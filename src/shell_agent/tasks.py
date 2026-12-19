"""Run local tasks with a caller-supplied review and output interface."""
from dataclasses import replace as replace_proposal
from datetime import datetime, timezone
from functools import partial
import csv
from hashlib import sha256
import json
import http.client
import os
import re
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile
from time import monotonic, time_ns
from zipfile import BadZipFile

import psutil

from .command_input import CommandEdit
from .artifacts import missing_artifacts, requested_artifacts
from .https_fetch import download
from .execution import OUTPUT_LIMIT, Denied, PolicyError, execute, propose, resolve_program
from .listeners import ReportInterrupted, export_report, pinned_workspace, snapshot
from .log_archive import ArchiveCancelled, publish_archive, select_logs
from .csv_projection import project_csv
from .output import decode_output
from .output_files import FileVerification, OutputFile, declared_files, missing_output_names
from .file_intent import chat_request, deletion_question, overwrite_request
from .sandbox import IsolationUnavailable, LinuxSandbox
from .terminal import command_review
from .workspace_files import FileRequest, SEARCH_FILES, SIZE_ENTRIES, TEXT_BYTES, explicit_size_glob, file_results, format_results, reviewed_selection, select_files, target_directory
from .windows_sandbox import EXPORT_LIMIT, WindowsSandbox
from .tool_help import approved_tool_arguments, binary_fingerprint, explicitly_named
from .workspace_changes import apply_changes, changes_for, format_changes


SUPPORTED_TASKS = ("Built-in tasks: Git version, Git status, local TCP listeners with optional JSON export, "
                   "workspace log archives, and read-only workspace file operations.")

FILE_PLAN_ERRORS = {
    "csv_output_mismatch": "The CSV destination differs from the planned output. Specify one output filename.",
    "invalid_csv_path": "Use two different .csv filenames in the workspace root. This step wrote no files.",
    "invalid_workspace_path": "Use a relative output path inside the selected workspace. This step wrote no files.",
    "csv_destination_exists": "The destination CSV already exists. It was left unchanged. Choose a new filename.",
}


class ReviewPreview(str):
    """A serialized approval request, separate from the command's output."""


def present_review(run, operation, details, show, *, correction=None):
    if operation == "workspace_changes" and show is print:
        show(f"Workspace: {details['cwd']}\n{details['effects']}\n{format_changes(details['changes'])}")
    else:
        preview = {**details, "correction": correction} if correction else details
        if show is print and sys.stdout.isatty() and "executable" in preview:
            show(command_review(preview))
        else:
            show(ReviewPreview(json.dumps(preview, indent=2, ensure_ascii=False)))
    return run.review(operation, details)


def review(run, operation, details, prompt, confirm, show):
    spec = present_review(run, operation, details, show)
    return run.decide(spec, confirm(prompt))


def sandbox_backend():
    return WindowsSandbox if os.name == "nt" else LinuxSandbox


def prepare_isolation(run, show, *, operation=None):
    try:
        backend = sandbox_backend().prepare(run.workspace)
        if isinstance(backend, WindowsSandbox):
            backend = replace_proposal(backend, progress=show)
        return backend
    except IsolationUnavailable as error:
        run.transition("planning", "unsupported", "isolation_unavailable", operation, done=True,
                       details={"reason": "sandbox_preflight_failed"})
        show(f"Required file or network isolation is unavailable. No process started. {error}\n"
             "Check the sandbox setup and retry with the same permissions.")
        return None


def relative_workspace_mentions(request, workspace):
    if workspace is None:
        return request
    pattern = re.escape(str(workspace))
    if os.name == "nt":
        pattern = pattern.replace(re.escape("\\"), r"[\\/]")
    return re.sub(pattern + r"""(?=$|[\\/\s"'，。,;)])""", ".", request, flags=re.I if os.name == "nt" else 0)


def requested_host_data(request, workspace=None):
    text = relative_workspace_mentions(request, workspace)
    # Explicit host concepts in prose. Quoted path names are still data.
    text = re.sub(r"""["'`“][^"'“”`\n]*[\\/][^"'“”`\n]*["'”`]""", " ", text)
    return bool(re.search(
        r"\b(?:my|host(?:'s)?|current user(?:'s)?|(?:my|the) computer's)\s+(?:temp(?:orary)?(?:\s+directory)?|desktop)\b"
        r"|\b(?:host(?:'s)?|my|real|local) (?:computer name|host ?name)\b"
        r"|(?:本机|宿主机|当前用户|我的电脑)(?:的|当前用户的?)?(?:临时目录|临时文件|桌面|计算机名|主机名)",
        text, re.I,
    ))


HOST_SCOPE_MESSAGE = ("This request needs data from the host computer. Isolation only exposes the workspace "
                      "and guest data. Clarify the target or explicitly select current-account permissions.")


def needs_host_permissions(target_scope, command, *, isolated):
    # The restricted version check already reads the installed Git executable.
    return target_scope == "host" and (isolated or command != ["git", "--version"])


def prepare_command(run, command, show, *, host, sandbox, require_isolation, target_scope,
                    expected_binary, export_name, workspace_write, offer_host=False):
    op = "command"
    if command == ["git", "--version"]:
        op = "git_version"
    elif command[:2] == ["git", "status"]:
        op = "git_status"
    if workspace_write:
        if host or export_name is not None:
            run.transition("planning", "invalid", "conflicting_permissions", op, done=True)
            show("Choose Workspace alone. Write relative paths in the private project copy.")
            return 2
        require_isolation = True
    if export_name is not None:
        if host or not export_filename_valid(export_name):
            run.transition("planning", "invalid", "invalid_sandbox_output", op, done=True)
            show("Choose a new .txt, .md, .json, .csv or .log filename and use isolated execution.")
            return 2
        if os.path.lexists(run.workspace / export_name):
            run.transition("planning", "invalid", "sandbox_output_exists", op, done=True)
            show("The sandbox output destination already exists. Choose a new filename.")
            return 2
        require_isolation = True
    if target_scope == "guest":
        if host:
            run.transition("planning", "clarification_required", "guest_scope_required", op, done=True)
            show("This request targets the sandbox. Select OS isolation instead of current-account permissions.")
            return 2
        require_isolation = True
    isolated = require_isolation or sandbox is not None
    host_target = needs_host_permissions(target_scope, command, isolated=isolated)
    offer_host = offer_host and not isolated and not host and expected_binary is None
    if (not host or isolated) and host_target and not offer_host:
        run.transition("planning", "clarification_required", "host_scope_required", op, done=True)
        show(HOST_SCOPE_MESSAGE)
        return 2
    if require_isolation and sandbox is None:
        sandbox = prepare_isolation(run, show, operation=op)
        if sandbox is None:
            return 2
    try:
        if sandbox is not None:
            proposal = propose(command, run.workspace, sandbox=sandbox)
        elif host:
            proposal = propose(command, run.workspace, host=True)
        else:
            try:
                proposal = propose(command, run.workspace, host=False)
            except PolicyError as error:
                if error.reason != "outside_restricted_scope":
                    raise
                proposal = None
            if offer_host and proposal is None and not host_target:
                try:
                    sandbox_backend().resolve(command[0])
                except FileNotFoundError:
                    host_target = True
            if offer_host and host_target:
                proposal = propose(command, run.workspace, host=True)
            elif proposal is None:
                sandbox = prepare_isolation(run, show, operation=op)
                if sandbox is None:
                    return 2
                proposal = propose(command, run.workspace, sandbox=sandbox)
                workspace_write = True
    except (PolicyError, FileNotFoundError) as error:
        event = error.decision if isinstance(error, PolicyError) else "unsupported"
        reason = error.reason if isinstance(error, PolicyError) else "executable_missing"
        details = {"reason": reason}
        if command and command[0]:
            details["executable"] = Path(command[0]).name
        run.transition("planning", event, event, op, done=True, details=details)
        show(str(error))
        if isinstance(error, FileNotFoundError) and not isolated:
            shell = "PowerShell" if os.name == "nt" else "Bash"
            show(f"For a {shell} built-in or pipeline, select {shell} in Commands or pass a quoted script to run --shell.")
        if event == "denied":
            show("No process started. Revise the command and submit it for review.")
        return 2
    if workspace_write:
        proposal = replace_proposal(proposal, policy="workspace")
    if export_name is not None:
        proposal = replace_proposal(proposal, export_name=export_name)
        show(f"Write the output to {sandbox.guest_export / export_name}. A second approval will publish it "
             f"to {run.workspace / export_name}.")
    if expected_binary is not None and binary_fingerprint(proposal.executable) != expected_binary:
        run.transition("planning", "failed", "executable_changed", op, done=True)
        show("The executable changed after help was read. Start a new task to inspect it again.")
        return 2
    if host and show is print:
        show("Host access: this command can read and change files and use the network as your account.")
    elif proposal.policy == "restricted" and show is print:
        effect = {"git_status": "inspect repository status.", "git_version": "display the installed Git version."}
        show("Expected effect: " + effect.get(op, "inspect the Git repository without writing to it."))
    try:
        details = proposal.details()
    except OSError as error:
        run.transition("planning", "failed", "workspace_unavailable", op, done=True)
        show(str(error))
        return 1
    return op, proposal, details


