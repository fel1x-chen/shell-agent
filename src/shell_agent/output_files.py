"""Verify workspace files requested as task results."""
from contextlib import contextmanager, ExitStack
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic_core import PydanticCustomError

from .listeners import pinned_workspace
from .log_archive import local_file, source_identity
from .workspace_files import open_readonly


def workspace_file_path(value, info):
    workspace = (info.context or {}).get("workspace")
    native = Path(value)
    if workspace is not None and native.is_absolute() and native.is_relative_to(workspace):
        path = native.relative_to(workspace).as_posix()
    else:
        path = value.replace("\\", "/").removeprefix("./")
    parts = path.split("/")
    if PureWindowsPath(path).anchor or "\\" in path or value.endswith(("/", "\\")) or any(
        part in {"", ".", ".."} or (ntpath.isreserved(part) if hasattr(ntpath, "isreserved")
                                   else PureWindowsPath(part).is_reserved())
        or part.endswith((" ", ".")) or any(c in '<>:"|?*' or not c.isprintable() for c in part)
        for part in parts
    ):
        raise PydanticCustomError("invalid_workspace_path", "Use a relative file path inside the workspace.")
    return path


WorkspaceFilePath = Annotated[str, AfterValidator(workspace_file_path)]


class OutputFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    path: WorkspaceFilePath
    contains: str | None = Field(default=None, min_length=1)
    equals: str | None = None
    tool_version: bool = False
    json_key: str | None = None

    def check_content(self, stream, version):
        suffix = Path(self.path).suffix.casefold()
        text_format = suffix in {".txt", ".log", ".md", ".csv", ".json"}
        if self.equals is None and os.fstat(stream.fileno()).st_size == 0:
            raise ValueError("the output file is empty")
        if not (text_format or self.contains or self.equals is not None or self.tool_version):
            return
        data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("content verification exceeds the 1 MiB limit")
        text = data.decode("utf-8-sig")
        if "\x00" in text:
            raise ValueError("expected a UTF-8 text file")
        if suffix == ".json":
            parsed = json.loads(text)
            if self.json_key is not None and (not isinstance(parsed, dict) or self.json_key not in parsed):
                raise ValueError("the requested JSON key is missing")
        if self.equals is not None and text != self.equals:
            raise ValueError("the file does not match the expected text")
        if self.contains is not None and self.contains not in text:
            raise ValueError("the expected text is missing from the file")
        if self.tool_version and (not version or version not in text):
            raise ValueError("the inspected tool version is missing from the file")

    def description(self):
        checks = ["created or changed"]
        if Path(self.path).suffix.casefold() == ".json":
            checks.append("valid JSON")
        if self.equals is not None:
            checks.append("exact text " + json.dumps(self.equals, ensure_ascii=False))
        if self.contains is not None:
            checks.append("contains " + json.dumps(self.contains, ensure_ascii=False))
        if self.json_key is not None:
            checks.append("JSON key " + json.dumps(self.json_key, ensure_ascii=False))
        if self.tool_version:
            checks.append("contains the inspected tool version")
        if len(checks) == 1:
            checks.append("nonempty")
        return f"{self.path} ({', '.join(checks)})"

    def checks_requested_content(self):
        return self.equals is not None or self.contains is not None or self.tool_version or self.json_key is not None


# Preserve explicit destinations even when the proposed command omits them.
_FILE = (r"(?:[\"'\x60“]([^\"'\x60”\r\n]+)[\"'\x60”]|([^\s\"'\x60，。；、,;!?()]+?\.[a-z0-9_-]+)"
         r"(?=$|[\s，。；、,;!?()]|\.(?:\s|$)|和|以及|必须|内容|包含))")
