from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from shell_agent.execution import Proposal, execute
from shell_agent.state import State
from shell_agent.tasks import run_command


class StateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = State(self.root)
        self.addCleanup(self.store.db.close)
        self.run = self.store.start(self.root)

    def test_automatic_title_keeps_the_first_message_and_is_assigned_once(self):
        session = self.store.manage("new")
        self.assertEqual(self.store.active()["title"], "New session")
        self.assertEqual(self.store.title_source(session, "First question"), "First question")
        self.assertEqual(self.store.title_source(session, "Retry"), "First question")
        self.store.save_chat_turn(session, "Retry", "answer", "First topic")
        self.assertIsNone(self.store.title_source(session, "Follow-up"))
        self.store.save_chat_turn(session, "Follow-up", "answer", "Different topic")
        self.assertEqual(self.store.active()["title"], "First topic")
        named = self.store.manage("new", "Named session")
        self.assertIsNone(self.store.title_source(named, "Named session question"))

    def test_fresh_state_only_creates_a_session_when_work_starts(self):
        with TemporaryDirectory() as name:
            state = State(Path(name))
            try:
                self.assertIsNone(state.active())
                self.assertEqual(state.sessions(), [])
                run = state.start(Path(name))
                self.assertEqual(run.session, state.active_session_id())
                self.assertEqual(state.active()["title"], "New session")
                run.transition("planning", "completed", "fixture", done=True)
                self.assertIsNone(state.manage("delete", run.session))
                self.assertEqual(state.sessions(), [])
            finally:
                state.db.close()

    def test_legacy_default_preserves_history_and_removes_empty_placeholder(self):
        for used in (False, True):
            with self.subTest(used=used), TemporaryDirectory() as name:
                folder = Path(name)
                old = State(folder)
                try:
                    sid = old.manage("new", "Default")
                    if used:
                        run = old.start(folder)
                        run.transition("planning", "completed", "fixture", done=True)
                        old.save_chat_turn(sid, "question", "answer")
                    old.db.execute("ALTER TABLE chat_turns DROP COLUMN run_id")
                    old.db.execute("PRAGMA user_version=0")
                finally:
                    old.db.close()
                migrated = State(folder)
                try:
                    if used:
                        self.assertEqual(migrated.active_session_id(), sid)
                        self.assertEqual(migrated.active()["title"], "Previous session")
                        self.assertEqual(migrated.chat_turns(sid)[0]["question"], "question")
                        self.assertEqual(migrated.history(sid)[0]["id"], run.id)
                    else:
                        self.assertEqual(migrated.sessions(), [])
                finally:
                    migrated.db.close()

    def test_approval_is_bound_to_controller_and_spec_and_consumed(self):
        spec = self.run.review("git_version", {"arguments": ["--version"]})
        with self.assertRaises(ValueError):
            replace(self.run, controller="other").decide(spec, True)
        with self.assertRaises(ValueError):
            self.run.decide(spec.replace("--version", "status"), True)
        self.run.decide(spec, True)
        with self.assertRaises(ValueError):
            self.run.decide(spec, True)

    def test_identical_commands_in_two_sessions_require_their_own_approval(self):
        other_session = self.store.manage("new", "Other")
        other = self.store.start(self.root, session_id=other_session)
        details = {"arguments": ["--version"]}
        first = self.run.review("git_version", details)
        second = other.review("git_version", details)
        with self.assertRaises(ValueError):
            other.decide(first, True)
        with self.assertRaises(ValueError):
            replace(self.run, session=other_session).decide(first, True)
        for session in (other_session, self.run.session):
            events = self.store.history(session)[0]["events"]
            self.assertNotIn("launch_requested", [event["event"] for event in events])
        other.decide(second, True)
        self.run.decide(first, True)

    def test_edit_then_revert_still_needs_fresh_approval(self):
        original = self.run.review("git_status", {"arguments": ["status"]})
        edited = self.run.review("git_status", {"arguments": ["status", "--short"]})
        latest = self.run.review("git_status", {"arguments": ["status"]})
        for stale in (original, edited):
            with self.assertRaises(ValueError):
                self.run.decide(stale, True)
        self.run.decide(latest, True)
        with self.assertRaises(ValueError):
            self.run.decide(latest, True)
        events = self.store.history(self.run.session)[0]["events"]
        self.assertEqual(sum(e["event"] == "launch_requested" for e in events), 1)

    def test_reviewed_process_receives_exact_arguments_cwd_and_closed_stdin(self):
        script = ("import json, os, sys; "
                  "print(json.dumps([sys.argv[1:], os.getcwd(), sys.stdin.read(), "
                  "os.getenv('DEEPSEEK_API_KEY')])); sys.exit(7)")
        args = ("two words", "Unicode-\u96ea", 'embedded"quote', "")
        proposal = Proposal(Path(sys.executable), ("-c", script, *args), self.root)
        self.run.decide(self.run.review("command", proposal.details()), True)
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture-only"}):
            result, event = execute(proposal, self.run)
        self.assertEqual((event, result.returncode), ("exited", 7))
        received, cwd, stdin, key = json.loads(result.stdout)
        self.assertEqual(received, list(args))
        self.assertTrue(Path(cwd).samefile(self.root))
        self.assertEqual((stdin, key), ("", None))
        with self.assertRaisesRegex(ValueError, "unused command approval"):
            execute(proposal, self.run)

    def test_host_inherits_system_paths_but_no_provider_credentials(self):
        program = ("import json, os; print(json.dumps([os.getenv(k) for k in "
                   "['HOME', 'TEMP', 'ProgramFiles', 'PSModuleAnalysisCachePath', "
                   "'OPENAI_API_KEY', 'SHELL_AGENT_API_KEY', 'DEEPSEEK_API_KEY']]))")
        proposal = Proposal(Path(sys.executable), ("-c", program), self.root, policy="host", targets=None)
        self.run.decide(self.run.review("command", proposal.details()), True)
        folder = str(self.root)
        cache = str(self.root / "PowerShell cache")
        with patch.dict(os.environ, HOME=folder, TEMP=folder, PSModuleAnalysisCachePath=cache,
                        OPENAI_API_KEY="example", SHELL_AGENT_API_KEY="example", DEEPSEEK_API_KEY="example"):
            result, _ = execute(proposal, self.run)
        paths = [os.environ["ProgramFiles"], cache] if os.name == "nt" else [None, None]
        self.assertEqual(json.loads(result.stdout), [folder, folder, *paths, None, None, None])

    def test_changed_launch_fields_do_not_consume_approval(self):
        other = self.root / "other"
        other.mkdir()
        proposal = Proposal(Path(sys.executable), ("-c", "print(1)"), self.run.workspace, "host")
        self.run.decide(self.run.review("command", proposal.details()), True)
        with patch("shell_agent.execution.subprocess.Popen") as launch:
            for change in (dict(policy="restricted"), dict(arguments=("-c", "print(2)")),
                           dict(cwd=other), dict(mode="shell"), dict(targets=("elsewhere",)),
                           dict(executable=other / "changed")):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, "changed"):
                    execute(replace(proposal, **change), self.run)
            launch.assert_not_called()

    def test_cancellation_pending_until_process_termination(self):
        proposal = Proposal(Path(sys.executable), ("-c", "import time; time.sleep(30)"), self.root)
        from shell_agent.execution import terminate
        observed = []

        def observe_termination(process):
            observed.append(self.store.history(self.run.session)[0]["phase"])
            terminate(process)
            self.assertIsNotNone(process.returncode)

        with patch("shell_agent.tasks.propose", return_value=proposal), \
             patch("shell_agent.execution.drain", side_effect=KeyboardInterrupt), \
             patch("shell_agent.execution.terminate", observe_termination):
            code = run_command(self.run, ["git", "--version"], lambda _: True,
                               lambda _: None, lambda *_: None)
        self.assertEqual(code, 130)
        self.assertEqual(observed, ["cancelling"])
        events = self.store.history(self.run.session)[0]["events"]
        self.assertEqual([e["event"] for e in events][-2:], ["termination_requested", "cancelled"])
        self.assertIsNotNone(events[-1]["result"])
