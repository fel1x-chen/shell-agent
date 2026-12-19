"""Session selection, run ownership, and durable execution history."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

import psutil


def approval_digest(spec):
    return hashlib.sha256(spec.encode("utf-8")).hexdigest()


def audit_spec(spec):
    # Free-form argv and scripts may contain credentials in any position.
    record = {key: spec[key] for key in ("operation", "run_id", "revision", "policy",
              "mode", "reason", "executable") if key in spec}
    if "arguments" in spec:
        record["argument_count"] = len(spec["arguments"])
    record["digest"] = approval_digest(json.dumps(spec, sort_keys=True))
    return record


def state_folder():
    if os.name == "nt":
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    return base / "shell-agent"


class State:
    def __init__(self, folder=None):
        self.folder = folder or state_folder()
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(self.folder / "state.sqlite3", isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sessions(
                id TEXT PRIMARY KEY, title TEXT NOT NULL, active INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS untitled_sessions(session TEXT PRIMARY KEY, first_message TEXT);
            CREATE UNIQUE INDEX IF NOT EXISTS active_session ON sessions(active) WHERE active=1;
            CREATE TABLE IF NOT EXISTS runs(
                id TEXT PRIMARY KEY, session TEXT NOT NULL, workspace TEXT NOT NULL,
                controller TEXT NOT NULL, pid INTEGER NOT NULL, born REAL NOT NULL,
                phase TEXT NOT NULL, live INTEGER NOT NULL, context TEXT, pending TEXT);
            CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY, run_id TEXT NOT NULL, event TEXT NOT NULL,
                operation TEXT, result INTEGER, details TEXT, time TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS chat_turns(session TEXT, question TEXT, answer TEXT);
            CREATE INDEX IF NOT EXISTS chat_session ON chat_turns(session);
            CREATE TABLE IF NOT EXISTS step_numbers(run_id TEXT PRIMARY KEY, task_id TEXT, step INTEGER);
            CREATE TABLE IF NOT EXISTS run_kinds(run_id TEXT PRIMARY KEY, kind TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS removed_desktop_runs(run_id TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS outputs(run_id TEXT, content TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS workspace_updates(
                run_id TEXT, path TEXT, action TEXT, status TEXT, PRIMARY KEY(run_id, path));
        """)
        with self.transaction():
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                self._migrate_default_session()
            if version < 2:
                self.db.execute("ALTER TABLE chat_turns ADD COLUMN run_id TEXT")
                self.db.execute("PRAGMA user_version=2")
            for row in self.db.execute("SELECT * FROM runs WHERE live=1").fetchall():
                try:
                    alive = psutil.Process(row["pid"]).create_time() == row["born"]
                except psutil.NoSuchProcess:
                    alive = False
                if not alive:
                    phase = ("outcome_unknown" if row["phase"] in ("running", "cancelling")
                             else "interrupted")
                    self.db.execute("UPDATE runs SET phase=?,live=0,pending=NULL WHERE id=?", (phase, row["id"]))
                    self.db.execute("INSERT INTO events(run_id,event) VALUES(?,?)", (row["id"], phase))

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.rollback()
            raise
        else:
            self.db.commit()

    def sessions(self, *, untitled="New session"):
        return self.db.execute("""SELECT s.id,
            CASE WHEN u.session IS NULL THEN s.title ELSE ? END AS title, s.active
            FROM sessions s LEFT JOIN untitled_sessions u ON u.session=s.id ORDER BY s.rowid""", (untitled,)).fetchall()

    def active(self):
        return self.db.execute("SELECT * FROM sessions WHERE active=1").fetchone()

    def active_session_id(self):
        row = self.active()
        return row["id"] if row else None

    def _migrate_default_session(self):
        first = self.db.execute("SELECT id,title,active FROM sessions ORDER BY rowid LIMIT 1").fetchone()
        if first is None or first["title"] != "Default":
            return
        sid = first["id"]
        used = self.db.execute("""SELECT 1 FROM runs WHERE session=?
            UNION ALL SELECT 1 FROM chat_turns WHERE session=? LIMIT 1""", (sid, sid)).fetchone()
        if used:
            self.db.execute("UPDATE sessions SET title='Previous session' WHERE id=?", (sid,))
        else:
            self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))
            if first["active"]:
                self.db.execute("UPDATE sessions SET active=1 WHERE id=(SELECT id FROM sessions ORDER BY rowid LIMIT 1)")

    def _new(self, title):
        sid = uuid4().hex
        self.db.execute("UPDATE sessions SET active=0 WHERE active=1")
        self.db.execute("INSERT INTO sessions VALUES(?,?,1)", (sid, title or "New session"))
        if title is None:
            self.db.execute("INSERT INTO untitled_sessions(session) VALUES(?)", (sid,))
        return sid

    def manage(self, action, value=None):
        with self.transaction():
            if action == "new":
                return self._new(value)
            sid = value or self.active_session_id()
            if sid is None:
                raise ValueError("No active session.")
            rows = self.sessions()
            ids = [row["id"] for row in rows]
            if sid not in ids:
                raise ValueError("Unknown session ID.")
            if action == "use":
                self.db.execute("UPDATE sessions SET active=0 WHERE active=1")
                self.db.execute("UPDATE sessions SET active=1 WHERE id=?", (sid,))
                return sid
            if self.db.execute("SELECT 1 FROM runs WHERE session=? AND live=1", (sid,)).fetchone():
                raise ValueError("Finish or cancel the active run first.")
            self.db.execute("UPDATE runs SET context=NULL,pending=NULL WHERE session=?", (sid,))
            self.db.execute("UPDATE events SET details=NULL WHERE run_id IN (SELECT id FROM runs WHERE session=?)", (sid,))
            self.db.execute("DELETE FROM chat_turns WHERE session=?", (sid,))
            self.db.execute("UPDATE untitled_sessions SET first_message=NULL WHERE session=?", (sid,))
            self.db.execute("DELETE FROM outputs WHERE run_id IN (SELECT id FROM runs WHERE session=?)", (sid,))
            self.db.execute("DELETE FROM workspace_updates WHERE run_id IN (SELECT id FROM runs WHERE session=?)", (sid,))
            if action == "delete":
                active = self.active_session_id() == sid
                index = ids.index(sid)
                ids.pop(index)
                self.db.execute("DELETE FROM sessions WHERE id=?", (sid,))
                self.db.execute("DELETE FROM untitled_sessions WHERE session=?", (sid,))
                if active and ids:
                    self.db.execute("UPDATE sessions SET active=1 WHERE id=?", (ids[min(index, len(ids) - 1)],))
            return self.active_session_id()

    def rename_session(self, sid, title):
        title = title.strip()
        if not title:
            raise ValueError("Enter a session title.")
        with self.transaction():
            updated = self.db.execute("UPDATE sessions SET title=? WHERE id=?", (title, sid))
            if updated.rowcount != 1:
                raise ValueError("Unknown session ID.")
            self.db.execute("DELETE FROM untitled_sessions WHERE session=?", (sid,))

    def start(self, workspace, *, session_id=None, task_id=None, step=1, kind=None):
        with self.transaction():
            sid = session_id or self.active_session_id() or self._new(None)
            run = Run(self, uuid4().hex, uuid4().hex, sid, workspace.resolve())
            self.db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,'planning',1,NULL,NULL)",
                            (run.id, run.session, str(run.workspace), run.controller,
                             os.getpid(), psutil.Process().create_time()))
            self.db.execute("INSERT INTO step_numbers VALUES(?,?,?)", (run.id, task_id or run.id, step))
            if kind is not None:
                self.db.execute("INSERT INTO run_kinds VALUES(?,?)", (run.id, kind))
            return run

    def chat_turns(self, sid):
        return self.db.execute(
            "SELECT question,answer,run_id FROM chat_turns WHERE session=? ORDER BY rowid DESC LIMIT 12",
            (sid,),
        ).fetchall()

    def title_source(self, sid, question):
        self.db.execute("UPDATE untitled_sessions SET first_message=? WHERE session=? AND first_message IS NULL",
                        (question, sid))
        row = self.db.execute("SELECT first_message FROM untitled_sessions WHERE session=?", (sid,)).fetchone()
        return row["first_message"] if row else None

    def save_chat_turn(self, sid, question, answer, title=None, *, run_id=None):
        with self.transaction():
            self.db.execute("INSERT INTO chat_turns(session,question,answer,run_id) VALUES(?,?,?,?)",
                            (sid, question, answer, run_id))
            if title and self.db.execute("DELETE FROM untitled_sessions WHERE session=?", (sid,)).rowcount:
                self.db.execute("UPDATE sessions SET title=? WHERE id=?", (title, sid))

    def chat_run_questions(self, sid):
        return {entry["run_id"]: entry["question"] for entry in self.chat_run_entries(sid)}

    def chat_run_entries(self, sid):
        return self.db.execute("""SELECT run_id,question,
            CASE WHEN json_valid(answer) THEN json_type(answer, '$.task_request') = 'text' ELSE 0 END AS task_offer
            FROM chat_turns WHERE session=? AND run_id IS NOT NULL""", (sid,)).fetchall()

    def remove_desktop_run(self, sid, run_id):
        removed = self.db.execute("""INSERT OR IGNORE INTO removed_desktop_runs(run_id)
            SELECT r.id FROM runs r LEFT JOIN step_numbers n ON n.run_id=r.id
            WHERE r.session=? AND r.id=? AND r.live=0 AND COALESCE(n.task_id,r.id)=r.id
            AND NOT EXISTS (
                SELECT 1 FROM runs child JOIN step_numbers step ON step.run_id=child.id
                WHERE step.task_id=r.id AND child.live=1
            )""", (sid, run_id))
        if removed.rowcount != 1:
            raise ValueError("Select a finished run in this session.")

    def run_phases(self, task_id):
        return dict(self.db.execute("""SELECT r.id,r.phase FROM runs r
            LEFT JOIN step_numbers n ON n.run_id=r.id WHERE r.id=? OR n.task_id=?""",
            (task_id, task_id)))

    def history(self, sid, *, include_removed=True):
        rows = self.db.execute("""SELECT r.id,workspace,phase,pending,r.live,
            COALESCE(n.task_id,r.id) AS task_id,COALESCE(n.step,1) AS step,k.kind
            FROM runs r LEFT JOIN step_numbers n ON n.run_id=r.id
            LEFT JOIN run_kinds k ON k.run_id=r.id
            LEFT JOIN removed_desktop_runs removed ON removed.run_id=COALESCE(n.task_id,r.id)
            WHERE r.session=? AND (? OR removed.run_id IS NULL) ORDER BY r.rowid""",
            (sid, include_removed))
        history = []
        for row in rows:
            pending = json.loads(row["pending"]) if row["pending"] else None
            if pending and "digest" not in pending:
                pending = audit_spec(pending)
            events = []
            for event in self.db.execute("SELECT event,operation,result,details,time FROM events WHERE run_id=? ORDER BY seq", (row["id"],)):
                item = dict(event)
                if item["details"]:
                    data = json.loads(item["details"])
                    if "digest" not in data and any(key in data for key in ("revision", "arguments", "destination", "script")):
                        item["details"] = json.dumps(audit_spec(data))
                events.append(item)
            record = dict(row, pending=pending, events=events, output=[])
            updates = self.workspace_updates(row["id"])
            if updates:
                record["changes"] = updates
            history.append(record)
        return history

    def workspace_updates(self, run_id):
        return [dict(row) for row in self.db.execute(
            "SELECT status,action,path FROM workspace_updates WHERE run_id=? ORDER BY rowid", (run_id,)
        )]


