from contextlib import ExitStack
from io import StringIO
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from deepseek_fixture import deepseek_http_fixture



class CliTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.workspace = self.root / "project"
        self.workspace.mkdir()
        self.env = dict(os.environ, LOCALAPPDATA=temp.name, XDG_STATE_HOME=temp.name,
                        HOME=temp.name, PYTHONIOENCODING="utf-8", DEEPSEEK_API_KEY="",
                        OPENAI_API_KEY="", GIT_CONFIG_NOSYSTEM="1")

    def cli(self, *args, answer="", cwd=None):
        return subprocess.run([sys.executable, "-m", "shell_agent", *args], input=answer,
                              capture_output=True, encoding="utf-8", cwd=cwd or self.workspace,
                              env=self.env, timeout=30)

    def mock_planner(self, plan_for):
        stack = ExitStack()
        self.addCleanup(stack.close)
        env, requests = stack.enter_context(deepseek_http_fixture(plan_for))
        self.env.update(env)
        return requests

    def history(self):
        return json.loads(self.cli("session", "history").stdout)

    def session(self, *args):
        result = self.cli("session", *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def wait_phase(self, phase):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            runs = self.history()
            if runs and runs[-1]["phase"] == phase:
                return runs[-1]
        self.fail(f"No run reached {phase}")

    def test_labeled_process_fixtures(self):
        self.mock_planner(lambda _: {"operation": "git_version", "filename": None})
        fixtures = json.loads(Path(__file__).with_name("cli_cases.json").read_text(encoding="utf-8"))
        for case in fixtures:
            with self.subTest(case=case["id"]):
                result = self.cli(*case["args"], answer=case["answer"])
                self.assertEqual(result.returncode, case["code"], result.stderr)
                self.assertIn(case["visible"], result.stdout + result.stderr)
                run = self.history()[-1]
                self.assertEqual(run["phase"], case["phase"])
                self.assertEqual([e["event"] for e in run["events"]], case["events"])

    def test_interactive_review_lists_literal_arguments_and_separates_streams(self):
        from shell_agent.command_input import format_command
        from shell_agent.state import State
        from shell_agent.tasks import run_command
        from shell_agent.terminal import write

        out, err = StringIO(), StringIO()
        out.isatty = err.isatty = lambda: True
        with patch.dict(os.environ, self.env), patch("sys.stdout", out), patch("sys.stderr", err):
            state = State()
            self.addCleanup(state.db.close)
            script = "import sys; print('answer'); print('warning', file=sys.stderr)"
            code = run_command(state.start(self.workspace), [sys.executable, "-c", script, "", "two words"],
                               lambda _: True, print, write, host=True)
        self.assertEqual(code, 0)
        expected = format_command([sys.executable, "-c", script, "", "two words"])
        self.assertIn("Command to review\n" + expected + "\n", out.getvalue())
        self.assertIn('Argument 3  ""', out.getvalue())
        self.assertIn('Argument 4  "two words"', out.getvalue())
        self.assertIn("Working directory", out.getvalue())
        self.assertIn("Permissions  host", out.getvalue())
        self.assertNotIn("executable_id", out.getvalue())
        self.assertIn("Standard output (stdout)\nanswer", out.getvalue())
        self.assertIn("Standard error (stderr)\nwarning", err.getvalue())
        self.assertIn("Exit 0", out.getvalue())

    def test_explicit_shell_pipeline_runs_only_after_review(self):
        script = ("'blue sky' | ForEach-Object { $_.ToUpper() }" if os.name == "nt"
                  else "printf 'blue sky\\n' | tr a-z A-Z")
        for answer, code in (("n\n", 1), ("y\n", 0)):
            result = self.cli("run", "--host", "--shell", script, answer=answer)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            self.assertIn(json.dumps(script), result.stdout)
            self.assertIn('"mode": "shell"', result.stdout)
            self.assertEqual("BLUE SKY" in result.stdout, code == 0)
        invalid = self.cli("run", "--shell", "echo", "extra")
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("one quoted value", invalid.stderr)

    def test_local_program_needs_explicit_host_selection_then_separate_approval(self):
        if os.name == "nt":
            program = sys.executable
        else:
            program = str(self.workspace / "local-tool")
            Path(program).write_text("#!/bin/sh\nprintf 'marker-123\\n'\n", encoding="utf8")
            Path(program).chmod(0o700)
        args = ("run", program, "-c", "print('marker-123')")
        for answer, selected, code in [("y\ny\n", False, 1), ("host\nn\n", True, 1), ("host\ny\n", True, 0)]:
            with self.subTest(answer=answer):
                result = self.cli(*args, answer=answer)
                self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                self.assertIn("Type host", result.stdout)
                self.assertEqual("Run once?" in result.stdout, selected)
                self.assertEqual("Exit 0" in result.stdout, code == 0)
        history = self.history()
        for run in history[:-1]:
            self.assertNotIn("launch_requested", [e["event"] for e in run["events"]])
        events = [e["event"] for e in history[-1]["events"]]
        self.assertEqual(events[:4], ["approval_requested", "host_review_selected", "approval_requested", "launch_requested"])
        self.assertEqual(events.count("approval_consumed"), 1)

    def test_edit_chat_preview_then_revise_the_pending_approval(self):
        requests = self.mock_planner(lambda _: {"command": ["git", "status"], "explanation": "Show status."})
        result = self.cli("chat", "--no-rag", answer=(
            "Show Git status\n/edit git 'unclosed\n/edit git status --short\n/run\ne\n\ne\ngit --version\ny\n/exit\n"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Edit rejected", result.stdout)
        self.assertIn("Edit cancelled", result.stdout)
        self.assertIn('"--short"', result.stdout)
        self.assertIn("git version ", result.stdout)
        self.assertEqual(len(requests), 1)
        events = self.history()[-1]["events"]
        self.assertEqual([e["event"] for e in events][:5], [
            "approval_requested", "command_revised", "approval_requested", "launch_requested", "approval_consumed"])
        digests = [json.loads(e["details"])["digest"] for e in events[:4] if e["details"]]
        self.assertNotEqual(digests[0], digests[1])
        self.assertEqual(digests[1], digests[2])

    def test_installed_git_version_uses_restricted_review_in_chat_and_tasks(self):
        command = ["git", "--version"]
        replies = iter([{"command": command, "target_scope": "host", "explanation": "Read the Git version."},
                        {"operation": "command", "target_scope": "host", "argv": command}])
        self.mock_planner(lambda _: next(replies))
        for mode, args, answer in (("chat", ["--no-rag"], "Check Git version\n/run\ny\n/exit\n"),
                                   ("task", ["Check Git version"], "y\n")):
            with self.subTest(mode=mode):
                result = self.cli(mode, *args, answer=answer)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("current-account", result.stdout)
                self.assertIn('"policy": "restricted"', result.stdout)
                self.assertIn("git version ", result.stdout)

    def test_editing_a_generated_task_rechecks_policy_before_approval(self):
        requests = self.mock_planner(lambda _: {"operation": "command", "argv": ["git", "--version"]})
        result = self.cli("task", "Show Git version", answer="e\ngit clean\ny\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Denied", result.stdout, result.stderr)
        self.assertEqual(len(requests), 1)
        events = self.history()[-1]["events"]
        self.assertEqual([e["event"] for e in events], ["approval_requested", "command_revised", "denied"])

    def test_successful_wrong_operation_is_only_executed(self):
        self.mock_planner(lambda _: {"operation": "git_version", "criteria": {"operations": ["git_version"],
                                                                               "report": None}})
        for options in ([], ["--stepwise"]):
            with self.subTest(options=options):
                result = self.cli("task", *options, "Report how many files are in this workspace.", answer="y\n")
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertIn("no independent result check", result.stdout)
                parent, step = self.history()[-2:]
                self.assertEqual((parent["phase"], step["phase"]), ("executed", "completed"))
                self.assertEqual(parent["events"][-1]["event"], "results_collected")

    def test_expected_workspace_count_checked_against_observed_data(self):
        (self.workspace / "one.txt").write_text("one")
        (self.workspace / "two.txt").write_text("two")
        self.mock_planner(lambda body: ({"operation": "complete", "message": "Done."}
                                        if json.loads(body["messages"][-1]["content"]).get("observed")
                                        else {"operation": "files", "files": {"action": "size", "path": "."}}))
        for count, phase in ((2, "completed"), (3, "failed")):
            result = self.cli("task", "--stepwise", "--expect-output", f'"file_count": {count}',
                              "Count the regular files in this workspace.", answer="y\n")
            self.assertEqual(result.returncode, 0 if count == 2 else 2, result.stdout)
            self.assertEqual(self.history()[-2]["phase"], phase)

    def test_natural_language_requires_deepseek_key(self):
        commands = (("chat",), ("task", "show git version"), ("task", "--stepwise", "show git version"))
        for command in commands:
            with self.subTest(command=command):
                result = self.cli(*command, answer="y\n")
                self.assertEqual(result.returncode, 2)
                self.assertIn("Set DEEPSEEK_API_KEY", result.stdout + result.stderr)
                self.assertNotIn("Run once?", result.stdout)

    def test_offline_status_in_repository(self):
        subprocess.run(["git", "init", "-q"], cwd=self.workspace, env=self.env, check=True)
        # A direct command must work even with a configured but unreachable provider.
        self.env.update(DEEPSEEK_API_KEY="unusable", HTTPS_PROXY="http://127.0.0.1:1")
        guard = self.root / "import-guard"
        guard.mkdir()
        (guard / "sitecustomize.py").write_text(
            "import sys\nsys.modules['shell_agent.planner'] = None\nsys.modules['openai'] = None\n")
        self.env["PYTHONPATH"] = os.pathsep.join([str(guard), self.env.get("PYTHONPATH", "")])
        result = self.cli("run", "git", "status", answer="y\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Run once?", result.stdout)
        self.assertIn(f"Platform {platform.system()}", result.stdout)
        self.assertEqual(self.history()[-1]["events"][-1]["operation"], "git_status")

    def test_switch_while_pending_and_clear(self):
        def plan_for(request):
            system = request["messages"][0]["content"]
            operation = "git_version" if "last successful operation was git_version" in system else "unsupported"
            return {"operation": operation, "filename": None}

        self.mock_planner(plan_for)
        a = self.session("new", "A")
        proc = subprocess.Popen([sys.executable, "-m", "shell_agent", "run", "git", "--version"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=self.workspace, env=self.env, text=True, encoding="utf-8")
        try:
            run = self.wait_phase("approval")
            self.assertEqual(run["pending"]["argument_count"], 1)
            self.assertEqual(Path(run["workspace"]), self.workspace.resolve())
            self.assertEqual(self.cli("session", "clear").returncode, 2)
            b = self.session("new", "B")
            self.assertEqual(self.cli("session", "delete", a).returncode, 2)
            self.assertEqual(self.history(), [])
            out, err = proc.communicate("yes\n", timeout=10)
            self.assertEqual(proc.returncode, 0, err)
            self.assertIn(a, out)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        self.assertEqual(self.history(), [])
        self.assertEqual(self.cli("task", "repeat").returncode, 2)
        self.session("use", a)
        self.assertEqual(self.history()[-1]["output"], [])
        self.assertEqual(self.cli("task", "再查一次", answer="y\n").returncode, 0)
        self.session("clear")
        cleared = self.history()
        self.assertTrue(all(not run["output"] for run in cleared))
        self.assertTrue(all(event["details"] is None for run in cleared for event in run["events"]))
        self.assertEqual(cleared[-1]["events"][-1]["operation"], "git_version")
        self.assertEqual(self.cli("task", "repeat").returncode, 2)
        self.session("use", b)

    def test_middle_deletion_routes_next_task(self):
        requests = self.mock_planner(lambda _: {"operation": "git_version", "filename": None})
        middle = self.session("new", "Middle")
        last = self.session("new", "Last")
        self.session("use", middle)
        self.assertEqual(self.session("delete", middle), last)
        active, = [s for s in json.loads(self.session("list")) if s["active"]]
        self.assertEqual(active["id"], last)
        result = self.cli("task", "查看 Git 版本", answer="y\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(last, result.stdout)
        system = requests[0]["messages"][0]["content"]
        self.assertIn(f"Current session ID: {last}.", system)
        self.assertNotIn(middle, system)
        self.assertEqual(self.history()[-1]["events"][-1]["operation"], "git_version")

    def test_crash_after_intent_preserves_steps_without_replay(self):
        script = """
from shell_agent.state import State
from pathlib import Path
import os
s = State()
r = s.start(Path.cwd())
r.decide(r.review('listeners', {}), True)
r.transition('running','collected','collected','listeners')
r.decide(r.review('export', {'destination':'report.json'}), True)
os._exit(3)
"""
        result = subprocess.run([sys.executable, "-c", script], cwd=self.workspace, env=self.env)
        self.assertEqual(result.returncode, 3)
        run, = self.history()
        self.assertEqual(run["phase"], "outcome_unknown")
        self.assertEqual(run["output"], [])
        self.assertEqual([e["event"] for e in run["events"]][-3:],
                         ["approval_requested", "launch_requested", "outcome_unknown"])
        self.assertEqual(self.history(), [run])
        self.assertFalse((self.workspace / "report.json").exists())

    def test_crash_during_workspace_apply_never_retries_unknown_or_pending_paths(self):
        script = """
from shell_agent.state import State
from pathlib import Path
import os
state = State()
run = state.start(Path.cwd())
changes = [{"path": name, "action": "add"} for name in ("first", "second", "third")]
details = {"changes": changes, "policy": "workspace"}
run.decide(run.review("workspace_changes", details), True)
run.claim_command(details)
run.record_updates(changes)
for path in ("first", "second"):
    run.mark_update(path, "unknown")
    Path(path).write_bytes(b"approved")
    if path == "second":
        os._exit(3)
    run.mark_update(path, "applied")
"""
        result = subprocess.run([sys.executable, "-c", script], cwd=self.workspace, env=self.env)
        self.assertEqual(result.returncode, 3)
        run, = self.history()
        self.assertEqual(run["phase"], "outcome_unknown")
        self.assertEqual([row["status"] for row in run["changes"]], ["applied", "unknown", "pending"])
        (self.workspace / "second").write_bytes(b"manual change")
        self.assertEqual(self.history(), [run])
        self.assertEqual((self.workspace / "second").read_bytes(), b"manual change")
        self.assertFalse((self.workspace / "third").exists())
