import unittest

from shell_agent.command_input import display_command, format_command, parse_command_line, shell_command


class CommandInputTests(unittest.TestCase):
    def test_script_choice_keeps_exact_text_and_control_characters_are_visible(self):
        script = "echo 'one two' | sort\n echo three"
        self.assertEqual(shell_command(script, windows=False), ["bash", "-c", script])
        self.assertEqual(shell_command(script, windows=True),
                         ["powershell", "-NoProfile", "-NonInteractive", "-Command", script])
        text = display_command(["example", "a\u202eb", "hello\x1b[0m", script])
        self.assertIn(r"\u202e", text)
        self.assertIn(r"\x1b", text)
        self.assertIn(r"\n", text)
        self.assertNotIn("\n", text)
        with self.assertRaises(ValueError):
            shell_command(" ")

    def test_editor_round_trips_scripts_and_rejects_a_second_unquoted_command(self):
        argv = ["a path/tool", "", "Felix's file", 'a "quote"', "中文", "a\\", "line 1\nline 2 | cat", "$x"]
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.assertEqual(parse_command_line(format_command(argv, windows=windows), windows=windows), argv)
                with self.assertRaises(ValueError):
                    parse_command_line("git status\ngit --version", windows=windows)

    def test_normal_command_and_literal_arguments(self):
        for windows in (False, True):
            with self.subTest(windows=windows):
                self.assertEqual(parse_command_line("git status --short", windows=windows),
                                 ["git", "status", "--short"])
                self.assertEqual(parse_command_line('tool "two words" "" "中文" "|" "$name"', windows=windows),
                                 ["tool", "two words", "", "中文", "|", "$name"])

    def test_windows_paths_and_explicit_powershell_script(self):
        command = r'"C:\Program Files\Tool\tool.exe" "C:\Users\Felix\My Notes\" C:\Temp\note.txt'
        self.assertEqual(parse_command_line(command, windows=True),
                         [r"C:\Program Files\Tool\tool.exe", "C:\\Users\\Felix\\My Notes\\",
                          r"C:\Temp\note.txt"])
        script = "powershell -NoProfile -Command 'Get-ChildItem | Select-Object Name'"
        self.assertEqual(parse_command_line(script, windows=True),
                         ["powershell", "-NoProfile", "-Command", "Get-ChildItem | Select-Object Name"])
        self.assertEqual(parse_command_line("tool 'Felix''s file' \"quoted `\"word`\"\"", windows=True),
                         ["tool", "Felix's file", 'quoted "word"'])

    def test_linux_escapes_and_explicit_bash_script(self):
        self.assertEqual(parse_command_line(r'cat two\ words.txt "path\part"', windows=False),
                         ["cat", "two words.txt", r"path\part"])
        self.assertEqual(parse_command_line("bash -c 'printf x | cat'", windows=False),
                         ["bash", "-c", "printf x | cat"])

    def test_bad_syntax_stops_before_review(self):
        for line in ("", "' ' arg", "tool 'unclosed", "git status | cat", "tool > output", "tool\x00arg"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_command_line(line)
