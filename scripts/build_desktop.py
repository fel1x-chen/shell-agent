"""Build a relocatable desktop bundle on the target operating system."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import os
from pathlib import Path
from shutil import copyfile, make_archive, unpack_archive
import subprocess
import sys
from tempfile import TemporaryDirectory


def build(folder, target, signing):
    root = Path(__file__).resolve().parents[1]
    command = [
        sys.executable, "-m", "PyInstaller", "--onedir", "--name", "ShellAgent",
        "--specpath", str(folder), "--paths", str(root / "src"), "--collect-data", "shell_agent",
        "--exclude-module", "sentence_transformers", "--exclude-module", "torch",
        str(root / "scripts" / "launch_desktop.py"),
    ]
    if sys.platform == "win32":
        command[-1:-1] = ["--windowed", "--icon", str(root / "src/shell_agent/assets/shell-agent.ico")]
    subprocess.run(command, cwd=folder, check=True)
    dist = folder / "dist"
    platform = "windows" if sys.platform == "win32" else "linux"
    if signing:
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                        str(root / "scripts" / "sign_desktop.ps1"), str(dist / "ShellAgent"), *signing], check=True)
        platform = "windows-signed"
    name = f"ShellAgent-{version('shell-agent')}-{platform}"
    archive = Path(make_archive(str(folder / name), "zip" if sys.platform == "win32" else "gztar", dist, "ShellAgent"))
    check = folder / "check"
    unpack_archive(archive, check)
    binary = check / "ShellAgent" / ("ShellAgent.exe" if sys.platform == "win32" else "ShellAgent")
    subprocess.run([str(binary), "--check"], cwd=check, check=True, timeout=90,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONPATH=""))
    digest = sha256()
    with archive.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    target.mkdir(exist_ok=True, parents=True)
    copyfile(archive, target / archive.name)
    (target / (archive.name + ".sha256")).write_text(f"{digest.hexdigest()}  {archive.name}\n", encoding="ascii")
    print(target / archive.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[1] / "dist")
    parser.add_argument("--sign-windows", nargs=2, metavar=("THUMBPRINT", "TIMESTAMP_URL"),
                        help="Sign the Windows release with a trusted publisher certificate before archiving.")
    args = parser.parse_args()
    if args.sign_windows and sys.platform != "win32":
        parser.error("--sign-windows requires Windows")
    with TemporaryDirectory() as tmp:
        build(Path(tmp), args.output.resolve(), args.sign_windows)
