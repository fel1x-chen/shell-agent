import sys

from .command_input import CommandEdit, format_command, parse_command_line


def edit_command(command):
    print("Current command")
    print(format_command(command))
    while True:
        line = input("Replacement command (blank to cancel editing)> ")
        if not line.strip():
            return None
        try:
            return CommandEdit(parse_command_line(line))
        except ValueError as error:
            print(error)


def confirm(prompt, *, command=None):
    try:
        if command is not None:
            print("Enter e to edit this command and review it again.")
        answer = input(prompt).strip().casefold()
        if command is not None and answer in {"e", "edit"}:
            return edit_command(command)
        return answer in {"y", "yes"}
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
    sys.stdout.flush()
    sys.stdout.buffer.write(stdout)
    sys.stderr.buffer.write(stderr)
