import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from deepseek_fixture import deepseek_http_fixture
from shell_agent.sandbox import IsolationUnavailable, LinuxSandbox
from shell_agent.state import State
from shell_agent.tasks import run_command


class SandboxTests(unittest.TestCase):
    def test_isolated_process_can_read_project_and_write_scratch(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("The Bubblewrap backend is Linux-only.")
        with TemporaryDirectory() as directory, socket.socket() as listener:
            folder = Path(directory)
            workspace = folder / "project"
            workspace.mkdir()
            inside = workspace / "project.txt"
            inside.write_text("project")
            outside = folder / "outside.txt"
            outside.write_text("outside")
            (workspace / "linked.txt").hardlink_to(outside)
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(0.1)
            try:
                LinuxSandbox.prepare(workspace)
            except IsolationUnavailable as error:
                if os.getenv("SHELL_AGENT_TEST_SANDBOX") == "1":
                    raise
                self.skipTest(str(error))

            fixture = f"""
import os
from pathlib import Path
import socket
assert Path.cwd() == Path('/workspace')
assert Path('project.txt').read_text() == 'project'
scratch = Path('/tmp/sandbox-probe')
scratch.write_text('temporary')
assert scratch.read_text() == 'temporary'
assert not Path({str(outside)!r}).exists()
assert os.getenv('DEEPSEEK_API_KEY') is None
assert len(os.listdir('/proc/self/fd')) == 4
for target in ('project.txt', 'linked.txt'):
    try:
        Path(target).write_text('changed')
    except OSError:
        pass
    else:
        raise AssertionError('workspace is writable')
for family in (socket.AF_INET, socket.AF_UNIX):
    try:
        with socket.socket(family) as client:
            if family == socket.AF_INET:
                client.connect({listener.getsockname()!r})
    except PermissionError:
        pass
    else:
        raise AssertionError('socket creation was allowed')
print('isolated-workspace-verified')
"""
            args = [sys.executable, "-m", "shell_agent", "run", "--require-isolation", "python3", "-c", fixture]
            env = {**os.environ, "XDG_STATE_HOME": str(folder / "state"), "DEEPSEEK_API_KEY": "fixture-key"}
            denied = subprocess.run(args, input="n\n", text=True, cwd=workspace, env=env,
                                    capture_output=True, timeout=15)
            self.assertEqual(denied.returncode, 1, denied.stderr)
            self.assertNotIn("Exit 0", denied.stdout)
            accepted = subprocess.run(args, input="y\n", text=True, cwd=workspace, env=env,
                                      capture_output=True, timeout=15)
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            self.assertIn('"policy": "isolated"', accepted.stdout)
            self.assertIn("Run once? [y/N] isolated-workspace-verified\n", accepted.stdout)
            self.assertEqual(inside.read_text(), "project")
            self.assertEqual(outside.read_text(), "outside")
            with self.assertRaises(TimeoutError):
                listener.accept()

            def plan_for(_):
                return {"operation": "command", "argv": ["cat", "project.txt"], "requires_isolation": True}

            with deepseek_http_fixture(plan_for) as (provider, requests):
                natural = subprocess.run(
                    [sys.executable, "-m", "shell_agent", "task", "--require-isolation", "Read project.txt"],
                    input="y\n", text=True, cwd=workspace, env={**env, **provider},
                    capture_output=True, timeout=20,
                )
            self.assertEqual(natural.returncode, 0, natural.stdout + natural.stderr)
            self.assertIn("Run once? [y/N] project", natural.stdout)
            self.assertIn("read-only guest workspace /workspace", requests[0]["messages"][0]["content"])

            state = State(folder / "replacement-state")
            try:
                run = state.start(workspace)
                sandbox = LinuxSandbox.prepare(workspace)

                def replace_workspace(_):
                    workspace.rename(folder / "moved")
                    workspace.mkdir()
                    return True

                output = []
                status = run_command(run, ["true"], replace_workspace, output.append, lambda *_: None,
                                     sandbox=sandbox)
                self.assertEqual(status, 1)
                self.assertIn("workspace changed", output[-1])
            finally:
                state.db.close()
