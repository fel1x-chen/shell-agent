"""Round-trip literal arguments in desktop and CLI command editors."""

from dataclasses import dataclass
import os
import re
import shlex


@dataclass(frozen=True)
class CommandEdit:
    argv: list[str]


def shell_command(script, *, windows=os.name == "nt"):
    if not script.strip() or "\x00" in script:
        raise ValueError("Enter a nonempty script without null characters.")
    if windows:
        return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]
    return ["bash", "-c", script]


def format_command(arguments, *, windows=os.name == "nt"):
    if not windows:
        return shlex.join(arguments)
    return " ".join(arg if re.fullmatch(r"[A-Za-z0-9_./:\\\\-]+", arg)
                    else "'" + arg.replace("'", "''") + "'" for arg in arguments)


def display_command(arguments):
    """Make non-printing characters visible without changing the launch arguments."""
    command = format_command(arguments)
    return "".join(char if char.isprintable() else char.encode("unicode_escape").decode("ascii")
                   for char in command)


def parse_command_line(text: str, *, windows: bool = os.name == "nt") -> list[str]:
    if "\x00" in text:
        raise ValueError("A command cannot contain a null character.")

    arguments = []
    token = []
    started = False
    quote = None
    escape = "`" if windows else "\\"
    index = 0
    while index < len(text):
        char = text[index]
        index += 1
        if quote is None and char in "\r\n":
            raise ValueError("Keep line breaks inside a quoted script or argument.")
        if char == escape and quote != "'":
            if index == len(text):
                raise ValueError("Finish the escape at the end of the command.")
            following = text[index]
            if quote is None and following in "\r\n":
                raise ValueError("Keep line breaks inside a quoted script or argument.")
            if windows or quote is None or following in {'"', "\\", "$", "`"}:
                token.append(following)
                index += 1
            else:
                token.append(char)
            started = True
        elif quote is not None:
            if char != quote:
                token.append(char)
            elif windows and text[index:index + 1] == quote:
                token.append(quote)
                index += 1
            else:
                quote = None
        elif char in {"'", '"'}:
            quote = char
            started = True
        elif char.isspace():
            if started:
                arguments.append("".join(token))
                token.clear()
                started = False
        elif char in "|&;<>":
            raise ValueError("Quote literal operators or pass your script as an argument to PowerShell or Bash.")
        else:
            token.append(char)
            started = True

    if quote is not None:
        raise ValueError("Close the quoted argument before review.")
    if started:
        arguments.append("".join(token))
    if not arguments or not arguments[0].strip():
        raise ValueError("Enter an executable and any arguments.")
    return arguments
