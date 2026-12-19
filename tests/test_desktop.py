from contextlib import ExitStack, nullcontext
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from shell_agent.state import State


def chat_chunk(content=None, *, finish_reason=None):
    return SimpleNamespace(choices=[SimpleNamespace(
        delta=SimpleNamespace(content=content), finish_reason=finish_reason,
    )])


class DesktopTests(unittest.TestCase):
    def setUp(self):
        try:
            from shell_agent.desktop import Desktop, QApplication, QSettings
        except ModuleNotFoundError as error:
            if error.name != "PySide6":
                raise
            self.skipTest("Install the desktop extra to run Qt tests.")
        stack = ExitStack()
        self.addCleanup(stack.close)
        platform = os.getenv("QT_QPA_PLATFORM", "offscreen")
        stack.enter_context(patch.dict(os.environ, {"QT_QPA_PLATFORM": platform, "DEEPSEEK_API_KEY": "fixture"}))
        self.app = QApplication.instance() or QApplication([])
        folder = stack.enter_context(TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": folder, "XDG_STATE_HOME": folder}))
        self.folder = Path(folder).resolve()
        self.state = State()
        settings = QSettings(str(self.state.folder / "desktop.ini"), QSettings.Format.IniFormat)
        settings.setValue("language", "en")
        settings.sync()
        self.addCleanup(self.state.db.close)
        self.original = self.state.manage("new", "Original")
        self.other = self.state.manage("new", "Other")
        self.state.manage("use", self.original)
        self.credentials = MagicMock()
        self.credentials.get_password.return_value = None
        if os.name == "nt":
            stack.enter_context(patch("shell_agent.desktop.WinVaultKeyring", return_value=self.credentials))
        self.ui = Desktop(self.folder, self.state)
        self.ui.show()
        self.addCleanup(self.close_window)

    def close_window(self):
        if self.ui.worker is not None:
            self.ui.cancel()
            self.until(lambda: self.ui.worker is None)
        self.ui.timer.stop()
        self.ui.close()

    def until(self, predicate):
        deadline = monotonic() + 15
        while monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            sleep(0.01)
        self.fail("Desktop state did not advance.")

    def wait_review(self):
        self.until(lambda: self.ui.pending is not None)

    def wait_done(self):
        self.until(lambda: self.ui.worker is None)

    def click_chat_link(self, caption):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtGui import QTextCursor

        view = self.ui.chat_output
        cursor = view.document().find(caption)
        self.assertFalse(cursor.isNull(), caption)
        cursor.setPosition(cursor.selectionStart())
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
        view.setTextCursor(cursor)
        view.ensureCursorVisible()
        self.app.processEvents()
        point = view.cursorRect(cursor).center()
        self.assertTrue(view.anchorAt(point))
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)

    def test_first_use_links_only_fill_drafts_and_explain_data_and_approval(self):
        from shell_agent.desktop import EXAMPLES, QFileDialog

        ui = self.ui
        ui.language_button.click()
        ui.resize(920, 630)
        ui.new_session()
        self.app.processEvents()
        self.assertEqual(ui.session_title.text(), "新建会话")
        self.assertIn("相关文件名", ui.chat_output.toPlainText())
        self.assertIn("命令输出", ui.chat_output.toPlainText())
        self.assertIn("批准一次", ui.review_guide.toPlainText())
        self.assertEqual(ui.chat_output.verticalScrollBar().value(), 0)
        with patch("shell_agent.chat.OpenAI") as provider, patch.object(ui, "start_job") as submit:
            with patch.object(QFileDialog, "getExistingDirectory", return_value="") as choose:
                self.click_chat_link("更换工作区")
                choose.assert_called_once()
            with patch.object(ui, "configure_model") as settings:
                self.click_chat_link("选择模型")
                settings.assert_called_once()
            for prompt in EXAMPLES.values():
                self.click_chat_link(ui.t(prompt))
                self.assertEqual(ui.question.text(), ui.t(prompt))
            ui.question.setText("保留这条草稿")
            self.click_chat_link("解释 git status")
            self.assertEqual(ui.question.text(), "保留这条草稿")
            self.click_chat_link("直接输入 git --version")
            self.assertEqual(ui.command_line.text(), "git --version")
            self.assertEqual(ui.tabs.currentIndex(), 2)
            submit.assert_not_called()
            provider.assert_not_called()
        self.assertEqual(self.state.history(ui.session), [])

    def test_language_switch_preserves_drafts_and_pending_approval(self):
        from shell_agent.desktop import Desktop, PermissionMode, QLabel, ModelDialog

        ui = self.ui
        ui.question.setText("Send")
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        original = ui.pending
        ui.language_button.click()
        self.assertEqual(ui.tabs.tabText(0), "对话")
        self.assertEqual(ui.question.text(), "Send")
        self.assertEqual(ui.pending, original)
        self.assertEqual(ui.approve.text(), "批准一次")
        self.assertIn("读取本机 Git 版本", ui.review_permissions.text())
        self.assertIn("执行目录", ui.review_preview.toPlainText())
        self.assertEqual(ui.timeline.currentItem().text(1), "等待批准")
        self.assertNotIn("launch_requested", str(self.state.history(ui.session)))
        ui.approve.click()
        self.wait_done()
        self.assertIn("命令已执行", ui.chat_output.toPlainText())
        self.assertIn("标准输出 (stdout)", ui.output.toPlainText())
        self.assertIn("退出码 0", ui.output.toPlainText())
        self.assertIn("git version", ui.chat_output.toPlainText())
        self.assertIn("查看运行详情", ui.chat_output.toPlainText())
        for mode, expected in ((PermissionMode.WORKSPACE, "写回"), (PermissionMode.ISOLATED, "不能联网"),
                               (PermissionMode.HOST, "删除"), (PermissionMode.DEFAULT, "读写")):
            ui.chat_permissions.button(mode).click()
            self.assertIn(expected, ui.chat_permissions.parent().findChild(QLabel).text())
        dialog = ModelDialog(ui)
        self.assertEqual(dialog.windowTitle(), "模型设置")
        self.assertIn("密钥", dialog.key.placeholderText())
        dialog.close()
        second = Desktop(self.folder, self.state)
        try:
            self.assertEqual(second.send_button.text(), "发送")
            self.assertNotIn("git version", second.chat_output.toPlainText())
            self.until(lambda: second.probe_button.isEnabled())
        finally:
            second.close()
        ui.language_button.click()
        self.assertEqual(ui.send_button.text(), "Send")
        self.assertIn("View run details", ui.chat_output.toPlainText())
        self.assertIn("Standard output (stdout)", ui.output.toPlainText())

    def test_history_hover_keeps_complete_escaped_titles_and_compact_layout(self):
        ui = self.ui
        title = "检查 " + "very long folder name " * 15 + "<last path>"
        run = self.state.start(self.folder, session_id=ui.session, kind="chat")
        self.state.save_chat_turn(ui.session, title, json.dumps({"explanation": "OK"}), run_id=run.id)
        run.transition("planning", "completed", "chat_closed", done=True)
        ui.resize(920, 630)
        for theme in ("light", "dark"):
            ui.language_button.click()
            ui.theme_buttons[theme].click()
            self.app.processEvents()
            item = ui.timeline.currentItem()
            self.assertTrue(item.text(0).endswith(title))
            self.assertIn("&lt;last path&gt;", item.toolTip(0))
            self.assertEqual(item.toolTip(0), item.toolTip(1))
            self.assertEqual(ui.review_context.toolTip(), item.toolTip(0))
            self.assertLess(ui.timeline.geometry().bottom(), ui.review_title.y())
            self.assertLess(ui.review_context.height(), ui.review_context.fontMetrics().height() * 2)
            self.assertEqual(ui.chat_output.horizontalScrollBar().maximum(), 0)

    def test_setup_shows_missing_isolation_and_accepts_key_without_restart(self):
        from shell_agent.desktop import ModelDialog
        from shell_agent.sandbox import IsolationUnavailable

        self.until(self.ui.probe_button.isEnabled)
        with patch("shell_agent.desktop.sandbox_backend") as backend:
            backend.return_value.prepare.side_effect = IsolationUnavailable("Sandbox feature is disabled.")
            self.ui.probe_button.click()
            self.until(self.ui.probe_button.isEnabled)
        self.assertIn("Sandbox feature is disabled.", self.ui.isolation_status.text())

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            self.ui.load_model()
            self.assertEqual(self.ui.key_status.text(), "Add API key")
            dialog = ModelDialog(self.ui)
            dialog.key.setText("sample-key")
            self.credentials.get_password.return_value = "sample-key"
            dialog.accept()
        if os.name == "nt":
            self.credentials.set_password.assert_called_once_with("Shell Agent V2", "DeepSeek API key", "sample-key")
        self.assertEqual(self.ui.key_status.text(), "deepseek-flash")
        self.ui.request.setPlainText("Show Git status")
        with patch.object(self.ui, "start_job") as start:
            self.ui.submit_task()
        self.assertEqual(start.call_args.args[1].keywords["api_key"], "sample-key")

    def test_model_choice_persists_without_secrets_and_applies_to_chat_and_task(self):
        from shell_agent.desktop import Desktop, ModelDialog
        with patch.dict(os.environ, {"OPENAI_API_KEY": "openai-fixture"}):
            dialog = ModelDialog(self.ui)
            dialog.key.setText("unsaved-deepseek-key")
            dialog.provider.setCurrentIndex(dialog.provider.findData("openai"))
            self.assertFalse(dialog.key.text())
            self.assertTrue(dialog.endpoint.isReadOnly())
            dialog.model.setEditText("gpt-5.4-mini")
            dialog.accept()
            self.assertEqual(self.ui.key_status.text(), "gpt-5.4-mini")
            self.assertIn("OpenAI", self.ui.model_button.text())
            with patch.object(self.ui, "start_job") as start:
                self.ui.question.setText("List files")
                self.ui.send_chat()
                self.ui.request.setPlainText("Show Git version")
                self.ui.submit_task()
            chat, task = [call.args[1].keywords for call in start.call_args_list]
            self.assertEqual((chat["key"], task["api_key"]), ("openai-fixture",) * 2)
            self.assertEqual(chat["model"], task["model"])
            self.assertEqual(chat["model"].name, "gpt-5.4-mini")
            reopened = Desktop(self.folder, self.state)
            self.assertEqual(reopened.model, self.ui.model)
            reopened.close()
        ini = Path(self.ui.settings.fileName()).read_text(encoding="utf-8")
        self.assertNotIn("openai-fixture", ini)
        self.assertNotIn("unsaved-deepseek-key", ini)

    def test_custom_endpoint_edit_discards_unsaved_key_and_never_reuses_another_service_key(self):
        from shell_agent.desktop import ModelDialog
        dialog = ModelDialog(self.ui)
        dialog.provider.setCurrentIndex(dialog.provider.findData("custom"))
        dialog.model.setEditText("local-model")
        dialog.endpoint.setText("https://models.example/first")
        dialog.key.setText("example-key")
        dialog.endpoint.setText("https://models.example/second")
        self.assertFalse(dialog.key.text())
        dialog.accept()
        self.assertFalse(self.ui.api_key)
        self.credentials.set_password.assert_not_called()
        self.assertEqual(self.ui.model.base_url, "https://models.example/second")
        self.ui.save_model(self.ui.model, "example-key", False)
        self.assertNotIn("example-key", Path(self.ui.settings.fileName()).read_text(encoding="utf-8"))
        self.ui.save_model(self.ui.model, "", True)
        self.assertFalse(self.ui.api_key)

    def test_host_choice_is_not_approval_and_never_changes_the_next_run(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.command_input import format_command
        ui = self.ui
        argv = [sys.executable, "-c", "print('preview')", "", "a b"]
        with patch("shell_agent.tasks.sandbox_backend") as backend, patch("shell_agent.tasks.execute") as launch:
            backend.return_value.resolve.side_effect = FileNotFoundError("Not available in the guest.")
            ui.command_line.setText(format_command(argv))
            ui.submit_command()
            self.wait_review()
            self.assertTrue(ui.host_review.isVisible())
            self.assertFalse(ui.approve.isEnabled())
            self.assertIn(format_command(argv), ui.review_preview.toPlainText())
            ui.host_review.click()
            self.wait_review()
            self.assertTrue(ui.approve.isEnabled())
            self.assertFalse(ui.host_review.isVisible())
            self.assertIn("Current account permissions", ui.review_permissions.text())
            launch.assert_not_called()
            ui.decline.click()
            self.wait_done()
            self.assertFalse(ui.copy_review_button.isVisible())
            self.assertEqual(ui.command_permissions.checkedId(), PermissionMode.DEFAULT)
            ui.submit_command()
            self.wait_review()
            self.assertTrue(ui.host_review.isVisible())
            ui.decline.click()
            self.wait_done()
            launch.assert_not_called()

    def test_theme_switch_keeps_the_active_review_and_is_restored(self):
        from shell_agent.desktop import Desktop
        from shell_agent.desktop_theme import DARK, LIGHT

        ui = self.ui
        self.state.save_chat_turn(self.original, "Show Git version.", json.dumps({
            "command": "git --version", "explanation": "Display the installed version.",
        }))
        ui.refresh()
        ui.question.setText("Unsent draft")
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        pending = ui.pending

        for name, colors in (("dark", DARK), ("light", LIGHT), ("dark", DARK)):
            with self.subTest(theme=name):
                ui.theme_buttons[name].click()
                self.assertTrue(ui.theme_buttons[name].isChecked())
                self.assertEqual(ui.palette().window().color().name(), colors["canvas"])
                self.assertEqual(ui.stepwise.palette().base().color().name(), colors["field"])
                self.assertIn(colors["code_text"], ui.chat_output.toHtml())
                self.assertEqual(ui.question.text(), "Unsent draft")
                self.assertEqual(ui.pending, pending)
                self.assertTrue(ui.approve.isEnabled())
                self.assertIn("--version", ui.review_preview.toPlainText())
        ui.decline.click()
        self.wait_done()
        self.assertEqual(ui.review_title.text(), "Review declined")
        self.assertIn("No process started", ui.output.toPlainText())
        window = Desktop(self.folder, self.state)
        try:
            self.assertTrue(window.theme_buttons["dark"].isChecked())
            self.assertEqual(window.palette().window().color().name(), DARK["canvas"])
        finally:
            window.timer.stop()
            window.close()

    def test_empty_desktop_session_list_does_not_create_a_placeholder(self):
        from shell_agent.desktop import Desktop, QMessageBox

        self.state.manage("delete", self.other)
        self.state.manage("delete", self.original)
        window = Desktop(self.folder, self.state)
        try:
            self.assertIsNone(window.session)
            self.assertEqual(window.session_list.count(), 0)
            window.new_session()
            self.assertEqual(window.session_list.count(), 1)
            self.assertEqual(window.session_title.text(), "New session")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                window.forget_session("delete")
            self.assertIsNone(window.session)
            self.assertEqual(window.session_list.count(), 0)
            window.command_line.setText("git --version")
            window.submit_button.click()
            self.until(lambda: window.approve.isEnabled())
            self.assertEqual(window.session_list.count(), 1)
            self.assertEqual(window.session_title.text(), "New session")
            window.decline.click()
            self.until(lambda: window.worker is None)
        finally:
            window.timer.stop()
            window.close()

    def test_command_output_decodes_mixed_stream_encodings(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        for _ in range(4):
            run = self.state.start(self.folder, session_id=self.original, kind="chat")
            run.transition("planning", "completed", "chat_closed", done=True)
        ui.resize(ui.minimumSize().expandedTo(ui.minimumSizeHint()))
        ui.workspace_label.setText(str(self.folder / ("a very long project name " * 10)))
        help_text = "用法: wsl.exe [Argument]"
        stdout = (help_text + "\r\n").encode("utf-16-le")
        stderr = "UTF-8 错误输出\n".encode("utf-8")
        script = (f"import sys; sys.stdout.buffer.write(bytes.fromhex('{stdout.hex()}'));"
                  f"sys.stderr.buffer.write(bytes.fromhex('{stderr.hex()}')); sys.exit(7)")
        ui.tabs.setCurrentIndex(2)
        ui.command_line.setText(shlex.join([sys.executable, "-c", script]))
        ui.command_permissions.button(PermissionMode.HOST).setChecked(True)
        ui.submit_button.click()
        self.wait_review()
        self.assertIn("Current account permissions", ui.review_permissions.text())
        self.assertNotIn("host_command", ui.review_preview.toPlainText())
        self.assertFalse(ui.output.isVisible())
        ui.approve.click()
        self.wait_done()
        self.assertEqual(ui.tabs.currentIndex(), 0)
        self.assertTrue(ui.output.isVisible())
        for theme in ("dark", "light"):
            ui.theme_buttons[theme].click()
            self.app.processEvents()
            self.assertLess(ui.timeline.geometry().bottom(), ui.review_title.y())
            self.assertIn("exited with code 7", ui.run_failure.text())
            self.assertIn("exited with code 7", ui.chat_output.toPlainText())
            self.assertIn("UTF-8 错误输出", ui.chat_output.toPlainText())
            self.assertIn("Check", ui.run_failure.text())
            shown = ui.output.toPlainText()
            self.assertIn("Standard output (stdout)\n" + help_text, shown)
            self.assertIn("Standard error (stderr)\nUTF-8 错误输出", shown)
            self.assertNotIn("\x00", shown)
            self.assertIn("Exit 7", shown)

    def test_denial_and_missing_isolation_explain_the_next_action(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.planner import TaskPlan
        from shell_agent.sandbox import IsolationUnavailable

        ui = self.ui
        ui.tabs.setCurrentIndex(2)
        ui.command_line.setText("git clean")
        ui.submit_button.click()
        self.wait_done()
        self.assertIn("Revise", ui.run_failure.text())
        self.assertIn("untracked files", ui.output.toPlainText())
        self.assertFalse(ui.approve.isEnabled())
        ui.command_permissions.button(PermissionMode.ISOLATED).click()
        ui.command_line.setText("git --version")
        with patch("shell_agent.tasks.sandbox_backend") as backend:
            backend.return_value.prepare.side_effect = IsolationUnavailable("Fixture sandbox disabled.")
            ui.submit_button.click()
            self.wait_done()
        self.assertIn("Check sandbox", ui.run_failure.text())
        self.assertIn("Fixture sandbox disabled.", ui.output.toPlainText())
        self.assertFalse(ui.approve.isEnabled())
        self.assertEqual([e["event"] for run in self.state.history(self.original) for e in run["events"]],
                         ["denied", "isolation_unavailable"])

        ui.request.setPlainText("List the local TCP listeners.")
        ui.task_permissions.button(PermissionMode.ISOLATED).click()
        with patch("shell_agent.tasks.sandbox_backend"), patch(
            "shell_agent.planner.plan_task", return_value=TaskPlan(operation="listeners")
        ):
            ui.task_button.click()
            self.wait_done()
        self.assertIn("selected isolation settings", ui.run_failure.text())
        self.assertNotIn("Check sandbox", ui.run_failure.text())

    def test_four_entry_points_launch_the_same_reviewed_command(self):
        from deepseek_fixture import deepseek_http_fixture
        from shell_agent.command_input import format_command
        from shell_agent.desktop import PermissionMode, QFileDialog

        ui = self.ui
        project = self.folder / "workspace 中文"
        project.mkdir()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(project)):
            ui.change_workspace_button.click()
        script = ("import json, os, sys; print('RECEIVED', json.dumps("
                  "[sys.executable, sys.orig_argv[1:], os.getcwd()]))")
        argv = [sys.executable, "-c", script, "a b", "", "O'Brien", '"quoted"', "中文", "a|b", "trailing\\"]
        reply = {"command": argv, "explanation": "Show the literal arguments."}
        reviews = []

        def verify(spec, output):
            actual = next(line.split("RECEIVED ", 1)[1] for line in output.splitlines()
                          if "RECEIVED [" in line)
            program, arguments, cwd = json.loads(actual)
            self.assertTrue(os.path.samefile(program, spec["executable"]))
            self.assertEqual(arguments, spec["arguments"])
            self.assertEqual(arguments, argv[1:])
            self.assertEqual(cwd, spec["cwd"])
            self.assertEqual(cwd, str(project))
            self.assertEqual(spec["policy"], "host")
            reviews.append(spec)

        for generated in (False, True):
            with self.subTest(source="desktop", generated=generated):
                if generated:
                    ui.tabs.setCurrentIndex(0)
                    ui.chat_permissions.button(PermissionMode.HOST).click()
                    with patch("shell_agent.chat.OpenAI") as client:
                        create = client.return_value.__enter__.return_value.chat.completions.create
                        create.return_value = nullcontext([chat_chunk(json.dumps(reply)), chat_chunk(finish_reason="stop")])
                        ui.question.setText("Give a command to report literal arguments.")
                        ui.send_button.click()
                        self.wait_done()
                    ui.review_chat_button.click()
                else:
                    ui.tabs.setCurrentIndex(2)
                    ui.command_permissions.button(PermissionMode.HOST).click()
                    ui.command_line.setText(format_command(argv))
                    ui.submit_button.click()
                self.wait_review()
                spec = json.loads(ui.pending[1])
                ui.approve.click()
                self.wait_done()
                verify(spec, ui.output.toPlainText())

        with deepseek_http_fixture(lambda _: reply) as (provider, calls):
            for mode, args, answer in (("run", argv, "y\n"), ("chat", ["--no-rag"], "Show arguments\n/run\ny\n/exit\n")):
                with self.subTest(source=mode):
                    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "shell_agent", mode, "--host", *args],
                                            input=answer, cwd=project, text=True, encoding="utf8", capture_output=True,
                                            env={**os.environ, **provider, "PYTHONIOENCODING": "utf8"}, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    spec, _ = json.JSONDecoder().raw_decode(result.stdout[result.stdout.index("{\n"):])
                    verify(spec, result.stdout)
            self.assertEqual(len(calls), 1)
        self.assertEqual(reviews, [reviews[0]] * 4)

    def test_execution_permissions_are_exclusive_and_stepwise_is_independent(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        for group in (ui.chat_permissions, ui.task_permissions, ui.command_permissions):
            self.assertEqual(group.checkedId(), PermissionMode.DEFAULT)
            for mode in (PermissionMode.HOST, PermissionMode.ISOLATED, PermissionMode.WORKSPACE, PermissionMode.DEFAULT):
                group.button(mode).click()
                self.assertEqual(group.checkedId(), mode)
                self.assertEqual(sum(choice.isChecked() for choice in group.buttons()), 1)
                self.assertTrue(ui.stepwise.isChecked())
                group.button(mode).click()
                self.assertEqual(group.checkedId(), mode)

    def test_workspace_review_shows_literal_diff_and_can_be_discarded(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.execution import ProcessResult
        from shell_agent.tasks import sandbox_backend
        from shell_agent.workspace_changes import Entry

        ui = self.ui
        ui.command_permissions.button(PermissionMode.WORKSPACE).click()
        self.assertFalse(ui.command_output.isEnabled())
        ui.command_line.setText("powershell" if os.name == "nt" else "true")
        info = self.folder.stat()
        backend = sandbox_backend()(self.folder, (info.st_dev, info.st_ino), Path("unused"))
        result = ProcessResult(0, b"", b"", 0.1, False, trees=({}, {"sample.txt": Entry(b"<sample>", (), 0, 0)}))
        with patch("shell_agent.tasks.prepare_isolation", return_value=backend), \
                patch("shell_agent.tasks.execute", return_value=(result, "exited")) as launch:
            ui.submit_button.click()
            self.wait_review()
            self.assertIn("writable", ui.review_permissions.text())
            ui.approve.click()
            self.wait_review()
            self.assertIn("sample.txt", ui.review_preview.toPlainText())
            self.assertIn("+<sample>", ui.review_preview.toPlainText())
            ui.language_button.click()
            self.assertIn("本机工作区", ui.review_permissions.text())
            self.assertIn("写回工作区", ui.review_title.text())
            ui.language_button.click()
            ui.decline.click()
            self.wait_done()
            self.assertEqual(launch.call_count, 1)
        self.assertFalse((self.folder / "sample.txt").exists())
        self.assertIn("Discarded", ui.output.toPlainText())
        self.assertIn("private copy discarded", ui.chat_output.toPlainText())
        self.assertNotIn("changes applied", ui.chat_output.toPlainText())

    def test_chat_reports_export_only_after_the_file_is_saved(self):
        from shell_agent.execution import ProcessResult
        from shell_agent.tasks import sandbox_backend

        ui = self.ui
        ui.language_button.click()
        ui.command_line.setText("powershell" if os.name == "nt" else "true")
        ui.command_output.setText("example.txt")
        info = self.folder.stat()
        backend = sandbox_backend()(self.folder, (info.st_dev, info.st_ino), Path("unused"))
        result = ProcessResult(0, b"", b"", 0.1, False, artifact=b"example")
        target = self.folder / "example.txt"
        with patch("shell_agent.tasks.prepare_isolation", return_value=backend), \
                patch("shell_agent.tasks.execute", return_value=(result, "exited")) as launch:
            for save in (False, True):
                ui.submit_button.click()
                self.wait_review()
                ui.approve.click()
                self.wait_review()
                self.assertFalse(target.exists())
                self.assertNotIn("已保存 example.txt", ui.chat_output.toPlainText())
                (ui.approve if save else ui.decline).click()
                self.wait_done()
                self.assertEqual(target.exists(), save)
                self.assertEqual("已保存 example.txt" in ui.chat_output.toPlainText(), save)
            ui.submit_button.click()
            self.wait_done()
            self.assertIn("导出目标已存在", ui.chat_output.toPlainText())
            self.assertEqual(ui.chat_output.toPlainText().count("已保存 example.txt"), 1)
            self.assertEqual(launch.call_count, 2)
            self.assertEqual(target.read_bytes(), b"example")

    def test_script_entry_is_explicit_and_reverts_with_the_session(self):
        from shell_agent.command_input import shell_command
        from shell_agent.desktop import PermissionMode
        ui = self.ui
        script = "echo 'one two' | sort"
        ui.command_line.setText(script)
        ui.submit_command()
        self.assertIsNone(ui.worker)
        ui.command_shell.setChecked(True)
        ui.command_permissions.button(PermissionMode.HOST).click()
        ui.submit_command()
        self.wait_review()
        spec = json.loads(ui.pending[1])
        self.assertEqual(spec["arguments"], shell_command(script)[1:])
        self.assertEqual(spec["mode"], "shell")
        ui.command_shell.setChecked(False)
        self.wait_done()
        self.assertEqual(self.state.history(self.original)[-1]["phase"], "cancelled")
        ui.command_shell.setChecked(True)
        ui.switch_session(self.other)
        self.assertFalse(ui.command_shell.isChecked())
        ui.switch_session(self.original)
        self.assertTrue(ui.command_shell.isChecked())

    def test_changing_command_permission_cancels_pending_review(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        ui.command_permissions.button(PermissionMode.HOST).click()
        self.wait_done()
        history = self.state.history(self.original)[0]
        self.assertEqual(history["phase"], "cancelled")
        self.assertEqual(ui.command_permissions.checkedId(), PermissionMode.HOST)

    def test_switching_sessions_restores_each_draft_without_cancelling_approval(self):
        from shell_agent.desktop import PermissionMode
        from PySide6.QtWidgets import QLabel

        ui = self.ui
        self.assertEqual(ui.command_line.text(), "")
        ui.request.setPlainText("Make both artifacts.")
        ui.task_permissions.button(PermissionMode.HOST).setChecked(True)
        ui.expected_report.setText("ports.json")
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()

        ui.session_list.setCurrentRow(1)
        self.assertEqual(ui.request.toPlainText(), "")
        self.assertEqual(ui.task_permissions.checkedId(), PermissionMode.DEFAULT)
        self.assertEqual(ui.expected_report.text(), "")
        self.assertEqual(ui.command_line.text(), "")
        self.assertEqual(ui.review_context.text(), "")
        self.assertFalse(ui.review_context.isVisible())
        ui.request.setPlainText("Second session draft")
        ui.task_permissions.button(PermissionMode.ISOLATED).setChecked(True)
        ui.stepwise.setChecked(False)
        ui.command_line.setText("other-command")
        self.assertFalse(ui.cancelled.is_set())

        ui.session_list.setCurrentRow(0)
        self.assertEqual(ui.request.toPlainText(), "Make both artifacts.")
        self.assertEqual(ui.task_permissions.checkedId(), PermissionMode.HOST)
        self.assertEqual(ui.task_permissions.parent().findChild(QLabel).text(),
                         ui.task_permissions.checkedButton().toolTip())
        self.assertTrue(ui.stepwise.isChecked())
        self.assertFalse(ui.expected_output.isEnabled())
        self.assertEqual(ui.expected_report.text(), "ports.json")
        self.assertEqual(ui.command_line.text(), "git --version")
        self.assertTrue(ui.approve.isEnabled())
        ui.approve.click()
        self.wait_done()
        self.assertTrue(ui.expected_output.isEnabled())
        self.assertTrue(ui.expected_report.isEnabled())
        ui.tabs.setCurrentIndex(1)
        self.assertEqual(ui.timeline.topLevelItem(0).text(0), "Command · git --version")
        self.assertEqual(ui.review_context.text(), "Command · git --version · Completed")
        self.assertEqual(self.state.history(self.original)[-1]["kind"], "command")

        ui.session_list.setCurrentRow(1)
        self.assertEqual(ui.request.toPlainText(), "Second session draft")
        self.assertEqual(ui.task_permissions.checkedId(), PermissionMode.ISOLATED)
        self.assertFalse(ui.stepwise.isChecked())
        self.assertFalse(ui.expected_output.isEnabled())
        self.assertFalse(ui.expected_report.isEnabled())
        self.assertEqual(ui.command_line.text(), "other-command")
        self.assertNotIn("Second session draft", "\n".join(self.state.db.iterdump()))

        legacy = self.state.start(self.folder, session_id=self.other)
        legacy.transition("planning", "completed", "exited", "git_status", result=0, done=True)
        ui.refresh()
        self.assertEqual(ui.timeline.topLevelItem(0).text(0), "Run · git status")
        self.assertEqual(ui.review_context.text(), "Run · git status · Completed")

    def test_change_workspace_binds_runs_and_restores_folder_drafts(self):
        from shell_agent.chat import ChatReply
        from shell_agent.desktop import QFileDialog

        ui = self.ui
        original = ui.workspace
        other = (self.folder / "other workspace").resolve()
        other.mkdir()
        ui.question.setText("Question for the first workspace")
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        self.assertFalse(ui.change_workspace_button.isEnabled())
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(other)) as choose:
            ui.change_workspace()
            choose.assert_not_called()
        self.assertEqual(json.loads(ui.pending[1])["cwd"], str(original))
        ui.decline.click()
        self.wait_done()

        ui.chat_task_turns[self.original] = "old-offer"
        ui.chat_previews[self.original] = ChatReply(command=["git", "--version"], explanation="Example")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(other)) as choose:
            ui.change_workspace_button.click()
        self.assertEqual(choose.call_args.args[2], str(original))
        self.assertEqual(ui.workspace, other)
        self.assertIn(str(other), ui.workspace_label.text())
        self.assertIn(str(original), ui.review_context.text())
        self.assertEqual(ui.question.text(), "")
        self.assertEqual(ui.command_line.text(), "")
        self.assertFalse(ui.chat_task_turns)
        self.assertFalse(ui.chat_previews)

        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        self.assertEqual(json.loads(ui.pending[1])["cwd"], str(other))
        ui.approve.click()
        self.wait_done()
        self.assertEqual([run["workspace"] for run in self.state.history(self.original)],
                         [str(original), str(other)])
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(original)):
            ui.change_workspace_button.click()
        self.assertEqual(ui.question.text(), "Question for the first workspace")
        self.assertEqual(ui.command_line.text(), "git --version")
        self.assertIn(str(other), ui.review_context.text())

    def test_remove_finished_run_hides_its_steps_and_keeps_audit(self):
        from shell_agent.desktop import QMessageBox

        ui = self.ui
        kept = self.state.start(self.folder, session_id=self.original, kind="command")
        kept.transition("planning", "completed", "fixture", done=True)
        task = self.state.start(self.folder, session_id=self.original, kind="task")
        step = self.state.start(self.folder, session_id=self.original, task_id=task.id, step=1)
        step.transition("planning", "completed", "fixture", done=True)
        ui.refresh()
        ui.timeline.setCurrentItem(ui.timeline.topLevelItem(0).child(0))
        self.assertFalse(ui.remove_run_button.isEnabled())
        with self.assertRaises(ValueError):
            self.state.remove_desktop_run(self.original, task.id)

        task.transition("planning", "completed", "fixture", done=True)
        ui.live[step.id] = ["Private step output."]
        ui.live[task.id] = ["Combined output."]
        ui.refresh()
        self.assertTrue(ui.remove_run_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            ui.remove_run_button.click()
        self.assertEqual(ui.timeline.topLevelItemCount(), 2)

        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            ui.remove_run_button.click()
        self.assertEqual(ui.timeline.topLevelItemCount(), 1)
        self.assertEqual(ui.timeline.topLevelItem(0).childCount(), 0)
        self.assertNotIn(task.id, ui.live)
        self.assertNotIn(step.id, ui.live)
        reopened = State()
        try:
            self.assertEqual([run["id"] for run in reopened.history(self.original, include_removed=False)],
                             [kept.id])
            self.assertEqual([run["id"] for run in reopened.history(self.original)],
                             [kept.id, task.id, step.id])
        finally:
            reopened.db.close()

    def test_edit_and_running_cancellation_across_sessions(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        ui.command_permissions.button(PermissionMode.HOST).setChecked(True)
        ui.command_line.setText(shlex.join([sys.executable, "-c", "from pathlib import Path; Path('unexpected').touch()"]))
        ui.submit_button.click()
        self.wait_review()
        self.assertIn("unexpected", ui.review_preview.toPlainText())
        ui.command_line.setText(shlex.join([sys.executable, "--version"]))
        self.wait_done()
        self.assertFalse((self.folder / "unexpected").exists())
        self.assertEqual(self.state.history(self.original)[0]["phase"], "cancelled")

        ui.tabs.setCurrentIndex(1)
        ui.request.setPlainText("Start a temporary local fixture.")
        ui.stepwise.setChecked(False)
        ui.task_permissions.button(PermissionMode.HOST).setChecked(True)
        from shell_agent.planner import TaskPlan
        command = [sys.executable, "-c", "from pathlib import Path; import time; print('before-cancel', flush=True); "
                   "Path('ready').touch(); time.sleep(20)"]
        with patch("shell_agent.planner.plan_task", return_value=TaskPlan(operation="command", argv=command)):
            ui.task_button.click()
            self.wait_review()
            ui.approve.click()
            self.until(lambda: (self.folder / "ready").exists())
            ui.session_list.setCurrentRow(1)
            self.assertEqual(ui.session, self.other)
            self.assertEqual(ui.timeline.topLevelItemCount(), 0)
            self.assertEqual(ui.cancel_button.text(), "Return to run")
            ui.cancel_button.click()
            self.assertEqual(ui.session, self.original)
            self.assertFalse(ui.cancelled.is_set())
            self.assertEqual(ui.cancel_button.text(), "Cancel run")
            ui.cancel_button.click()
            self.wait_done()
        self.assertEqual(self.state.history(self.original)[-1]["phase"], "cancelled")
        self.assertEqual(self.state.history(self.other), [])
        self.assertIn("cancelled", ui.output.toPlainText())
        self.assertIn("before-cancel", ui.output.toPlainText())
        self.assertNotIn("before-cancel", str(self.state.history(self.original)))

    def test_timeout_offscreen_keeps_step_output_and_redacted_approval_in_original_session(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.planner import TaskPlan

        ui = self.ui
        ui.request.setPlainText("Show a diagnostic.")
        ui.task_permissions.button(PermissionMode.HOST).click()
        script = ("from pathlib import Path; import sys, time; print('private-result', flush=True); "
                  "print('private-error', file=sys.stderr, flush=True); Path('running').touch(); time.sleep(20)")
        command = [sys.executable, "-c", script, "private-argument"]
        with patch("shell_agent.planner.plan_task", return_value=TaskPlan(operation="command", argv=command)):
            ui.task_button.click()
            self.wait_review()
            step = self.state.history(self.original)[-1]
            ui.session_list.setCurrentRow(1)
            self.assertFalse(ui.approve.isEnabled())
            self.assertFalse(ui.edit_review_button.isVisible())
            ui.approve.click()
            self.assertEqual(self.state.history(self.original)[-1]["pending"], step["pending"])
            ui.cancel_button.click()
            self.assertIn("private-argument", ui.review_preview.toPlainText())
            ui.approve.click()
            self.until(lambda: (self.folder / "running").is_file())
            ui.session_list.setCurrentRow(1)
            with patch("shell_agent.execution.TIMEOUT", 0):
                self.wait_done()
        self.assertEqual(ui.output.toPlainText(), "")
        self.assertEqual(self.state.history(self.other), [])
        ui.session_list.setCurrentRow(0)
        parent = ui.timeline.topLevelItem(0)
        for item in (parent, parent.child(0)):
            ui.timeline.setCurrentItem(item)
            self.assertIn("time limit", ui.run_failure.text())
            self.assertIn("private-result", ui.output.toPlainText())
            self.assertIn("private-error", ui.output.toPlainText())
        history = self.state.history(self.original)
        self.assertEqual(history[-1]["phase"], "timed_out")
        self.assertEqual(history[-1]["id"], step["id"])
        events = history[-1]["events"]
        self.assertEqual([event["event"] for event in events], [
            "approval_requested", "launch_requested", "approval_consumed", "termination_requested", "timed_out"])
        self.assertEqual(json.loads(events[0]["details"])["digest"], json.loads(events[1]["details"])["digest"])
        self.assertIsNone(history[-1]["pending"])
        self.assertNotIn("private-", "\n".join(self.state.db.iterdump()))

    def test_chat_history_and_generated_command_approval(self):
        ui = self.ui
        ui.session_list.setCurrentRow(1)
        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            responses = [
                {"command": None, "explanation": "Git tracks changes."},
                {"command": ["git", "--version"], "explanation": "Display the Git version."},
            ]
            create.side_effect = [
                nullcontext([chat_chunk(json.dumps(reply)), chat_chunk(finish_reason="stop")])
                for reply in responses
            ]
            for question in ("What does Git do?", "How do I check its version?"):
                ui.question.setText(question)
                ui.send_button.click()
                self.wait_done()
        self.assertEqual(create.call_args.kwargs["messages"][-3]["content"], "What does Git do?")
        self.assertTrue(create.call_args.kwargs["stream"])
        self.assertIn("Git tracks changes.", ui.chat_output.toPlainText())
        self.assertIn("git --version", ui.chat_output.toPlainText())
        self.assertEqual(len(self.state.chat_turns(self.other)), 2)
        self.assertEqual(self.state.chat_turns(self.original), [])
        ui.run_summaries.clear()
        ui.refresh()
        self.assertEqual(ui.timeline.topLevelItem(0).text(0), "Chat · How do I check its version?")
        self.assertEqual(ui.timeline.topLevelItem(1).text(0), "Chat · What does Git do?")
        self.assertFalse(any(event["event"] == "launch_requested"
                             for run in self.state.history(self.other) for event in run["events"]))
        ui.review_chat_button.click()
        self.wait_review()
        self.assertIn("Restricted access", ui.review_permissions.text())
        ui.approve.click()
        self.wait_done()
        self.assertIn("git version", ui.output.toPlainText())
        self.assertIn("git version", ui.chat_output.toPlainText())
        self.assertIn("View run details", ui.chat_output.toPlainText())
        self.assertEqual(len(self.state.chat_turns(self.other)), 2)
        from shell_agent.desktop import QMessageBox
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            ui.forget_session("clear")
            self.assertEqual(self.state.chat_turns(self.other), [])
            self.assertEqual(self.state.chat_run_questions(self.other), {})
            self.assertNotIn("git version", ui.output.toPlainText())
            self.assertNotIn("git version", ui.chat_output.toPlainText())
            ui.forget_session("delete")
        self.assertEqual(ui.session, self.original)

    def test_chat_offer_opens_the_session_task_and_reviews_each_step(self):
        from shell_agent.planner import CompletionCriteria, TaskPlan
        from shell_agent.workspace_files import FileRequest

        ui = self.ui
        self.assertEqual(ui.tabs.tabText(ui.tabs.currentIndex()), "Chat")
        self.assertFalse(ui.tabs.isTabVisible(ui.task_tab))
        (self.folder / "sample.txt").write_bytes(b"first\nverified fixture line\n")
        question = "先检查 Git 版本，再读取 sample.txt 的最后一行。"
        goal = "Inspect the Git version and read the last line of sample.txt."
        responses = [
            {"command": None, "task_request": None, "explanation": "Git tracks changes."},
            {"command": None, "task_request": goal, "explanation": "可以为你规划这两个检查。"},
        ]
        steps = [
            TaskPlan(operation="git_version", criteria=CompletionCriteria(
                operations=["git_version", "files"], report=None)),
            TaskPlan(operation="files", files=FileRequest(action="tail", path="sample.txt", limit=1)),
            TaskPlan(operation="complete", message="Git and the file were inspected."),
        ]
        with patch("shell_agent.chat.OpenAI") as client, patch(
            "shell_agent.planner.plan_task", side_effect=steps
        ) as planner:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.side_effect = [
                nullcontext([chat_chunk(json.dumps(response)), chat_chunk(finish_reason="stop")])
                for response in responses
            ]
            ui.question.setText("What does Git do?")
            ui.send_button.click()
            self.wait_done()
            self.assertIn("Git tracks changes.", ui.chat_output.toPlainText())
            self.assertTrue(ui.review_plan_button.isHidden())
            ui.question.setText(question)
            ui.send_button.click()
            self.wait_done()
            self.assertFalse(ui.review_plan_button.isHidden())
            self.assertTrue(ui.timeline.topLevelItem(0).text(0).startswith("Task offer · "))
            self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Ready to review")
            self.assertFalse(ui.tabs.isTabVisible(ui.task_tab))
            self.assertFalse(ui.approve.isEnabled())
            planner.assert_not_called()

            ui.session_list.setCurrentRow(1)
            self.assertTrue(ui.review_plan_button.isHidden())
            ui.review_plan_button.click()
            planner.assert_not_called()
            ui.session_list.setCurrentRow(0)
            ui.review_plan_button.click()
            self.wait_review()
            self.assertEqual(ui.tabs.currentIndex(), ui.task_tab)
            self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Awaiting Approval")
            self.assertEqual(ui.timeline.topLevelItem(1).text(1), "Plan offered")
            self.assertTrue(ui.review_plan_button.isHidden())
            request = planner.call_args.args[0]
            self.assertTrue(request.startswith(question))
            self.assertIn(goal, request)
            self.assertIn("--version", ui.review_preview.toPlainText())
            self.assertFalse(any(event["event"] == "launch_requested"
                                 for run in self.state.history(self.original) for event in run["events"]))
            self.assertEqual(self.state.history(self.other), [])

            ui.approve.click()
            self.wait_review()
            self.assertIn("sample.txt", ui.review_preview.toPlainText())
            self.assertNotIn("verified fixture line", ui.output.toPlainText())
            ui.approve.click()
            self.wait_done()
            self.assertIn("Git and the file were inspected.", ui.output.toPlainText())
            self.assertIn("verified fixture line", ui.output.toPlainText())
            self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Executed")
            self.assertEqual(ui.tabs.currentIndex(), 0)
            self.assertIn("goal not independently verified", ui.chat_output.toPlainText())
            self.assertIn("verified fixture line", ui.chat_output.toPlainText())
            self.assertEqual(ui.chat_output.toPlainText().count("verified fixture line"), 1)
            self.assertNotIn('"results"', ui.chat_output.toPlainText())
            self.assertIn("git version", ui.chat_output.toPlainText())
            self.assertNotIn("verified fixture line", str([dict(row) for row in self.state.chat_turns(self.original)]))
            self.assertEqual(planner.call_count, 3)
            ui.review_plan_button.click()
            self.assertIsNone(ui.worker)

    def test_chat_projects_csv_after_two_reviews(self):
        from shell_agent.planner import TaskPlan

        ui = self.ui
        source = self.folder / "orders.csv"
        destination = self.folder / "summary.csv"
        original = b'id,unused,value\r\n2,x,"a,b"\r\n1,y,10\r\n'
        source.write_bytes(original)
        goal = "Select value and id from orders.csv and save to summary.csv."
        proposal = TaskPlan(operation="project_csv", projection={
            "source": "orders.csv", "destination": "summary.csv", "columns": ["value", "id"],
        }, output_files=[{"path": "summary.csv"}])
        reply = {"command": None, "task_request": goal, "explanation": "Review the CSV transformation."}
        with patch("shell_agent.chat.OpenAI") as client, patch("shell_agent.planner.plan_task", side_effect=[
            proposal, TaskPlan(operation="complete", message="The requested CSV was produced.")
        ]):
            client.return_value.__enter__.return_value.chat.completions.create.return_value = nullcontext(
                [chat_chunk(json.dumps(reply)), chat_chunk(finish_reason="stop")])
            ui.question.setText(goal)
            ui.send_button.click()
            self.wait_done()
            ui.review_plan_button.click()
            self.wait_review()
            self.assertIn("orders.csv", ui.review_preview.toPlainText())
            ui.approve.click()
            self.wait_review()
            self.assertIn("summary.csv", ui.review_preview.toPlainText())
            self.assertFalse(destination.exists())
            ui.approve.click()
            self.wait_done()
        self.assertEqual(destination.read_bytes(), b'value,id\r\n"a,b",2\r\n10,1\r\n')
        self.assertEqual(source.read_bytes(), original)
        self.assertIn("Saved summary.csv · 2 rows", ui.chat_output.toPlainText())

    def test_repeat_csv_after_clarification_distinguishes_conflict_and_invalid_path(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        ui.language_button.click()
        ui.chat_permissions.button(PermissionMode.HOST).setChecked(True)
        source = self.folder / "orders.csv"
        source.write_bytes(b"id,value\n1,original\n")
        saved = self.folder / "summary.csv"
        saved.write_bytes(b"value,id\noriginal,1\n")
        original = "从 orders.csv 中依次选取 value 和 id 两列，保存为 summary.csv"
        reply = {"command": None, "task_request": original, "explanation": "提取 CSV 列。"}
        for destination, message in (
            (saved, "目标 CSV 已存在，原文件未改动"),
            (self.folder.parent / "summary.csv", "工作区根目录"),
        ):
            proposal = {"operation": "project_csv", "projection": {
                "source": str(source), "destination": str(destination), "columns": ["value", "id"],
            }, "output_files": [{"path": str(destination)}]}
            with self.subTest(path=destination), patch("shell_agent.chat.OpenAI") as client, patch(
                "shell_agent.planner.model_content", side_effect=[
                    json.dumps({"operation": "clarify", "message": "请补充输出文件名。"}), json.dumps(proposal)]
            ) as model:
                client.return_value.__enter__.return_value.chat.completions.create.return_value = nullcontext(
                    [chat_chunk(json.dumps(reply)), chat_chunk(finish_reason="stop")])
                ui.question.setText("重复上一个请求")
                ui.send_button.click()
                self.wait_done()
                ui.review_plan_button.click()
                self.until(lambda: ui.pending_clarification is not None)
                ui.clarification_answer.setText(str(saved))
                ui.continue_task.click()
                self.wait_done()
                self.assertEqual(model.call_count, 2)
                self.assertIn(message, ui.run_failure.text())
                self.assertIn(message, ui.chat_output.toPlainText())
                self.assertNotIn("Invalid plan field", ui.output.toPlainText())
                self.assertFalse(ui.approve.isEnabled())
                self.assertEqual(saved.read_bytes(), b"value,id\noriginal,1\n")
                self.assertEqual(source.read_bytes(), b"id,value\n1,original\n")

    def test_verified_report_and_archive_show_both_names_and_counts(self):
        from shell_agent.planner import CompletionCriteria, TaskPlan

        ui = self.ui
        ui.language_button.click()
        ui.request.setPlainText("Export the TCP listeners to ports.json, then archive the last 24 hours of logs as logs.zip.")
        (self.folder / "service.log").write_text("sample")
        snapshot = {"observed_at": "2026-12-08T00:00:00+00:00", "partial": False, "listeners": []}
        plans = [TaskPlan(operation="listeners", filename="ports.json",
                          criteria=CompletionCriteria(operations=["listeners"], report="ports.json")),
                 TaskPlan(operation="log_archive", filename="logs.zip", hours=24)]
        with patch("shell_agent.tasks.snapshot", return_value=snapshot), patch(
            "shell_agent.planner.plan_task", side_effect=plans
        ):
            ui.task_button.click()
            for caption in ("查看本机 TCP", "保存这份 TCP", "打包为 ZIP"):
                self.wait_review()
                self.assertIn(caption, ui.review_title.text())
                self.assertNotIn("任务结果已核验", ui.chat_output.toPlainText())
                ui.approve.click()
            self.wait_done()
        result = ui.chat_output.toPlainText()
        self.assertIn("任务结果已核验", result)
        self.assertIn("0 条 TCP 监听记录", result)
        self.assertIn("已保存 ports.json", result)
        self.assertIn("已保存 logs.zip，包含 1 个日志文件", result)
        self.assertNotIn("observed_at", result)
        self.assertEqual(json.loads((self.folder / "ports.json").read_text()), snapshot)
        self.assertTrue((self.folder / "logs.zip").is_file())

    def test_result_link_opens_only_the_original_run_without_replaying_output(self):
        from PySide6.QtCore import QUrl
        from shell_agent.desktop import QMessageBox, PermissionMode

        ui = self.ui
        text = '<a href="run:other">test output</a>'
        ui.command_permissions.button(PermissionMode.HOST).click()
        ui.command_line.setText(shlex.join([sys.executable, "-c", f"print({text!r})"]))
        ui.submit_button.click()
        self.wait_review()
        ui.approve.click()
        self.wait_done()
        run_id = ui.run_id
        self.assertIn(text, ui.chat_output.toPlainText())
        self.assertNotIn('href="run:other"', ui.chat_output.toHtml())
        self.assertIn(f'href="run:{run_id}"', ui.chat_output.toHtml())
        ui.session_list.setCurrentRow(1)
        ui.chat_output.anchorClicked.emit(QUrl("run:" + run_id))
        self.assertIsNone(ui.timeline.currentItem())
        self.assertNotIn(text, ui.chat_output.toPlainText())
        ui.session_list.setCurrentRow(0)
        ui.command_line.setText("git --version")
        ui.submit_button.click()
        self.wait_review()
        ui.decline.click()
        self.wait_done()
        self.assertIn("Review declined", ui.chat_output.toPlainText())
        self.click_chat_link("View run details")
        self.assertIn(text, ui.output.toPlainText())
        self.assertFalse(ui.approve.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            ui.remove_run_button.click()
        self.assertNotIn(text, ui.chat_output.toPlainText())
        self.assertNotIn(run_id, ui.stream_previews)
        self.assertEqual(len(self.state.history(self.original)), 2)
        self.assertEqual(self.state.chat_turns(self.original), [])

    def test_new_chat_turn_expires_an_unopened_task_offer(self):

        ui = self.ui
        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.side_effect = [
                nullcontext([chat_chunk(json.dumps(response)), chat_chunk(finish_reason="stop")])
                for response in (
                    {"command": None, "task_request": "Check Git status.", "explanation": "I can plan that."},
                    {"command": None, "explanation": "You're welcome."},
                )
            ]
            ui.question.setText("Check Git status.")
            ui.send_button.click()
            self.wait_done()
            self.assertFalse(ui.review_plan_button.isHidden())
            ui.question.setText("Thanks!")
            ui.send_button.click()
            self.wait_done()
        self.assertTrue(ui.review_plan_button.isHidden())
        self.assertFalse(ui.tabs.isTabVisible(ui.task_tab))
        ui.review_plan_button.click()
        self.assertIsNone(ui.worker)
        self.assertTrue(all(run["kind"] == "chat" for run in self.state.history(self.original)))

    def test_run_it_after_preview_reviews_exact_command_only_once(self):
        ui = self.ui
        cmd = ["git", "status", "--short"]
        with patch("shell_agent.chat.OpenAI") as client, patch("shell_agent.planner.plan_task") as planner:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext([
                chat_chunk(json.dumps({"command": cmd, "target_scope": "workspace", "explanation": "Git status."})),
                chat_chunk(finish_reason="stop"),
            ])
            ui.question.setText("给我查看 Git 状态的命令")
            ui.send_button.click()
            self.wait_done()
            ui.question.setText("现在帮我执行")
            ui.send_button.click()
            self.wait_done()
            self.assertTrue(ui.review_plan_button.isVisible())
            self.assertFalse(ui.review_chat_button.isVisible())
            ui.review_plan_button.click()
            self.wait_review()
            self.assertIn("--short", ui.review_preview.toPlainText())
            ui.decide(False)
            self.wait_done()
            ui.question.setText("Run it")
            ui.send_button.click()
            self.wait_done()
            self.assertFalse(ui.review_plan_button.isVisible())
            self.assertIn("Which command", ui.chat_output.toPlainText())
            create.assert_called_once()
            planner.assert_not_called()
            events = [e["event"] for r in self.state.history(self.original) for e in r["events"]]
            self.assertEqual(events.count("approval_requested"), 1)
            self.assertNotIn("launch_requested", events)

    def test_long_chat_command_wraps_without_changing_the_text(self):
        from shell_agent.desktop import QTextCursor

        ui = self.ui
        ui.resize(ui.minimumWidth(), ui.height())
        from shell_agent.command_input import format_command

        arguments = ["powershell", "-Command", 'echo  "' + 'x' * 240 + '" | echo "<value>&"']
        command = format_command(arguments)
        response = {"command": arguments, "explanation": "This is a preview."}
        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext([chat_chunk(json.dumps(response)), chat_chunk(finish_reason="stop")])
            ui.question.setText("Show a long command.")
            ui.send_button.click()
            self.wait_done()

        transcript = ui.chat_output
        block = transcript.document().lastBlock()
        self.assertGreater(block.layout().lineCount(), 1)
        self.assertEqual(transcript.horizontalScrollBar().maximum(), 0)
        self.assertIn("This is a preview.", transcript.toPlainText())
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        self.assertEqual(cursor.selectedText(), command)
        self.assertEqual(ui.chat_previews[self.original].command, arguments)
        with patch("shell_agent.desktop.QApplication.clipboard") as clipboard:
            ui.copy_chat_button.click()
            clipboard.return_value.setText.assert_called_once_with(command)

    def test_edit_preview_and_pending_command_require_a_new_review(self):
        from shell_agent.chat import ChatReply
        from shell_agent.command_input import format_command
        from shell_agent.desktop import QTimer

        ui = self.ui
        original = ["tool", "a\u00a0b", "c d", "O'Brien", "", "中文", "line 1\nline 2"]
        ui.chat_previews[self.original] = ChatReply(command=original, explanation="Preview only.")
        ui.update_controls()
        seen = []

        def edit(replacement):
            dialog = self.app.activeModalWidget()
            seen.append(dialog.editor.document().toRawText().replace("\u2029", "\n"))
            dialog.editor.setPlainText("git 'unclosed")
            dialog.review.click()
            seen.append(dialog.error.isVisible())
            dialog.editor.setPlainText(replacement)
            dialog.review.click()

        QTimer.singleShot(0, lambda: edit("git status --short"))
        ui.edit_chat_button.click()
        self.wait_review()
        self.assertEqual(seen, [format_command(original), True])
        self.assertEqual(ui.review_arguments, ["git", "status", "--short"])
        self.assertEqual(json.loads(ui.pending[1])["arguments"],
                         ["--no-optional-locks", "-c", "core.fsmonitor=false",
                          "status", "--ignore-submodules=all", "--short"])
        self.assertTrue(ui.edit_review_button.isVisible())
        QTimer.singleShot(0, lambda: edit("git --version"))
        ui.edit_review_button.click()
        self.wait_review()
        self.assertEqual(seen[2:], ["git status --short", True])
        self.assertEqual(json.loads(ui.pending[1])["arguments"], ["--version"])
        self.assertEqual(ui.timeline.currentItem().text(0), "Command · git --version")
        self.assertNotIn("--short", ui.review_preview.toPlainText())
        spec = json.loads(ui.pending[1])
        expected = format_command([spec["executable"], "--version"])
        self.assertIn(expected, ui.review_preview.toPlainText())
        with patch("shell_agent.desktop.QApplication.clipboard") as clipboard:
            ui.copy_review_button.click()
            clipboard.return_value.setText.assert_called_once_with(expected)
        events = self.state.history(self.original)[-1]["events"]
        self.assertEqual([event["event"] for event in events],
                         ["approval_requested", "command_revised", "approval_requested"])
        ui.approve.click()
        self.wait_done()
        self.assertIn("git version ", ui.output.toPlainText())
        self.assertEqual(ui.timeline.currentItem().text(0), "Command · git --version")
        self.assertFalse(ui.edit_review_button.isVisible())
        self.assertNotIn("O'Brien", str(self.state.history(self.original)))

    def test_unsupported_chat_preview_explains_why_it_stopped(self):
        from shell_agent.chat import ChatReply

        ui = self.ui
        ui.chat_previews[self.original] = ChatReply(command=["some-command", "dummy-private-argument"],
                                                   explanation="Fixture.")
        ui.update_controls()
        with patch("shell_agent.tasks.sandbox_backend") as backend:
            backend.return_value.prepare.return_value.resolve.side_effect = FileNotFoundError(
                "Tool unavailable inside isolation."
            )
            ui.review_chat_button.click()
            self.wait_done()
        self.assertIn("Tool unavailable inside isolation.", ui.output.toPlainText())
        self.assertNotIn("Requested command:", ui.output.toPlainText())
        self.assertFalse(ui.approve.isEnabled())
        run = self.state.history(self.original)[-1]
        self.assertEqual(run["phase"], "unsupported")
        self.assertFalse(any(event["event"] == "launch_requested" for event in run["events"]))
        ui.live.clear()
        ui.run_summaries.clear()
        ui.refresh()
        self.assertEqual(ui.timeline.topLevelItem(0).text(0), "Command · some-command")
        self.assertNotIn("dummy-private-argument", "\n".join(self.state.db.iterdump()))

    def test_new_session_uses_first_chat_as_its_title(self):
        ui = self.ui
        ui.new_session()
        new_session = ui.session
        self.assertEqual(ui.session_title.text(), "New session")
        question = "怎么查看当前 Git 分支？"
        answer = {"title": "查看 Git 分支", "explanation": "Use git branch --show-current.", "command": None}
        finish = Event()

        def chunks():
            if finish.wait(timeout=10):
                yield chat_chunk(json.dumps(answer))
                yield chat_chunk(finish_reason="stop")

        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext(chunks())
            try:
                ui.question.setText(question)
                ui.send_button.click()
                ui.session_list.setCurrentRow(0)
            finally:
                finish.set()
            self.wait_done()
        request = create.call_args.kwargs["messages"]
        self.assertIn("title", request[0]["content"])
        self.assertEqual(request[-1]["content"], question)
        self.assertEqual(ui.session, self.original)
        self.assertEqual(ui.session_title.text(), "Original")
        ui.session_list.setCurrentRow(2)
        self.assertEqual(ui.session, new_session)
        self.assertEqual(ui.session_title.text(), answer["title"])
        self.assertEqual(self.state.active()["title"], answer["title"])
        self.assertNotIn("title", json.loads(self.state.chat_turns(new_session)[0]["answer"]))

    def test_renaming_session_preserves_manual_title_during_first_reply(self):
        from shell_agent.desktop import QInputDialog

        ui = self.ui
        ui.new_session()
        sid = ui.session
        started = Event()
        finish = Event()
        reply = {"title": "Automatic title", "explanation": "Hello.", "command": None}

        def chunks():
            started.set()
            if finish.wait(timeout=10):
                yield chat_chunk(json.dumps(reply))
                yield chat_chunk(finish_reason="stop")

        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext(chunks())
            try:
                ui.question.setText("Hello.")
                ui.send_button.click()
                self.until(started.is_set)
                with patch.object(QInputDialog, "getText", return_value=("ignored", False)):
                    ui.rename_session_action.trigger()
                self.assertEqual(ui.session_title.text(), "New session")
                with patch.object(QInputDialog, "getText", return_value=("   ", True)):
                    ui.rename_session_action.trigger()
                self.assertEqual(ui.statusBar().currentMessage(), "Enter a session title.")
                with patch.object(QInputDialog, "getText", return_value=("  我的项目  ", True)) as dialog:
                    ui.rename_session_action.trigger()
                self.assertEqual(dialog.call_args.kwargs["text"], "New session")
                self.assertEqual(ui.session_list.currentItem().text(), "我的项目")
                self.assertEqual(ui.session_title.text(), "我的项目")
            finally:
                finish.set()
            self.wait_done()

        self.assertEqual(ui.session, sid)
        self.assertEqual(ui.session_title.text(), "我的项目")
        self.assertEqual(self.state.active()["title"], "我的项目")
        self.assertEqual(self.state.chat_turns(sid)[0]["question"], "Hello.")

    def test_chat_shows_user_and_streamed_text_before_completion(self):
        ui = self.ui
        start = Event()
        finish = Event()

        def chunks():
            if not start.wait(timeout=10):
                return
            yield chat_chunk('{"command":["git","--version"],"explanation":"First <part>')
            if not finish.wait(timeout=10):
                return
            yield chat_chunk(' and final part."}')
            yield chat_chunk(finish_reason="stop")

        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext(chunks())
            try:
                ui.question.setText("Show the Git version.")
                ui.send_button.click()
                self.assertIn("Show the Git version.", ui.chat_output.toPlainText())
                self.assertIn("Waiting for DeepSeek", ui.chat_output.toPlainText())
                start.set()
                self.until(lambda: "First <part>" in ui.chat_output.toPlainText())
                self.assertNotIn("final part", ui.chat_output.toPlainText())
                self.assertNotIn("git --version", ui.chat_output.toPlainText())
                self.assertFalse(ui.review_chat_button.isEnabled())
                self.assertEqual(self.state.chat_turns(self.original), [])
                ui.session_list.setCurrentRow(1)
                self.assertNotIn("First <part>", ui.chat_output.toPlainText())
                ui.session_list.setCurrentRow(0)
                self.assertIn("First <part>", ui.chat_output.toPlainText())
            finally:
                start.set()
                finish.set()
            self.wait_done()
        transcript = ui.chat_output.toPlainText()
        self.assertEqual(transcript.count("Show the Git version."), 1)
        self.assertIn("First <part> and final part.", transcript)
        self.assertIn("git --version", transcript)
        self.assertTrue(ui.review_chat_button.isEnabled())
        self.assertEqual(len(self.state.chat_turns(self.original)), 1)

    def test_incomplete_chat_does_not_save_or_offer_a_command(self):
        ui = self.ui
        payload = '{"command":"git --version","explanation":"Partial reply."}'
        with patch("shell_agent.chat.OpenAI") as client:
            create = client.return_value.__enter__.return_value.chat.completions.create
            create.return_value = nullcontext([chat_chunk(payload), chat_chunk(finish_reason="length")])
            ui.question.setText("Show the Git version.")
            ui.send_button.click()
            self.wait_done()
        self.assertIn("Show the Git version.", ui.chat_output.toPlainText())
        self.assertIn("Partial reply.", ui.chat_output.toPlainText())
        self.assertIn("Chat failed", ui.chat_notice.text())
        self.assertFalse(ui.review_chat_button.isEnabled())
        self.assertEqual(self.state.chat_turns(self.original), [])

    def test_file_task_waits_for_workspace_read_approval(self):
        from shell_agent.planner import TaskPlan
        from shell_agent.workspace_files import FileRequest

        ui = self.ui
        (self.folder / "sample.txt").write_bytes(b"first\ndesktop fixture\n")
        ui.tabs.setCurrentIndex(1)
        ui.stepwise.setChecked(False)
        ui.request.setPlainText("Show the last line of sample.txt.")
        plan = TaskPlan(operation="files", files=FileRequest(action="tail", path="sample.txt", limit=1))
        with patch("shell_agent.planner.plan_task", return_value=plan):
            ui.task_button.click()
            self.wait_review()
            self.assertIn("sample.txt", ui.review_preview.toPlainText())
            self.assertIn("Action · tail", ui.review_preview.toPlainText())
            self.assertIn("Limit · 1", ui.review_preview.toPlainText())
            self.assertNotIn("desktop fixture", ui.output.toPlainText())
            ui.approve.click()
            self.wait_done()
        self.assertIn("desktop fixture", ui.output.toPlainText())
        self.assertEqual(ui.timeline.topLevelItem(0).text(0), "Task · Query workspace files")

    def test_file_results_show_a_table_and_keep_raw_output_available(self):
        from shell_agent.planner import CompletionCriteria, TaskPlan
        from shell_agent.workspace_files import FileRequest

        ui = self.ui
        (self.folder / "large.log").write_bytes(b"a" * 4096)
        (self.folder / "small.log").write_bytes(b"b" * 1024)
        (self.folder / "notes.txt").write_bytes(b"c" * 8192)
        ui.request.setPlainText("Show the two largest .log files.")
        plan = TaskPlan(operation="files", files=FileRequest(action="largest", path=".", limit=2, pattern="*.log"),
                        criteria=CompletionCriteria(operations=["files"], report=None))
        with patch("shell_agent.planner.plan_task", side_effect=[plan, TaskPlan(operation="complete", message="Both log sizes are listed.")]):
            ui.task_button.click()
            self.wait_review()
            self.assertTrue(ui.file_results_view.isHidden())
            ui.approve.click()
            self.wait_done()
        shown = ui.file_results_view.toPlainText()
        self.assertIn("Size (bytes)", shown)
        self.assertIn("4,096", shown)
        self.assertIn("1,024", shown)
        self.assertLess(shown.index("large.log"), shown.index("small.log"))
        self.assertNotIn("notes.txt", shown)
        self.assertTrue(ui.file_results_view.isVisible())
        self.assertTrue(ui.output.isVisible())
        ui.raw_output_button.click()
        self.assertTrue(ui.output.isVisible())
        self.assertIn('"size": 4096', ui.output.toPlainText())
        self.assertIn("Both log sizes are listed.", ui.output.toPlainText())
        ui.timeline.setCurrentItem(ui.timeline.topLevelItem(0).child(0))
        self.assertTrue(ui.file_results_view.isVisible())
        self.assertIn("large.log", ui.file_results_view.toPlainText())
        ui.raw_output_button.click()
        self.assertIn('"size": 4096', ui.output.toPlainText())

    def test_task_verification_failure_explains_missing_results_above_output(self):
        from shell_agent.planner import CompletionCriteria, TaskPlan

        ui = self.ui
        ui.request.setPlainText("Measure the workspace files.")
        plans = [
            TaskPlan(operation="git_version", criteria=CompletionCriteria(operations=["files"], report=None)),
            TaskPlan(operation="complete", message="The command finished."),
        ]
        with patch("shell_agent.planner.plan_task", side_effect=plans):
            ui.task_button.click()
            self.wait_review()
            self.assertIn("--version", ui.review_preview.toPlainText())
            ui.approve.click()
            self.wait_done()
        self.assertTrue(ui.run_failure.isVisible())
        self.assertIn("task result could not be verified", ui.run_failure.text())
        self.assertIn("task result could not be verified", ui.chat_output.toPlainText())
        self.assertNotIn("Task verified", ui.chat_output.toPlainText())
        self.assertIn("Query workspace files", ui.run_failure.text())
        self.assertIn("git version", ui.output.toPlainText())
        self.assertIn("Exit 0", ui.output.toPlainText())
        self.assertNotIn('"decision": "approval_required"', ui.output.toPlainText())
        ui.live.clear()
        ui.refresh()
        self.assertIn("Query workspace files", ui.run_failure.text())
        ui.timeline.setCurrentItem(ui.timeline.topLevelItem(0).child(0))
        self.assertFalse(ui.run_failure.isVisible())

    def test_task_clarification_stays_with_its_session_and_run(self):
        from shell_agent.planner import CompletionCriteria, TaskPlan
        from shell_agent.workspace_files import FileRequest

        ui = self.ui
        ui.tabs.setCurrentIndex(1)
        ui.request.setPlainText("Check Git and read the specified file.")
        (self.folder / "answer.txt").write_bytes(b"fixture answer")
        question = "Which file should I read?"
        plans = [
            TaskPlan(operation="git_version", criteria=CompletionCriteria(
                operations=["git_version", "files"], report=None)),
            TaskPlan(operation="clarify", message=question),
            TaskPlan(operation="files", files=FileRequest(action="tail", path="answer.txt")),
            TaskPlan(operation="complete", message="Read Git and the requested file."),
        ]
        with patch("shell_agent.planner.plan_task", side_effect=plans) as planner:
            ui.task_button.click()
            self.wait_review()
            ui.approve.click()
            self.until(lambda: ui.clarification_panel.isVisible())
            task_id = ui.run_id
            self.assertEqual(ui.clarification_question.text(), question)
            self.assertFalse(ui.approve.isEnabled())
            self.assertFalse(ui.continue_task.isEnabled())
            self.assertEqual(self.state.history(self.original)[0]["phase"], "awaiting_clarification")
            ui.clarification_answer.setText("answer.txt")

            ui.session_list.setCurrentRow(1)
            self.assertFalse(ui.clarification_panel.isVisible())
            ui.submit_clarification()
            self.assertEqual(planner.call_count, 2)
            self.assertEqual(self.state.history(self.other), [])
            ui.session_list.setCurrentRow(0)
            self.assertEqual(ui.clarification_answer.text(), "answer.txt")
            ui.continue_task.click()
            self.wait_review()
            self.assertEqual(ui.run_id, task_id)
            self.assertEqual(planner.call_args.kwargs["clarifications"][0]["answer"], "answer.txt")
            self.assertEqual([step["operation"] for step in planner.call_args.kwargs["observed"]], ["git_version"])
            self.assertTrue(ui.approve.isEnabled())
            self.assertIn("answer.txt", ui.review_preview.toPlainText())
            ui.approve.click()
            self.wait_done()

        parent, *steps = self.state.history(self.original)
        self.assertEqual(parent["phase"], "executed")
        self.assertEqual([step["step"] for step in steps], [1, 2])
        self.assertEqual([event["event"] for event in parent["events"]][:2],
                         ["clarification_requested", "clarification_answered"])
        self.assertNotIn(question, "\n".join(self.state.db.iterdump()))
        self.assertIn("fixture answer", ui.output.toPlainText())

    def test_cancel_while_waiting_for_a_task_answer(self):
        from shell_agent.planner import TaskPlan

        ui = self.ui
        ui.request.setPlainText("Read a file.")
        with patch("shell_agent.planner.plan_task",
                   return_value=TaskPlan(operation="clarify", message="Which file?")) as planner:
            ui.task_button.click()
            self.until(lambda: ui.clarification_panel.isVisible())
            ui.cancel_button.click()
            self.wait_done()
        self.assertFalse(ui.clarification_panel.isVisible())
        self.assertEqual(planner.call_count, 1)
        parent, = self.state.history(self.original)
        self.assertEqual(parent["phase"], "cancelled")
        self.assertEqual([event["event"] for event in parent["events"]], ["clarification_requested", "cancelled"])

    def test_wrong_operation_and_incomplete_outputs_in_task_history(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.output_files import OutputFile
        from shell_agent.planner import CompletionCriteria, TaskPlan

        ui = self.ui
        ui.tabs.setCurrentIndex(1)
        ui.stepwise.setChecked(False)
        ui.task_permissions.button(PermissionMode.HOST).setChecked(True)
        version = TaskPlan(operation="git_version",
                           criteria=CompletionCriteria(operations=["git_version"], report=None))
        one = TaskPlan(operation="command", argv=[sys.executable, "-c",
                       "from pathlib import Path; Path('alpha.txt').write_text('first')"],
                       output_files=[OutputFile(path="alpha.txt")])
        for request, plan, phase in (("Count workspace files.", version, "executed"),
                                     ("创建两个文件：alpha.txt 和 beta.txt。", one, "failed")):
            ui.request.setPlainText(request)
            with patch("shell_agent.planner.plan_task", return_value=plan):
                ui.task_button.click()
                self.wait_review()
                ui.approve.click()
                self.wait_done()
            self.assertEqual(ui.timeline.topLevelItem(0).text(1), phase.title())
            parent, child = self.state.history(self.original)[-2:]
            self.assertEqual((parent["phase"], child["phase"]), (phase, "completed"))

    def test_stepwise_status_updates_while_an_approved_command_has_no_output(self):
        from shell_agent.execution import ProcessResult
        from shell_agent.planner import TaskPlan

        ui = self.ui
        ui.request.setPlainText("Check the Git version.")
        ui.expected_output.setText("git version")
        started = Event()
        release = Event()

        def execute(*_args, **_kwargs):
            started.set()
            release.wait(timeout=10)
            return ProcessResult(0, b"git version fixture", b"", 0.0, False), "exited"

        plans = [TaskPlan(operation="git_version"), TaskPlan(operation="complete", message="Git reported its version.")]
        with patch("shell_agent.planner.plan_task", side_effect=plans), patch(
            "shell_agent.tasks.execute", side_effect=execute
        ):
            try:
                ui.task_button.click()
                self.wait_review()
                ui.approve.click()
                ui.timeline.setCurrentItem(ui.timeline.topLevelItem(0).child(0))
                self.until(started.is_set)
                self.until(lambda: ui.timeline.currentItem().text(1) == "Running")
                self.assertTrue(ui.timeline.currentItem().text(0).startswith("Step 1"))
                self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Running")
                self.assertFalse(ui.approve.isEnabled())
                self.assertNotIn("git version fixture", ui.output.toPlainText())
            finally:
                release.set()
            self.wait_done()
        self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Completed")

    def test_command_repair_shows_error_and_both_argument_lists_before_approval(self):
        from shell_agent.desktop import PermissionMode
        from shell_agent.planner import TaskPlan

        ui = self.ui
        ui.tabs.setCurrentIndex(1)
        ui.request.setPlainText("Show the Python version.")
        ui.expected_output.setText("Python")
        ui.task_permissions.button(PermissionMode.HOST).setChecked(True)
        first = TaskPlan(operation="command", argv=[sys.executable, "--versoin"])
        complete = TaskPlan(operation="complete", message="Python reported its version.")
        fix = {"arguments": ["--version"], "explanation": "Correct the spelling of the version flag."}
        with patch("shell_agent.planner.plan_task", side_effect=[first, complete]), patch(
            "shell_agent.planner.model_content", return_value=json.dumps(fix)
        ):
            ui.task_button.click()
            self.wait_review()
            ui.approve.click()
            self.wait_review()
            self.assertEqual(ui.review_title.text(), "Run corrected command once?")
            text = ui.review_preview.toPlainText()
            for value in ("Previous exit", "--versoin", fix["explanation"], "Revised arguments", "--version"):
                self.assertIn(value, text)
            self.assertEqual(ui.timeline.currentItem().parent().childCount(), 2)
            ui.approve.click()
            self.wait_done()
        self.assertEqual(ui.timeline.topLevelItem(0).text(1), "Completed")

    def test_stepwise_success_and_decline_show_separate_reviews(self):
        from shell_agent.desktop import PermissionMode

        ui = self.ui
        ui.tabs.setCurrentIndex(1)
        ui.request.setPlainText("Check Git version, then run a local calculation.")
        ui.expected_output.setText("42")
        ui.task_permissions.button(PermissionMode.HOST).setChecked(True)
        from shell_agent.planner import TaskPlan
        first = TaskPlan(operation="git_version")
        second = TaskPlan(operation="command", argv=[sys.executable, "-c", "print(6 * 7)"])
        complete = TaskPlan(operation="complete", message="The calculation returned 42.")
        for accepted in (False, True):
            with self.subTest(accepted=accepted), patch(
                "shell_agent.planner.plan_task", side_effect=[first, second, complete]
            ) as planner:
                ui.task_button.click()
                self.wait_review()
                self.assertIn("--version", ui.review_preview.toPlainText())
                ui.approve.click()
                self.wait_review()
                self.assertIn("print(6 * 7)", ui.review_preview.toPlainText())
                self.assertIn("git version", planner.call_args.kwargs["observed"][0]["stdout"])
                pending = ui.timeline.currentItem()
                self.assertTrue(pending.text(0).startswith("Step 2"))
                parent_item = pending.parent()
                previous = next(parent_item.child(i) for i in range(parent_item.childCount())
                                if parent_item.child(i).text(0).startswith("Step 1"))
                ui.timeline.setCurrentItem(previous)
                self.assertFalse(ui.approve.isEnabled())
                self.assertEqual(ui.review_context.text(), "Step 1 · git --version · Completed")
                self.assertIn("git version ", ui.output.toPlainText())
                self.assertIn("Exit 0", ui.output.toPlainText())
                self.assertNotIn("print(6 * 7)", ui.output.toPlainText())
                ui.timeline.setCurrentItem(parent_item)
                self.assertEqual(parent_item.text(1), "Awaiting Approval")
                self.assertEqual(ui.review_title.text(), "Waiting for step approval")
                self.assertFalse(ui.approve.isEnabled())
                self.assertNotIn('"decision": "approval_required"', ui.output.toPlainText().split("Step 2 | Run")[-1])
                self.assertTrue(ui.review_pending_button.isVisible())
                ui.review_pending_button.click()
                self.assertEqual(ui.timeline.currentItem(), pending)
                self.assertFalse(ui.review_pending_button.isVisible())
                self.assertTrue(ui.approve.isEnabled())
                (ui.approve if accepted else ui.decline).click()
                self.wait_done()
                parent, first_run, second_run = self.state.history(self.original)[-3:]
                self.assertEqual([first_run["step"], second_run["step"]], [1, 2])
                self.assertEqual(first_run["phase"], "completed")
                self.assertEqual(second_run["phase"], "completed" if accepted else "declined")
                self.assertEqual(parent["phase"], "completed" if accepted else "stopped")
                self.assertEqual(planner.call_count, 3 if accepted else 2)
                self.assertEqual(ui.timeline.topLevelItem(0).childCount(), 2)
                self.assertTrue(ui.timeline.topLevelItem(0).text(0).startswith("Task · git --version"))
                if accepted:
                    self.assertIn("Verified expected output.", ui.output.toPlainText())
                else:
                    self.assertNotIn("launch_requested", [event["event"] for event in second_run["events"]])