def run_command(run, command, confirm, show, write, *, observed=None, host=False, cancelled=None, sandbox=None,
                require_isolation=False, target_scope=None, expected_binary=None, export_name=None,
                standalone_task=False, diagnose_failure=False, observation_limit=4096, workspace_write=False,
                correction=None, editable=False, offer_host=False):
    revised = False
    while True:
        prepared = prepare_command(run, command, show, host=host, sandbox=sandbox, require_isolation=require_isolation,
                                   target_scope=target_scope, expected_binary=expected_binary,
                                   export_name=export_name, workspace_write=workspace_write, offer_host=offer_host)
        if isinstance(prepared, int):
            return prepared
        op, proposal, details = prepared
        context = None
        if correction:
            previous = correction["proposal"]
            if {**details, "arguments": previous["arguments"]} != previous:
                run.transition("planning", "failed", "correction_scope_changed", op, done=True)
                show("The executable, workspace or permissions changed. Start a new task.")
                return 2
            context = {"previous_arguments": previous["arguments"], "exit_code": correction["exit_code"],
                       "stderr": correction["stderr"], "explanation": correction["explanation"]}
        if proposal.policy == "host" and not host:
            reason = ("This request targets data on your computer." if target_scope == "host" else
                      "This program is unavailable in the isolated workspace.")
            request = dict(details, decision="host_review_required", reason=reason)
            spec = present_review(run, "host_access", request, show)
            choice = confirm("Review with host access?", host_request=True)
            if choice is not True:
                run.decide(spec, choice)
                show("Host access not selected. No process started.")
                return 1
            run.transition("approval", "planning", "host_review_selected", op, approved_spec=spec)
        spec = present_review(run, op, details, show, correction=context)
        if editable and not correction and expected_binary is None:
            decision = confirm("Run once? [y/N] ", command=command)
            if isinstance(decision, CommandEdit):
                run.transition("approval", "planning", "command_revised", op, approved_spec=spec)
                command = decision.argv
                revised = True
                show("Command edited. Checking the revised command before approval.")
                continue
        else:
            decision = confirm("Run corrected command once? [y/N] " if correction else "Run once? [y/N] ")
        if not run.decide(spec, decision):
            show("Cancelled. No process started." if decision is None else "Declined. No process started.")
            return 1
        break
    try:
        if expected_binary is not None and binary_fingerprint(proposal.executable) != expected_binary:
            raise Denied("The executable changed after approval. Start a new task.")
        result, event = (execute(proposal, run) if cancelled is None
                         else execute(proposal, run, cancelled=cancelled))
    except (InterruptedError, KeyboardInterrupt):
        run.transition("running cancelling", "cancelled", "cancelled", op, done=True)
        show("Cancelled. Check any partial effects before trying again.")
        return 130
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        run.transition("running cancelling", "failed", "launch_failed", op, done=True)
        show(str(error))
        return 1
    if proposal.policy == "workspace" and event == "exited" and result.returncode == 0:
        write(result.stdout, result.stderr)
        show(f"Exit 0 | private workspace closed | {result.elapsed:.3f}s")
        if result.truncated:
            show(f"Output truncated to {OUTPUT_LIMIT} bytes per stream.")
        if result.collection_error:
            run.transition("running", "failed", "workspace_collection_failed", op, result=0, done=True)
            show(f"Command succeeded. Cannot collect the private changes. {result.collection_error} No changes applied.")
            return 1
        status, changes = publish_workspace(run, proposal, result.trees, confirm, show, cancelled)
        if status == 0 and observed is not None:
            observed.append({"operation": op, "exit_code": 0, "changes": changes,
                             "verification": "workspace_read_back" if changes else "exit_zero",
                             "stdout": decode_output(result.stdout[:observation_limit]),
                             "stderr": decode_output(result.stderr[:observation_limit]),
                             "output_truncated": result.truncated or max(len(result.stdout), len(result.stderr)) > observation_limit})
        return status
    if export_name is not None and event == "exited" and result.returncode == 0:
        write(result.stdout, result.stderr)
        show(f"Exit 0 | sandbox stopped | {result.elapsed:.3f}s")
        if result.truncated:
            show(f"Output truncated to {OUTPUT_LIMIT} bytes per stream.")
        status = publish_sandbox_output(run, proposal, result.artifact, confirm, show, cancelled)
        if status == 0 and observed is not None:
            observed.append({"operation": op, "exit_code": 0, "artifact": export_name,
                             "stdout": decode_output(result.stdout[:observation_limit]),
                             "stderr": decode_output(result.stderr[:observation_limit]),
                             "verification": "sandbox_output_published"})
        return status
    verification = None
    status = result.returncode
    audit_event = event
    phase = event
    if event == "exited":
        phase = "failed"
        if status == 0:
            if op == "git_version" and not result.stdout.strip().startswith(b"git version "):
                status = 1
                audit_event = "verification_failed"
            else:
                phase = "completed"
                verification = "git_version_output" if op == "git_version" else "exit_zero"
    if standalone_task and phase == "completed" and op == "command":
        phase = "executed"
    run.transition("running" if event == "exited" else "cancelling", phase, audit_event, op,
                   result=result.returncode, done=True,
                   context=op if phase in {"completed", "executed"} else None)
    if observed is not None and event == "exited" and (phase == "completed" or result.returncode != 0):
        observed.append({
            "operation": op, "exit_code": result.returncode, "verification": verification,
            **({"proposal": details} if result.returncode != 0 and not diagnose_failure and not revised else {}),
            "stdout": decode_output(result.stdout[:observation_limit]),
            "stderr": decode_output(result.stderr[:observation_limit]),
            "elapsed_seconds": result.elapsed,
            "output_truncated": result.truncated or max(len(result.stdout), len(result.stderr)) > observation_limit,
        })
    write(result.stdout, result.stderr)
    exit_text = f"Exit {result.returncode}" if result.returncode is not None else "No exit code"
    if event == "timed_out":
        show(f"Command timed out after {result.elapsed:.3f}s. {exit_text}. Check for partial changes before retrying.")
    elif event == "cancelled":
        show(f"Command cancelled after {result.elapsed:.3f}s. {exit_text}. Check for partial changes before retrying.")
    else:
        show(f"{exit_text} | {result.elapsed:.3f}s")
        if result.returncode and proposal.policy == "restricted" and b"not a git repository" in result.stderr:
            show("Select the repository root containing .git as the working directory.")
        elif result.returncode and show is print:
            show("Check the command arguments and working directory before trying again.")
    if phase == "executed":
        show("The command exited successfully. No task result check was specified.")
    if result.truncated:
        show(f"Output truncated to {OUTPUT_LIMIT} bytes per stream.")
    if audit_event == "verification_failed":
        show("Git exited successfully but did not report a version.")
    return {"cancelled": 130, "timed_out": 124}.get(event, status)


