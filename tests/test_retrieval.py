import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

from shell_agent.retrieval import PlannerIndex, references, retrieve


class RetrievalTests(unittest.TestCase):
    def test_planner_returns_full_sections_and_ranks_the_pending_operation(self):
        index = PlannerIndex(references())
        objective = "Export a TCP listener report, then archive the logs."
        lexical = index.search(objective, "Windows", pending={"log_archive"}, category_hints=False)
        ranked = index.search(objective, "Windows", pending={"log_archive"}, completed={"listeners"})
        self.assertEqual(lexical[0]["category"], "listeners")
        self.assertEqual([note["category"] for note in ranked], ["log_archive", "listeners"])
        root = Path(__file__).resolve().parents[1]
        for note in ranked:
            guide = (root / note["source"]).read_text(encoding="utf-8")
            self.assertEqual(note["section"], guide[guide.index("## Planning reference"):].strip())

    def test_failed_rebuild_leaves_active_planner_index_available(self):
        notes = [note for note in references() if note.get("scope") == "planner"]
        index = PlannerIndex(notes)
        before = index.search("Archive logs", "Linux")
        replacement = {**notes[0], "title": "Replacement TCP guide"}
        with self.assertRaisesRegex(ValueError, "require a title"):
            index.rebuild([replacement, {**notes[1], "section": ""}])
        self.assertEqual(index.search("Archive logs", "Linux"), before)
        self.assertEqual(index.search("TCP listeners", "Linux")[0]["title"], notes[0]["title"])
        index.rebuild([replacement, notes[1]])
        self.assertEqual(index.search("TCP listeners", "Linux")[0]["title"], "Replacement TCP guide")

    def test_official_sections_cover_daily_tasks_in_chat_and_planning(self):
        baseline = PlannerIndex([note for note in references() if note.get("scope") == "planner"])
        expanded = PlannerIndex(references())
        for system, query, source in (
            ("Windows", "看看 D 盘还有多少剩余空间", "get-psdrive"),
            ("Linux", "Show free disk space for the mounted device", "#page=157"),
            ("Windows", "按进程号找程序并显示名字", "get-process"),
            ("Linux", "Find service logs from earlier today", "journalctl"),
            ("Linux", "Show the paths with staged changes", "git-diff"),
            ("Windows", "列出代码库的最近提交", "git-log"),
            ("Windows", "Sort the values in numeric order and retain duplicates", "sort-object"),
            ("Windows", "只显示匹配的行数", "measure-object"),
            ("Windows", "保留以数字开头的原行", "select-string"),
            ("Windows", "Make a byte-for-byte copy of the archive", "copy-item"),
            ("Windows", "Print lines 8 through 15 of the source file", "select-object"),
            ("Windows", "输出第 3 到第 8 行", "select-object"),
            ("Linux", "按数值从小到大排列，保留重复行", "sort.1"),
            ("Linux", "Find all regular files larger than 32 bytes", "find.1"),
            ("Linux", "Count matching lines in today's input", "grep.1"),
            ("Linux", "逐字节复制文件到指定路径", "cp.1"),
        ):
            with self.subTest(system=system, query=query):
                self.assertFalse(any(source in note["source"] for note in baseline.search(query, system)))
                self.assertIn(source, expanded.search(query, system)[0]["source"])
                self.assertIn(source, retrieve(query, system)[0]["source"])

    def test_hybrid_uses_context_and_filters_platform(self):
        model = Mock()
        vectors = MagicMock()
        vectors.__matmul__.return_value = [0.4, 0.99, 0.4, 0.78, 0.99, 0.3] + [0.0] * (len(references()) - 6)
        with patch("shell_agent.retrieval.semantic_index", return_value=(model, vectors)):
            notes = retrieve("Make it twelve", "Linux", hybrid=True,
                             previous_question="Show the largest files")
        model.encode.assert_called_once_with("Show the largest files\nMake it twelve",
                                             normalize_embeddings=True)
        self.assertEqual([note["title"] for note in notes],
                         ["Linux file sizes and find implementations", "Logical size and count of workspace files"])
        self.assertTrue(all(note["platform"] in {"Linux", "any"} for note in notes))
