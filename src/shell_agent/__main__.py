import argparse
from importlib.metadata import version
import json
from pathlib import Path
import platform
import sys

from .state import State
from .providers import PROVIDERS, select_model
from .command_input import shell_command
from .tasks import listeners, natural_task, prepare_isolation, report_filename_valid, run_command, workspace_files
from .terminal import clarify, confirm, write


def main():
    parser = argparse.ArgumentParser(prog="shell-agent", description="Review and run a local command.")
    parser.add_argument("--version", action="version", version=version("shell-agent"))
    commands = parser.add_subparsers(dest="mode")
    commands.add_parser("desktop", help="Open the desktop command review interface")
    conversation = commands.add_parser("chat", help="Ask questions and follow up in the current session")
    retrieval = conversation.add_mutually_exclusive_group()
    retrieval.add_argument("--hybrid", action="store_true", help="Use local embeddings and keyword ranking")
    retrieval.add_argument("--no-rag", action="store_true", help="Disable reference retrieval")
    direct = commands.add_parser("run", help="Review a directly entered command")
    direct.add_argument("--shell", metavar="SCRIPT", help="Review one Windows PowerShell or Linux Bash script")
    direct.add_argument("command", nargs=argparse.REMAINDER)
    task = commands.add_parser("task", help="Describe a supported local task")
    for entry in (direct, task, conversation):
        permissions = entry.add_mutually_exclusive_group()
        permissions.add_argument("--require-isolation", action="store_true",
                                 help="Require an isolated read-only workspace with no network")
        permissions.add_argument("--host", action="store_true",
                                 help="Review commands with current-account file and network access")
        permissions.add_argument("--workspace", action="store_true",
                                 help="Run on an isolated writable copy and review changes before applying")
    direct.add_argument("--sandbox-output", metavar="NAME",
                        help="Review one text file for publication from the OS sandbox")
    task.add_argument("request", help="Task in English or Chinese")
    task.add_argument("--stepwise", action="store_true", help="Plan from reviewed local step results")
    task.add_argument("--expect-output", metavar="TEXT", help="Require text in verified step output")
    task.add_argument("--expect-report", metavar="NAME.json", help="Require a verified listener report")
    for entry in (conversation, task):
        entry.add_argument("--provider", choices=PROVIDERS, default="deepseek", help="Model service (default: deepseek)")
        entry.add_argument("--model", help="Model ID for the selected provider")
        entry.add_argument("--base-url", help="Chat Completions API root for --provider custom")
    inspect = commands.add_parser("listeners", help="Inspect local TCP listeners")
    inspect.add_argument("--export", metavar="NAME.json")
    files = commands.add_parser("files", help="Review a read-only workspace file operation")
    files.add_argument("action", choices=("list", "largest", "tail", "search", "size"))
    files.add_argument("path", nargs="?", default=".", help="Relative workspace file or directory")
    files.add_argument("--limit", type=int, default=20, help="Maximum entries, lines or matches")
    files.add_argument("--pattern", help="Filename glob for directory selection")
    files.add_argument("--query", help="Literal text fragment for search")
    sessions = commands.add_parser("session", help="Manage sessions and inspect run history")
    actions = sessions.add_subparsers(dest="action", required=True)
    for action in ("list", "history", "new", "use", "clear", "delete"):
        cmd = actions.add_parser(action)
        if action == "new":
            cmd.add_argument("title", nargs="?", help="Optional name; otherwise generated from the first chat message")
        elif action in ("use", "delete"):
            cmd.add_argument("id")
    args = parser.parse_args()
    if args.mode is None:
        parser.print_help()
        return 0
    if args.mode in ("chat", "task"):
        try:
            args.model = select_model(args.model, args.provider, args.base_url)
        except ValueError as error:
            parser.error(str(error))
    if args.mode == "task" and args.expect_report is not None:
        if not args.stepwise or not report_filename_valid(args.expect_report):
            task.error("--expect-report requires --stepwise and a local .json filename")
    if args.mode == "task" and args.expect_output is not None:
        if not args.stepwise or not args.expect_output.strip():
            task.error("--expect-output requires --stepwise and non-blank text")
    if args.mode == "run" and args.sandbox_output is not None and (args.host or args.workspace):
        direct.error("--sandbox-output cannot be combined with --host or --workspace")
    if args.mode == "run" and args.shell is not None:
        if args.command:
            direct.error("Pass the full script as one quoted value after --shell.")
        try:
            args.command = shell_command(args.shell)
        except ValueError as error:
            direct.error(str(error))
    if args.mode == "desktop":
        try:
            from .desktop import main as desktop_main
        except ModuleNotFoundError as error:
            if error.name != "PySide6":
                raise
            print('Install desktop support with python -m pip install "shell-agent[desktop]".', file=sys.stderr)
            return 2
        return desktop_main()
    state = State()
    try:
        if args.mode == "chat":
            from .chat import chat
            return chat(state, model=args.model, rag=not args.no_rag, hybrid=args.hybrid, host=args.host,
                        require_isolation=args.require_isolation, workspace_write=args.workspace)
        if args.mode == "session":
            if args.action == "list":
                print(json.dumps([dict(row) for row in state.sessions()], indent=2))
            elif args.action == "history":
                print(json.dumps(state.history(state.active_session_id()), indent=2))
            else:
                sid = state.manage(args.action, getattr(args, "title", None) or getattr(args, "id", None))
                print(sid or "No active session.")
            return 0
        run = state.start(Path.cwd(), kind="task" if args.mode == "task" else "command")
        print(f"Session {run.session} | Run {run.id} | Workspace {run.workspace} | "
              f"Platform {platform.system()}", flush=True)
        if args.mode == "listeners":
            return listeners(run, args.export, confirm, print)
        if args.mode == "files":
            from .workspace_files import FileRequest

            try:
                request = FileRequest(action=args.action, path=args.path, limit=args.limit,
                                      pattern=args.pattern, query=args.query)
            except ValueError as error:
                run.transition("planning", "invalid", "invalid", "files", done=True)
                raise error
            return workspace_files(run, request, confirm, print, write)
        sandbox = None
        if args.mode == "task" and (args.require_isolation or args.workspace):
            sandbox = prepare_isolation(run, lambda message: print(message, file=sys.stderr))
            if sandbox is None:
                return 2
        if args.mode == "task":
            return natural_task(run, args.request, args.model, confirm, print, write,
                                stepwise=args.stepwise, expected_report=args.expect_report,
                                expected_output=args.expect_output, host=args.host, sandbox=sandbox, clarify=clarify,
                                workspace_write=args.workspace, editable=True, offer_host=True)
        return run_command(run, args.command, confirm, print, write, host=args.host,
                           require_isolation=args.require_isolation, export_name=args.sandbox_output,
                           workspace_write=args.workspace, offer_host=True)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    finally:
        state.db.close()


if __name__ == "__main__":
    raise SystemExit(main())