def publish_workspace(run, proposal, trees, confirm, show, cancelled):
    operation = "workspace_changes"
    before, after = trees
    try:
        changes = changes_for(before, after)
    except ValueError as error:
        run.transition("running", "failed", "workspace_diff_failed", operation, done=True)
        show(f"No changes applied. {error}")
        return 1, []
    if not changes:
        run.transition("running", "executed", "workspace_unchanged", operation, done=True, result=0)
        show("Command executed. No file content or directory changes to apply.")
        return 0, []
    run.transition("running", "collected", "workspace_staged", operation, result=0)
    identity = proposal.sandbox.workspace_identity
    deletions = [item for item in changes if item["action"] == "delete"]
    reviews = [("Apply these workspace changes?", changes, "Only the listed changes will be applied.")]
    if deletions:
        reviews.append(("Confirm removal of these originals?", deletions,
                        "Delete these original paths, including move sources. This cannot be undone."))
    for prompt, items, effects in reviews:
        if cancelled and cancelled():
            run.transition("collected", "cancelled", "cancelled", operation, done=True)
            show("Cancelled. No workspace changes applied.")
            return 130, []
        details = {"policy": "workspace", "cwd": str(run.workspace), "directory_id": identity,
                   "changes": items, "effects": effects}
        if not review(run, operation, details, prompt + " [y/N] ", confirm, show):
            show("Discarded the private copy. No workspace changes applied.")
            return 1, []
        run.claim_command(details)
        if items is changes and deletions:
            run.transition("running", "collected", "changes_approved", operation)
    try:
        apply_changes(run, identity, before, after, changes, cancelled)
    except (KeyboardInterrupt, OSError, ValueError) as error:
        stopped = isinstance(error, (KeyboardInterrupt, InterruptedError))
        phase, code = ("cancelled", 130) if stopped else ("failed", 1)
        run.transition("running", phase, "workspace_apply_interrupted" if stopped else "workspace_apply_failed",
                       operation, done=True, result=code)
        show(f"The command succeeded but publication did not finish. {error}")
        for row in run.state.workspace_updates(run.id):
            show(f"{row['status']} · {row['action']} {row['path']}")
        return code, []
    run.transition("running", "completed", "workspace_verified", operation, done=True, result=0)
    show(f"Applied and verified {len(changes)} workspace changes.")
    return 0, [{"action": item["action"], "path": item["path"],
                "type": (item.get("after") or item["before"])["type"]} for item in changes]


def filename_valid(filename, extension):
    return (Path(filename).name == filename and Path(filename).suffix.lower() == extension
            and not (os.name == "nt" and (os.path.isreserved(filename) if hasattr(os.path, "isreserved")
                                         else Path(filename).is_reserved()))
            and not any(c in filename for c in "/\\:\x00"))


def export_filename_valid(filename):
    return (filename_valid(filename, Path(filename).suffix.lower())
            and Path(filename).suffix.lower() in {".txt", ".md", ".json", ".csv", ".log"}
            and not any(char in '<>"|?*' or not char.isprintable() for char in filename))


def publish_sandbox_output(run, proposal, artifact, confirm, show, cancelled):
    try:
        reviewed = run.workspace.stat()
        if (reviewed.st_dev, reviewed.st_ino) != proposal.sandbox.workspace_identity:
            raise ValueError("The workspace changed after command approval. No file was published.")
    except (OSError, ValueError) as error:
        run.transition("running", "failed", "sandbox_output_invalid", "sandbox_output", done=True)
        show(str(error))
        return 1
    return publish_reviewed_bytes(run, "sandbox_output", proposal.export_name, artifact, reviewed,
                                  confirm, show, cancelled, source="sandbox output")


def publish_reviewed_bytes(run, operation, filename, artifact, reviewed, confirm, show, cancelled, *, source):
    destination = run.workspace / filename
    try:
        if not export_filename_valid(filename):
            raise ValueError("Choose a new text filename in the workspace root.")
        if artifact is None:
            raise ValueError(f"The sandbox did not produce {filename}. No file was published.")
        if len(artifact) > EXPORT_LIMIT:
            raise ValueError(f"The {source} exceeds {EXPORT_LIMIT // 1024} KiB. No file was published.")
        try:
            content = artifact.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise ValueError(f"The {source} is not UTF-8 text. No file was published.") from error
        if any(ord(char) < 32 and char not in "\r\n\t" for char in content):
            raise ValueError(f"The {source} contains binary data. No file was published.")
        if destination.suffix.lower() == ".json":
            try:
                json.loads(content)
            except (json.JSONDecodeError, RecursionError) as error:
                raise ValueError(f"The {source} is not valid JSON. No file was published.") from error
        if os.path.lexists(destination):
            raise FileExistsError("The destination already exists. No file was overwritten.")
    except (OSError, ValueError) as error:
        run.transition("running", "failed", f"{operation}_invalid", operation, done=True)
        show(str(error))
        return 1

    run.transition("running", "collected", f"{operation}_collected", operation, result=0)
    if cancelled is not None and cancelled():
        run.transition("collected", "cancelled", "cancelled", operation, done=True)
        return 130
    preview = "".join(char if char.isprintable() or char in "\n\t" else ascii(char)[1:-1]
                      for char in content[:1024])
    details = {"policy": "restricted", "destination": str(destination), "size": len(artifact),
               "sha256": sha256(artifact).hexdigest(), "preview": preview,
               "effects": "create one new file in the workspace; existing files are preserved"}
    if not review(run, operation, details, f"Publish {source}? [y/N] ", confirm, show):
        show("No file was published.")
        return 1
    try:
        with pinned_workspace(run.workspace, reviewed) as folder:
            stream = NamedTemporaryFile(dir=folder, prefix=".shell-agent-", delete=False)
            staged = Path(stream.name)
            try:
                with stream:
                    stream.write(artifact)
                if cancelled is not None and cancelled():
                    run.transition("running", "cancelled", "cancelled", operation, done=True)
                    show("No file was published.")
                    return 130
                os.link(staged, folder / filename)
            finally:
                staged.unlink()
    except (OSError, ValueError) as error:
        run.transition("running", "failed", f"{operation}_publish_failed", operation, done=True)
        show(f"Could not publish the {source}. {error}")
        return 1
    run.transition("running", "completed", f"{operation}_published", operation, done=True, result=0)
    show(f"Published {destination}")
    return 0


def report_filename_valid(filename):
    return filename_valid(filename, ".json")


def listeners(run, filename, confirm, show, *, observed=None):
    if filename is not None and not report_filename_valid(filename):
        run.transition("planning", "invalid", "invalid", done=True)
        show("Choose a new .json filename in the current directory.")
        return 2
    show("Inspect local IPv4 and IPv6 TCP listeners and visible process names. Output: terminal. No files changed.")
    inspection = {"decision": "approval_required", "reason": "local_listener_inspection",
                  "mode": "builtin", "cwd": str(run.workspace), "output": "terminal",
                  "effects": "inspect local listener metadata", "targets": []}
    if not review(run, "listeners", inspection, "Collect snapshot? [y/N] ", confirm, show):
        return 1
    try:
        report = snapshot()
    except (OSError, psutil.Error) as error:
        run.transition("running", "failed", "failed", "listeners", done=True)
        show(str(error))
        return 1
    output = json.dumps(report, indent=2)
    run.transition("running", "collected" if filename else "completed", "collected",
                   "listeners", done=not filename, context="listeners")
    show(output)
    if observed is not None:
        observed.append({"operation": "listeners", "verification": "snapshot_collected",
                         "listener_count": len(report["listeners"]),
                         "stdout": output[:4096], "output_truncated": len(output) > 4096})
    if not filename:
        return 0
    destination = run.workspace / filename
    show("Create a new report at " + json.dumps(str(destination)))
    if os.path.lexists(destination):
        run.transition("collected", "denied", "denied", "export", done=True, details={"reason": "target_exists"})
        show("Destination already exists. Choose a new filename.")
        return 1
    try:
        directory = run.workspace.stat()
    except OSError as error:
        run.transition("collected", "failed", "workspace_unavailable", "export", done=True)
        show(str(error))
        return 1
    export = {"decision": "approval_required", "reason": "new_workspace_report", "mode": "builtin",
              "cwd": str(run.workspace), "effects": "create one new file", "destination": str(destination),
              "targets": [str(destination)], "directory_id": [directory.st_dev, directory.st_ino]}
    if not review(run, "export", export, "Export this snapshot? [y/N] ", confirm, show):
        return 1
    try:
        with pinned_workspace(run.workspace, directory) as pinned:
            proof = export_report(report, pinned / filename)
    except ReportInterrupted:
        run.transition("running", "cancelled", "cancelled", "export", done=True, result=130)
        show("Export cancelled before publication.")
        return 130
    except FileExistsError:
        run.transition("running", "failed", "target_conflict", "export", done=True)
        show("Destination appeared after review. Choose a new filename and review again.")
        return 1
    except (OSError, ValueError) as error:
        run.transition("running", "failed", "failed", "export", done=True)
        show(str(error))
        return 1
    run.transition("running", "completed", "exported", "export", done=True)
    if observed is not None:
        observed.append({"operation": "export", "artifact": filename,
                         "publication": {**proof, "directory_id": [directory.st_dev, directory.st_ino]},
                         "verification": "report_read_back_and_published"})
    show("Report exported.")
    return 0