@dataclass(frozen=True)
class Run:
    state: State
    id: str
    controller: str
    session: str
    workspace: Path

    def record_updates(self, changes):
        with self.state.transaction():
            self.state.db.executemany("INSERT INTO workspace_updates VALUES(?,?,?,'pending')",
                                      [(self.id, item["path"], item["action"]) for item in changes])

    def mark_update(self, path, status):
        self.state.db.execute("UPDATE workspace_updates SET status=? WHERE run_id=? AND path=?",
                              (status, self.id, path))

    def context(self):
        row = self.state.db.execute(
            "SELECT context FROM runs WHERE session=? AND context IS NOT NULL ORDER BY rowid DESC LIMIT 1",
            (self.session,)).fetchone()
        return row[0] if row else None

    def transition(self, before, phase, event, operation=None, *, done=False, result=None,
                   context=None, pending=None, approved_spec=None, details=None):
        with self.state.transaction():
            db = self.state.db
            allowed = tuple(before.split())
            marks = ",".join("?" for _ in allowed)
            if approved_spec is not None:
                row = db.execute("SELECT pending FROM runs WHERE id=?", (self.id,)).fetchone()
                if row is None or not row[0] or json.loads(row[0]).get("digest") != approval_digest(approved_spec):
                    raise ValueError("The proposal differs from the pending approval.")
            changed = db.execute(f"""UPDATE runs SET phase=?,live=?,context=COALESCE(?,context),pending=?
                WHERE id=? AND controller=? AND session=? AND live=1 AND phase IN ({marks})""",
                (phase, int(not done), context, pending, self.id, self.controller, self.session, *allowed))
            if changed.rowcount != 1:
                raise ValueError("This controller cannot change the run in its current state.")
            db.execute("INSERT INTO events(run_id,event,operation,result,details) VALUES(?,?,?,?,?)",
                       (self.id, event, operation, result, json.dumps(details) if details else None))

    def review(self, operation, details):
        spec = json.dumps({**details, "operation": operation, "run_id": self.id,
                           "session_id": self.session, "revision": uuid4().hex}, sort_keys=True)
        record = audit_spec(json.loads(spec))
        self.transition("planning collected approval", "approval", "approval_requested", operation,
                        pending=json.dumps(record), details=record)
        return spec

    def decide(self, spec, approved):
        if approved is not None and not isinstance(approved, bool):
            raise TypeError("Approval must be an explicit yes, no or cancellation.")
        operation = json.loads(spec)["operation"]
        details = audit_spec(json.loads(spec))
        if approved:
            details["decision"] = "allowed"
            self.transition("approval", "running", "launch_requested", operation, approved_spec=spec, details=details)
        else:
            phase = "cancelled" if approved is None else "declined"
            details["decision"] = phase
            self.transition("approval", phase, phase, operation, done=True, approved_spec=spec, details=details)
        return approved

    def claim_command(self, details):
        """Consume the latest approved launch, checking the spec at the process boundary."""
        with self.state.transaction():
            db = self.state.db
            row = db.execute("""SELECT e.event,e.operation,e.details FROM events e
                JOIN runs r ON r.id=e.run_id WHERE r.id=? AND r.session=? AND r.controller=?
                AND r.workspace=? AND r.phase='running' AND r.live=1 ORDER BY e.seq DESC LIMIT 1""",
                (self.id, self.session, self.controller, str(self.workspace))).fetchone()
            if not row or row["event"] != "launch_requested":
                raise ValueError("This run has no unused command approval.")
            approved = json.loads(row["details"])
            spec = {**details, "operation": row["operation"], "run_id": self.id,
                    "session_id": self.session, "revision": approved["revision"]}
            if approval_digest(json.dumps(spec, sort_keys=True)) != approved["digest"]:
                raise ValueError("The command or workspace changed after approval. Review it again.")
            db.execute("INSERT INTO events(run_id,event,operation) VALUES(?,?,?)",
                       (self.id, "approval_consumed", row["operation"]))
