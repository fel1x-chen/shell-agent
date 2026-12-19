import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from shell_agent.chat import ChatReply, ask
from shell_agent.planner import TaskPlan
from shell_agent.state import State
from shell_agent.tasks import natural_task


class OverwriteTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name)
        self.state = State(self.workspace / "state")
        self.addCleanup(self.state.db.close)
        self.sid = self.state.manage("new")

    def chat(self, question):
        result, _ = ask(self.state, self.sid, None, question, rag=False, offer_tasks=True)
        return result

    def task(self, request, confirm=None, **options):
        self.run = self.state.start(self.workspace, session_id=self.sid)
        self.log = []
        return natural_task(self.run, request, None, confirm or self.fail, self.log.append, self.fail, **options)

    def test_ask_for_only_missing_paths_before_any_model_call(self):
        for request, missing, known in (
            ("Overwrite the obsolete profile with the correct backup.", ("source", "destination"), ""),
            ("请用新版配置替换旧版文件。", ("源文件", "目标文件"), ""),
            ("Replace live.ini with my latest backup.", ("source",), "destination"),
            ("Copy my last backup over live.ini.", ("source",), "destination"),
            ("把 active.ini 替换为原来的备份。", ("源文件",), "目标文件"),
            ("Use approved.ini to overwrite the stale config.", ("destination",), "source"),
            ("用 approved.ini 覆盖那份旧配置。", ("目标文件",), "源文件"),
        ):
            with self.subTest(request=request), patch("shell_agent.chat.reply") as reply, patch(
                "shell_agent.planner.plan_task"
            ) as planner:
                result = self.chat(request)
                self.assertIsNone(result.command)
                self.assertIsNone(result.task_request)
                self.assertEqual(self.task(request, planner_context="Overwrite live.ini with backup.ini."), 2)
                self.assertEqual(self.log, [result.explanation])
                for word in missing:
                    self.assertIn(word, result.explanation)
                if known:
                    self.assertNotIn(known, result.explanation)
                self.assertEqual(self.state.run_phases(self.run.id)[self.run.id], "clarification_required")
                reply.assert_not_called()
                planner.assert_not_called()

    def test_chat_and_task_keep_only_user_supplied_paths(self):
        self.state.save_chat_turn(self.sid, "Which files?", json.dumps({"explanation": "Use guess.ini."}))
        with patch("shell_agent.chat.reply", return_value=ChatReply(
            command=None, task_request="Overwrite live.ini with guess.ini.", explanation="Copy."
        )) as reply:
            self.assertIn("源文件", self.chat("用最新的备份覆盖旧配置文件。").explanation)
            self.assertIn("目标文件", self.chat("源文件是“实际 2.ini”").explanation)
            answer = self.chat("目标文件是 live.ini")
            reply.assert_called_once()
        self.assertNotIn("guess.ini", answer.task_request)
        self.assertIn("实际 2.ini", answer.task_request)
        bad = TaskPlan(operation="command", argv=["cp", "guess.ini", "live.ini"])
        with patch("shell_agent.planner.plan_task", return_value=bad), patch("shell_agent.tasks.run_command") as run:
            self.assertEqual(self.task("目标文件是 live.ini", planner_context=answer.task_request), 2)
            run.assert_not_called()

    def test_undefined_deletion_requires_selection_in_chat_and_tasks(self):
        with patch("shell_agent.chat.reply") as reply, patch("shell_agent.planner.plan_task") as planner:
            for request in ("Delete redundant downloads in this project.", "清理下载目录中过期的文件。"):
                question = self.chat(request)
                self.assertIsNone(question.command)
                self.assertEqual(self.task(request), 2)
                self.assertEqual(self.log, [question.explanation])
            self.assertIsNone(self.chat("是的").command)
            reply.assert_not_called()
            planner.assert_not_called()
            reply.return_value = ChatReply(command=None, explanation="Selection received.")
            self.assertEqual(self.chat("仅 downloads 下的 *.tmp").explanation, "Selection received.")
            planner.return_value = TaskPlan(operation="command", argv=["git", "--version"])
            decline = Mock(return_value=False)
            self.assertEqual(self.task("Delete stale backups.", decline,
                                       clarify=lambda _: "Only files matching backups/*.tmp."), 1)
            self.assertEqual(planner.call_args.kwargs["clarifications"][0]["answer"],
                             "Only files matching backups/*.tmp.")
            decline.assert_called_once()

    def test_missing_names_cannot_come_from_context_or_arbitrary_selections(self):
        with patch("shell_agent.planner.plan_task") as planner:
            self.assertEqual(self.task("Go ahead.", planner_context="Overwrite old.ini with guess.ini."), 2)
            self.assertIn("source", self.log[0])
            answers = Mock(return_value="Either a.ini or b.ini")
            self.assertEqual(self.task("Overwrite live.ini with my backup.", clarify=answers), 2)
            self.assertEqual(answers.call_count, 3)
            planner.assert_not_called()

    def test_chat_follow_up_preserves_the_known_target_and_allows_switching_topics(self):
        request = "Overwrite live.ini with my backup."
        with patch("shell_agent.chat.reply", side_effect=[
            ChatReply(command=["cp", "approved.ini", "live.ini"], explanation="Copy."),
            ChatReply(command=["git", "--version"], explanation="Git version."),
        ]):
            self.chat(request)
            self.assertIsNone(self.chat("Either approved.ini or draft.ini").command)
            self.assertEqual(self.chat("approved.ini").command, ["cp", "approved.ini", "live.ini"])
            self.chat(request)
            self.assertEqual(self.chat("Show Git version.").command, ["git", "--version"])

    def test_same_run_answers_reach_the_planner_and_still_need_review(self):
        argv = [sys.executable, "-c", "import shutil; shutil.copyfile('safe.cfg', 'old.cfg')"]
        plan = TaskPlan(operation="command", argv=argv)
        answers = Mock(side_effect=["safe.cfg", "old.cfg"])
        decline = Mock(return_value=False)
        with patch("shell_agent.planner.plan_task", return_value=plan) as planner, patch(
            "shell_agent.tasks.execute"
        ) as execute:
            code = self.task("Replace the bad config with the good copy.", decline, host=True, clarify=answers)
        self.assertEqual(code, 1, self.log)
        planner.assert_called_once()
        turns = planner.call_args.kwargs["clarifications"]
        self.assertEqual([turn["answer"] for turn in turns], ["safe.cfg", "old.cfg"])
        decline.assert_called_once()
        execute.assert_not_called()
        self.assertEqual(json.loads(self.log[-2])["arguments"], argv[1:])
        self.assertEqual(self.state.run_phases(self.run.id)[self.run.id], "declined")

    def test_non_file_transforms_and_negative_instructions_stay_available(self):
        for request in (
            "List backups but do not overwrite the old file.",
            "复制一份备份，不要覆盖原文件。",
            "不要用备份覆盖线上文件。",
            "Replace foo with bar in notes.txt.",
            "把 notes.txt 中的每个 red 替换成 blue。",
            "将a.csv中的abc替换成xyz。",
            "Replace 'hello' with 'world' in messages.txt.",
            "Overwrite notes.txt with the literal text OK.",
            "Write the text 'overwrite' to mode.txt.",
            "Show the first line of overwrite.log.",
            "Remove the old file old.txt.",
            "Delete old logs older than 30 days.",
            "仅预览多余的下载文件，不删除。",
            "删除旧的 *.bak 文件。",
            "Remove duplicate lines from standard input.",
            "Delete my old Git branch.",
            "Do not remove old downloads.",
        ):
            with self.subTest(request=request), patch("shell_agent.chat.reply", return_value=ChatReply(
                command=["example"], explanation="Preview."
            )):
                self.assertEqual(self.chat(request).command, ["example"])

    def test_named_paths_and_copy_direction(self):
        cases = (
            ("Overwrite old.txt with new.txt.", ["cp", "--", "new.txt", "old.txt"], True),
            ("Overwrite old.txt with new.txt.", ["cp", "--", "old.txt", "new.txt"], False),
            ("Overwrite old.txt with new.txt.", ["cp", "another/new.txt", "old.txt"], False),
            ("Overwrite old.txt with new.txt.", ["cp", "other new.txt", "old.txt"], False),
            ("Use ./input to replace ./output.", ["cp", "input", "guess"], False),
            ('Overwrite "file with spaces.txt" with "a b.txt".', ["cp", "a b.txt", "file with spaces.txt"], True),
            ("请用“用户配置.ini”覆盖“旧.ini”。", ["cp", "用户配置.ini", "旧.ini"], True),
            ("请用新.txt的内容覆盖旧.txt。", ["cp", "新.txt", "旧.txt"], True),
            ("用“记录 2.csv”覆盖“记录.csv”。",
             ["powershell", "-Command", "Copy-Item -LiteralPath '记录 2.csv' -Destination '记录.csv' -Force"], True),
            ("用“记录 2.csv”覆盖“记录.csv”。",
             ["powershell", "-Command", "Copy-Item -LiteralPath '记录 3.csv' -Destination '记录.csv' -Force"], False),
        )
        for request, argv, allowed in cases:
            with self.subTest(argv=argv), patch("shell_agent.chat.reply", return_value=ChatReply(
                command=argv, explanation="Copy."
            )):
                self.assertEqual(self.chat(request).command, argv if allowed else None)