def has_verified_report(observed, filename: str) -> bool:
    return any(
        result["operation"] == "export"
        and result.get("artifact") == filename
        and result.get("verification") == "report_read_back_and_published"
        for result in observed
    )


def workspace_files(run, request, confirm, show, write, *, observed=None, cancelled=None, on_file_result=None,
                    file_cache=None):
    operation = "files"
    try:
        directory, reviewed_directory, single_name = target_directory(run.workspace, request)
        selection = reviewed_selection(directory, reviewed_directory, request, single_name)
    except (OSError, ValueError) as error:
        run.transition("planning", "failed", "file_selection_failed", operation, done=True)
        show(str(error))
        return 2
    details = {
        "decision": "approval_required", "reason": "read_workspace_files", "mode": "builtin",
        "policy": "restricted",
        "cwd": str(run.workspace), "effects": "read workspace entries; no file writes or network access",
        "output": "bounded JSON", "directory": str(directory),
        "directory_id": [reviewed_directory.st_dev, reviewed_directory.st_ino],
        "request": request.model_dump(exclude_none=True),
        "targets": [str(directory / name) for name, _, _ in selection],
        "source_ids": [info for _, _, info in selection],
    }
    if request.action in {"search", "tail"}:
        details["bytes_per_file"] = TEXT_BYTES
    if request.action == "search":
        details["max_files"] = SEARCH_FILES
    if request.action == "size":
        details["max_entries"] = SIZE_ENTRIES
        details["effects"] = "sum logical sizes recursively; skip links and other filesystems; no writes or network"
    cache_key = None
    if file_cache is not None:
        canonical_request = {**details["request"], "path": os.path.normcase(os.path.normpath(request.path))}
        cache_key = sha256(json.dumps({**details, "request": canonical_request}, sort_keys=True).encode()).digest()
        if cache_key in file_cache:
            source, output, evidence = file_cache[cache_key]
            if cancelled is not None and cancelled():
                return cancel_planning(run, show)
            run.transition("planning", "completed", "workspace_files_reused", operation, done=True,
                           details={"source_run": source})
            observed.append({**evidence, "reused_from": source})
            show("Reused the verified file query from this task. File contents were not read again.")
            write(output.encode(), b"")
            if on_file_result is not None:
                on_file_result(run.id, request.action, output)
            return 0
    if not review(run, operation, details, "Read these workspace files? [y/N] ", confirm, show):
        show("Cancelled.")
        return 1
    try:
        if cancelled is not None and cancelled():
            raise KeyboardInterrupt
        if request.action == "size":
            current = reviewed_selection(directory, reviewed_directory, request, single_name)
            if current != selection:
                raise ValueError("File selection changed after review. Request a new approval.")
            rows, partial, skipped = file_results(directory, request, current, single_name=single_name)
        else:
            with pinned_workspace(directory, reviewed_directory) as pinned:
                if select_files(pinned, request, single_name) != selection:
                    raise ValueError("File selection changed after review. Request a new approval.")
                rows, partial, skipped = file_results(pinned, request, selection, single_name=single_name)
        if cancelled is not None and cancelled():
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        run.transition("running", "cancelled", "cancelled", operation, done=True, result=130)
        show("Cancelled.")
        return 130
    except (OSError, ValueError) as error:
        run.transition("running", "failed", "file_read_failed", operation, done=True)
        show(str(error))
        return 1
    output = format_results(rows, partial, skipped)
    if request.older_than_days is not None:
        data = json.loads(output)
        data["total_bytes"] = sum(row["size"] for row in rows)
        output = json.dumps(data) + "\n"
    run.transition("running", "completed", "workspace_files_read", operation, done=True, context=operation)
    if observed is not None:
        evidence = {"operation": operation, "verification": "workspace_files_read", "request": details["request"],
                    "stdout": output[:4096], "output_truncated": len(output) > 4096 or partial}
        observed.append(evidence)
        if file_cache is not None:
            file_cache[cache_key] = (run.id, output, evidence)
    write(output.encode(), b"")
    if on_file_result is not None:
        on_file_result(run.id, request.action, output)
    return 0


def compare_inputs(run, comparison, confirm, show, write, observed, cancelled):
    key_only = comparison.kind == "env_keys"
    selections = []
    details = {"decision": "approval_required", "request": comparison.model_dump(), "cwd": str(run.workspace), "targets": [],
               "source_ids": [], "policy": "restricted", "mode": "builtin", "reason": "compare_inputs",
               "effects": "read the reviewed inputs without modifying files",
               "output": "key names only" if key_only else "file counts and unmatched names"}
    try:
        for path in (comparison.left, comparison.right):
            request = FileRequest(action="env_keys" if key_only else "names", path=path, limit=100)
            folder, identity, name = target_directory(run.workspace, request)
            selection = reviewed_selection(folder, identity, request, name)
            selections.append((request, folder, identity, name, selection))
            details["targets"].extend(str(folder / entry) for entry, _, _ in selection)
            details["source_ids"].append([identity.st_dev, identity.st_ino, selection])
    except (OSError, ValueError) as error:
        run.transition("planning", "failed", "file_selection_failed", done=True)
        show(str(error))
        return 2
    if not review(run, "compare", details, "Compare these inputs? [y/N] ", confirm, show):
        show("Cancelled.")
        return 1
    inputs = []
    try:
        for request, folder, identity, name, selection in selections:
            if cancelled is not None and cancelled():
                run.transition("running cancelling", "cancelled", "cancelled", done=True)
                return 130
            with pinned_workspace(folder, identity) as pinned:
                if select_files(pinned, request, name) != selection:
                    raise ValueError("An input changed after approval.")
                rows, partial, skipped = file_results(pinned, request, selection, single_name=name)
                if partial or skipped:
                    raise ValueError("Could not read the complete comparison inputs.")
                inputs.append(rows)
    except (OSError, ValueError) as error:
        run.transition("running cancelling", "failed", "comparison_failed", done=True)
        show(str(error))
        return 1
    left, right = inputs
    if key_only:
        present = {row["name"]: row["empty"] for row in right}
        result = {"missing": sorted({row["name"] for row in left} - present.keys()),
                  "empty": sorted(name for name, empty in present.items() if empty)}
    else:
        def unmatched(rows, other):
            stems = {Path(row["name"]).stem for row in other}
            return [row["name"] for row in rows if Path(row["name"]).stem not in stems]
        result = {"left_count": len(left), "right_count": len(right),
                  "left_only": unmatched(left, right), "right_only": unmatched(right, left)}
    output = json.dumps(result, ensure_ascii=False)
    write(output.encode(), b"")
    if observed is not None:
        observed.append({"operation": "compare", "stdout": output, "inputs": comparison.model_dump()})
    run.transition("running", "completed", "inputs_compared", done=True)
    return 0


