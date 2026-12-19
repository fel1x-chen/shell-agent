"""Build the exact local Git reads eligible for one-time review."""

import os
import re
import subprocess

from .log_archive import local_file
from .workspace_files import local_directory


READ_OPTIONS = ("--no-optional-locks", "-c", "core.fsmonitor=false")
STATUS = {
    "--short", "-s", "--branch", "-b", "-sb", "-bs", "--porcelain", "--porcelain=v1",
    "--porcelain=v2", "--untracked-files=no", "--untracked-files=normal", "--untracked-files=all",
}
DIFF = {"--cached", "--staged", "--name-only", "--name-status", "--stat", "--shortstat",
        "--numstat", "--summary", "--no-renames", "--no-color", "HEAD"}
FILES = {"--cached", "-c", "--stage", "-s", "--modified", "-m", "--deleted", "-d",
         "--others", "-o", "--exclude-standard", "--full-name", "--unmerged", "-u"}
REVISIONS = {
    ("HEAD",), ("--abbrev-ref", "HEAD"), ("--short", "HEAD"), ("--verify", "HEAD"),
    ("--show-toplevel",), ("--is-inside-work-tree",), ("--is-bare-repository",),
    ("--show-prefix",), ("--git-dir",), ("--symbolic-full-name", "HEAD"),
}


def history_options(command, options):
    limited = command == "show" and ("-s" in options or "--no-patch" in options)
    tokens = iter(options)
    for arg in tokens:
        if arg in {"--oneline", "--pretty=oneline", "--no-decorate", "--no-color", "--no-patch", "-s",
                   "--first-parent", "--no-merges", "HEAD"}:
            continue
        # Only metadata placeholders. Signature placeholders can invoke a verifier.
        if re.fullmatch(r"--(?:format|pretty)=(?:t?format:)?(?:%(?:[hHsnbBpP]|[ac][endirIs])|[ ,.:()_-])+", arg):
            continue
        if limited or command != "log":
            return False
        if arg in {"-n", "--max-count"}:
            count = next(tokens, "")
        elif match := re.fullmatch(r"(?:-n?|--max-count=)([0-9]+)", arg):
            count = match[1]
        else:
            return False
        if not re.fullmatch(r"[1-9][0-9]?|100", count):
            return False
        limited = True
    return limited


def restricted_arguments(args):
    if args == ("--version",):
        return args
    if args == ("branch", "--show-current"):
        return (*READ_OPTIONS, *args)
    if args[:1] == ("rev-parse",):
        if args[1:] in REVISIONS or (args[2:] == ("HEAD",) and
                                    re.fullmatch(r"--short=(?:[4-9]|[1-5][0-9]|6[0-4])", args[1])):
            return (*READ_OPTIONS, *args)
        return None
    literal = args[:1] == ("--literal-pathspecs",)
    if literal:
        args = args[1:]
    if not args:
        return None
    command, options = args[0], args[1:]
    prefix = READ_OPTIONS
    if command == "diff":
        prefix += ("-c", "diff.autoRefreshIndex=false")
    if "--" in options:
        split = options.index("--")
        paths = options[split + 1:]
        if not paths or any(not p.isprintable() or not p or ":" in p or p.startswith(("/", "\\"))
                            or ".." in re.split(r"[/\\]", p) for p in paths):
            return None
        options = options[:split]
        prefix += ("--literal-pathspecs",)
    elif literal:
        return None
    if command == "status" and set(options) <= STATUS:
        return (*prefix, command, "--ignore-submodules=all", *args[1:])
    if command == "diff" and set(options) <= DIFF:
        return (*prefix, command, "--no-ext-diff", "--no-textconv", "--ignore-submodules=all", *args[1:])
    if command == "ls-files" and set(options) <= FILES:
        return (*prefix, *args)
    if command in {"log", "show"} and history_options(command, options):
        return (*prefix, command, "--no-show-signature", "--no-use-mailmap", "--no-ext-diff",
                "--no-textconv", "--no-patch", *args[1:])
    return None


# Inspect key names only. Following includes would itself permit reads outside the workspace.
EXTERNAL_SETTINGS = (
    r"include\.path|includeif\..*\.path|core\.worktree|extensions\.(worktreeconfig|partialclone)|"
    r"remote\..*\.promisor"
)


def local_repository(proposal, env):
    git = proposal.cwd / ".git"
    command = next(arg for arg in proposal.arguments
                   if arg in {"status", "diff", "log", "show", "branch", "ls-files", "rev-parse"})
    # Keep Git's ordinary status error, but never let diff switch to implicit --no-index.
    if not os.path.lexists(git):
        return command == "status"
    for name in ("", "objects", "objects/info", "objects/pack", "refs", "refs/heads", "info"):
        path = git / name
        if os.path.lexists(path) and not local_directory(path.lstat()):
            return False
    for name in ("config", "config.worktree", "index", "HEAD", "packed-refs"):
        path = git / name
        if os.path.lexists(path) and not local_file(path.lstat()):
            return False
    if any(os.path.lexists(git / name) for name in ("commondir", "objects/info/alternates")):
        return False
    blocked = EXTERNAL_SETTINGS
    if command in {"status", "diff", "ls-files"}:
        blocked += r"|filter\..*\.(clean|process|smudge)|core\.(attributesfile|excludesfile)|diff\.orderfile"
    if command in {"log", "show"}:
        blocked += r"|mailmap\.file|format\.pretty|pretty\..*|diff\.orderfile|core\.attributesfile"
    check = subprocess.run(
        [proposal.executable, "config", "--get-regexp", "--local", "--no-includes", "--name-only", f"^({blocked})$"],
        cwd=proposal.cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=10,
    )
    return check.returncode == 1
