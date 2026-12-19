"""Entry point for the standalone desktop bundle."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QEventLoop

from shell_agent.desktop import QApplication, Desktop, main
from shell_agent.state import State


def check():
    app = QApplication([])
    with TemporaryDirectory() as tmp:
        state = State(Path(tmp) / "state")
        window = Desktop(Path(tmp), state)
        window.show()
        while not window.probe_button.isEnabled():
            app.processEvents(QEventLoop.ProcessEventsFlag.WaitForMoreEvents)
        visible = window.isVisible() and window.send_button.isVisible()
        window.close()
        state.db.close()
    return 0 if visible else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="ShellAgent")
    parser.add_argument("--check", action="store_true", help="Open and close a temporary test window")
    parser.add_argument("--workspace", type=Path, help="Open this directory without the workspace picker")
    args = parser.parse_args()
    if args.check:
        raise SystemExit(check())
    if args.workspace is not None and not args.workspace.is_dir():
        parser.error("--workspace must be an existing directory")
    raise SystemExit(main(workspace=args.workspace, choose_workspace=True))