def archive_logs(run, filename, hours, confirm, show, *, observed=None, cancelled=None):
    operation = "log_archive"
    if not filename_valid(filename, ".zip"):
        run.transition("planning", "invalid", "invalid", operation, done=True)
        show("Choose a new .zip filename in the current directory.")
        return 2
    destination = run.workspace / filename
    if os.path.lexists(destination):
        run.transition("planning", "denied", "denied", operation, done=True, details={"reason": "target_exists"})
        show("Destination already exists. Choose a new filename.")
        return 1
    end_ns = time_ns()
    start_ns = end_ns - hours * 3600 * 10**9
    try:
        directory = run.workspace.stat()
        with pinned_workspace(run.workspace, directory) as pinned:
            sources = select_logs(pinned, start_ns, end_ns)
    except (OSError, ValueError) as error:
        run.transition("planning", "failed", "selection_failed", operation, done=True)
        show(str(error))
        return 1
    window = [datetime.fromtimestamp(value / 10**9, timezone.utc).isoformat() for value in (start_ns, end_ns)]
    show(f"Log modification time (UTC, inclusive): {window[0]} to {window[1]}")
    if not sources:
        run.transition("planning", "stopped", "no_matching_logs", operation, done=True, result=1)
        show("No matching .log files. No archive created.")
        return 1
    details = {"decision": "approval_required", "reason": "new_workspace_archive", "mode": "builtin",
               "cwd": str(run.workspace), "effects": "create one ZIP and keep all source files",
               "destination": str(destination), "targets": [str(destination)],
               "directory_id": [directory.st_dev, directory.st_ino],
               "mtime_ns": [start_ns, end_ns], "sources": sources}
    if not review(run, operation, details, "Archive these files? [y/N] ", confirm, show):
        show("Cancelled.")
        return 1
    try:
        with pinned_workspace(run.workspace, directory) as pinned:
            proof = publish_archive(pinned, filename, sources, start_ns, end_ns, cancelled)
    except ArchiveCancelled:
        run.transition("running", "cancelled", "cancelled", operation, done=True, result=130)
        show("Archive cancelled before publication.")
        return 130
    except FileExistsError:
        run.transition("running", "failed", "target_conflict", operation, done=True)
        show("Destination appeared after review. Choose a new filename and review again.")
        return 1
    except (OSError, ValueError, BadZipFile) as error:
        run.transition("running", "failed", "archive_failed", operation, done=True)
        show(str(error))
        return 1
    run.transition("running", "completed", "archived", operation, done=True, context=operation)
    if observed is not None:
        observed.append({"operation": operation, "artifact": filename, "file_count": len(sources),
                         "publication": {**proof, "directory_id": [directory.st_dev, directory.st_ino]},
                         "verification": "archive_read_back_and_published"})
    show(f"Archived {len(sources)} log file(s) in {json.dumps(filename)}.")
    return 0


def missing_results(criteria, observed):
    operations = {result["operation"] for result in observed}
    missing = sorted(set(criteria.operations) - operations)
    for pair in criteria.comparisons:
        if not any(row.get("operation") == "compare" and row.get("inputs") == pair.model_dump() for row in observed):
            missing.append(f"comparison of {pair.left} and {pair.right}")
    if criteria.report is not None and not has_verified_report(observed, criteria.report):
        missing.append(criteria.report)
    return missing


def verified_reference_step(plan, results):
    if plan.operation == "files":
        return any(result.get("verification") == "workspace_files_read" for result in results)
    if plan.operation == "listeners":
        if plan.filename is not None:
            return has_verified_report(results, plan.filename)
        return any(result.get("verification") == "snapshot_collected" for result in results)
    return any(result["operation"] == "log_archive"
               and result.get("artifact") == plan.filename
               and result.get("verification") == "archive_read_back_and_published" for result in results)


def file_verification_failure(run, problems, show):
    run.transition("planning", "failed", "unverified_completion", done=True,
                   details={"reason": "output_files_unverified"})
    show("Could not verify the requested files:\n" + "\n".join(problems))
    return 2


MAX_STEPS = 4
MAX_CLARIFICATIONS = 3
TASK_SECONDS = 600


class TaskBudget:
    def __init__(self, confirm, cancelled):
        self.deadline = monotonic() + TASK_SECONDS
        self.prompt = confirm
        self.cancel_requested = cancelled

    def expired(self):
        return monotonic() >= self.deadline

    def __call__(self):
        return self.expired() or (self.cancel_requested is not None and self.cancel_requested())

    def confirm(self, prompt, **options):
        if self():
            return None
        answer = self.prompt(prompt, **options)
        return None if self() else answer