_FILE_LIST = (
    r"(?:\b(?:create|write|generate|produce|export|save)\s+(?:the\s+)?"
    r"(?:(?P<en_count>\d+|two|three|four)\s+)?(?:output\s+)?files?\b"
    r"|(?:创建|写入|生成|导出|保存)(?:以下|下列)?(?:(?P<zh_count>[\d两二三四]+)个)?(?:输出)?文件)"
)
_FILE_LIST_HEADER = re.compile(_FILE_LIST, re.I)
_DESTINATION = re.compile(
    r"(?:" + _FILE_LIST + r"\s*[:：]?\s*|\b(?:to|into|as|write|create|export|save|named)\s+"
    r"|写入|存入|保存到|保存为|导出到|导出为|文件名为|创建)"
    r"\s*(?:(?:工作区|当前目录)(?:下的|中的|的)\s*)?" + _FILE, re.I)
_NEXT_DESTINATION = re.compile(r"\s*(?:,\s*(?:and\s+)?|\band\s+|，|、|以及|和)\s*" + _FILE, re.I)
_WRITE = re.compile(r"\b(?:save|write|create|export|generate|store)\b|保存|写入|生成|导出|创建|存入", re.I)


# Only literals explicitly attached to an output in the user's text authorize
# a content verdict. A word occurring somewhere in the prompt is insufficient.
_LITERAL = r"""(?:"([^"\r\n]*)"|'([^'\r\n]*)'|`([^`\r\n]*)`|“([^”\r\n]*)”|([\w-]+(?:\.[\w-]+)*(?:\s*=\s*[\w-]+(?:\.[\w-]+)*)?))"""
_RELATION = (
    r"\s*(?:[,:，：]\s*)?(?:the\s+)?(?:file\s+)?"
    r"(?:(?:must\s+|should\s+)?contain(?:s|ing)?(?:\s+the\s+(?P<key>key))?"
    r"|(?:必须|应)?(?:包含|含有)(?:文本)?(?P<zhkey>键名?)?"
    r"|(?P<exact>(?:must\s+|should\s+)?equal(?:s)?|(?:with\s+)?(?:exact\s+)?content(?:s)?\s*(?:exactly|equal\s+to|=)"
    r"|内容(?:必须|应)?(?:精确|完全)?(?:等于|为)))\s*"
)
_END_LITERAL = r"\s*(?=$|\.(?:\s|$)|[;,，。；\n]|\band\s+(?:create|write|export|save)\b|并(?:创建|写入|保存))"


def path_reference(path, workspace):
    prefix = r"\./"
    if workspace is not None:
        prefix += "|" + re.escape(Path(workspace).as_posix().rstrip("/") + "/")
    pattern = "(?:" + prefix + ")?" + re.escape(path)
    return pattern.replace("/", r"[\\/]") if os.name == "nt" else "(?-i:" + pattern + ")"


def user_file_checks(request, files, workspace):
    for path, rule in files.items():
        escaped = path_reference(path, workspace)
        name = r"""(?<![a-zA-Z0-9_./:-])["'`“]?""" + escaped + r"""["'`”]?(?![a-zA-Z0-9_/-]|\.[\w-])"""
        references = [name, name + r"\s*[.。]\s*(?:it\b|该文件|其内容)"]
        fields = {}
        for reference in references:
            pattern = "(?:" + reference + ")" + _RELATION + _LITERAL + _END_LITERAL
            for match in re.finditer(pattern, request, re.I):
                # The final five captures belong to _LITERAL.
                value = next(v for v in match.groups()[-5:] if v is not None)
                key = ("equals" if match["exact"] else
                       "json_key" if (match["key"] or match["zhkey"]) and Path(path).suffix.lower() == ".json" else "contains")
                if key in fields and fields[key] != value:
                    raise ValueError(f"Clarify the distinct content requirements for {path}.")
                fields[key] = value
        # Direct literal assignment: "write the word ready to x" or "write 'ready' to x".
        before = (r"\bwrite\s+(?:(?:the\s+(?:word|text|literal)|exactly)\s+|(?=[\"'`“]))"
                  + _LITERAL + r"\s+(?:to|into)\s+" + name)
        for match in re.finditer(before, request, re.I):
            value = next(v for v in match.groups() if v is not None)
            if "equals" in fields and fields["equals"] != value:
                raise ValueError(f"Clarify the distinct content requirements for {path}.")
            fields["equals"] = value
        if "equals" in fields and "contains" in fields and fields["contains"] not in fields["equals"]:
            raise ValueError(f"The requested exact text and required substring conflict for {path}.")
        files[path] = rule.model_copy(update=fields)


