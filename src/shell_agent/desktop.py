"""Qt desktop workspace for chat, planning, and reviewed local execution."""
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import IntEnum
from functools import partial
from html import escape
import json
import os
from pathlib import Path
import platform
from queue import Empty, Queue
import sys
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QLibraryInfo, QLocale, QSettings, QSignalBlocker, QTimer, Qt, QTranslator
from PySide6.QtGui import QFontDatabase, QIcon, QPainter, QTextCursor, QTextOption
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSizePolicy, QSplitter, QTabWidget, QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .command_input import CommandEdit, display_command, format_command, parse_command_line, shell_command
from .desktop_text import ZH, chinese, chinese_notice
from .desktop_theme import STYLE, THEMES, widget_palette
from .output import decode_output, format_stream
from .providers import CREDENTIAL_ERRORS, PROVIDERS, provider_error, select_model
from .sandbox import IsolationUnavailable
from .state import State
from .workspace_changes import format_changes
from .tasks import (FILE_PLAN_ERRORS, ReviewPreview, export_filename_valid, natural_task, prepare_isolation,
                    report_filename_valid, run_command, sandbox_backend)


if os.name == "nt":
    from .providers import WinVaultKeyring


class HeaderLabel(QLabel):
    """Keep the full title or path accessible without crowding out the approval pane."""

    def __init__(self, name, elide=Qt.TextElideMode.ElideMiddle):
        super().__init__()
        self.elide = elide
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, event):
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(), self.elide, rect.width())
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.drawText(rect, self.alignment(), text)