def natural_task(run, request, model, confirm, show, write, *, stepwise=False,
                 expected_report=None, expected_output=None, host=False, cancelled=None, sandbox=None,
                 rag="improved", clarify=None, api_key=None, on_file_result=None, planner_context=None,
                 workspace_write=False, editable=False, write_step=None, offer_host=False, on_step_result=None):
    from openai import OpenAIError
    from .providers import provider_error
    from pydantic import ValidationError
    from .planner import TaskPlan, plan_task, suggest_correction

    def writer_for(step):
        return partial(write_step, step.id) if write_step is not None else write

    cancelled = TaskBudget(confirm, cancelled)
    confirm = cancelled.confirm
    if workspace_write and sandbox is None:
        sandbox = prepare_isolation(run, show)
        if sandbox is None:
            return 2
    required_artifacts = requested_artifacts(request)
    size_glob = explicit_size_glob(request)
    stepwise = stepwise or bool(required_artifacts)
    observed = [] if stepwise else None
    criteria = None
    clarifications = []
    task_details = request
    if planner_context:
        turns = run.state.chat_turns(run.session)
        if turns and turns[0]["question"] == request:
            task_details = chat_request(request, turns[1:])
    planner_request = request if not planner_context else f"{request}\n\nContext resolving the same request:\n{planner_context}"
    file_check = None
    file_cache = {}
    review_outputs = True
    clarified_scope = None
    retry = None
    correction_used = False
    attempted = set()
    index = 0
    while index <= MAX_STEPS:
        if cancelled():
            return cancel_planning(run, show, cancelled)
        if len(clarifications) >= MAX_CLARIFICATIONS:
            clarify = None
        correction = None
        try:
            overwrite = overwrite_request(task_details, planner_context)
            question = deletion_question(task_details) or (overwrite and overwrite.question())
            if question:
                plan = TaskPlan(operation="clarify", message=question)
            elif retry:
                plan, correction = retry
                retry = None
            else:
                plan = plan_task(planner_request, model, previous=run.context(), session=run.session, workspace=run.workspace,
                                 observed=observed, expected_report=expected_report, expected_output=expected_output,
                                 criteria=criteria, isolated=sandbox is not None, host=host, rag=rag, diagnostic=show,
                                 workspace_write=workspace_write, required_artifacts=required_artifacts,
                                 clarifications=tuple(clarifications), api_key=api_key)
        except ValidationError as error:
            issues = error.errors(include_input=False, include_url=False)
            for issue in issues:
                if issue["type"] in FILE_PLAN_ERRORS:
                    reason = "invalid_csv_path" if issue["loc"][:1] == ("projection",) else issue["type"]
                    run.transition("planning", "invalid", reason, done=True)
                    show(FILE_PLAN_ERRORS[reason])
                    return 2
            if any(issue["type"] != "outside_workspace" for issue in issues):
                run.transition("planning", "failed", "planning_failed", done=True, details={"reason": "invalid_schema"})
                show("The model returned an invalid task plan. No command was started for this plan.")
                for issue in issues:
                    show(f"Invalid plan field {issue['loc'] or ('plan',)} ({issue['type']}).")
                return 2
            plan = None
        except ValueError as error:
            run.transition("planning", "failed", "planning_failed", done=True)
            show(str(error))
            return 2
        except OpenAIError as error:
            run.transition("planning", "failed", "planning_failed", done=True)
            show(provider_error("Planning", error))
            return 2
        if cancelled():
            return cancel_planning(run, show, cancelled)
        if overwrite and plan and plan.argv and (issue := overwrite.mismatch(plan.argv)):
            run.transition("planning", "clarification_required", "target_mismatch", done=True)
            show(issue)
            return 2
        if clarified_scope is not None and plan is not None and plan.operation not in {"complete", "unsupported", "clarify"}:
            if plan.operation != "files" or Path(plan.files.path) != clarified_scope:
                run.transition("planning", "clarification_required", "target_mismatch", done=True)
                show(f"The proposal does not read the confirmed workspace path {str(clarified_scope)!r}. No step started.")
                return 2
        scoped_read = plan is not None and plan.operation in {"files", "compare", "command"}
        host_target = scoped_read and (
            needs_host_permissions(plan.target_scope, plan.argv,
                                   isolated=sandbox is not None or plan.requires_isolation or bool(plan.sandbox_output))
            or clarified_scope is None and requested_host_data(task_details, run.workspace)
        )
        if (host_target and plan.operation == "command" and offer_host and not host and sandbox is None
                and not workspace_write and not plan.requires_isolation and not plan.sandbox_output
                and plan.target_scope != "guest"):
            plan = plan.model_copy(update={"target_scope": "host"})
            host_target = False
        if plan is None or (host_target and (not host or sandbox is not None or plan.operation != "command")):
            if clarify is None or clarified_scope is not None:
                run.transition("planning", "clarification_required", "host_scope_required", done=True)
                show(HOST_SCOPE_MESSAGE)
                return 2
            question = (f"The proposed target needs host access. Selected workspace: {run.workspace}. "
                        "To read a different target here, enter a relative file or folder (. for the workspace). "
                        "To keep the original host target, cancel and select current-account permissions.")
            answer = collect_clarification(run, question, clarify, cancelled, show)
            if answer is None:
                return cancel_planning(run, show, cancelled)
            try:
                path = FileRequest(action="list", path=answer["answer"].strip()).path
            except ValueError:
                run.transition("planning", "clarification_required", "host_scope_required", done=True)
                show("Enter a relative workspace path without parent traversal. No permission was changed.")
                return 2
            clarified_scope = Path(path)
            clarifications.append(answer)
            continue
        if plan.operation == "clarify" and clarify is not None:
            answer = collect_clarification(run, plan.message, clarify, cancelled, show)
            if answer is None:
                return cancel_planning(run, show, cancelled)
            clarifications.append(answer)
            task_details += "\n" + answer["answer"]
            required_artifacts = list(dict.fromkeys([*required_artifacts, *requested_artifacts(task_details)]))
            if required_artifacts and not stepwise:
                stepwise = True
                observed = []
            size_glob = size_glob or explicit_size_glob(task_details)
            review_outputs = True
            continue
        if plan.diagnose_failure and observed is None:
            stepwise = True
            observed = []
        if size_glob and plan.operation == "files" and plan.files.action == "size":
            plan.files = plan.files.model_copy(update={"pattern": size_glob})
        if review_outputs and plan.operation not in {"clarify", "unsupported"}:
            try:
                frozen = file_check.rules if file_check else []
                rules = declared_files(task_details, [*frozen, *plan.output_files], workspace=run.workspace)
                count = missing_output_names(task_details, rules)
                if count:
                    names = ", ".join(rule.path for rule in rules) or "(none)"
                    question = (f"You requested {count} output files, but the identified paths are {names}. "
                                "Enter all output paths, one per line or separated by commas.")
                    if clarify is None:
                        run.transition("planning", "clarification_required", "output_paths_required", done=True)
                        show(question)
                        return 2
                    answer = collect_clarification(run, question, clarify, cancelled, show)
                    if answer is None:
                        return cancel_planning(run, show, cancelled)
                    names = [OutputFile(path=name.strip()).path for name in
                             re.split(r"[,，、\n]", answer["answer"]) if name.strip()]
                    if len(set(names)) != count or not {rule.path for rule in frozen}.issubset(names):
                        raise ValueError(f"Provide {count} distinct paths, including previously confirmed outputs.")
                    clarifications.append(answer)
                    task_details += "\nSave to " + " and ".join(json.dumps(name, ensure_ascii=False) for name in names)
                    continue
                # Built-in publishers already check their own contents and destinations.
                builtins = {name for _, name in required_artifacts}
                if plan.operation in {"listeners", "log_archive"}:
                    builtins.add(plan.filename)
                rules = [rule for rule in rules if rule.path not in builtins or
                         rule.checks_requested_content()]
                if plan.operation != "tool_help" and rules and rules != frozen:
                    updated = FileVerification(run.workspace, rules)
                    if file_check:
                        updated.before.update(file_check.before)
                    file_check = updated
                    if observed is None:
                        observed = []
                    show("Output files to verify: " + "; ".join(rule.description() for rule in rules))
                review_outputs = False
            except (OSError, ValueError) as error:
                return file_verification_failure(run, [str(error)], show)
        if plan.operation == "tool_help":
            if index or expected_report is not None or required_artifacts:
                run.transition("planning", "clarification_required", "tool_help_scope", done=True)
                show("Submit the named tool as a separate task with its required result.")
                return 2
            return run_tool_task(run, plan.tool, request, model, confirm, show, writer_for, host=host,
                                 sandbox=sandbox, cancelled=cancelled, expected_output=expected_output, rag=rag,
                                 clarify=clarify, clarifications=clarifications, api_key=api_key,
                                 output_files=rules)
        if plan.requires_isolation and sandbox is None and (host or plan.operation != "command"):
            run.transition("planning", "unsupported", "isolation_not_selected", done=True)
            show("This proposal requires OS isolation. Submit it as a sandbox-compatible command.")
            return 2
        if plan.operation == "complete":
            return finish_task(run, observed, criteria, expected_report, expected_output, file_check, show,
                               plan.message, required_artifacts=required_artifacts)
        if plan.operation in {"clarify", "unsupported"}:
            return apply_plan(run, plan, confirm, show, write, observed=observed,
                              host=host, cancelled=cancelled, sandbox=sandbox,
                              on_file_result=on_file_result, user_request=task_details)
        if observed is None:
            observed = []
        reference_step = plan.operation in {"listeners", "log_archive", "files"}
        infer_criteria = expected_report is None and expected_output is None
        if infer_criteria and index == 0:
            criteria = plan.criteria
            if criteria is not None and criteria.report is not None and not report_filename_valid(criteria.report):
                run.transition("planning", "failed", "missing_completion_criteria", done=True)
                show("The planner did not provide verifiable completion criteria. Clarify the desired result.")
                return 2
            if criteria is not None:
                show("Completion criteria: " + criteria.model_dump_json())
        if index == MAX_STEPS:
            break
        if plan.operation == "command":
            key = tuple(plan.argv)
            if key in attempted:
                run.transition("planning", "stopped", "repeated_command", done=True)
                show("This command was already attempted in this task. No repeat was started.")
                return 2
            attempted.add(key)
        step = run.state.start(run.workspace, session_id=run.session, task_id=run.id, step=index + 1)
        show(f"Step {index + 1} | Run {step.id}")
        first_result = len(observed)
        code = apply_plan(step, plan, confirm, show, writer_for(step), observed=observed, host=host, file_cache=file_cache,
                          workspace_write=workspace_write, correction=correction, editable=editable, offer_host=offer_host,
                          cancelled=cancelled, sandbox=sandbox, on_file_result=on_file_result, user_request=task_details)
        if on_step_result is not None:
            for result in observed[first_result:]:
                on_step_result(step.id, result)
        if cancelled.expired():
            return cancel_planning(run, show, cancelled)
        if (code and not cancelled() and not plan.diagnose_failure and plan.operation == "command"
                and len(observed) > first_result and observed[-1].get("proposal")):
            failure = observed.pop()
            if correction_used:
                show("The corrected command failed. No further retries will be proposed.")
            elif failure["proposal"]["policy"] == "restricted":
                show("Check the selected Git workspace. Restricted Git commands are not retried.")
            elif index + 1 < MAX_STEPS:
                try:
                    fix = suggest_correction(api_key, model, task_details, failure)
                except (OpenAIError, ValueError) as error:
                    show(f"Could not verify a correction ({type(error).__name__}). No retry started.")
                else:
                    if cancelled():
                        return cancel_planning(run, show, cancelled)
                    show("Diagnosis: " + fix.explanation)
                    if fix.arguments is not None:
                        if host:
                            show("Check for partial changes from the previous host command before approving.")
                        argv = [plan.argv[0], *fix.arguments]
                        retry = (plan.model_copy(update={"argv": argv}), {**failure, "explanation": fix.explanation})
                        correction_used = True
                        index += 1
                        continue
        if code != 0 and not cancelled() and plan.diagnose_failure and observed[first_result:] and observed[-1]["exit_code"] != 0:
            from .planner import summarize_failure
            try:
                explanation = summarize_failure(api_key, model, request, observed[-1])
            except (OpenAIError, ValueError) as error:
                show(f"Diagnosis failed ({type(error).__name__}).")
            else:
                show(explanation)
                run.transition("planning", "executed", "failure_explained", done=True)
                return 0
        if code != 0:
            phase = "stopped" if stepwise else run.state.run_phases(run.id)[step.id]
            run.transition("planning", phase, "step_stopped", done=True, result=code)
            return code
        if reference_step and not verified_reference_step(plan, observed[first_result:]):
            run.transition("planning", "failed", "unverified_step", done=True)
            show("The reference step did not produce the expected evidence.")
            return 2
        if not stepwise:
            return finish_task(run, observed, criteria, expected_report, expected_output, file_check, show,
                               required_artifacts=required_artifacts)
        if (criteria is not None and "files" not in criteria.operations
                and ("compare" not in criteria.operations or criteria.comparisons)
                and not missing_results(criteria, observed)
                and (file_check is None or not file_check.problems())
                and not missing_artifacts(required_artifacts, observed, run.workspace)):
            return finish_task(run, observed, criteria, expected_report, expected_output, file_check, show,
                               required_artifacts=required_artifacts)
        index += 1
    run.transition("planning", "stopped", "step_limit", done=True)
    show(f"Stopped after reaching the {MAX_STEPS}-step limit.")
    return 2


