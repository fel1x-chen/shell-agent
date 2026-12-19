import json
import sys

from .command_input import CommandEdit, display_command, parse_command_line
from .output import format_stream


def command_review(spec):
    def literal(value):
        return json.dumps(value, ensure_ascii=not value.isprintable())

    def path(value):
        return value if value.isprintable() and value == value.strip() else literal(value)

    lines = ["Command to review", display_command([spec["executable"], *spec["arguments"]]), ""]
    if spec.get("decision") == "host_review_required":
        lines.append(spec["reason"])
        lines.append("Selecting host access opens a separate approval for this command only.")
    for key, title in (("cwd", "Working directory"), ("workspace_source", "Host workspace"),
                       ("guest_output", "Guest output"), ("destination", "Publish to")):
        if key in spec:
            lines.append(f"{title}  {path(spec[key])}")
    lines.append(f"Permissions  {spec['policy']}  ·  {spec['effects']}")
    if "correction" in spec:
        fix = spec["correction"]
        lines.append(f"Previous exit {fix['exit_code']}  {literal(fix['stderr'])}")
        lines.append("Previous arguments  " + ", ".join(map(literal, fix["previous_arguments"])))
        lines.append("Proposed fix  " + literal(fix["explanation"]))
    program = "Interpreter" if spec["mode"] == "shell" else "Executable"
    lines.append(f"{program}  {path(spec['executable'])}")
    lines += [f"  Argument {number}  {literal(arg)}" for number, arg in enumerate(spec["arguments"], 1)]
    if spec["targets"] is None:
        lines.append("Targets  Unknown before execution")
    lines.append(f"Output  {spec['output']}")
    return "\n".join(lines)


def edit_command(command):
    print("Current command")
    print(display_command(command))
    while True:
        line = input("Replacement command (blank to cancel editing)> ")
        if not line.strip():
            return None
        try:
            return CommandEdit(parse_command_line(line))
        except ValueError as error:
            print(error)


def confirm(prompt, *, command=None, host_request=False):
    try:
        if host_request:
            print("Host access allows file changes and network access as your account.")
            return input("Type host to review this command with host access, or Enter to stop: ").strip().casefold() == "host"
        if command is not None:
            print("Enter e to edit this command and review it again.")
        while True:
            answer = input(prompt).strip().casefold()
            if command is None or answer not in {"e", "edit"}:
                return answer in {"y", "yes"}
            edit = edit_command(command)
            if edit is not None:
                return edit
            print("Edit cancelled. The current review is unchanged.")
    except (EOFError, KeyboardInterrupt):
        return None


def clarify(question):
    print(question, flush=True)
    try:
        while True:
            answer = input("Answer to continue (/cancel stops the task): ").strip()
            if answer.casefold() == "/cancel":
                return None
            if answer:
                return answer
    except (EOFError, KeyboardInterrupt):
        return None


def write(stdout, stderr):
    for name, stream, data in (("stdout", sys.stdout, stdout), ("stderr", sys.stderr, stderr)):
        stream.flush()
        if stream.isatty():
            stream.write(format_stream(name, data))
        else:
            stream.buffer.write(data)
        stream.flush()
