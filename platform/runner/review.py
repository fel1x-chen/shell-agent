"""Encode and verify the exact v1 review bytes shared with the API."""
from hashlib import sha256
import json
import re


FIELDS = (
    "version", "project_id", "run_id", "revision", "runner_id", "snapshot_id",
    "executable", "executable_sha256", "args", "script", "cwd", "access",
    "network", "timeout_seconds", "policy_version",
)
GO_ESCAPES = str.maketrans({c: f"\\u{ord(c):04x}" for c in "<>&\u2028\u2029"})


def encode(spec: dict) -> bytes:
    if not isinstance(spec, dict) or spec.keys() != set(FIELDS):
        raise ValueError("invalid review fields")
    if type(spec["version"]) is not int or spec["version"] != 1:
        raise ValueError("unsupported review version")
    for key in ("revision", "timeout_seconds"):
        if type(spec[key]) is not int or not 1 <= spec[key] <= 2**31 - 1:
            raise ValueError(f"invalid {key}")
    for key in ("project_id", "run_id", "runner_id", "snapshot_id", "policy_version"):
        if not isinstance(spec[key], str) or not spec[key] or "\0" in spec[key]:
            raise ValueError(f"invalid {key}")
    if spec["cwd"] != "/workspace" or spec["access"] != "read-only" or spec["network"] != "none":
        raise ValueError("unsupported review scope")
    program = spec["executable"]
    digest = spec["executable_sha256"]
    if (not isinstance(program, str) or not program.startswith("/") or "\0" in program
            or any(part in ("", ".", "..") for part in program.split("/")[1:])
            or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)):
        raise ValueError("invalid executable identity")
    args, script = spec["args"], spec["script"]
    if not isinstance(args, list) or any(not isinstance(arg, str) or "\0" in arg for arg in args):
        raise ValueError("expected an array of NUL-free arguments")
    if script is not None and (not program.endswith("/bash") or args != ["-c"]
                               or not isinstance(script, str) or not script.strip(" \t\n\r\v\f")
                               or "\0" in script):
        raise ValueError("invalid explicit Bash script")
    ordered = {key: spec[key] for key in FIELDS}
    text = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))
    return text.translate(GO_ESCAPES).encode("utf-8")


def verify(raw: bytes, expected_sha256: str) -> dict:
    if sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("review digest mismatch")
    spec = json.loads(raw.decode("utf-8"))
    if encode(spec) != raw:
        raise ValueError("invalid review encoding")
    return spec


def argv(spec: dict) -> list[str]:
    args = [spec["executable"], *spec["args"]]
    if spec["script"] is not None:
        args.append(spec["script"])
    return args