def collect_clarification(run, question, clarify, cancelled, show):
    run.transition("planning", "awaiting_clarification", "clarification_requested")
    answer = clarify(question)
    if answer is None or cancelled():
        return None
    run.transition("awaiting_clarification", "planning", "clarification_answered")
    show("Clarification received. Continuing the task.")
    return {"question": question, "answer": answer}


def run_tool_task(run, tool, request, model, confirm, show, writer_for, *, host, sandbox, cancelled, expected_output, rag,
                  clarify, clarifications, api_key, output_files):
    from openai import OpenAIError
    from .planner import plan_task

    def stop(message, *, clarification=False, code=2):
        phase = "clarification_required" if clarification else "stopped"
        run.transition("planning", phase, "tool_help_stopped", done=True, result=code)
        show(message)
        return code

    if not any(explicitly_named(text, tool.program) for text in (request, *(turn["answer"] for turn in clarifications))):
        return stop("Name the executable you want to use.", clarification=True)
    if not host or sandbox is not None:
        return stop("Inspecting an installed tool requires explicit current-account permissions.", clarification=True)
    try:
        executable = resolve_program(tool.program, run.workspace)
    except (OSError, PolicyError) as error:
        return stop(str(error), clarification=True)
    identity = binary_fingerprint(executable)
    if identity is None:
        return stop("The executable became unavailable. Check its path and try again.", clarification=True)
    evidence = {"executable": str(executable), "subcommand": tool.subcommand}
    observed = []
    for index, (label, arguments) in enumerate((
        ("version", ["--version"]), ("help", [*([tool.subcommand] if tool.subcommand else []), "--help"])
    ), 1):
        if cancelled is not None and cancelled():
            return cancel_planning(run, show, cancelled)
        step = run.state.start(run.workspace, session_id=run.session, task_id=run.id, step=index)
        show(f"Step {index} | Read installed tool {label}")
        code = run_command(step, [str(executable), *arguments], confirm, show, writer_for(step), host=True,
                           observed=observed, cancelled=cancelled, expected_binary=identity,
                           observation_limit=OUTPUT_LIMIT if label == "help" else 4096)
        if code:
            if cancelled.expired():
                return cancel_planning(run, show, cancelled)
            return stop(f"Tool {label} inspection did not finish. No task command was started.", code=code)
        output = "\n".join(part for part in (observed[-1]["stdout"], observed[-1]["stderr"]) if part).strip()
        if not output or observed[-1]["output_truncated"]:
            return stop(f"Tool {label} was empty or truncated. Provide the relevant help text.", clarification=True)
        evidence[label] = output

    if cancelled is not None and cancelled():
        return cancel_planning(run, show, cancelled)
    while True:
        try:
            plan = plan_task(request, model, session=run.session, workspace=run.workspace, host=True, rag=rag, diagnostic=show,
                             local_tool_help=evidence, clarifications=tuple(clarifications), api_key=api_key)
            if cancelled():
                return cancel_planning(run, show, cancelled)
            if plan.operation == "command" and not plan.requires_isolation and plan.target_scope != "guest":
                arguments = approved_tool_arguments(plan.argv, executable, tool.subcommand, evidence["help"])
                break
        except OpenAIError as error:
            return stop(f"Planning from local help failed ({type(error).__name__}).", clarification=True)
        except ValueError:
            return stop("The proposed executable, subcommand, or options could not be verified against local help.",
                        clarification=True)
        if plan.operation != "clarify":
            return stop("The model did not provide a command for the inspected tool.", clarification=True)
        if clarify is None or len(clarifications) >= MAX_CLARIFICATIONS:
            return stop(plan.message, clarification=True)
        answer = collect_clarification(run, plan.message, clarify, cancelled, show)
        if answer is None:
            return cancel_planning(run, show, cancelled)
        clarifications.append(answer)
    if cancelled is not None and cancelled():
        return cancel_planning(run, show, cancelled)
    try:
        details = "\n".join([request, *(turn["answer"] for turn in clarifications)])
        rules = declared_files(details, [*output_files, *plan.output_files], named_tool=True, workspace=run.workspace)
        file_check = FileVerification(run.workspace, rules) if rules else None
        if file_check:
            show("Output files to verify: " + "; ".join(rule.description() for rule in rules))
    except (OSError, ValueError) as error:
        return file_verification_failure(run, [str(error)], show)
    step = run.state.start(run.workspace, session_id=run.session, task_id=run.id, step=3)
    show("Step 3 | Review the command based on installed tool help")
    result = []
    code = run_command(step, arguments, confirm, show, writer_for(step), host=True, cancelled=cancelled,
                       observed=result, expected_binary=identity)
    if cancelled.expired():
        return cancel_planning(run, show, cancelled)
    if code:
        return stop("The task command did not finish successfully.", code=code)
    if file_check:
        return finish_task(run, result, None, None, expected_output, file_check, show, version=evidence["version"])
    if expected_output is not None:
        return finish_task(run, result, None, None, expected_output, None, show)
    run.transition("planning", "executed", "tool_command_exited", done=True)
    show("The tool exited successfully. No task result check was specified.")
    return 0


def cancel_planning(run, show, cancelled=None):
    if cancelled is not None and cancelled.expired():
        run.transition("planning awaiting_clarification", "timed_out", "task_deadline", done=True, result=124)
        show("The task time limit expired. No further action will start. Check completed steps for partial effects.")
        return 124
    run.transition("planning awaiting_clarification", "cancelled", "cancelled", done=True)
    show("Cancelled.")
    return 130


def finish_task(run, observed, criteria, expected_report, expected_output, file_check, show, message=None, *,
                version=None, required_artifacts=()):
    missing = missing_artifacts(required_artifacts, observed or (), run.workspace, final=True)
    if missing:
        run.transition("planning", "failed", "unverified_completion", done=True,
                       details={"reason": "artifacts_missing"})
        show("Required artifacts not verified: " + ", ".join(missing))
        return 2
    if file_check and (problems := file_check.problems(version)):
        return file_verification_failure(run, problems, show)
    if not observed:
        run.transition("planning", "failed", "unverified_completion", done=True,
                       details={"reason": "no_step_results"})
        show("Cannot verify task completion without observed step results.")
        return 2
    if expected_report is not None and not has_verified_report(observed, expected_report):
        run.transition("planning", "failed", "unverified_completion", done=True,
                       details={"reason": "report_missing"})
        show(f"Expected report was not verified: {expected_report}")
        return 2
    if expected_output is not None and not any(
        result.get("exit_code", 0) == 0 and expected_output in result.get("stdout", "") for result in observed
    ):
        run.transition("planning", "failed", "unverified_completion", done=True,
                       details={"reason": "expected_output_missing"})
        show("Expected text was not found in verified step output.")
        return 2
    event = "output_files_verified" if file_check else "completion_proposed"
    if criteria is not None and (missing := missing_results(criteria, observed)):
        if file_check and missing == ["files"]:
            run.transition("planning", "files_produced", "output_files_present", done=True)
            show("Verified output files: " + "; ".join(rule.description() for rule in file_check.rules))
            show("Files produced. A separate workspace file query was not observed.")
            if message:
                show(message)
            return 0
        run.transition("planning", "failed", "unverified_completion", done=True, details={
            "reason": "criteria_not_met",
            "operations": [operation for operation in criteria.operations if operation in missing],
            "report_missing": criteria.report in missing,
        })
        show("Completion criteria not met: " + ", ".join(missing))
        return 2
    if expected_output is not None:
        event = "output_completion_verified"
        show("Verified expected output.")
    if expected_report is not None:
        event = "report_completion_verified"
        show(f"Verified report: {expected_report}")
    if file_check:
        show("Verified output files: " + "; ".join(rule.description() for rule in file_check.rules))
        if any(not rule.checks_requested_content() for rule in file_check.rules):
            run.transition("planning", "files_produced", "output_files_present", done=True)
            show("Files produced. Some files have no expected content to compare against.")
            if message:
                show(message)
            return 0
    if required_artifacts:
        event = "task_completion_verified"
        show("Verified all requested workflow artifacts.")
    elif not (file_check or expected_output or expected_report):
        published = [row["artifact"] for row in observed if row.get("artifact")]
        published.extend(change["path"] for row in observed for change in row.get("changes", ())
                         if change["action"] in {"add", "edit"} and change["type"] == "file")
        if published:
            run.transition("planning", "files_produced", "output_files_present", done=True)
            show("Files produced: " + ", ".join(published) + ". The task goal has no independent result check.")
        else:
            run.transition("planning", "executed", "results_collected", done=True)
            show("Steps executed. The requested outcome has no independent result check.")
        if message:
            show(f"Planner summary: {message}")
        return 0
    run.transition("planning", "completed", event, done=True)
    if message:
        show(f"Planner summary: {message}")
    return 0