def declared_files(request, proposed, *, named_tool=False, workspace=None):
    files = {}
    normalized_request = request.replace("\\", "/")
    for rule in proposed:
        mention = r"(?<![A-Za-z0-9_./:-])" + path_reference(rule.path, workspace) + r"(?![A-Za-z0-9_:/-]|\.[\w.-])"
        if not re.search(mention, normalized_request, re.I if os.name == "nt" else 0):
            raise ValueError("Name the output path in the task before verifying it.")
        files[rule.path] = OutputFile(path=rule.path)
    for clause in re.split(r"[;\n；。]|\bbut\b|但是", request, flags=re.I):
        if not _WRITE.search(clause) or re.search(r"\b(?:do not|don't|never)\s+(?:write|save|export|create)\b|(?:不要|无需|不必)(?:保存|写入|导出|创建)", clause, re.I):
            continue
        for match in _DESTINATION.finditer(clause):
            while match:
                path = match[match.lastindex]
                if not Path(path).suffix:
                    break
                candidate = OutputFile.model_validate({"path": path}, context={"workspace": workspace})
                path = candidate.path
                rule = files.setdefault(path, candidate)
                if named_tool and re.search(
                    r"\bversion\s+(?:line\s+)?(?:to|into|in|as)\b|版本(?:号|信息)?\s*(?:写入|存入|保存)", clause, re.I
                ):
                    files[path] = rule.model_copy(update={"tool_version": True})
                match = _NEXT_DESTINATION.match(clause, match.end())
    user_file_checks(request, files, workspace)
    return list(files.values())


def missing_output_names(request, rules):
    """A stated number of outputs is independent evidence that a destination was lost."""
    counts = {"two": 2, "three": 3, "four": 4, "两": 2, "二": 2, "三": 3, "四": 4}
    for match in _FILE_LIST_HEADER.finditer(request):
        word = match["en_count"] or match["zh_count"]
        if word:
            count = int(word) if word.isdecimal() else counts.get(word.casefold())
            if count and len(rules) < count:
                return count
    return None


class FileVerification:
    def __init__(self, workspace, rules):
        self.workspace = workspace
        self.root = workspace.stat()
        self.rules = rules
        self.before = {rule.path: self.inspect(rule, before=True) for rule in rules}

    @contextmanager
    def target(self, name):
        parts = name.split("/")
        with pinned_workspace(self.workspace, self.root) as parent, ExitStack() as directories:
            for part in parts[:-1]:
                child = parent / part
                if os.name == "nt":
                    parent = directories.enter_context(pinned_workspace(child, child.lstat()))
                else:
                    fd = os.open(child, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
                    directories.callback(os.close, fd)
                    parent = Path("/proc/self/fd") / str(fd)
            yield parent / parts[-1]

    def inspect(self, rule, *, before=False, version=None):
        try:
            with self.target(rule.path) as target:
                info = target.lstat()
                if not local_file(info):
                    raise ValueError("expected a regular file without links")
                with os.fdopen(open_readonly(target), "rb") as stream:
                    fd = stream.fileno()
                    opened = os.fstat(fd)
                    if not local_file(opened) or not os.path.samestat(info, opened):
                        raise ValueError("the output changed during verification")
                    identity = source_identity(opened, fd=fd)
                    if before:
                        return identity
                    if identity == self.before[rule.path]:
                        raise ValueError("the file was already present and did not change")
                    rule.check_content(stream, version)
                    if source_identity(os.fstat(fd), fd=fd) != identity or not os.path.samestat(opened, target.lstat()):
                        raise ValueError("the output changed during verification")
        except FileNotFoundError:
            if before:
                return None
            raise ValueError("the requested output file is missing") from None

    def problems(self, version=None):
        errors = []
        for rule in self.rules:
            try:
                self.inspect(rule, version=version)
            except (OSError, ValueError, RecursionError) as error:
                errors.append(f"{rule.path}: {error}")
        return errors
