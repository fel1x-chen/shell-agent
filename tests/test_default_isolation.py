import json
from pathlib import Path, PurePosixPath
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from shell_agent.execution import ProcessResult
from shell_agent.planner import TaskPlan
from shell_agent.sandbox import IsolationUnavailable
from shell_agent.state import State
from shell_agent.tasks import natural_task, run_command


class DefaultIsolationTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name).resolve()
        self.state = State(self.folder / "state")
        self.addCleanup(self.state.db.close)

    def test_direct_and_generated_commands_use_same_sandbox_review(self):
        argv = ["cat", "two words.txt"]
        sandbox = SimpleNamespace(resolve=Mock(return_value=PurePosixPath("/usr/bin/cat")),
                                  guest_workspace="/workspace", effects="read-only workspace; no network",
                                  workspace_identity=(1, 2))
        result = ProcessResult(0, b"approved", b"", 0.01, False, trees=({}, {}))
        previews = []
        for generated in (False, True):
            for accepted in (False, True):
                with self.subTest(generated=generated, accepted=accepted), \
                     patch("shell_agent.tasks.sandbox_backend") as backend, \
                     patch("shell_agent.tasks.execute", return_value=(result, "exited")) as launch, \
                     patch("shell_agent.planner.plan_task",
                           return_value=TaskPlan(operation="command", argv=argv)):
                    backend.return_value.prepare.return_value = sandbox
                    run = self.state.start(self.folder)
                    output = []
                    write = Mock()

                    def confirm(prompt):
                        self.assertEqual(prompt, "Run once? [y/N] ")
                        launch.assert_not_called()
                        preview = json.loads(output[-1])
                        self.assertEqual(preview["policy"], "workspace")
                        self.assertEqual(preview["cwd"], "/workspace")
                        self.assertEqual(preview["arguments"], ["two words.txt"])
                        previews.append(preview)
                        return accepted

                    if generated:
                        code = natural_task(run, "Read the fixture file", None, confirm, output.append, write)
                    else:
                        code = run_command(run, argv, confirm, output.append, write)
                    self.assertEqual(code, 0 if accepted else 1, output)
                    self.assertEqual(launch.call_count, int(accepted))
                    backend.return_value.prepare.assert_called_once_with(self.folder)
                    if accepted:
                        self.assertIs(launch.call_args.args[0].sandbox, sandbox)
                        write.assert_called_once_with(b"approved", b"")
        self.assertTrue(all(preview == previews[0] for preview in previews))

    def test_restricted_version_check_does_not_override_an_isolated_host_target_or_other_tools(self):
        for command, options in ((["git", "--version"], {"require_isolation": True}),
                                 (["git", "--version"], {"workspace_write": True}),
                                 (["git", "--version", "extra"], {}),
                                 (["other-tool", "--version"], {})):
            with self.subTest(command=command, options=options):
                run = self.state.start(self.folder)
                confirm = Mock()
                result = run_command(run, command, confirm, lambda _: None, Mock(), target_scope="host", **options)
                self.assertEqual(result, 2)
                self.assertEqual(self.state.history(run.session)[-1]["phase"], "clarification_required")
                confirm.assert_not_called()

    def test_missing_sandbox_fails_closed_and_host_is_explicit(self):
        argv = [sys.executable, "-c", "print(42)"]
        result = ProcessResult(0, b"42", b"", 0.01, False)
        with patch("shell_agent.tasks.sandbox_backend") as backend, \
             patch("shell_agent.tasks.execute", return_value=(result, "exited")) as launch:
            prepare = backend.return_value.prepare
            prepare.side_effect = IsolationUnavailable("sandbox fixture unavailable")
            confirm, write, output = Mock(return_value=True), Mock(), []
            run = self.state.start(self.folder)
            self.assertEqual(run_command(run, argv, confirm, output.append, write), 2)
            self.assertIn("No process started", output[-1])
            self.assertEqual(self.state.history(run.session)[-1]["events"][-1]["event"], "isolation_unavailable")
            confirm.assert_not_called()
            launch.assert_not_called()
            prepare.assert_called_once()
            run = self.state.start(self.folder)
            self.assertEqual(run_command(run, argv, confirm, output.append, write, host=True), 0)
            self.assertEqual(launch.call_args.args[0].policy, "host")
            prepare.assert_called_once()

    def test_one_time_host_review_for_planned_host_target_keeps_explicit_isolation(self):
        import sys

        plan = TaskPlan(operation="command", argv=[sys.executable, "--version"], target_scope="host")
        for sandbox in (None, Mock()):
            with self.subTest(isolated=sandbox is not None), patch("shell_agent.planner.plan_task", return_value=plan), \
                    patch("shell_agent.tasks.execute") as launch:
                confirm = Mock(side_effect=[True, False])
                run = self.state.start(self.folder)
                code = natural_task(run, "Check the installed Python version", None, confirm, Mock(), Mock(),
                                    offer_host=True, sandbox=sandbox)
                self.assertNotEqual(code, 0)
                if sandbox is None:
                    self.assertEqual(confirm.call_count, 2)
                    self.assertTrue(confirm.call_args_list[0].kwargs["host_request"])
                    self.assertIn("Run once?", confirm.call_args_list[1].args[0])
                else:
                    confirm.assert_not_called()
                launch.assert_not_called()

    def test_explicit_denial_does_not_try_sandbox(self):
        with patch("shell_agent.tasks.sandbox_backend") as backend, \
             patch("shell_agent.tasks.execute") as launch:
            confirm = Mock()
            code = run_command(self.state.start(self.folder), ["git", "clean", "-fd"], confirm, Mock(), Mock(),
                               offer_host=True, target_scope="host")
            self.assertEqual(code, 2)
            confirm.assert_not_called()
            backend.assert_not_called()
            launch.assert_not_called()

    def test_unavailable_guest_executable_does_not_request_approval(self):
        with patch("shell_agent.tasks.sandbox_backend") as backend, \
             patch("shell_agent.tasks.execute") as launch:
            sandbox = backend.return_value.prepare.return_value
            sandbox.resolve.side_effect = FileNotFoundError("Not installed in the guest.")
            confirm, output = Mock(), []
            run = self.state.start(self.folder)
            code = run_command(run, ["example-tool"], confirm, output.append, Mock())
            self.assertEqual(code, 2)
            self.assertEqual(output[0], "Not installed in the guest.")
            self.assertIn("--shell", output[1])
            self.assertEqual(self.state.history(run.session)[-1]["phase"], "unsupported")
            confirm.assert_not_called()
            launch.assert_not_called()
