import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from shell_agent.execution import PolicyError, propose
from shell_agent.state import State
from shell_agent.tasks import run_command


class ReadOnlyGitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.repo = root / "sample repo"
        self.repo.mkdir()
        self.state = State(root / "state")
        self.addCleanup(self.state.db.close)
        self.git("init", "-q", "-b", "trial")

    def git(self, *args):
        env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR", "PATH") if key in os.environ}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", *args],
            cwd=self.repo, env=env, text=True,
        )

    def commit(self, name, subject):
        (self.repo / name).write_text(subject + "\n", encoding="utf-8")
        self.git("--literal-pathspecs", "add", "--", name)
        self.git("commit", "-qm", subject)

    def read(self, *args):
        messages, output = [], Mock()

        def approve(_):
            launch.assert_not_called()
            return True

        with patch("subprocess.Popen", wraps=subprocess.Popen) as launch, \
             patch("shell_agent.tasks.sandbox_backend", side_effect=AssertionError("unexpected isolation")):
            code = run_command(self.state.start(self.repo), ["git", *args], approve, messages.append, output)
        self.assertEqual(code, 0, (messages, output.call_args))
        spec = json.loads(messages[0])
        self.assertEqual(spec["policy"], "restricted")
        probe, command = launch.call_args_list
        self.assertEqual(probe.args[0][1:3], ["config", "--get-regexp"])
        self.assertEqual(str(probe.args[0][0]), spec["executable"])
        self.assertEqual(list(map(str, command.args[0])), [spec["executable"], *spec["arguments"]])
        self.assertEqual(str(command.kwargs["cwd"]), spec["cwd"])
        self.assertEqual(command.kwargs["env"]["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(command.kwargs["env"]["GIT_ALLOW_PROTOCOL"], "")
        stdout, stderr = output.call_args.args
        self.assertEqual(stderr, b"")
        return stdout.decode().replace("\r\n", "\n")

    def test_revision_and_bounded_file_history_use_literal_paths(self):
        name = "release notes [8].md"
        self.commit(name, "Initial")
        self.commit(name, "Revised")
        self.commit("release notes 8.md", "Other")
        head = self.git("rev-parse", "HEAD").strip()
        self.assertEqual(self.read("rev-parse", "--short=8", "HEAD"), head[:8] + "\n")
        self.assertEqual(self.read("rev-parse", "--is-inside-work-tree"), "true\n")
        self.assertEqual(self.read("log", "--oneline", "-n", "1"), head[:7] + " Other\n")
        self.assertEqual(self.read("log", "-n", "2", "--pretty=format:%s", "--", name), "Revised\nInitial")
        self.assertEqual(self.read("log", "--max-count=1", "--format=%h %s"), head[:7] + " Other\n")

    def test_staging_and_worktree_queries_leave_every_file_unchanged(self):
        self.commit("unstaged.txt", "Original")
        (self.repo / "unstaged.txt").write_text("Changed\n")
        (self.repo / "new file.txt").write_text("Staged\n")
        self.git("add", "--", "new file.txt")
        (self.repo / ".gitattributes").write_text("*.txt diff=fixture\n")
        for key in ("diff.external", "diff.fixture.command", "diff.fixture.textconv", "core.pager", "core.fsmonitor"):
            self.git("config", key, "echo invoked > helper-ran")
        self.git("config", "log.showSignature", "true")

        def snapshot():
            return {p: p.read_bytes() for p in self.repo.rglob("*") if p.is_file()}

        before = snapshot()
        self.assertIn("1 file changed", self.read("diff", "--cached", "--stat"))
        self.assertIn("+Changed", self.read("diff", "--", "unstaged.txt"))
        self.assertEqual(self.read("ls-files", "--cached", "--", "new file.txt"), "new file.txt\n")
        self.assertEqual(self.read("status", "--short", "--untracked-files=no"), 'A  "new file.txt"\n M unstaged.txt\n')
        self.assertEqual(self.read("log", "-1", "--format=%s"), "Original\n")
        self.assertEqual(snapshot(), before)

    def test_unapproved_commands_and_options_are_never_local_reads(self):
        for args in (
            ["-C", "..", "status"], ["-c", "core.pager=helper", "log", "-1"],
            ["branch", "new"], ["rev-parse", "--parseopt"], ["rev-parse", "--short=65", "HEAD"],
            ["ls-files", "--exclude-from=outside"],
            ["log", "--oneline"], ["log", "-101"], ["log", "-n", "0"], ["log", "-1", "-2"],
            ["log", "-1", "--pretty=format:%G?"], ["log", "-1", "--show-signature"],
            ["log", "-1", "--output=changed"], ["show", "HEAD:secret"], ["show", "-s", "HEAD:file"],
            ["diff", "--output", "changed"], ["diff", "--ext-diff"], ["diff", "--textconv"],
            ["diff", "--no-index", "a", "b"], ["diff", "--", "../file"], ["diff", "--", r"C:\file"],
            ["log", "-1", "--", ":(top)outside"], ["ls-files", "--", "/etc"], ["status", "--", r"..\file"],
        ):
            with self.subTest(args=args), self.assertRaises(PolicyError) as error:
                propose(["git", *args], self.repo)
            self.assertEqual(error.exception.reason, "outside_restricted_scope")

    def test_repository_controls_are_checked_after_approval(self):
        config = self.repo / ".git/config"
        before = config.read_bytes()
        for setting in ('[filter "test"]\nclean = helper', '[include]\npath = other',
                        '[remote "origin"]\npromisor = true', '[core]\nworktree = ..', '[invalid'):
            def approve(_):
                config.write_bytes(before + b"\n" + setting.encode() + b"\n")
                return True

            with self.subTest(setting=setting), patch("subprocess.Popen", wraps=subprocess.Popen) as launch:
                output = Mock()
                code = run_command(self.state.start(self.repo), ["git", "diff"], approve, Mock(), output)
                self.assertEqual(code, 1)
                output.assert_not_called()
                self.assertEqual(launch.call_count, 1)
                self.assertEqual(launch.call_args.args[0][1:3], ["config", "--get-regexp"])
        config.write_bytes(before + b'\n[filter "test"]\nclean = helper\n')
        self.assertEqual(self.read("branch", "--show-current"), "trial\n")

    def test_decline_and_external_metadata_do_not_start_git(self):
        args = ["git", "diff", "--", "first", "second"]
        with patch("subprocess.Popen") as launch:
            self.assertEqual(run_command(self.state.start(self.repo), args, lambda _: False, Mock(), Mock()), 1)
            child = self.repo / "child"
            child.mkdir()
            self.assertIn("Select the repository root", propose(["git", "status"], child).details()["effects"])
            self.assertEqual(run_command(self.state.start(child), args, lambda _: True, Mock(), Mock()), 1)
            (child / ".git").write_text("gitdir: ../.git\n")
            self.assertEqual(run_command(self.state.start(child), args, lambda _: True, Mock(), Mock()), 1)
            (self.repo / ".git/objects/info/alternates").write_text("../external\n")
            self.assertEqual(run_command(self.state.start(self.repo), args, lambda _: True, Mock(), Mock()), 1)
            launch.assert_not_called()
