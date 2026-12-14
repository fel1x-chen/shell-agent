import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import httpx
from openai import OpenAI

from deepseek_fixture import deepseek_http_fixture

from shell_agent.planner import TaskPlan, plan_task
from shell_agent.execution import ProcessResult
from shell_agent.tasks import has_verified_report, natural_task, run_command


class PlannerTests(unittest.TestCase):
    def test_generated_commands_share_direct_review(self):
        with TemporaryDirectory() as folder:
            for argv, answer, code, marker in (
                (["git", "status", "--short"], "n\n", 1, "Declined. No process started."),
                (["git", "--version"], "y\n", 0, "git version "),
            ):
                def reply(request):
                    return {"operation": "command", "filename": None, "argv": argv}

                with self.subTest(argv=argv), deepseek_http_fixture(reply) as (provider, requests):
                    env = {**os.environ, **provider, "LOCALAPPDATA": folder, "XDG_STATE_HOME": folder}
                    previews = []
                    for entry in (["task", "Perform the requested operation"], ["run", *argv]):
                        result = subprocess.run([sys.executable, "-m", "shell_agent", *entry],
                                                cwd=folder, env=env, input=answer, text=True,
                                                capture_output=True, timeout=30)
                        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
                        self.assertIn(marker, result.stdout)
                        self.assertIn(json.dumps(argv[-1]), result.stdout)
                        preview, _ = json.JSONDecoder().raw_decode(result.stdout[result.stdout.index("{"):])
                        previews.append(preview)
                    self.assertEqual(previews[0], previews[1])
                    self.assertEqual(len(requests), 1)

    def test_cli_clarification_resumes_verified_steps_and_can_cancel(self):
        from shell_agent.state import State, state_folder

        question = "Which file should I read?"
        cases = (("a.txt", 0, "executed"), ("/cancel", 130, "cancelled"))
        for answer, code, phase in cases:
            with self.subTest(answer=answer), TemporaryDirectory() as folder:
                workspace = Path(folder) / "workspace"
                workspace.mkdir()
                (workspace / "a.txt").write_bytes(b"verified file content")
                proposals = iter((
                    {"operation": "git_version", "criteria": {"operations": ["git_version", "files"], "report": None}},
                    {"operation": "clarify", "message": question},
                    {"operation": "files", "files": {"action": "tail", "path": "a.txt"}},
                    {"operation": "complete", "message": "Read the requested file."},
                ))
                with deepseek_http_fixture(lambda _: next(proposals)) as (provider, requests):
                    env = {**os.environ, **provider, "LOCALAPPDATA": folder, "XDG_STATE_HOME": folder}
                    process = subprocess.run(
                        [sys.executable, "-m", "shell_agent", "task", "--stepwise", "Check Git and read the file."],
                        cwd=workspace, env=env, input=f"y\n{answer}\ny\n", encoding="utf-8", capture_output=True,
                        timeout=30,
                    )
                self.assertEqual(process.returncode, code, process.stdout + process.stderr)
                self.assertIn(question, process.stdout)
                with patch.dict(os.environ, {"LOCALAPPDATA": folder, "XDG_STATE_HOME": folder}):
                    state = State(state_folder())
                    try:
                        parent, *steps = state.history(state.active_session_id())
                        self.assertEqual(parent["phase"], phase)
                        self.assertEqual([step["step"] for step in steps], [1, 2] if code == 0 else [1])
                        self.assertTrue(all(step["task_id"] == parent["id"] for step in steps))
                    finally:
                        state.db.close()
                self.assertEqual(len(requests), 4 if code == 0 else 2)
                if code == 0:
                    payload = json.loads(requests[2]["messages"][-1]["content"])
                    self.assertEqual(payload["request"], "Check Git and read the file.")
                    self.assertEqual(payload["clarifications"], [{"question": question, "answer": answer}])
                    self.assertEqual(payload["criteria"]["operations"], ["git_version", "files"])
                    self.assertEqual([step["operation"] for step in payload["observed"]], ["git_version"])
                    self.assertIn("verified file content", process.stdout)

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": "unused"})
    @patch("shell_agent.planner.OpenAI")
    def test_requires_deepseek_configuration(self, client):
        with self.assertRaisesRegex(ValueError, "Set DEEPSEEK_API_KEY"):
            plan_task("Show Git version", None)
        with self.assertRaisesRegex(ValueError, "must name a DeepSeek model"):
            plan_task("Show Git version", "gpt-example")
        client.assert_not_called()

    @patch.dict(os.environ, {"DEEPSEEK_API_KEY": "fixture"})
    def test_deepseek_default(self):
        prompts = []

        def reply(request):
            body = json.loads(request.content)
            prompts.append(body["messages"])
            self.assertEqual(request.url.host, "api.deepseek.com")
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant",
                "content": '{"operation":"listeners","filename":"ports.json"}'}}]})

        def client(**kwargs):
            return OpenAI(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(reply)))

        with patch("shell_agent.planner.OpenAI", side_effect=client):
            for request in ("List listening ports and save to ports.json",
                            "看看哪些程序在监听端口，把结果存成 ports.json"):
                plan = plan_task(request, None)
                self.assertEqual((plan.operation, plan.filename), ("listeners", "ports.json"))
                plan_task(request, None, use_references=False)
        for enabled, disabled in zip(prompts[::2], prompts[1::2]):
            self.assertEqual(enabled[-1], disabled[-1])
            self.assertNotIn("docs/tcp-listener-guide.md", enabled[0]["content"])
            self.assertEqual(enabled[-2]["role"], "user")
            enabled = enabled[-2]["content"]
            self.assertIn("docs/tcp-listener-guide.md", enabled)
            self.assertNotIn("docs/log-archive-guide.md", enabled)
            self.assertNotIn("docs/tcp-listener-guide.md", str(disabled))

    def test_hosted_plan_uses_local_approval(self):
        def plan_for(request):
            user = request["messages"][-1]["content"]
            if user.startswith("{"):
                step = json.loads(user)
                count = len(step["observed"])
                if step["request"] in {"Require an export in this run.", "Check version output."} and count:
                    plan = {"operation": "complete", "filename": None,
                            "message": step.get("expected_output", "Already exported.")}
                elif step["request"] == "Check listeners, then Git version if none.":
                    if not count:
                        plan = {"operation": "listeners", "filename": None,
                                "criteria": {"operations": ["listeners", "git_version"], "report": None}}
                    elif step["observed"][0].get("listener_count") == 0:
                        plan = {"operation": "git_version", "filename": None}
                    else:
                        plan = {"operation": "unsupported", "filename": None}
                elif step["request"] == "Export a report to goal.json.":
                    plan = {
                        0: {"operation": "listeners", "filename": "goal.json",
                            "criteria": {"operations": [], "report": "goal.json"}},
                        2: {"operation": "complete", "filename": None, "message": "Report published."},
                    }[count]
                elif step["request"] == "Show Git version and status.":
                    plan = {
                        0: {"operation": "git_version", "filename": None,
                            "criteria": {"operations": ["git_version", "git_status"], "report": None}},
                        1: {"operation": "complete", "filename": None, "message": "Done.",
                            "criteria": {"operations": ["git_version"], "report": None}},
                    }[count]
                elif step["request"] == "Check invalid proposal after version.":
                    plan = {
                        0: {"operation": "git_version", "filename": None},
                        1: {"operation": "git_version", "filename": "invalid.json"},
                    }[count]
                elif step["request"] == "Check failure before export.":
                    plan = {
                        0: {"operation": "git_version", "filename": None},
                        1: {"operation": "git_status", "filename": None},
                        2: {"operation": "listeners", "filename": "must-not-exist.json"},
                    }[count]
                else:
                    plan = {
                        0: {"operation": "git_version", "filename": None},
                        1: {"operation": "listeners", "filename": "ports.json"},
                        3: {"operation": "complete", "filename": None, "message": "Reviewed the results."},
                    }[count]
                if count == 0 and step["request"] in {
                    "Show Git version.", "Check failure before export.", "Check invalid proposal after version."
                }:
                    plan["criteria"] = {"operations": ["git_version", "git_status"], "report": None}
            else:
                plan = {"operation": "listeners", "filename": "ports.json"}
            return plan

        with TemporaryDirectory() as folder, deepseek_http_fixture(plan_for) as (provider, received):
            env = dict(os.environ, LOCALAPPDATA=folder, HOME=folder, XDG_STATE_HOME=folder,
                       PYTHONIOENCODING="utf-8", **provider)
            request = "列一下 TCP 监听情况，导出到 ports.json"
            result = subprocess.run([sys.executable, "-m", "shell_agent", "task",
                                     request], input="n\n",
                                    cwd=folder, capture_output=True, encoding="utf-8",
                                    env=env, timeout=30)
            self.assertFalse((Path(folder) / "ports.json").exists())
            stepwise = subprocess.run([sys.executable, "-m", "shell_agent", "task",
                                       "--stepwise", "--expect-report", "ports.json",
                                       "Show Git version and export listeners to ports.json."],
                                      input="y\ny\ny\n", cwd=folder, capture_output=True,
                                      encoding="utf-8", env=env, timeout=30)
            declined = subprocess.run([sys.executable, "-m", "shell_agent", "task",
                                        "--stepwise", "Show Git version."],
                                       input="n\n", cwd=folder, capture_output=True,
                                       encoding="utf-8", env=env, timeout=30)
            failed = subprocess.run([sys.executable, "-m", "shell_agent", "task",
                                     "--stepwise", "Check failure before export."],
                                    input="y\ny\ny\ny\n", cwd=folder, capture_output=True,
                                    encoding="utf-8", env=env, timeout=30)
            missing = subprocess.run([sys.executable, "-m", "shell_agent", "task",
                                      "--stepwise", "--expect-report", "ports.json",
                                      "Require an export in this run."],
                                     input="y\n", cwd=folder, capture_output=True,
                                     encoding="utf-8", env=env, timeout=30)
            output_results = []
            for expected in ("git version", "output-only-in-the-model-summary"):
                output_results.append(subprocess.run(
                    [sys.executable, "-m", "shell_agent", "task",
                     "--stepwise", "--expect-output", expected, "Check version output."],
                    input="y\n", cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30,
                ))
            invalid = subprocess.run(
                [sys.executable, "-m", "shell_agent", "task",
                 "--stepwise", "Check invalid proposal after version."],
                input="y\ny\n", cwd=folder, capture_output=True,
                encoding="utf-8", env=env, timeout=30,
            )
            history = subprocess.run(
                [sys.executable, "-m", "shell_agent", "session", "history"],
                cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30, check=True,
            )
            inferred = subprocess.run(
                [sys.executable, "-m", "shell_agent", "task",
                 "--stepwise", "Export a report to goal.json."],
                input="y\ny\n", cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30,
            )
            premature = subprocess.run(
                [sys.executable, "-m", "shell_agent", "task",
                 "--stepwise", "Show Git version and status."],
                input="y\n", cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30,
            )
            empty_snapshot_script = """
import sys
from unittest.mock import patch
from shell_agent.__main__ import main

sys.argv = ["shell-agent", "task", "--stepwise",
            "Check listeners, then Git version if none."]
snapshot = {"observed_at": "2026-12-06T00:00:00+00:00", "partial": False, "listeners": []}
with patch("shell_agent.tasks.snapshot", return_value=snapshot):
    raise SystemExit(main())
"""
            empty_result = subprocess.run(
                [sys.executable, "-c", empty_snapshot_script], input="y\ny\n",
                cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30,
            )
            empty_history = subprocess.run(
                [sys.executable, "-m", "shell_agent", "session", "history"],
                cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30, check=True,
            )
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(len(received), 20)
            session_id = result.stdout.split()[1]
            self.assertIn(session_id, received[0]["messages"][0]["content"])
            self.assertEqual(received[0]["messages"][-1]["content"], request)
            self.assertEqual(received[0]["response_format"], {"type": "json_object"})
            self.assertTrue(all(record["model"] == "deepseek-flash" for record in received))
            self.assertIn("Collect snapshot?", result.stdout)
            self.assertEqual(stepwise.returncode, 0, stepwise.stdout + stepwise.stderr)
            self.assertIn("Verified report: ports.json", stepwise.stdout)
            self.assertEqual(json.loads(received[1]["messages"][-1]["content"])["expected_report"],
                             "ports.json")
            self.assertEqual(missing.returncode, 2, missing.stdout + missing.stderr)
            self.assertIn("Expected report was not verified: ports.json", missing.stdout)
            self.assertNotIn("Planner summary:", missing.stdout)
            matched, unmatched = output_results
            self.assertEqual(matched.returncode, 0, matched.stdout + matched.stderr)
            self.assertIn("Verified expected output.", matched.stdout)
            self.assertEqual(unmatched.returncode, 2, unmatched.stdout + unmatched.stderr)
            self.assertIn("Expected text was not found in verified step output.", unmatched.stdout)
            self.assertNotIn("Planner summary:", unmatched.stdout)
            self.assertEqual(json.loads(received[9]["messages"][-1]["content"])["expected_output"],
                             "git version")
            self.assertEqual(declined.returncode, 1, declined.stdout + declined.stderr)
            sent = [json.loads(r["messages"][-1]["content"])["observed"] for r in received[1:]]
            self.assertEqual(sent[0], [])
            self.assertEqual(sent[1][0]["exit_code"], 0)
            self.assertIn("git version", sent[1][0]["stdout"])
            self.assertEqual(sent[1][0]["verification"], "git_version_output")
            self.assertEqual(sent[2][-1], {"operation": "export", "artifact": "ports.json",
                                         "verification": "report_read_back_and_published"})
            self.assertEqual(sent[3], [])
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn("git version", failed.stdout)
            self.assertIn("not a git repository", failed.stderr)
            self.assertNotIn("Step 3", failed.stdout)
            self.assertEqual(sent[4], [])
            self.assertEqual(sent[5][0]["operation"], "git_version")
            self.assertEqual(invalid.returncode, 2, invalid.stdout + invalid.stderr)
            self.assertIn("The model returned an invalid task plan.", invalid.stdout)
            self.assertNotIn("Step 2", invalid.stdout)
            invalid_requests = [
                message["observed"] for record in received[1:]
                if (message := json.loads(record["messages"][-1]["content"]))["request"]
                == "Check invalid proposal after version."
            ]
            self.assertEqual(invalid_requests[0], [])
            self.assertEqual(invalid_requests[1][0]["verification"], "git_version_output")
            parent, child = json.loads(history.stdout)[-2:]
            self.assertEqual(parent["phase"], "failed")
            self.assertEqual(parent["events"][-1]["event"], "planning_failed")
            self.assertEqual(child["phase"], "completed")
            self.assertEqual(child["output"], [])
            self.assertFalse((Path(folder) / "invalid.json").exists())
            self.assertFalse((Path(folder) / "must-not-exist.json").exists())
            self.assertIn("listeners", json.loads((Path(folder) / "ports.json").read_text()))
            self.assertEqual(inferred.returncode, 0, inferred.stdout + inferred.stderr)
            self.assertIn("Files produced: goal.json.", inferred.stdout)
            self.assertTrue((Path(folder) / "goal.json").is_file())
            self.assertEqual(premature.returncode, 2, premature.stdout + premature.stderr)
            self.assertIn("Completion criteria not met: git_status", premature.stdout)
            final_request = json.loads(received[-3]["messages"][-1]["content"])
            self.assertEqual(final_request["criteria"]["operations"], ["git_version", "git_status"])
            self.assertEqual(empty_result.returncode, 0, empty_result.stdout + empty_result.stderr)
            self.assertEqual(empty_result.stdout.count("[y/N]"), 2)
            self.assertIn('"listeners": []', empty_result.stdout)
            self.assertIn("git version", empty_result.stdout)
            empty_observed = json.loads(received[-1]["messages"][-1]["content"])["observed"]
            self.assertEqual(len(empty_observed), 1)
            self.assertEqual(empty_observed[0]["listener_count"], 0)
            self.assertEqual(empty_observed[0]["verification"], "snapshot_collected")
            task, query, fallback = json.loads(empty_history.stdout)[-3:]
            self.assertEqual(task["phase"], "executed")
            self.assertEqual(task["events"][-1]["event"], "results_collected")
            self.assertEqual(query["events"][-1]["event"], "collected")
            self.assertEqual(query["output"], [])
            self.assertEqual(fallback["events"][-1]["event"], "exited")


    def test_stepwise_interruption_stops_before_dependent_export(self):
        # Run the production CLI and real child. Inject SIGINT at the wait boundary for portability.
        script = r"""
import signal
import subprocess
import sys
from time import monotonic, sleep
from pathlib import Path
from unittest.mock import patch
from shell_agent.__main__ import main
from shell_agent.execution import Proposal, propose
from shell_agent.planner import CompletionCriteria, TaskPlan

plans = [
    TaskPlan(operation="git_version", filename=None,
             criteria=CompletionCriteria(operations=["git_version", "git_status"], report=None)),
    TaskPlan(operation="git_status", filename=None),
    TaskPlan(operation="listeners", filename="must-not-exist.json"),
]

def fixture_proposal(command, cwd, *, host=False):
    if command == ["git", "status"]:
        return Proposal(Path(sys.executable),
                        ("-c", "from pathlib import Path; import time; "
                         "print('partial output', flush=True); Path('child-ready').touch(); time.sleep(60)"),
                        cwd)
    return propose(command, cwd, host=host)

mode = sys.argv[1]
from shell_agent.execution import drain

def fixture_drain(stream, buffer):
    if mode == "cancelled" and Path("child-ready").exists():
        signal.raise_signal(signal.SIGINT)
    return drain(stream, buffer)

sys.argv = ["shell-agent", "task", "--stepwise", "Check interruption before export."]
with patch("shell_agent.planner.plan_task", side_effect=plans) as planner, patch(
    "shell_agent.tasks.propose", side_effect=fixture_proposal
), patch("shell_agent.execution.drain", fixture_drain):
    code = main()
    if planner.call_count != 2:
        raise AssertionError(f"Unexpected number of planner calls: {planner.call_count}")
raise SystemExit(code)
"""
        for phase, exit_code in (("timed_out", 124), ("cancelled", 130)):
            with self.subTest(phase=phase), TemporaryDirectory() as folder:
                env = dict(os.environ, LOCALAPPDATA=folder, HOME=folder, XDG_STATE_HOME=folder,
                           PYTHONIOENCODING="utf-8")
                result = subprocess.run([sys.executable, "-c", script, phase], input="y\ny\ny\ny\n",
                                        cwd=folder, capture_output=True, encoding="utf-8", env=env, timeout=30)
                self.assertEqual(result.returncode, exit_code, result.stdout + result.stderr)
                self.assertNotIn("Step 3", result.stdout)
                self.assertFalse((Path(folder) / "must-not-exist.json").exists())

                history = subprocess.run([sys.executable, "-m", "shell_agent", "session", "history"],
                                         cwd=folder, capture_output=True, encoding="utf-8", env=env,
                                         timeout=10, check=True)
                parent, first, second = json.loads(history.stdout)
                self.assertEqual(parent["phase"], "stopped")
                self.assertEqual(parent["events"][-1]["event"], "step_stopped")
                self.assertEqual(parent["events"][-1]["result"], exit_code)
                self.assertEqual(first["phase"], "completed")
                self.assertEqual(first["output"], [])
                self.assertEqual(second["phase"], phase)
                self.assertEqual([event["event"] for event in second["events"]][-2:],
                                 ["termination_requested", phase])
                self.assertEqual(second["output"], [])
                self.assertNotEqual(second["events"][-1]["result"], 0)

    def test_non_execution_results_bypass_approval(self):
        for operation, phase in (("clarify", "clarification_required"), ("complete", "failed"),
                                 ("unsupported", "unsupported")):
            with self.subTest(operation=operation):
                message = None if operation == "unsupported" else "Check the result."
                plan = TaskPlan(operation=operation, filename=None, message=message)
                run, confirm, show, write = (Mock() for _ in range(4))
                with patch("shell_agent.planner.plan_task", return_value=plan):
                    self.assertEqual(natural_task(run, "request", None, confirm, show, write), 2)
                self.assertEqual(run.transition.call_args.args[1], phase)
                confirm.assert_not_called()
                write.assert_not_called()

    def test_host_temporary_target_cannot_be_substituted_with_guest_data(self):
        from shell_agent.planner import TaskPlan
        from shell_agent.state import State
        from shell_agent.tasks import natural_task

        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = temp.name
        state = State(Path(folder))
        self.addCleanup(state.db.close)
        run = state.start(Path(folder))
        proposal = TaskPlan(operation="command", argv=["powershell", "-Command", "echo $env:TEMP"])
        with patch("shell_agent.planner.plan_task", return_value=proposal), patch(
            "shell_agent.tasks.sandbox_backend"
        ) as backend:
            messages = []
            confirm = Mock()
            code = natural_task(run, "检查当前用户临时目录的大小", None, confirm, messages.append, Mock())
        self.assertEqual(code, 2)
        self.assertIn("host computer", messages[-1])
        self.assertEqual(state.history(run.session)[-1]["phase"], "clarification_required")
        confirm.assert_not_called()
        backend.assert_not_called()

    def test_rejects_incompatible_planner_payloads(self):
        for fields in (
            dict(operation="command", filename=None, argv=[]),
            dict(operation="command", filename=None, argv=["tool", "bad\x00argument"]),
            dict(operation="git_version", filename=None, argv=["unexpected"]),
            dict(operation="clarify", filename=None, message=" "),
            dict(operation="complete", filename="report.json", message="Done"),
            dict(operation="git_status", filename=None, message="Done"),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                TaskPlan(**fields)


    def test_zero_exit_can_verify_empty_status_but_not_empty_version(self):
        for command, status, event in (
            (["git", "status"], 0, "exited"),
            (["git", "--version"], 1, "verification_failed"),
        ):
            with self.subTest(command=command):
                run = Mock()
                observed = []
                result = ProcessResult(0, b"", b"", 0.01, False)
                proposal = Mock()
                proposal.details.return_value = {}
                with patch("shell_agent.tasks.propose", return_value=proposal), patch(
                    "shell_agent.tasks.execute", return_value=(result, "exited")
                ):
                    code = run_command(run, command, lambda _: True, Mock(), Mock(), observed=observed)
                self.assertEqual(code, status)
                self.assertEqual(run.transition.call_args.args[2], event)
                if status == 0:
                    self.assertEqual(observed[0]["stdout"], "")
                else:
                    self.assertEqual(observed, [])

    def test_has_verified_report_requires_matching_verified_export(self):
        export = {
            "operation": "export",
            "artifact": "ports.json",
            "verification": "report_read_back_and_published",
        }
        cases = [
            ("empty", [], False),
            ("collection only", [{"operation": "listeners", "verification": "snapshot_collected"}], False),
            ("wrong filename", [dict(export, artifact="other.json")], False),
            ("unverified", [dict(export, verification="failed")], False),
            ("verified", [export], True),
        ]
        for label, observed, expected in cases:
            with self.subTest(label=label):
                self.assertEqual(has_verified_report(observed, "ports.json"), expected)