def label(text, name=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(name)
    widget.setWordWrap(True)
    return widget


def button(text, callback, *, primary=False):
    widget = QPushButton(text)
    widget.clicked.connect(callback)
    if primary:
        widget.setObjectName("primary")
    return widget


def page(notebook, title, *, scrollable=False):
    widget = QWidget()
    widget.setObjectName("page")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    if scrollable:
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(widget)
        notebook.addTab(scroll, title)
    else:
        notebook.addTab(widget, title)
    return layout


def language(settings):
    default = "zh" if QLocale.system().language() == QLocale.Language.Chinese else "en"
    return settings.value("language", default, type=str)


def form_texts(form):
    """Capture the fixed, English form labels before loading session or command data."""
    for widget in form.findChildren(QWidget):
        if isinstance(widget, (QAbstractButton, QLabel)):
            if widget.text() in ZH:
                yield widget.setText, widget.text()
        elif isinstance(widget, QGroupBox):
            yield widget.setTitle, widget.title()
        elif isinstance(widget, (QLineEdit, QPlainTextEdit, QTextBrowser)) and widget.placeholderText() in ZH:
            yield widget.setPlaceholderText, widget.placeholderText()
        if widget.toolTip() in ZH:
            yield widget.setToolTip, widget.toolTip()
        if widget.accessibleName() in ZH:
            yield widget.setAccessibleName, widget.accessibleName()
        if isinstance(widget, QMenu):
            for action in widget.actions():
                if action.text() in ZH:
                    yield action.setText, action.text()


class ModelDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.t = window.t
        self.setWindowTitle(self.t("Model settings"))
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.addWidget(label("Choose a model", "heading"))
        layout.addWidget(label("Chat and task planning send your request and relevant session context "
                               "to this service. Direct commands skip the model.", "muted"))
        form = QFormLayout()
        form.setVerticalSpacing(10)
        self.provider = QComboBox()
        for name, service in PROVIDERS.items():
            self.provider.addItem(service.label, name)
        self.provider.setCurrentIndex(self.provider.findData(window.model.provider))
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.model.lineEdit().setPlaceholderText("Enter the model ID")
        self.endpoint = QLineEdit()
        self.endpoint.setPlaceholderText("https://your-service.example/v1")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Leave blank to keep the existing key")
        form.addRow("Provider", self.provider)
        form.addRow("Model", self.model)
        form.addRow("Base URL", self.endpoint)
        form.addRow("API key", self.key)
        layout.addLayout(form)
        self.forget = QCheckBox("Remove the saved key for this service")
        self.forget.toggled.connect(self.key.setDisabled)
        layout.addWidget(self.forget)
        self.hint = label("", "muted")
        layout.addWidget(self.hint)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        apply = button("Save settings", self.accept, primary=True)
        apply.setDefault(True)
        actions.addWidget(apply)
        layout.addLayout(actions)
        for setter, text in form_texts(self):
            setter(self.t(text))
        self.provider.currentIndexChanged.connect(self.load_provider)
        self.endpoint.textChanged.connect(self.reset_key)
        self.load_provider()

    def reset_key(self):
        self.key.clear()
        self.forget.setChecked(False)

    def load_provider(self):
        self.reset_key()
        name = self.provider.currentData()
        service = PROVIDERS[name]
        settings = self.parent().settings
        self.model.clear()
        self.model.addItems(service.models)
        self.model.setEditText(settings.value(f"models/{name}", self.model.currentText(), type=str))
        self.endpoint.setReadOnly(name != "custom")
        self.endpoint.setText(service.url or settings.value("custom_url", "", type=str))
        self.key.setEnabled(bool(service.variable))
        self.forget.setVisible(bool(service.variable))
        if not service.variable:
            self.key.setPlaceholderText(self.t("No API key required"))
            self.hint.setText(self.t("Start the {name} server and enter the ID of an installed model.").format(name=service.label))
        else:
            self.key.setPlaceholderText(self.t("Leave blank to keep the existing key"))
            storage = ("Windows Credential Manager stores the key." if self.parent().credentials is not None
                       else "Keys entered here last until this window closes.")
            self.hint.setText(self.t(storage) + " " + self.t("You can also set {variable}.").format(variable=service.variable) +
                              (" " + self.t("Set SHELL_AGENT_BASE_URL to the same address.") if name == "custom" else ""))

    def accept(self):
        provider = self.provider.currentData()
        try:
            model = select_model(self.model.currentText(), provider, self.endpoint.text() if provider == "custom" else None)
            self.parent().save_model(model, self.key.text().strip(), self.forget.isChecked())
        except ValueError as error:
            self.hint.setText(self.t(str(error)))
            return
        except CREDENTIAL_ERRORS:
            self.hint.setText(self.t("Could not update Windows Credential Manager. Check your account permissions."))
            return
        super().accept()


class CommandEditor(QDialog):
    def __init__(self, parent, command):
        super().__init__(parent)
        self.t = parent.t
        self.setWindowTitle(self.t("Edit command"))
        self.resize(650, 340)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Edit the command", "heading"))
        layout.addWidget(label("Keep arguments with spaces in quotes. Changes require a new review.", "muted"))
        self.editor = QPlainTextEdit(format_command(command))
        self.editor.setAccessibleName("Command to review")
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.editor.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.editor.setTabChangesFocus(True)
        layout.addWidget(self.editor)
        self.error = label("", "runFailure")
        self.error.hide()
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Cancel", self.reject))
        self.review = button("Review changes", self.submit, primary=True)
        actions.addWidget(self.review)
        layout.addLayout(actions)
        for setter, text in form_texts(self):
            setter(self.t(text))

    def submit(self):
        try:
            text = self.editor.document().toRawText().replace("\u2029", "\n")
            self.edit = CommandEdit(parse_command_line(text))
        except ValueError as error:
            self.error.setText(self.t(str(error)))
            self.error.show()
            return
        self.accept()


class PermissionMode(IntEnum):
    DEFAULT = 0
    ISOLATED = 1
    HOST = 2
    WORKSPACE = 3


def permission_choices(layout, title="Execution permissions"):
    box = QGroupBox(title)
    box.setObjectName("permissions")
    content = QVBoxLayout(box)
    content.setContentsMargins(7, 10, 7, 6)
    content.setSpacing(4)
    choices = QHBoxLayout()
    choices.setSpacing(3)
    content.addLayout(choices)
    hint = label("", "muted")
    content.addWidget(hint)
    group = QButtonGroup(box)
    for mode, text, tooltip in (
        (PermissionMode.DEFAULT, "Default",
         "Use limited local operations or an isolated copy. Review each command."),
        (PermissionMode.WORKSPACE, "Workspace",
         "Use a private copy with no network. Review changes before applying."),
        (PermissionMode.ISOLATED, "Read-only",
         "Require isolation. No network or changes to the project."),
        (PermissionMode.HOST, "Host",
         "Run as your account with access to your files and network."),
    ):
        choice = QPushButton(text)
        choice.setCheckable(True)
        choice.setObjectName("permission")
        choice.setToolTip(tooltip)
        choice.setAccessibleDescription(tooltip)
        choice.toggled.connect(lambda checked, button=choice: checked and hint.setText(button.toolTip()))
        group.addButton(choice, mode)
        choices.addWidget(choice, 1)
    group.button(PermissionMode.DEFAULT).setChecked(True)
    layout.addWidget(box)
    return group


def command_block(text, colors):
    font = "Consolas" if os.name == "nt" else "monospace"
    return (f'<pre style="white-space:pre-wrap;font-family:{font};font-size:16px;'
            f'margin:6px 0 12px;background:{colors["code"]};color:{colors["code_text"]}">'
            f'{escape(text)}</pre>')


def review_document(spec, colors, t=str):
    def literal(value):
        if isinstance(value, str) and value and value.strip() == value and value.isprintable():
            return escape(value)
        return escape(json.dumps(value, ensure_ascii=isinstance(value, str) and not value.isprintable()))

    def section(title, value):
        return (f'<p style="margin: 0 0 9px 0"><b>{t(title)}</b><br>'
                f'<span style="font-family: monospace; white-space: pre-wrap">{value}</span></p>')

    parts = []
    if "executable" in spec:
        command = display_command([spec["executable"], *spec["arguments"]])
        parts.append(f'<p style="margin:0"><b>{t("Command")}</b></p>')
        parts.append(command_block(command, colors))
    for title, key in (("Working directory", "cwd"), ("Host workspace", "workspace_source")):
        if key in spec:
            parts.append(section(title, literal(spec[key])))
    if "correction" in spec:
        context = spec["correction"]
        parts.append(section(t("Previous exit {code}").format(code=context["exit_code"]),
                             literal(context["stderr"] or t("No stderr"))))
        parts.append(section("Proposed fix", literal(context["explanation"])))
        parts.append(section("Previous arguments", literal(context["previous_arguments"])))
        if spec["policy"] == "host":
            parts.append(section("Check the workspace", t("The previous command may have made changes.")))
    if "changes" in spec:
        parts.append(section("Workspace changes", escape(format_changes(spec["changes"]))))
    if "executable" in spec:
        title = "Interpreter" if spec.get("mode") == "shell" else "Executable"
        parts.append(section(title, literal(spec["executable"])))
    if "arguments" in spec:
        args = spec["arguments"]
        rows = "<br>".join(f"{number}. {literal(arg)}" for number, arg in enumerate(args, 1))
        parts.append(section("Revised arguments" if "correction" in spec else "Arguments", rows or t("None")))
    if "request" in spec:
        rows = "<br>".join(f"{t(key.replace('_', ' ').title())} · {literal(t(value) if key == 'action' else value)}"
                           for key, value in spec["request"].items())
        parts.append(section("File query", rows))
    for title, key in (
        ("Directory", "directory"),
        ("Source", "source"), ("Columns in output order", "columns"), ("Reviewed URL", "url"),
        ("Bytes per file", "bytes_per_file"), ("Maximum entries", "max_entries"), ("Maximum files", "max_files"),
        ("Guest output path", "guest_output"), ("Destination", "destination"), ("Output", "output"),
        ("Size in bytes", "size"), ("SHA-256", "sha256"), ("First 1,024 characters", "preview"),
    ):
        if key in spec:
            value = t(spec[key]) if key == "output" else spec[key]
            parts.append(section(title, literal(value)))
    targets = spec.get("targets", [])
    if targets is None:
        parts.append(section("Targets", t("Unknown before execution")))
    elif targets:
        parts.append(section("Targets", "<br>".join(literal(target) for target in targets)))
    return "".join(parts)


FILE_RESULT_COLUMNS = {
    "env_keys": ("Configuration keys", (("name", "Key"), ("empty", "Empty"))),
    "names": ("Filenames", (("name", "Name"),)),
    "list": ("Directory entries", (("name", "Name"), ("kind", "Type"), ("size", "Size (bytes)"))),
    "largest": ("Largest files", (("name", "Name"), ("size", "Size (bytes)"))),
    "size": ("Directory size", (("file_count", "Files"), ("total_bytes", "Total size (bytes)"))),
    "tail": ("Last lines", (("file", "File"), ("text", "Text"))),
    "search": ("Matches", (("file", "File"), ("line", "Line"), ("text", "Text"))),
}


def file_value(key, value, t):
    if key == "kind":
        return t(value)
    if key == "empty":
        return t("Yes" if value else "No")
    return f"{value:,}" if isinstance(value, int) else value


def file_result_document(action, payload, colors, t=str):
    title, columns = FILE_RESULT_COLUMNS[action]
    parts = [f"<p><b>{t(title)}</b></p>"]
    rows = payload["results"]
    if rows:
        header = "".join(f'<th align="left">{t(heading)}</th>' for _, heading in columns)
        parts.append(f'<table width="100%" cellspacing="0" cellpadding="6"><tr bgcolor="{colors["code"]}">{header}</tr>')
        for row in rows:
            values = [file_value(key, row[key], t) if key in row else "—" for key, _ in columns]
            cells = (f'<td style="white-space: pre-wrap">{escape(value)}</td>' for value in values)
            parts.append("<tr>" + "".join(cells) + "</tr>")
        parts.append("</table>")
    else:
        parts.append("<p>" + t("No matching results.") + "</p>")
    if "total_bytes" in payload:
        parts.append("<p>" + t("Total: {size:,} bytes").format(size=payload["total_bytes"]) + "</p>")
    if payload["partial"]:
        parts.append("<p>" + t("Some results were omitted by the query or output limits.") + "</p>")
    if payload["non_utf8_files_skipped"]:
        parts.append("<p>" + t("Non-UTF-8 files skipped: {count}").format(count=payload["non_utf8_files_skipped"]) + "</p>")
    return "".join(parts)


def review_permissions(spec, t=str):
    policy = spec.get("policy")
    if spec.get("decision") == "host_review_required":
        return t(spec["reason"]) + " " + t("Review with your account’s file and network access for this command only. "
                                          "You will still need to approve the command.")
    if policy == "host":
        return t("Current account permissions") + "\n" + t("Can read and change files and use the network as your account.")
    if "changes" in spec:
        return t("Original workspace") + "\n" + t(spec["effects"])
    name = {"isolated": "OS isolation", "restricted": "Restricted access",
            "workspace": "Workspace"}.get(policy, "Local operation")
    return t(name) + "\n" + t(spec["effects"]) if spec.get("effects") else t(name)


@dataclass
class ChatDraft:
    question: str
    history: list
    answer: str = ""


EXAMPLES = {
    "question": "Explain what git status --short does.",
    "preview": "Preview a command to check the Git version.",
    "files": "List the five largest files in this folder.",
}


DRAFT_DEFAULTS = {
    "question": "", "chat_permissions": PermissionMode.DEFAULT,
    "request": "", "stepwise": True, "expected_output": "", "expected_report": "",
    "task_permissions": PermissionMode.DEFAULT,
    "command_line": "", "command_output": "", "command_shell": False, "command_permissions": PermissionMode.DEFAULT,
}
RUN_OPERATIONS = {
    "workspace_changes": "Review workspace changes",
    "project_csv": "Select CSV columns", "fetch_https": "Download file",
    "git_status": "git status", "git_version": "git --version", "listeners": "Inspect TCP listeners",
    "sandbox_output": "Publish sandbox output", "export": "Export TCP report", "log_archive": "Archive logs", "files": "Query workspace files",
}


def run_operations(run, t=str):
    operations = {}
    for event in run["events"]:
        operation = event["operation"]
        if event["event"] == "command_revised":
            operations.pop(operation, None)
        elif operation in RUN_OPERATIONS:
            operations[operation] = t(RUN_OPERATIONS[operation])
        elif operation == "command" and event["details"]:
            executable = json.loads(event["details"]).get("executable")
            if executable:
                operations[operation] = Path(executable).name
    if "export" in operations:
        operations.pop("listeners", None)
    return list(operations.values())


def failure_summary(run, t=str):
    if not run["events"]:
        return ""
    event = run["events"][-1]
    if event["event"] == "isolation_unavailable":
        if event["details"] and json.loads(event["details"]).get("reason") == "sandbox_preflight_failed":
            return t("The sandbox is unavailable. No command ran. Select Check sandbox before trying again.")
        return t("The selected isolation settings cannot support this operation. Review the required access.")
    if run["phase"] == "denied":
        return t("Policy blocked the command before launch. Revise it and request a new review.")
    if run["phase"] == "unsupported" and event["event"] == "unsupported":
        return t("This operation is unavailable. Check the selected environment and tool before retrying.")
    if run["phase"] == "timed_out":
        return t("The time limit expired. Check completed steps and any partial changes before retrying.")
    if run["phase"] == "outcome_unknown":
        return t("The app closed before recording the result. Inspect the workspace before running this again.")
    if run["phase"] in {"invalid", "clarification_required", "stopped"}:
        return t({
            **FILE_PLAN_ERRORS,
            "sandbox_output_exists": "The sandbox output destination already exists. Choose a new filename.",
            "invalid_sandbox_output": "Choose a new .txt, .md, .json, .csv or .log filename and use isolated execution.",
            "host_scope_required": "The isolated command cannot access this location on your computer. Review the target and permissions.",
            "guest_scope_required": "This request targets the sandbox. Select OS isolation instead of current-account permissions.",
            "repeated_command": "This command was already attempted in this task. No repeat was started.",
            "step_limit": "The step limit was reached. Check what finished before starting another task.",
        }.get(event["event"], ""))
    if run["phase"] != "failed":
        return ""
    if event["event"] == "exited":
        return t("The command exited with code {code}. Check its output and arguments before retrying.").format(code=event["result"])
    if event["event"] != "unverified_completion":
        return t({
            "csv_projection_failed": "Could not select these columns. Check the source header and the details below.",
            "project_csv_publish_failed": "Could not create the CSV. Check the workspace and choose a new name.",
            "launch_failed": "The execution environment failed while starting or running the command.",
            "workspace_apply_failed": "The command succeeded. Check which changes reached the workspace below.",
            "workspace_collection_failed": "The command succeeded, but its private changes could not be collected.",
            "planning_failed": "The planner could not produce a usable plan.",
            "sandbox_output_invalid": "The command exited successfully, but the sandbox did not return a valid file.",
            "sandbox_output_publish_failed": "The sandbox file was collected, but publication failed.",
            "missing_completion_criteria": "The planner did not specify how to verify the requested result.",
            "unverified_step": "A step ran but did not produce the evidence required for this task.",
            "verification_failed": "The command exited successfully, but its output did not match the expected result.",
        }.get(event["event"], ""))

    details = json.loads(event["details"]) if event["details"] else {}
    explanation = {
        "artifacts_missing": "The required output files were not verified.",
        "no_step_results": "There were no step results to check.",
        "report_missing": "The required report was not verified.",
        "expected_output_missing": "The expected text did not appear in the command output.",
        "output_files_unverified": "The requested output files could not be verified. See the file checks below.",
    }.get(details.get("reason"), "")
    if details.get("reason") == "criteria_not_met":
        checks = [RUN_OPERATIONS.get(operation, operation) for operation in details["operations"]]
        if details["report_missing"]:
            checks.append("Verify the required report")
        return "\n".join([t("The task result could not be verified."), t("Still required"),
                          *(f"• {t(check)}" for check in checks)])
    return t("The task result could not be verified.") + (" " + t(explanation) if explanation else "")


def excerpt(text):
    text = text.strip()
    lines = text.splitlines()
    preview = "\n".join(lines[:3])[:220]
    return preview + ("…" if len(lines) > 3 or len(preview) < len(text) else "")


def file_excerpt(action, payload, t):
    rows = payload["results"]
    if action == "size" and rows:
        preview = t("{count:,} files · {size:,} bytes").format(
            count=rows[0]["file_count"], size=rows[0]["total_bytes"])
    elif rows:
        _, columns = FILE_RESULT_COLUMNS[action]
        preview = "\n".join(" · ".join(t("{size:,} bytes").format(size=row[key]) if key == "size"
                                       else file_value(key, row[key], t) for key, _ in columns if key in row)
                            for row in rows[:3])
        if len(rows) > 3:
            preview += "…"
    else:
        preview = t("No matching results.")
    if payload["partial"] or payload["non_utf8_files_skipped"]:
        preview = t("Partial results") + " · " + preview
    return excerpt(preview)


def result_heading(run, t):
    phase = run["phase"]
    event = run["events"][-1]["event"]
    if event == "csv_destination_exists":
        return "warning", t("CSV already exists")
    if phase == "completed":
        if event == "exited":
            return "success", t("Command finished · exit 0")
        if event == "workspace_verified":
            return "success", t("Workspace changes applied and checked")
        return "success", t("Task verified") if run["kind"] == "task" and event.endswith("_verified") else t("Operation completed")
    if phase == "executed" and event == "workspace_unchanged":
        return "warning", t("Command finished · no workspace changes")
    if phase == "declined":
        events = {item["event"] for item in run["events"]}
        if "workspace_staged" in events:
            return "code", t("Changes declined · private copy discarded")
        if any(name.endswith("_collected") for name in events) or run["events"][-1]["operation"] == "export":
            return "code", t("Save declined · file not published")
    if phase in ("cancelled", "declined"):
        return "code", t("Run cancelled" if phase == "cancelled" else "Review declined")
    if phase in ("executed", "files_produced", "clarification_required", "stopped"):
        return "warning", t({
            "executed": "Steps ran · goal not independently verified",
            "files_produced": "Files created · content not fully verified",
            "clarification_required": "More information needed",
            "stopped": "Task stopped",
        }[phase])
    return "error", t({
        "denied": "Command blocked", "unsupported": "Operation unavailable",
        "outcome_unknown": "Result unknown", "timed_out": "Time limit reached",
        "invalid": "Invalid request",
    }.get(phase, "Task failed" if run["kind"] == "task" else "Command failed"))


def step_summary(result):
    """Keep only the values needed to display a built-in operation's outcome."""
    operation = result["operation"]
    if operation == "listeners":
        return "TCP listeners found: {count}", {"count": result["listener_count"]}
    if operation == "compare":
        data = json.loads(result["stdout"])
        if "missing" in data:
            return "Missing keys: {missing} · Empty keys: {empty}", {
                key: ", ".join(data[key]) or "0" for key in ("missing", "empty")
            }
        return "Left only: {left} · Right only: {right}", {
            "left": ", ".join(data["left_only"]) or "0", "right": ", ".join(data["right_only"]) or "0",
        }
    if operation == "log_archive":
        return "Saved {name} · {count} log files", {"name": result["artifact"], "count": result["file_count"]}
    if operation == "project_csv":
        return "Saved {name} · {count} rows", {"name": result["artifact"], "count": result["rows"]}
    if operation == "fetch_https":
        return "Saved {name} · {size:,} bytes", {"name": result["artifact"], "size": result["size"]}
    if "artifact" in result:
        return "Saved {name}", {"name": result["artifact"]}


class Desktop(QMainWindow):
    def __init__(self, workspace, state):
        super().__init__()
        self.workspace = workspace
        self.state = state
        self.session = state.active_session_id()
        self.events = Queue()
        self.answer = Queue()
        self.cancelled = Event()
        self.worker = None
        self.job_kind = None
        self.job_session = None
        self.run_id = None
        self.active_run_phases = {}
        self.next_phase_check = 0.0
        self.isolation_probe = 0
        self.isolation_error = None
        self.pending = None
        self.review_arguments = None
        self.pending_review_item = None
        self.pending_clarification = None
        self.live = {}
        self.result_turns = {}
        self.stream_previews = {}
        self.step_summaries = {}
        self.file_results = {}
        self.rendered_file_results = None
        self.result_run_id = None
        self.run_summaries = {}
        self.chat_previews = {}
        self.chat_task_turns = {}
        self.task_sessions = set()
        self.chat_status = {}
        self.chat_drafts = {}
        self.chat_view_session = None
        self.input_drafts = {}
        self.credentials = WinVaultKeyring() if os.name == "nt" else None
        self.session_keys = {}
        if self.credentials is not None:
            self.credentials.persist = "local machine"

        self.setWindowTitle("Shell Agent")
        self.resize(1330, 800)
        self.setMinimumSize(920, 630)
        self.settings = QSettings(str(state.folder / "desktop.ini"), QSettings.Format.IniFormat)
        self.t = str
        self.qt_text = QTranslator(self)
        self.qt_text.load("qtbase_zh_CN", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath))
        provider = self.settings.value("provider", "deepseek", type=str)
        self.model = select_model(self.settings.value(f"models/{provider}"), provider,
                                  self.settings.value("custom_url") if provider == "custom" else None)
        scheme = QApplication.styleHints().colorScheme()
        default_theme = "dark" if scheme == Qt.ColorScheme.Dark else "light"
        theme = self.settings.value("theme", default_theme, type=str)
        if theme not in THEMES:
            theme = default_theme
        if os.name == "nt":
            font = self.font()
            font.setFamilies(["Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI"])
            self.setFont(font)
        status = self.statusBar()
        status.hide()
        status.messageChanged.connect(lambda message: status.setVisible(bool(message)))
        root = QWidget()
        root.setObjectName("workspace")
        self.setCentralWidget(root)
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(178)
        sessions = QVBoxLayout(sidebar)
        sessions.setContentsMargins(12, 16, 12, 14)
        sessions.setSpacing(9)
        sessions.addWidget(label("Shell Agent", "brand"))
        sessions.addSpacing(15)
        sessions.addWidget(label("Sessions", "muted"))
        self.session_list = QListWidget()
        self.session_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.session_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.session_list.setObjectName("sessions")
        self.session_list.currentItemChanged.connect(self.select_session)
        sessions.addWidget(self.session_list, 1)
        sessions.addWidget(button("New session", self.new_session))
        session_options = QPushButton("Session options")
        menu = QMenu(session_options)
        menu.setObjectName("sessionMenu")
        self.rename_session_action = menu.addAction("Rename session", self.rename_session)
        menu.addAction("Clear history", lambda: self.forget_session("clear"))
        menu.addAction("Delete session", lambda: self.forget_session("delete"))
        session_options.setMenu(menu)
        sessions.addWidget(session_options)
        self.language_button = button("", self.switch_language)
        sessions.addWidget(self.language_button)
        row.addWidget(sidebar)

        content = QVBoxLayout()
        content.setContentsMargins(16, 12, 16, 14)
        content.setSpacing(9)
        header = QHBoxLayout()
        self.session_title = HeaderLabel("title", Qt.TextElideMode.ElideRight)
        header.addWidget(self.session_title, 2)
        self.workspace_label = HeaderLabel("muted")
        self.workspace_label.setText(f"{platform.system()}  ·  {workspace}")
        self.workspace_label.setToolTip(str(workspace))
        self.workspace_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.workspace_label, 3)
        self.change_workspace_button = button("Change workspace", self.change_workspace)
        header.addWidget(self.change_workspace_button)
        header.addWidget(self.build_theme_picker())
        content.addLayout(header)
        setup = QHBoxLayout()
        self.model_button = button("Model settings", self.configure_model)
        setup.addWidget(self.model_button)
        self.key_status = HeaderLabel("muted")
        setup.addWidget(self.key_status, 2)
        self.isolation_status = HeaderLabel("muted", Qt.TextElideMode.ElideRight)
        setup.addWidget(self.isolation_status, 4)
        self.probe_button = button("Check sandbox", self.check_isolation)
        setup.addWidget(self.probe_button, alignment=Qt.AlignmentFlag.AlignTop)
        content.addLayout(setup)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(12)
        content.addWidget(split, 1)
        row.addLayout(content, 1)
        self.tabs = QTabWidget()
        split.addWidget(self.tabs)
        self.build_chat()
        self.build_task()
        self.build_command()
        split.addWidget(self.build_review())
        split.setSizes([610, 448])

        self.form_texts = list(form_texts(self))
        self.apply_theme(theme)
        self.set_language(language(self.settings))
        self.load_model()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(35)
        self.check_isolation()

    def switch_language(self):
        name = "en" if self.t is chinese else "zh"
        self.settings.setValue("language", name)
        self.settings.sync()
        self.set_language(name)
        self.show_model()
        self.statusBar().clearMessage()

    def set_language(self, name):
        self.t = chinese if name == "zh" else str
        app = QApplication.instance()
        if name == "zh":
            app.installTranslator(self.qt_text)
        else:
            app.removeTranslator(self.qt_text)
        self.language_button.setText("English" if name == "zh" else "中文")
        for setter, source in self.form_texts:
            setter(self.t(source))
        for index, tab in enumerate(("Chat", "Task review", "Commands")):
            self.tabs.setTabText(index, self.t(tab))
        self.timeline.setHeaderLabels([self.t("Run"), self.t("Status")])
        for group in (self.chat_permissions, self.task_permissions, self.command_permissions):
            for choice in group.buttons():
                choice.setAccessibleDescription(choice.toolTip())
            group.parent().findChild(QLabel).setText(group.checkedButton().toolTip())
        self.show_guest_output_path(self.command_output.text())
        self.show_isolation()
        self.rendered_review = None
        self.reload_sessions()
        self.refresh()

    def configure_model(self):
        dialog = ModelDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def save_model(self, model, key, forget):
        entry = model.credential
        if self.credentials is not None:
            if forget and self.credentials.get_password(*entry):
                self.credentials.delete_password(*entry)
            elif key and not forget:
                self.credentials.set_password(*entry, key)
        elif forget:
            self.session_keys.pop(entry, None)
        elif key:
            self.session_keys[entry] = key
        self.settings.setValue("provider", model.provider)
        self.settings.setValue(f"models/{model.provider}", model.name)
        if model.provider == "custom":
            self.settings.setValue("custom_url", model.base_url)
        self.settings.sync()
        self.model = model
        self.load_model()
        if self.api_key and self.chat_status.get(self.session) == "Open Model settings to add an API key for chat.":
            self.chat_status.pop(self.session)
            self.render_chat()

    def load_model(self):
        entry = self.model.credential
        self.api_key = self.session_keys.get(entry)
        self.credential_error = False
        if self.credentials is not None and self.model.service.variable:
            try:
                self.api_key = self.credentials.get_password(*entry)
            except CREDENTIAL_ERRORS:
                self.credential_error = True
        self.api_key = self.api_key or self.model.environment_key()
        self.show_model()

    def show_model(self):
        notice = self.model.base_url
        if self.credential_error:
            notice += " · " + self.t("Windows Credential Manager is unavailable.")
        self.model_button.setText(self.t("Model · {provider}").format(provider=self.model.service.label))
        self.model_button.setToolTip(self.t("Change provider, model or API key"))
        self.key_status.setText(self.model.name if self.api_key else self.t("Add API key"))
        self.key_status.setToolTip(escape(self.key_status.text() + "\n" + notice))

    @property
    def draft_context(self):
        return self.session, self.workspace

    def change_workspace(self):
        if self.worker is not None:
            return
        selected = QFileDialog.getExistingDirectory(self, self.t("Choose a Shell Agent workspace"), str(self.workspace))
        if not selected:
            return
        workspace = Path(selected).resolve()
        if workspace == self.workspace:
            return
        self.chat_task_turns.clear()
        self.chat_previews.clear()
        self.switch_session(self.session, workspace=workspace)
        self.statusBar().clearMessage()
        self.refresh()
        self.check_isolation()

    def show_isolation(self):
        if self.isolation_error is None:
            text = self.t("Checking OS isolation…")
        elif self.isolation_error:
            detail = self.t(self.isolation_error)
            if self.isolation_error.startswith("Bubblewrap capability check failed."):
                detail = self.t("Bubblewrap cannot create an isolated environment here.")
            text = self.t("OS isolation unavailable.") + " " + detail
        else:
            text = self.t("OS isolation available")
        self.isolation_status.setText(text)
        tooltip = text
        if self.isolation_error and self.isolation_error not in text:
            tooltip += "\n" + self.isolation_error
        self.isolation_status.setToolTip(escape(tooltip))

    def check_isolation(self):
        self.probe_button.setEnabled(False)
        self.isolation_error = None
        self.show_isolation()
        self.isolation_probe += 1
        Thread(target=self.probe_isolation, args=(self.workspace, self.isolation_probe), daemon=True).start()

    def probe_isolation(self, workspace, probe):
        try:
            sandbox_backend().prepare(workspace)
        except IsolationUnavailable as error:
            status = str(error)
        else:
            status = ""
        self.events.put(("isolation", (probe, status)))

    def build_theme_picker(self):
        picker = QFrame()
        picker.setObjectName("themePicker")
        layout = QHBoxLayout(picker)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        group = QButtonGroup(picker)
        self.theme_buttons = {}
        for name in THEMES:
            choice = button(name.title(), partial(self.change_theme, name))
            choice.setObjectName("themeChoice")
            choice.setCheckable(True)
            choice.setAccessibleName(f"{name.title()} theme")
            group.addButton(choice)
            self.theme_buttons[name] = choice
            layout.addWidget(choice)
        return picker

    def apply_theme(self, name):
        self.colors = THEMES[name]
        palette = widget_palette(self.colors)
        self.setPalette(palette)
        self.setStyleSheet(STYLE.substitute(self.colors))
        for control in self.findChildren(QCheckBox):
            control.setPalette(palette)
        self.theme_buttons[name].setChecked(True)

    def change_theme(self, name):
        self.apply_theme(name)
        self.settings.setValue("theme", name)
        self.settings.sync()
        self.rendered_review = None
        self.render_chat()
        self.render_run()

    def build_chat(self):
        layout = page(self.tabs, "Chat")
        self.chat_output = QTextBrowser()
        self.chat_output.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.chat_output.setOpenLinks(False)
        self.chat_output.anchorClicked.connect(self.open_chat_link)
        layout.addWidget(self.chat_output, 1)
        self.review_plan_button = button("Review plan", self.review_chat_plan, primary=True)
        plan_row = QHBoxLayout()
        plan_row.addWidget(self.review_plan_button)
        self.plan_hint = label("See the first step. Nothing runs until you approve it.", "muted")
        plan_row.addWidget(self.plan_hint, 1)
        layout.addLayout(plan_row)
        self.chat_notice = label("", "muted")
        layout.addWidget(self.chat_notice)
        controls = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("Ask a question or request a local task")
        self.question.returnPressed.connect(self.send_chat)
        self.send_button = button("Send", self.send_chat, primary=True)
        controls.addWidget(self.question, 1)
        controls.addWidget(self.send_button)
        layout.addLayout(controls)
        self.chat_permissions = permission_choices(layout)
        self.chat_actions = QWidget()
        actions = QHBoxLayout(self.chat_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.copy_chat_button = button("Copy", self.copy_preview)
        self.edit_chat_button = button("Edit", self.edit_preview)
        self.review_chat_button = button("Review latest command", self.review_chat)
        actions.addWidget(self.copy_chat_button)
        actions.addWidget(self.edit_chat_button)
        actions.addStretch()
        actions.addWidget(self.review_chat_button)
        layout.addWidget(self.chat_actions)

    def build_task(self):
        layout = page(self.tabs, "Task review", scrollable=True)
        self.task_tab = self.tabs.count() - 1
        self.tabs.setTabVisible(self.task_tab, False)
        layout.addWidget(label("Describe a task", "heading"))
        self.request = QPlainTextEdit()
        self.request.setPlaceholderText("For example, show the Git version and then check the repository status.")
        layout.addWidget(self.request, 1)
        self.stepwise = QCheckBox("Plan and review one step at a time")
        self.stepwise.setChecked(True)
        layout.addWidget(self.stepwise)
        self.task_permissions = permission_choices(layout)
        evidence = QFormLayout()
        self.expected_output = QLineEdit()
        self.expected_report = QLineEdit()
        self.expected_report.setPlaceholderText("report.json")
        evidence.addRow("Expected output", self.expected_output)
        evidence.addRow("Expected report", self.expected_report)
        layout.addLayout(evidence)
        self.stepwise.toggled.connect(self.expected_output.setEnabled)
        self.stepwise.toggled.connect(self.expected_report.setEnabled)
        self.task_button = button("Plan task", self.submit_task, primary=True)
        layout.addWidget(self.task_button, alignment=Qt.AlignmentFlag.AlignRight)

    def build_command(self):
        layout = page(self.tabs, "Commands", scrollable=True)
        layout.addWidget(label("Review a command", "heading"))
        fields = QFormLayout()
        self.command_line = QLineEdit(DRAFT_DEFAULTS["command_line"])
        self.command_line.setPlaceholderText("Enter a command")
        self.command_line.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.command_line.returnPressed.connect(self.submit_command)
        fields.addRow("Command", self.command_line)
        self.command_output = QLineEdit()
        self.command_output.setPlaceholderText("Optional new .txt, .md, .json, .csv or .log file")
        fields.addRow("Sandbox output", self.command_output)
        layout.addLayout(fields)
        self.guest_output_hint = label("", "muted")
        layout.addWidget(self.guest_output_hint)
        self.command_output.textChanged.connect(self.show_guest_output_path)
        self.show_guest_output_path(self.command_output.text())
        shell = "PowerShell" if os.name == "nt" else "Bash"
        self.command_shell = QCheckBox(f"Run this line through {shell}")
        self.command_shell.toggled.connect(self.edited)
        layout.addWidget(self.command_shell)
        layout.addWidget(label(f"Quote paths with spaces. Select {shell} for built-ins, pipes and redirects.", "muted"))
        self.command_permissions = permission_choices(layout)
        self.command_permissions.idToggled.connect(lambda _mode, checked: checked and self.edited())
        self.command_permissions.idToggled.connect(
            lambda _mode, checked: checked and self.show_guest_output_path(self.command_output.text()))
        self.command_line.textChanged.connect(self.edited)
        self.command_output.textChanged.connect(self.edited)
        layout.addStretch()
        self.submit_button = button("Review command", self.submit_command, primary=True)
        layout.addWidget(self.submit_button, alignment=Qt.AlignmentFlag.AlignRight)

    def show_guest_output_path(self, value):
        if hasattr(self, "command_permissions"):
            mode = self.command_permissions.checkedId()
            self.command_output.setEnabled(mode not in (PermissionMode.WORKSPACE, PermissionMode.HOST))
            if mode == PermissionMode.WORKSPACE or (mode == PermissionMode.DEFAULT and not value.strip()):
                self.guest_output_hint.setText(self.t("Use relative paths. Review the changes before applying them."))
                return
            if mode == PermissionMode.HOST:
                self.guest_output_hint.setText(self.t("Approved commands change real files immediately."))
                return
        filename = value.strip()
        directory = sandbox_backend().guest_export
        path = directory / filename if export_filename_valid(filename) else directory
        self.guest_output_hint.setText(self.t("Write the output in {path}. Publishing requires a second approval.").format(path=path))

    def build_review(self):
        panel = QFrame()
        panel.setObjectName("runPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        history_header = QHBoxLayout()
        self.history_label = label("Run history", "heading")
        history_header.addWidget(self.history_label)
        history_header.addStretch()
        self.remove_run_button = button("Remove run", self.remove_run)
        self.remove_run_button.setEnabled(False)
        history_header.addWidget(self.remove_run_button)
        layout.addLayout(history_header)
        self.timeline = QTreeWidget()
        self.timeline.setHeaderLabels(["Run", "Status"])
        self.timeline.setIndentation(14)
        self.timeline.header().setStretchLastSection(False)
        self.timeline.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.timeline.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.timeline.currentItemChanged.connect(self.render_run)
        layout.addWidget(self.timeline)

        review_header = QHBoxLayout()
        self.review_title = label("Review & output", "heading")
        review_header.addWidget(self.review_title, 1)
        self.copy_review_button = button("Copy", self.copy_review)
        self.copy_review_button.setToolTip("Copy the full launch command with the resolved program path")
        review_header.addWidget(self.copy_review_button)
        self.edit_review_button = button("Edit", self.edit_review)
        review_header.addWidget(self.edit_review_button)
        layout.addLayout(review_header)
        self.review_context = HeaderLabel("muted")
        self.review_context.hide()
        layout.addWidget(self.review_context)
        self.review_guide = QTextBrowser()
        self.review_guide.setObjectName("guide")
        layout.addWidget(self.review_guide, 1)
        self.clarification_panel = QWidget()
        clarification = QVBoxLayout(self.clarification_panel)
        clarification.setContentsMargins(0, 0, 0, 0)
        self.clarification_question = label("", "reviewPermissions")
        clarification.addWidget(self.clarification_question)
        answer_row = QHBoxLayout()
        self.clarification_answer = QLineEdit()
        self.clarification_answer.setAccessibleName("Clarification answer")
        self.clarification_answer.setPlaceholderText("Answer the question to continue")
        self.clarification_answer.returnPressed.connect(self.submit_clarification)
        self.continue_task = button("Continue task", self.submit_clarification, primary=True)
        self.continue_task.setEnabled(False)
        self.clarification_answer.textChanged.connect(lambda text: self.continue_task.setEnabled(bool(text.strip())))
        answer_row.addWidget(self.clarification_answer, 1)
        answer_row.addWidget(self.continue_task)
        clarification.addLayout(answer_row)
        self.clarification_panel.hide()
        layout.addWidget(self.clarification_panel)
        self.run_failure = label("", "runFailure")
        self.run_failure.hide()
        layout.addWidget(self.run_failure)
        self.review_pending_button = button("Review pending step", self.focus_pending_review, primary=True)
        self.review_pending_button.hide()
        layout.addWidget(self.review_pending_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.review_permissions = label("", "reviewPermissions")
        self.review_permissions.hide()
        layout.addWidget(self.review_permissions)
        self.review_preview = QTextBrowser()
        self.review_preview.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.review_preview.setOpenLinks(False)
        self.review_preview.hide()
        layout.addWidget(self.review_preview, 1)
        self.host_review = button("Review on host", lambda: self.decide(True))
        self.host_review.hide()
        layout.addWidget(self.host_review, alignment=Qt.AlignmentFlag.AlignLeft)
        self.rendered_review = None
        self.raw_output_button = button("Show raw output", self.render_run)
        self.raw_output_button.setCheckable(True)
        self.raw_output_button.hide()
        layout.addWidget(self.raw_output_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.file_results_view = QTextBrowser()
        self.file_results_view.setOpenLinks(False)
        self.file_results_view.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.file_results_view.setAccessibleName("File results")
        self.file_results_view.hide()
        layout.addWidget(self.file_results_view, 1)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText("Waiting for output…")
        self.output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(self.output, 1)
        action = QHBoxLayout()
        self.cancel_button = button("Cancel run", self.cancel_or_return)
        self.decline = button("Decline", lambda: self.decide(False))
        self.approve = button("Approve once", lambda: self.decide(True), primary=True)
        self.approve.setToolTip("Approve only the step shown here. Later steps need their own approval.")
        action.addWidget(self.cancel_button)
        action.addStretch()
        action.addWidget(self.decline)
        action.addWidget(self.approve)
        layout.addLayout(action)
        return panel

    def focus_pending_review(self):
        if self.pending is not None and self.pending_review_item is not None:
            self.timeline.setCurrentItem(self.pending_review_item)

    def remove_run(self):
        item = self.timeline.currentItem()
        if item is None:
            return
        item = item.parent() or item
        run = item.data(0, Qt.ItemDataRole.UserRole + 2)
        if run["live"]:
            return
        choice = QMessageBox.question(
            self, self.t("Remove run"), self.t("Remove this run and any of its steps from desktop history?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            self.state.remove_desktop_run(self.session, run["id"])
        except ValueError as error:
            self.statusBar().showMessage(self.t(str(error)))
            return
        self.forget_result(run)
        for index in range(item.childCount()):
            self.forget_result(item.child(index).data(0, Qt.ItemDataRole.UserRole + 2))
        self.refresh()

    def forget_result(self, run):
        for cache in (self.live, self.stream_previews, self.step_summaries, self.result_turns,
                      self.file_results, self.run_summaries):
            cache.pop(run["id"], None)

    def reload_sessions(self):
        self.session_list.blockSignals(True)
        self.session_list.clear()
        for session in self.state.sessions(untitled=self.t("New session")):
            item = QListWidgetItem(session["title"])
            item.setToolTip(escape(item.text()))
            item.setData(Qt.ItemDataRole.UserRole, session["id"])
            self.session_list.addItem(item)
            if session["id"] == self.session:
                self.session_list.setCurrentItem(item)
        self.session_list.blockSignals(False)
        self.rename_session_action.setEnabled(self.session is not None)

    def select_session(self, item, _previous=None):
        if item is not None:
            self.switch_session(self.state.manage("use", item.data(Qt.ItemDataRole.UserRole)))
            self.refresh()

    def switch_session(self, sid, *, save_previous=True, workspace=None):
        workspace = self.workspace if workspace is None else workspace
        context = (sid, workspace)
        if context == self.draft_context:
            return
        previous = {}
        draft = self.input_drafts.get(context, DRAFT_DEFAULTS)
        for name in DRAFT_DEFAULTS:
            widget = getattr(self, name)
            with QSignalBlocker(widget):
                if isinstance(widget, QButtonGroup):
                    previous[name] = widget.checkedId()
                    widget.button(draft[name]).setChecked(True)
                elif isinstance(widget, QCheckBox):
                    previous[name] = widget.isChecked()
                    widget.setChecked(draft[name])
                elif isinstance(widget, QPlainTextEdit):
                    previous[name] = widget.toPlainText()
                    widget.setPlainText(draft[name])
                else:
                    previous[name] = widget.text()
                    widget.setText(draft[name])
        if save_previous:
            self.input_drafts[self.draft_context] = previous
        self.session = sid
        self.workspace = workspace
        self.workspace_label.setText(f"{platform.system()}  ·  {workspace}")
        self.workspace_label.setToolTip(str(workspace))
        self.show_guest_output_path(self.command_output.text())

    def ensure_session(self):
        if self.session is None:
            self.session = self.state.manage("new")
            self.reload_sessions()

    def new_session(self):
        self.switch_session(self.state.manage("new"))
        self.reload_sessions()
        self.refresh()
        self.tabs.setCurrentIndex(0)
        self.question.setFocus()

    def rename_session(self):
        sid = self.session
        item = self.session_list.currentItem()
        if item is None:
            return
        title, accepted = QInputDialog.getText(self, self.t("Rename session"), self.t("Session title"), text=item.text())
        if not accepted:
            return
        try:
            self.state.rename_session(sid, title)
        except ValueError as error:
            self.statusBar().showMessage(self.t(str(error)))
            return
        self.statusBar().clearMessage()
        self.reload_sessions()
        self.refresh(chat=False)

    def forget_session(self, action):
        sid = self.session
        if sid is None:
            self.statusBar().showMessage(self.t("No active session."))
            return
        if self.worker is not None and sid == self.job_session:
            self.statusBar().showMessage(self.t("Finish or cancel the active run first."))
            return
        session = self.session_list.currentItem()
        question = 'Clear history for "{title}"?' if action == "clear" else 'Delete "{title}"?'
        choice = QMessageBox.question(self, self.t("Confirm session change"),
                                      self.t(question).format(title=session.text()),
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            next_session = self.state.manage(action, sid)
        except ValueError as error:
            self.statusBar().showMessage(self.t(str(error)))
            return
        self.chat_previews.pop(sid, None)
        self.chat_task_turns.pop(sid, None)
        self.task_sessions = {context for context in self.task_sessions if context[0] != sid}
        self.chat_status.pop(sid, None)
        self.chat_drafts.pop(sid, None)
        if action == "delete":
            self.input_drafts = {context: draft for context, draft in self.input_drafts.items() if context[0] != sid}
        self.switch_session(next_session, save_previous=action != "delete")
        for run in self.state.history(sid):
            self.forget_result(run)
        self.reload_sessions()
        self.refresh()

    def submit_command(self):
        if self.worker is not None:
            return
        try:
            parse = shell_command if self.command_shell.isChecked() else parse_command_line
            argv = parse(self.command_line.text())
        except ValueError as error:
            self.statusBar().showMessage(self.t(str(error)))
            return
        export_name = self.command_output.text().strip() or None
        mode = self.command_permissions.checkedId()
        if mode in (PermissionMode.WORKSPACE, PermissionMode.HOST):
            export_name = None
        self.start_command(argv, host=mode == PermissionMode.HOST, kind="direct",
                           workspace_write=mode == PermissionMode.WORKSPACE,
                           require_isolation=mode == PermissionMode.ISOLATED, export_name=export_name)

    def start_command(self, argv, *, host, kind, require_isolation=False, target_scope=None, export_name=None,
                      workspace_write=False):
        def work(run, confirm, show, write, sandbox):
            code = run_command(run, argv, confirm, show, write, host=host, cancelled=self.cancelled.is_set,
                               sandbox=sandbox, require_isolation=require_isolation, target_scope=target_scope,
                               export_name=export_name, workspace_write=workspace_write, editable=kind == "preview",
                               offer_host=True)
            if export_name and code == 0:
                self.events.put(("step_summary", (run.id, ("Saved {name}", {"name": export_name}))))

        self.start_job(kind, work, summary=display_command(argv))

    def submit_task(self, *, planner_context=None):
        if self.worker is not None:
            return
        request = self.request.toPlainText().strip()
        if not request:
            self.statusBar().showMessage(self.t("Enter a task to plan."))
            return
        stepwise = self.stepwise.isChecked()
        output = (self.expected_output.text().strip() or None) if stepwise else None
        report = (self.expected_report.text().strip() or None) if stepwise else None
        if report is not None and not report_filename_valid(report):
            self.statusBar().showMessage(self.t("Enter a new workspace .json filename for the expected report."))
            return
        key = self.api_key
        if not key:
            self.statusBar().showMessage(self.t("Open Model settings to add an API key for task planning."))
            return
        mode = self.task_permissions.checkedId()
        options = dict(api_key=key, stepwise=stepwise, expected_output=output, expected_report=report, offer_host=True,
                       planner_context=planner_context, workspace_write=mode == PermissionMode.WORKSPACE,
                       host=mode == PermissionMode.HOST, cancelled=self.cancelled.is_set, editable=True)
        self.ensure_session()
        self.task_sessions.add(self.draft_context)
        self.tabs.setTabVisible(self.task_tab, True)
        self.tabs.setCurrentIndex(self.task_tab)
        self.start_job("task", partial(natural_task, request=request, model=self.model, **options),
                       summary=request, require_isolation=mode == PermissionMode.ISOLATED)

    def send_chat(self):
        from .chat import requests_exact_preview

        question = self.question.text().strip()
        if not question or self.worker is not None:
            return
        key = self.api_key
        followup = requests_exact_preview(question)
        preview = self.chat_previews.get(self.session) if followup else None
        prior_goal = None
        if followup and self.session in self.chat_task_turns:
            history = self.state.chat_turns(self.session)
            if history and history[0]["run_id"] == self.chat_task_turns[self.session]:
                prior_goal = json.loads(history[0]["answer"])["task_request"]
        if not key and not followup:
            self.chat_status[self.session] = "Open Model settings to add an API key for chat."
            self.render_chat()
            return
        self.ensure_session()
        if preview is None:
            self.chat_previews.pop(self.session, None)
        self.chat_task_turns.pop(self.session, None)
        self.question.clear()
        self.chat_status.pop(self.session, None)
        self.chat_drafts[self.session] = ChatDraft(question, self.state.chat_turns(self.session))
        self.start_job("chat", partial(self.ask, question=question, key=key, model=self.model, followup=followup,
                                       prior_goal=format_command(preview.command) if preview else prior_goal,
                                       host=self.chat_permissions.checkedId() == PermissionMode.HOST,
                                       workspace_write=self.chat_permissions.checkedId() == PermissionMode.WORKSPACE,
                                       require_isolation=self.chat_permissions.checkedId() == PermissionMode.ISOLATED),
                       summary=question)
        self.chat_output.moveCursor(QTextCursor.MoveOperation.End)

    def ask(self, run, *, question, key, model, followup=False, prior_goal=None, host=False, require_isolation=False,
            workspace_write=False):
        from openai import OpenAIError

        from .chat import ChatReply, ask, chat_client

        response = None
        try:
            if followup:
                chinese = any("\u4e00" <= c <= "\u9fff" for c in question)
                if prior_goal:
                    explanation = "请先审查待执行的操作。" if chinese else "Review the pending operation to continue."
                else:
                    explanation = ("请告诉我要执行哪条命令。" if chinese else "Which command would you like to run?")
                response = ChatReply(command=None, explanation=explanation, task_request=prior_goal)
                run.state.save_chat_turn(run.session, question, response.model_dump_json(), run_id=run.id)
                notes = []
            else:
                with chat_client(key, model) as client:
                    response, notes = ask(
                        run.state, run.session, client, question, workspace=run.workspace, run_id=run.id,
                        model=model, offer_tasks=True, host=host, require_isolation=require_isolation,
                        workspace_write=workspace_write,
                        on_text=lambda text: self.events.put(("chat_delta", (run.session, text))),
                    )
        except (OpenAIError, ValueError) as error:
            run.transition("planning", "failed", "chat_failed", done=True)
            notice = provider_error("Chat", error)
        else:
            run.transition("planning", "completed", "chat_closed", done=True)
            notice = "\n".join(f"Retrieved: {note['title']} ({note['source']})" for note in notes)
        self.events.put(("chat", (run.session, run.id, response, notice)))

    def review_chat_plan(self):
        if self.worker is not None:
            return
        turn_id = self.chat_task_turns.get(self.session)
        if turn_id is None:
            return
        history = self.state.chat_turns(self.session)
        if not history or history[0]["run_id"] != turn_id:
            self.chat_task_turns.pop(self.session)
            self.render_chat()
            return
        if self.session in self.chat_previews:
            self.chat_task_turns.pop(self.session)
            self.review_chat()
            return
        if not self.api_key:
            self.statusBar().showMessage(self.t("Open Model settings to add an API key for task planning."))
            return
        current = history[0]
        goal = json.loads(current["answer"])["task_request"].strip()
        request = current["question"]
        self.chat_task_turns.pop(self.session)
        self.request.setPlainText(request)
        self.stepwise.setChecked(True)
        self.expected_output.clear()
        self.expected_report.clear()
        self.task_permissions.button(self.chat_permissions.checkedId()).setChecked(True)
        self.submit_task(planner_context=goal if goal != request else None)

    def copy_preview(self):
        command = self.chat_previews[self.session].command
        QApplication.clipboard().setText(format_command(command))
        self.statusBar().showMessage(self.t("Command copied."), 3000)

    def copy_review(self):
        spec = json.loads(self.pending[1])
        QApplication.clipboard().setText(format_command([spec["executable"], *spec["arguments"]]))
        self.statusBar().showMessage(self.t("Launch command copied."), 3000)

    def edit_preview(self):
        proposal = self.chat_previews[self.session]
        dialog = CommandEditor(self, proposal.command)
        if dialog.exec():
            self.chat_previews[self.session] = proposal.model_copy(update={"command": dialog.edit.argv})
            self.review_chat()
        dialog.deleteLater()

    def edit_review(self):
        dialog = CommandEditor(self, self.review_arguments)
        if dialog.exec():
            self.decide(dialog.edit)
        dialog.deleteLater()

    def review_chat(self):
        if self.worker is None and self.session in self.chat_previews:
            proposal = self.chat_previews.pop(self.session)
            mode = self.chat_permissions.checkedId()
            self.start_command(proposal.command, host=mode == PermissionMode.HOST, kind="preview",
                               workspace_write=mode == PermissionMode.WORKSPACE,
                               require_isolation=mode == PermissionMode.ISOLATED, target_scope=proposal.target_scope,
                               export_name=proposal.sandbox_output)

    def start_job(self, kind, work, *, summary, require_isolation=False):
        self.ensure_session()
        self.cancelled.clear()
        self.command_approved = False
        self.job_kind = kind
        self.job_session = self.session
        self.submitted_tab = self.tabs.currentIndex()
        if kind != "chat":
            turns = self.state.chat_turns(self.session)
            self.origin_turn = turns[0]["run_id"] if turns else None
        self.run_id = None
        self.statusBar().clearMessage()
        self.worker = Thread(target=self.run_work,
                             args=(self.session, self.workspace, kind, work, summary, require_isolation))
        self.worker.start()
        self.refresh()

    def run_work(self, session, workspace, kind, work, summary, require_isolation):
        preview = None

        def show(message):
            nonlocal preview
            if isinstance(message, ReviewPreview):
                preview = message
            else:
                self.events.put(("output", message))

        def confirm(prompt, *, command=None, host_request=False):
            if self.cancelled.is_set():
                return None
            self.events.put(("review", (prompt.removesuffix(" [y/N] "), preview, command)))
            return self.answer.get()

        def clarify(question):
            if self.cancelled.is_set():
                return None
            response = Queue()
            self.events.put(("clarification", (run.id, question, response)))
            return response.get()

        def write_step(step_id, stdout, stderr):
            self.events.put(("streams", (step_id, stdout, stderr)))

        def file_result(step_id, action, output):
            self.events.put(("file_result", (run.id, step_id, action, output)))

        def step_result(step_id, result):
            summary = step_summary(result)
            if summary:
                self.events.put(("step_summary", (step_id, summary)))

        state = State()
        try:
            run_kind = "command" if kind in ("direct", "preview") else kind
            run = state.start(workspace, session_id=session, kind=run_kind)
            self.events.put(("started", (run.id, summary)))
            if kind == "chat":
                work(run)
            else:
                sandbox = prepare_isolation(run, show) if require_isolation else None
                if not require_isolation or sandbox is not None:
                    options = ({"clarify": clarify, "on_file_result": file_result, "write_step": write_step,
                                "on_step_result": step_result}
                               if kind == "task" else {})
                    work(run, confirm=confirm, show=show, write=partial(write_step, run.id), sandbox=sandbox, **options)
        finally:
            state.db.close()
            self.events.put(("done", None))

    def edited(self):
        if (self.job_kind == "direct" and self.worker is not None and not self.command_approved
                and self.job_session == self.session):
            self.submitted_tab = None
            self.statusBar().showMessage(self.t("Command changed. Review the new command to execute it."))
            self.cancel()

    def decide(self, answer):
        if self.pending is None:
            return
        if answer is not None and self.session != self.job_session:
            return
        parent = self.pending_review_item.parent() if self.pending_review_item is not None else None
        if parent is not None:
            phase = parent.data(0, Qt.ItemDataRole.UserRole + 2)["phase"]
            parent.setText(1, self.t(phase.replace("_", " ").title()))
        self.command_approved = answer is True and self.approve.isEnabled()
        self.pending = None
        self.review_arguments = None
        self.pending_review_item = None
        self.answer.put(answer)
        item = self.timeline.currentItem()
        if answer is not None and item is not None and item.parent() is not None:
            self.timeline.setCurrentItem(item.parent())
        self.render_run()

    def submit_clarification(self):
        pending = self.pending_clarification
        answer = self.clarification_answer.text().strip()
        if (pending is not None and pending[0] == self.run_id and self.session == self.job_session
                and not self.clarification_panel.isHidden() and answer):
            self.finish_clarification(answer)

    def finish_clarification(self, answer):
        if self.pending_clarification is not None:
            _, _, response = self.pending_clarification
            self.pending_clarification = None
            self.clarification_answer.clear()
            self.render_run()
            response.put(answer)

    def cancel_or_return(self):
        if self.session != self.job_session:
            self.switch_session(self.state.manage("use", self.job_session))
            self.reload_sessions()
            self.refresh(focus_run=True)
            return
        self.cancel()

    def cancel(self):
        self.cancelled.set()
        self.decide(None)
        self.finish_clarification(None)
        self.cancel_button.setEnabled(False)

    def poll(self):
        changed = False
        changed_chat = False
        focus_clarification = False
        try:
            while True:
                event, value = self.events.get_nowait()
                if event == "isolation":
                    probe, status = value
                    if probe == self.isolation_probe:
                        self.isolation_error = status
                        self.show_isolation()
                        self.probe_button.setEnabled(True)
                    continue
                if event == "chat_delta":
                    session, text = value
                    self.chat_drafts[session].answer = text
                    changed_chat |= session == self.session
                    continue
                changed = True
                if event == "started":
                    self.run_id, summary = value
                    self.live[self.run_id] = []
                    self.run_summaries[self.run_id] = summary
                elif event == "output":
                    self.live[self.run_id].append(value)
                elif event == "streams":
                    step_id, stdout, stderr = value
                    self.stream_previews[step_id] = excerpt(decode_output(stdout)), excerpt(decode_output(stderr))
                    self.live[self.run_id].append((stdout, stderr))
                    if step_id != self.run_id:
                        self.live[step_id] = [(stdout, stderr)]
                elif event == "file_result":
                    root_id, step_id, action, output = value
                    self.file_results.setdefault(root_id, {})[step_id] = action, json.loads(output), output
                elif event == "step_summary":
                    step_id, summary = value
                    self.step_summaries.setdefault(step_id, []).append(summary)
                elif event == "review":
                    self.pending = value[:2]
                    self.review_arguments = value[2]
                    if self.cancelled.is_set():
                        self.decide(None)
                elif event == "clarification":
                    self.pending_clarification = value
                    if self.cancelled.is_set():
                        self.finish_clarification(None)
                    else:
                        focus_clarification = True
                elif event == "chat":
                    session, turn_id, response, notice = value
                    self.chat_status[session] = notice
                    if response is not None:
                        self.chat_drafts.pop(session)
                        if response.title:
                            self.reload_sessions()
                        if response.command:
                            self.chat_previews[session] = response
                        if response.task_request:
                            self.chat_task_turns[session] = turn_id
                    changed_chat |= session == self.session
                else:
                    self.worker.join()
                    if self.job_kind != "chat" and self.run_id:
                        self.result_turns[self.run_id] = self.origin_turn
                        if self.job_session == self.session:
                            changed_chat = True
                            if self.tabs.currentIndex() == self.submitted_tab:
                                self.tabs.setCurrentIndex(0)
                            self.chat_output.moveCursor(QTextCursor.MoveOperation.End)
                    self.worker = None
                    self.job_kind = None
        except Empty:
            pass
        if changed:
            self.refresh(chat=changed_chat, focus_run=True)
            if focus_clarification and self.clarification_panel.isVisible():
                self.clarification_answer.setFocus()
        elif changed_chat:
            self.render_chat()
        elif self.worker is not None and self.run_id is not None and self.job_session == self.session:
            now = monotonic()
            if now >= self.next_phase_check:
                self.next_phase_check = now + 0.25
                if self.state.run_phases(self.run_id) != self.active_run_phases:
                    self.refresh(chat=False)

    def refresh(self, *, chat=True, focus_run=False):
        task_page_visible = self.draft_context in self.task_sessions
        if not task_page_visible and self.tabs.currentIndex() == self.task_tab:
            self.tabs.setCurrentIndex(0)
        self.tabs.setTabVisible(self.task_tab, task_page_visible)
        selected = self.timeline.currentItem()
        selected_id = selected.data(0, Qt.ItemDataRole.UserRole) if selected else None
        self.timeline.blockSignals(True)
        self.timeline.clear()
        history = self.state.history(self.session, include_removed=False)
        for widget in (self.history_label, self.remove_run_button, self.timeline):
            widget.setVisible(bool(history))
        self.active_run_phases = {run["id"]: run["phase"] for run in history if run["task_id"] == self.run_id}
        chat_entries = {entry["run_id"]: entry for entry in self.state.chat_run_entries(self.session)}
        labels = {run["id"]: run_operations(run, self.t) for run in history}
        step_labels = {}
        approval_id = None
        for run in history:
            if run["id"] != run["task_id"]:
                step_labels.setdefault(run["task_id"], []).extend(labels[run["id"]])
            if run["task_id"] == self.run_id and run["phase"] == "approval":
                approval_id = run["id"]
        active_step_status = next(
            (phase.title() for run_id, phase in self.active_run_phases.items()
             if run_id != self.run_id and phase in {"running", "cancelling"}),
            None,
        )
        if self.pending is not None and approval_id is not None and approval_id != self.run_id:
            active_step_status = "Awaiting Approval"
        if self.pending is not None and approval_id and self.review_arguments and self.job_kind != "task":
            self.run_summaries[approval_id] = display_command(self.review_arguments)
        self.run_items = items = {}
        for run in reversed(history):
            if run["id"] != run["task_id"]:
                title = self.t("Step {n}").format(n=run["step"])
                operations = labels[run["id"]]
            else:
                kind = run["kind"] or ("task" if run["id"] in step_labels else "run")
                title = self.t(kind.title())
                operations = list(dict.fromkeys(labels[run["id"]] + step_labels.get(run["id"], [])))
            recorded = ""
            if run["events"]:
                timestamp = datetime.fromisoformat(run["events"][0]["time"]).replace(tzinfo=timezone.utc)
                recorded = timestamp.astimezone().strftime("%Y-%m-%d %H:%M:%S")
            chat_entry = chat_entries.get(run["id"])
            offer = chat_entry is not None and chat_entry["task_offer"]
            if offer:
                title = self.t("Task offer")
            command = self.run_summaries.get(run["id"]) if run["kind"] == "command" else None
            summary = ((chat_entry["question"] if chat_entry else None) or command or " + ".join(operations)
                       or self.run_summaries.get(run["id"]) or recorded or run["id"][:8])
            summary = " ".join(summary.split())
            title += " · " + summary
            status = (active_step_status if active_step_status and run["id"] == self.run_id
                      and run["phase"] == "planning" else run["phase"].replace("_", " ").title())
            if run["phase"] == "approval":
                status = "Awaiting Approval"
            if offer:
                status = ("Ready to review" if self.chat_task_turns.get(self.session) == run["id"]
                          else "Plan offered")
            item = QTreeWidgetItem([title, self.t(status)])
            item.setData(0, Qt.ItemDataRole.UserRole, run["id"])
            item.setData(0, Qt.ItemDataRole.UserRole + 1, run["task_id"])
            item.setData(0, Qt.ItemDataRole.UserRole + 2, run)
            requested = self.run_summaries.get(run["id"])
            lines = [title]
            if requested and requested != summary:
                lines.append(requested)
            lines.extend([run["workspace"], recorded, self.t("Run") + " " + run["id"]])
            tooltip = "<p>" + "<br>".join(escape(line).replace("\n", "<br>") for line in lines if line) + "</p>"
            item.setToolTip(0, tooltip)
            item.setToolTip(1, tooltip)
            items[run["id"]] = item
        for run_id, item in items.items():
            parent_id = item.data(0, Qt.ItemDataRole.UserRole + 1)
            if parent_id != run_id and parent_id in items:
                items[parent_id].addChild(item)
            else:
                self.timeline.addTopLevelItem(item)
        self.pending_review_item = items.get(approval_id) if self.pending is not None else None
        preferred = selected_id
        if focus_run and self.job_session == self.session:
            preferred = self.run_id
        if self.pending_review_item is not None:
            preferred = approval_id
        if items:
            self.timeline.setCurrentItem(items.get(preferred, self.timeline.topLevelItem(0)))
        self.timeline.expandAll()
        row_height = max(self.timeline.sizeHintForRow(0), self.timeline.fontMetrics().height() + 8)
        reviewing = self.pending_review_item is not None
        self.timeline.setHeaderHidden(reviewing)
        header_height = 0 if reviewing else self.timeline.header().sizeHint().height()
        rows = 1 if reviewing else max(1, len(history))
        self.timeline.setMinimumHeight(header_height + row_height + 18)
        self.timeline.setMaximumHeight(min(header_height + rows * row_height + 18, 165))
        if reviewing:
            self.timeline.scrollToItem(self.pending_review_item)
        self.timeline.blockSignals(False)
        session = self.session_list.currentItem()
        self.session_title.setText(session.text() if session else self.t("New session"))
        self.session_title.setToolTip(escape(self.session_title.text()))
        self.render_run()
        self.update_controls()
        if chat:
            self.render_chat()

    def update_controls(self):
        idle = self.worker is None
        self.change_workspace_button.setToolTip(
            self.t("Choose the directory used by new runs." if idle else "Finish or cancel the active run to change the workspace.")
        )
        for widget in (self.change_workspace_button, self.send_button, self.submit_button, self.task_button, self.request,
                       self.task_permissions.parent(), self.stepwise, self.chat_permissions.parent(), self.model_button):
            widget.setEnabled(idle)
        self.expected_output.setEnabled(idle and self.stepwise.isChecked())
        self.expected_report.setEnabled(idle and self.stepwise.isChecked())
        self.review_plan_button.setEnabled(idle)
        has_preview = self.session in self.chat_previews and self.session not in self.chat_task_turns
        self.chat_actions.setVisible(has_preview)
        self.chat_actions.setEnabled(idle)
        self.review_chat_button.setEnabled(idle and has_preview)
        elsewhere = not idle and self.session != self.job_session
        self.cancel_button.setText(self.t("Return to run" if elsewhere else "Cancel run"))
        self.cancel_button.setVisible(not idle and (elsewhere or self.job_kind != "chat"))
        self.cancel_button.setEnabled(not idle and (elsewhere or self.job_kind != "chat") and not self.cancelled.is_set())

    def welcome(self):
        def link(target, text):
            return f'<a style="color:{self.colors["accent"]}" href="{target}">{escape(self.t(text))}</a>'

        examples = "".join(f'<p>{link("example:" + name, text)}</p>' for name, text in EXAMPLES.items())
        return (
            f'<h3>{self.t("What would you like to do?")}</h3>'
            f'<p>{self.t("Your workspace is the starting folder for commands.")} '
            f'{link("setup:workspace", "Choose a different folder")}</p>'
            f'<p><b>{self.t("Try an example")}</b><br>'
            f'{self.t("Select one to fill the input. You decide when to send or review it.")}</p>'
            f'{examples}<p>{link("example:direct", "Try git --version without a model")}</p>'
            f'<p><b>{self.t("What the model receives")}</b> · {link("setup:model", "Choose a model")}<br>'
            + self.t("The selected service may receive your request, recent chat, references, workspace paths and filenames. "
                     "Planning and corrections may also include tool help and excerpts of command output.") + "</p>"
        )

    def open_chat_link(self, url):
        if url.scheme() == "run" and url.path() in self.run_items:
            item = self.run_items[url.path()]
            self.timeline.setCurrentItem(item)
            self.timeline.scrollToItem(item)
            self.timeline.setFocus()
        elif self.worker is not None:
            return
        elif url.toString() == "setup:workspace":
            self.change_workspace()
        elif url.toString() == "setup:model":
            self.configure_model()
        elif url.scheme() == "example":
            direct = url.path() == "direct"
            if not direct and url.path() not in EXAMPLES:
                return
            target = self.command_line if direct else self.question
            if target.text() and (direct or target.text() not in [self.t(example) for example in EXAMPLES.values()]):
                self.statusBar().showMessage(self.t("Clear your draft before selecting an example."), 4000)
                return
            if direct:
                self.tabs.setCurrentIndex(2)
            target.setText("git --version" if direct else self.t(EXAMPLES[url.path()]))
            target.setFocus()

    def result_card(self, item):
        role = Qt.ItemDataRole.UserRole + 2
        run = item.data(0, role)
        steps = [item.child(i).data(0, role) for i in reversed(range(item.childCount()))] or [run]
        outcome = steps[-1] if run["events"][-1]["event"] == "step_stopped" else run
        color, title = result_heading(outcome, self.t)
        parts = []
        failure = failure_summary(outcome, self.t)
        if failure:
            parts.append(failure)
        for step in steps:
            key = step["id"]
            event = step["events"][-1]["event"]
            result = self.file_results.get(run["id"], {}).get(key)
            if result:
                parts.append(file_excerpt(*result[:2], self.t))
                continue
            if step["phase"] == "completed" and key in self.step_summaries:
                for template, values in self.step_summaries[key]:
                    parts.append(excerpt(self.t(template).format(**values)))
                continue
            if event == "workspace_verified":
                parts.append(excerpt("\n".join(change["path"] for change in step["changes"])))
            if key in self.stream_previews:
                stdout, stderr = self.stream_previews[key]
                if step["phase"] == "failed" and step is not outcome:
                    continue
                preview = (stderr or stdout) if step["phase"] == "failed" else (stdout or stderr)
                if preview:
                    parts.append(preview)
                elif event == "exited":
                    parts.append(self.t("No output."))
        detail = "<br>".join(escape(part).replace("\n", "<br>") for part in parts[:4])
        if len(parts) > 4:
            detail += "<br>…"
        colors = self.colors
        return (f'<table width="100%" cellspacing="0" cellpadding="10" bgcolor="{colors[color]}"><tr><td>'
                f'<b style="color:{colors[color + "_text"]}">{escape(title)}</b>'
                f'<br>{escape(excerpt(item.text(0)))}' + ("<br>" + detail if detail else "") +
                f'<br><a style="color:{colors["accent"]}" href="run:{run["id"]}">{self.t("View run details")}</a>'
                '</td></tr></table>')

    def render_chat(self):
        scroll = self.chat_output.verticalScrollBar()
        position = scroll.value()
        follow = self.chat_view_session != self.session or scroll.maximum() - position <= 16
        self.chat_view_session = self.session
        results = {}
        recent = [key for key in self.result_turns if key in self.run_items
                  and not self.run_items[key].data(0, Qt.ItemDataRole.UserRole + 2)["live"]][-12:]
        for key in recent:
            results.setdefault(self.result_turns[key], []).append(self.result_card(self.run_items[key]))
        turns = results.pop(None, [])
        accent = self.colors["accent"]
        draft = self.chat_drafts.get(self.session)
        history = draft.history if draft else self.state.chat_turns(self.session)
        task_turn = self.chat_task_turns.get(self.session)
        offer = bool(history and task_turn and history[0]["run_id"] == task_turn)
        self.review_plan_button.setVisible(offer)
        self.plan_hint.setVisible(offer)
        for turn in reversed(history):
            reply = json.loads(turn["answer"])
            question = escape(turn["question"]).replace("\n", "<br>")
            answer = escape(reply["explanation"]).replace("\n", "<br>")
            turns.append(f'<p style="color:{accent}"><b>{self.t("You")}</b><br>{question}</p>'
                         f'<p><b>Shell Agent</b><br>{answer}</p>')
            command = reply.get("command")
            if command:
                preview = display_command(command) if isinstance(command, list) else command
                turns.append(f'<p style="margin-bottom:2px"><b>{self.t("Command preview")}</b></p>')
                turns.append(command_block(preview, self.colors))
            turns.extend(results.get(turn["run_id"], []))
        if draft:
            question = escape(draft.question).replace("\n", "<br>")
            turns.append(f'<p style="color:{accent}"><b>{self.t("You")}</b><br>{question}</p>')
            answer = escape(draft.answer).replace("\n", "<br>")
            if not answer and not self.chat_status.get(self.session):
                waiting = self.t("Waiting for {name}…").format(name=self.model.service.label)
                answer = f'<span style="color:{self.colors["muted"]}">{escape(waiting)}</span>'
            if answer:
                turns.append(f'<p><b>Shell Agent</b><br>{answer}</p>')
        self.chat_output.setHtml("".join(turns) if turns else self.welcome())
        if not turns:
            scroll.setValue(0)
        elif follow:
            self.chat_output.moveCursor(QTextCursor.MoveOperation.End)
        else:
            scroll.setValue(position)
        notice = self.chat_status.get(self.session, "")
        self.chat_notice.setText(chinese_notice(notice) if self.t is chinese else notice)
        self.chat_notice.setVisible(bool(self.chat_notice.text()))

    def render_run(self, *_args):
        item = self.timeline.currentItem()
        run = item.data(0, Qt.ItemDataRole.UserRole + 2) if item is not None else None
        root = (item.parent() or item).data(0, Qt.ItemDataRole.UserRole + 2) if item is not None else None
        self.remove_run_button.setEnabled(root is not None and not root["live"])
        self.review_guide.setVisible(run is None)
        if run is None:
            steps = (
                ("1. Review the plan", "Ask a question or describe a task in Chat. Review plan shows the first step and its access. Nothing runs yet."),
                ("2. Approve one step", "Check the exact command, folder and file or network access. Approve once applies only to this step. You can decline."),
                ("3. Check the result", "Results appear in Chat. View run details opens the full output here. Saving changes from a private copy requires another approval."),
            )
            self.review_guide.setHtml("".join(
                f'<p style="color:{self.colors["accent"]}"><b>{self.t(name)}</b></p>'
                f'<p>{self.t(note)}</p>' for name, note in steps
            ))
        reviewing_task = (self.pending is not None and self.pending_review_item is not None
                          and self.session == self.job_session and run is not None and run["task_id"] == self.run_id)
        eligible = reviewing_task and item == self.pending_review_item
        self.edit_review_button.setVisible(eligible and self.review_arguments is not None)
        self.review_pending_button.setVisible(reviewing_task and not eligible)
        clarification = self.pending_clarification
        answering_task = (clarification is not None and self.session == self.job_session
                          and run is not None and run["task_id"] == clarification[0])
        self.clarification_panel.setVisible(answering_task)
        if answering_task:
            self.clarification_question.setText(clarification[1])
        outcome = run
        if run and run["events"] and run["events"][-1]["event"] == "step_stopped" and item.childCount():
            outcome = item.child(0).data(0, Qt.ItemDataRole.UserRole + 2)
        failure = failure_summary(outcome, self.t) if outcome is not None else ""
        self.run_failure.setText(failure)
        self.run_failure.setVisible(bool(failure))
        self.review_context.setVisible(item is not None and not eligible)
        if item is None:
            self.review_context.clear()
        else:
            context = item.text(0) if eligible else f"{item.text(0)} · {item.text(1)}"
            if Path(run["workspace"]) != self.workspace:
                context += f"  ·  {self.t('Host workspace')}  ·  {run['workspace']}"
            self.review_context.setText(context)
            self.review_context.setToolTip(item.toolTip(0))
        self.review_permissions.setVisible(eligible)
        self.review_preview.setVisible(eligible)
        spec = json.loads(self.pending[1]) if eligible else {}
        self.copy_review_button.setVisible("executable" in spec)
        if eligible:
            prompt, preview = self.pending
            self.review_title.setText(self.t(prompt))
            if self.rendered_review != preview:
                self.review_permissions.setText(review_permissions(spec, self.t))
                self.review_permissions.setProperty("host", spec.get("policy") == "host")
                self.review_permissions.style().unpolish(self.review_permissions)
                self.review_permissions.style().polish(self.review_permissions)
                self.review_preview.setHtml(review_document(spec, self.colors, self.t))
                self.review_preview.moveCursor(QTextCursor.MoveOperation.Start)
                self.rendered_review = preview
        else:
            title = "Review & output" if run else "Before you run anything"
            if answering_task:
                title = "Clarification needed"
            elif reviewing_task:
                title = "Waiting for step approval"
            elif outcome:
                title = {
                    "cancelled": "Run cancelled", "cancelling": "Stopping the command…",
                    "denied": "Command blocked", "declined": "Review declined",
                    "unsupported": "Operation unavailable", "timed_out": "Time limit reached",
                    "outcome_unknown": "Result unknown", "failed": "What went wrong",
                }.get(outcome["phase"], title)
            self.review_title.setText(self.t(title))
            self.rendered_review = None
        choosing_host = spec.get("decision") == "host_review_required"
        self.host_review.setVisible(choosing_host)
        self.approve.setVisible(eligible and not choosing_host)
        self.decline.setVisible(eligible)
        self.approve.setEnabled(eligible and not choosing_host)
        self.decline.setEnabled(eligible)
        message = ""
        if run is not None:
            for entry in self.live.get(run["id"], ()):
                if isinstance(entry, str):
                    message += (chinese_notice(entry) if self.t is chinese else entry) + "\n"
                else:
                    stdout, stderr = entry
                    message += format_stream("stdout", stdout, translate=self.t)
                    message += format_stream("stderr", stderr, translate=self.t)
            last_event = run["events"][-1] if run["events"] else None
            if (run["id"] != run["task_id"] and last_event
                    and last_event["event"] in {"exited", "timed_out", "cancelled"} and last_event["result"] is not None):
                message += f'{self.t("Exit")} {last_event["result"]}'
            if (last_event and last_event["event"] == "unsupported" and last_event["details"]
                    and json.loads(last_event["details"]).get("reason") == "outside_restricted_scope"):
                self.review_title.setText(self.t("Command blocked"))
                message = (self.t("This command is outside the restricted execution policy.") + "\n\n" +
                           self.t("No approval was requested and no process was started."))
            if not message and run["id"] != run["task_id"]:
                result = self.file_results.get(run["task_id"], {}).get(run["id"])
                if result:
                    message = result[2]
            if not message:
                message = "\n".join(
                    f'{event["time"]}  ' + (f'{self.t("Exit")} {event["result"]}' if event["event"] == "exited"
                                           else self.t(event["event"].replace("_", " "))) for event in run["events"]
                )
            if run.get("changes"):
                message += "\n\n" + "\n".join(
                    f"{self.t(item['status'])} · {self.t(item['action'])} {item['path']}" for item in run["changes"]
                )
        message = message.removesuffix("\n")
        if self.output.toPlainText() != message:
            self.output.setPlainText(message)
            self.output.moveCursor(QTextCursor.MoveOperation.Start if failure else QTextCursor.MoveOperation.End)
        self.render_file_results(run, eligible)

    def render_file_results(self, run, reviewing):
        run_id = run["id"] if run is not None else None
        if run_id != self.result_run_id:
            self.raw_output_button.setChecked(False)
            self.result_run_id = run_id
        results = []
        if run is not None:
            by_step = self.file_results.get(run["task_id"], {})
            if run_id == run["task_id"]:
                results = list(by_step.values())
            elif run_id in by_step:
                results = [by_step[run_id]]
        available = bool(results) and not reviewing
        raw = self.raw_output_button.isChecked()
        self.raw_output_button.setVisible(available)
        self.raw_output_button.setText(self.t("Show file results" if raw else "Show raw output"))
        show_summary = run is not None and run_id == run["task_id"] and run["phase"] == "executed"
        self.output.setVisible(run is not None and not reviewing and (not available or raw or show_summary))
        self.file_results_view.setVisible(available and not raw)
        if available and not raw:
            document = "".join(file_result_document(action, payload, self.colors, self.t) for action, payload, _ in results)
            view = run_id, document
            if view != self.rendered_file_results:
                self.file_results_view.setHtml(document)
                self.rendered_file_results = view

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            self.cancel()
            QTimer.singleShot(80, self.close)
        else:
            QApplication.instance().removeTranslator(self.qt_text)
            super().closeEvent(event)


def main(*, workspace=None, choose_workspace=False):
    if sys.platform.startswith("linux") and not any(
        os.getenv(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")
    ):
        print("Desktop needs a graphical session.", file=sys.stderr)
        return 2
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "shell-agent.png")))
    app.setStyle("Fusion")
    state = State()
    try:
        if workspace is None and choose_workspace:
            settings = QSettings(str(state.folder / "desktop.ini"), QSettings.Format.IniFormat)
            t = chinese if language(settings) == "zh" else str
            title = t("Choose a workspace · the folder where commands start. You can change it later.")
            selected = QFileDialog.getExistingDirectory(None, title, str(Path.home()))
            if not selected:
                return 0
            workspace = Path(selected)
        workspace = (workspace or Path.cwd()).resolve()
        window = Desktop(workspace, state)
        window.show()
        return app.exec()
    finally:
        state.db.close()