def apply_plan(run, plan, confirm, show, write, *, observed=None, correction=None, editable=False, offer_host=False,
               host=False, cancelled=None, sandbox=None, workspace_write=False,
               on_file_result=None, file_cache=None, user_request=""):
    if plan.operation == "fetch_https":
        if sandbox is not None:
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("Required OS isolation disables network access. No download was started.")
            return 2
        return run_fetch(run, plan.fetch, user_request, confirm, show, observed, cancelled)
    if plan.operation == "clarify":
        run.transition("planning", "clarification_required", "clarification_required", done=True)
        show(plan.message)
        return 2
    if plan.operation == "unsupported":
        run.transition("planning", "unsupported", "unsupported", done=True)
        show("This task is outside the supported execution scope.")
        show(SUPPORTED_TASKS)
        return 2
    if plan.operation == "listeners":
        if sandbox is not None:
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("Host listener inspection is unavailable in the network-isolated workspace.")
            return 2
        return listeners(run, plan.filename, confirm, show, observed=observed)
    if plan.operation == "log_archive":
        if sandbox is not None:
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("Writing a workspace archive is unavailable under the selected isolation profile.")
            return 2
        return archive_logs(run, plan.filename, plan.hours, confirm, show, observed=observed, cancelled=cancelled)
    if plan.operation == "project_csv":
        if sandbox is not None or plan.requires_isolation or plan.target_scope in {"guest", "host"}:
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("CSV projection reads the selected workspace. Use Default for this operation.")
            return 2
        return run_csv_projection(run, plan.projection, confirm, show, observed, cancelled)
    if plan.operation == "compare":
        if sandbox is not None:
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("Built-in comparisons cannot run under required OS isolation.")
            return 2
        return compare_inputs(run, plan.comparison, confirm, show, write, observed, cancelled)
    if plan.operation == "files":
        if sandbox is not None or plan.target_scope == "guest":
            run.transition("planning", "unsupported", "isolation_unavailable", done=True)
            show("The built-in workspace file reader is unavailable under the selected OS isolation profile.")
            return 2
        return workspace_files(run, plan.files, confirm, show, write, observed=observed, cancelled=cancelled,
                               on_file_result=on_file_result, file_cache=file_cache)
    if plan.operation == "command":
        if correction and correction["proposal"]["policy"] == "workspace":
            workspace_write = True
        return run_command(run, plan.argv, confirm, show, write, observed=observed, host=host,
                           cancelled=cancelled, sandbox=sandbox, require_isolation=plan.requires_isolation,
                           target_scope=plan.target_scope, standalone_task=observed is None,
                           export_name=plan.sandbox_output, diagnose_failure=plan.diagnose_failure,
                           workspace_write=workspace_write, correction=correction, editable=editable, offer_host=offer_host)
    return run_command(run, ["git", "status" if plan.operation == "git_status" else "--version"],
                       confirm, show, write, observed=observed, cancelled=cancelled, sandbox=sandbox,
                       workspace_write=workspace_write)


def run_fetch(run, fetch, user_request, confirm, show, observed, cancelled):
    operation = "fetch_https"
    try:
        parts = fetch.validate_scope(user_request)
        if not export_filename_valid(fetch.destination):
            raise ValueError("Choose a new .txt, .csv, .log, .md or .json file in the workspace root.")
        destination = run.workspace / fetch.destination
        if os.path.lexists(destination):
            raise ValueError("The destination already exists. Choose a new filename.")
        reviewed = run.workspace.stat()
    except (OSError, ValueError) as error:
        run.transition("planning", "invalid", "download_scope_invalid", operation, done=True)
        show(str(error))
        return 2
    details = {"policy": "restricted", "cwd": str(run.workspace), "url": fetch.url,
               "destination": str(destination), "output": f"up to {EXPORT_LIMIT} bytes in private staging",
               "effects": "one HTTPS GET to a public address; no redirects; review bytes before publication"}
    if not review(run, operation, details, "Download this URL? [y/N] ", confirm, show):
        return 1
    try:
        artifact = download(parts, cancelled)
    except InterruptedError:
        run.transition("running", "cancelled", "cancelled", operation, done=True)
        show("Download cancelled. No file was published.")
        return 130
    except (OSError, ValueError, http.client.HTTPException) as error:
        run.transition("running", "failed", "download_failed", operation, done=True)
        show(f"Download failed: {error}. No file was published.")
        return 1
    code = publish_reviewed_bytes(run, operation, fetch.destination, artifact, reviewed,
                                  confirm, show, cancelled, source="download")
    if code == 0 and observed is not None:
        observed.append({"operation": operation, "artifact": fetch.destination, "size": len(artifact),
                         "sha256": sha256(artifact).hexdigest(), "verification": "download_published"})
    return code


def run_csv_projection(run, selection, confirm, show, observed, cancelled):
    from .workspace_files import FileRequest, reviewed_selection

    operation = "project_csv"
    destination = run.workspace / selection.destination
    if os.path.lexists(destination):
        run.transition("planning", "invalid", "csv_destination_exists", operation, done=True)
        show(FILE_PLAN_ERRORS["csv_destination_exists"])
        return 2
    try:
        reviewed = run.workspace.stat()
        request = FileRequest(action="tail", path=selection.source)
        matches = reviewed_selection(run.workspace, reviewed, request, selection.source)
        if not matches:
            raise ValueError("The selected CSV is missing. Check the workspace and filename.")
        signature = matches[0][2]
    except (OSError, ValueError) as error:
        run.transition("planning", "invalid", "csv_selection_invalid", operation, done=True)
        show(str(error))
        return 2
    details = {"policy": "restricted", "cwd": str(run.workspace), "source": selection.source,
               "destination": str(destination), "columns": selection.columns,
               "effects": "read one workspace CSV; review the projected bytes before creating the new file"}
    if not review(run, operation, details, "Read and project these columns? [y/N] ", confirm, show):
        return 1
    try:
        data, rows = project_csv(run.workspace, reviewed, selection, signature, EXPORT_LIMIT)
    except (OSError, ValueError, csv.Error) as error:
        run.transition("running", "failed", "csv_projection_failed", operation, done=True)
        show(str(error))
        return 1
    code = publish_reviewed_bytes(run, operation, selection.destination, data, reviewed,
                                  confirm, show, cancelled, source="CSV projection")
    if code == 0:
        show(f"Published {rows} data rows with columns {', '.join(selection.columns)}.")
        if observed is not None:
            observed.append({"operation": operation, "artifact": selection.destination,
                             "verification": "csv_projection_published", "rows": rows, "columns": selection.columns})
    return code
