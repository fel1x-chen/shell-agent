"""Ask about incomplete file selections before generating destructive commands."""

from dataclasses import dataclass
import os
import re


_QUESTIONS = {
    (False, False): ("Give the source file path, then the destination file path to overwrite.",
                     "请依次提供源文件路径和要覆盖的目标文件路径。"),
    (False, True): ("Which source file path should I copy from?", "请提供要复制的源文件路径。"),
    (True, False): ("Which destination file path should I overwrite?", "请提供要覆盖的目标文件路径。"),
}
_QUOTED = re.compile(r"""["'\x60“‘]([^"'\x60”’\r\n]+)["'\x60”’]""")
_PATH = re.compile(_QUOTED.pattern + r"|(?:^|[\s=,:，：、])"
                  r"([\w.:\[\]-]*[/\\][\w./\\\[\]-]+|[\w.\[\]-]*\.[a-zA-Z0-9_-]+)")
_VERB = re.compile(r"(?<!\S)(?:overwrite|replace|copy(?= .+ over ))(?=\s|$)|覆盖(?!率)|替换", re.I)
_NEGATED = re.compile(r"(?:\b(?:not|no|never|don['’]t|without|avoid)(?:\s+\w+ly|\s+use .+ to)?"
                      r"|(?:不|不要|禁止|避免|无需|别)(?:直接|自动|随意|用.*)?)\s*$", re.I)
_FILE = re.compile(r"\b(?:files?|config(?:uration)?|settings|backup|report|document|copy|version|one)\b"
                   r"|文件|配置|备份|报告|文档|版本|那份", re.I)
_COPY = re.compile(r"(?:^|\n)(?:cp|mv|copy-item|move-item)\s", re.I)
_DELETE = re.compile(r"\b(?:delete|remove|purge|clean up|clear out)\b|删除|删掉|清理|清除|移除", re.I)
_FILE_SET = re.compile(r"\b(?:files?|folders?|director(?:y|ies)|downloads?|logs?|backups?|archives?|documents?)\b"
                       r"|文件|目录|下载|日志|备份|压缩包|文档", re.I)
_VAGUE = re.compile(r"\b(?:redundant|unneeded|unnecessary|unwanted|obsolete|stale|old|unused|extra|junk|duplicate)\b"
                    r"|多余|没用|无用|不需要|不用的|过期|陈旧|旧的|重复|垃圾", re.I)
_SELECTION = re.compile(r"[*?]\.\w+|\b\d+\s*(?:days?|hours?|weeks?|months?|[kmgt]?i?b)\b"
                        r"|\d+\s*(?:天|周|个月|小时|字节)|\d{4}-\d{2}-\d{2}"
                        r"|\b(?:named|matching|starting with|ending in|identical contents?)\b"
                        r"|名为|文件名包含|开头|结尾|内容相同", re.I)
_DELETE_QUESTIONS = (
    "Which files should be removed? Give exact paths or a folder and a selection rule, such as a filename pattern or age.",
    "要删除哪些文件？请指定文件路径，或给出目录和筛选条件，例如文件名模式或保留天数。",
)


def deletion_question(request):
    """A directory alone does not identify which of its contents are redundant."""
    first, _, answers = request.partition("\n")
    prose = _QUOTED.sub(" ", first)
    verb = _DELETE.search(prose)
    if not verb or _NEGATED.search(prose[:verb.start()]):
        return None
    if not _FILE_SET.search(prose) or not _VAGUE.search(_PATH.sub(" ", prose)) or _SELECTION.search(request):
        return None
    if re.search(r"\b(?:preview|dry run|explain|list only|show only)\b|仅列出|只列出|预览|解释|不删除", prose, re.I):
        return None
    if any(re.search(r"\.\w+$", path) for path in _paths(request)) or _QUOTED.search(answers):
        return None
    return _DELETE_QUESTIONS[not verb[0].isascii()]


def _paths(text):
    return list(dict.fromkeys(match[1] or match[2] for match in _PATH.finditer(text)))


def _path(text):
    names = _paths(text)
    return names[0] if len(names) == 1 else None


@dataclass(frozen=True)
class Overwrite:
    source: str | None
    destination: str | None
    chinese: bool

    def question(self):
        missing = _QUESTIONS.get((bool(self.source), bool(self.destination)))
        return missing[self.chinese] if missing else None

    def answer(self, text):
        if (pair := _file_pair(text)) and not pair.question():
            return pair
        names = _paths(re.sub(r"(?:源|目标)(?:文件)?(?:路径)?(?:是|为)", " ", text))
        source, destination = self.source, self.destination
        if re.search(r"\bor\b|或者|或是", text, re.I):
            return self
        names = [name for name in names if name not in (source, destination)]
        destination_first = re.match(r"(?:the )?(?:destination\b|target\b|to\b|目标)", text.strip(), re.I)
        if len(names) == 2 and not (source or destination):
            source, destination = reversed(names) if destination_first else names
        elif len(names) == 1:
            if destination_first or (source and not re.match(r"(?:source\b|源)", text, re.I)):
                destination = names[0]
            else:
                source = names[0]
        return Overwrite(source, destination, self.chinese)

    def mismatch(self, argv):
        text = os.path.normcase("\n".join(argv))

        def locate(path):
            name = os.path.normcase(path).removeprefix("." + os.sep)
            if _COPY.match(text):
                return re.search(r"^(?:\.[/\\])?" + re.escape(name) + "$", text, re.M)
            return re.search(r"""(?<![\w./\\:-])(["']?)(?:\.[/\\])?""" + re.escape(name) + r"""\1(?!["'\w./\\-])""", text)

        source, destination = locate(self.source), locate(self.destination)
        if source and destination and (
            not _COPY.search(text) or source.start() < destination.start()
            or re.search(r"-Destination\s+$", text[:destination.start()], re.I)
        ):
            return None
        return ("生成的命令未保留指定的源文件和目标文件，请重新说明覆盖方向。" if self.chinese else
                "The proposed command did not preserve the source and destination. Please restate the overwrite.")


def _file_pair(clause):
    prose = _QUOTED.sub(lambda match: "x" * len(match[0]), clause)
    verb = _VERB.search(prose)
    if not verb or _NEGATED.search(prose[:verb.start()]):
        return None
    before, after = clause[:verb.start()], clause[verb.end():]
    chinese = not verb[0].isascii()
    if chinese:
        marker = re.search(r"[用把将拿]", prose[:verb.start()])
        source = before[marker.end():] if marker else before
        destination = after.strip()
        if destination.startswith(("为", "成")):
            source, destination = destination[1:], source
    else:
        copying = verb[0].lower() == "copy"
        relation = r"\s+over\s+" if copying else r"\s+(?:with|from|by|using)\s+"
        marker = re.search(relation, prose[verb.end():], re.I)
        if marker:
            destination, source = after[:marker.start()], after[marker.end():]
            if copying:
                source, destination = destination, source
        else:
            source = before if re.search(r"\buse\b.+\bto\s*$", before, re.I) else ""
            destination = after
    if not (_FILE.search(prose) or _PATH.search(destination) or _PATH.search(source)):
        return None
    prose = _PATH.sub(" ", source + " " + destination)
    if re.search(r"\b(?:text(?! file)|string|lines?|words?|matches|occurrences|output)\b"
                 r"|文本(?!文件)|字符串|中的|里的", prose, re.I):
        return None
    if verb[0].lower() == "replace" and re.search(r"\bin\b", prose, re.I):
        return None
    return Overwrite(_path(source), _path(destination), chinese)


def overwrite_request(request, context=None):
    lines = request.splitlines()
    for index, line in enumerate(lines):
        for clause in re.split(r"[,，。;；]|\.(?:\s|$)", line):
            result = _file_pair(clause)
            if not result:
                continue
            for answer in lines[index + 1:]:
                if result.question():
                    result = result.answer(answer)
            return result
    # An assistant-authored task description can signal risk, never supply paths.
    if context and (hint := overwrite_request(context)):
        return Overwrite(None, None, hint.chinese).answer("\n".join(lines[1:]))
    return None


def chat_request(question, turns):
    """Only join answers to adjacent local path questions, never copy model-supplied names."""
    if _VERB.search(question) or _DELETE.search(question) or re.match(
        r"(?:show|give|list|explain|print|what|how)\b|给|查看|列出|什么|如何|解释", question, re.I
    ):
        return question
    messages = [question]
    for turn in turns:
        if not any(prompt in turn["answer"] for pair in (*_QUESTIONS.values(), _DELETE_QUESTIONS) for prompt in pair):
            break
        messages.append(turn["question"])
    return "\n".join(reversed(messages))
