import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx
from openai import OpenAI

from deepseek_fixture import deepseek_http_fixture
from shell_agent.chat import chat_client, reply
from shell_agent.planner import plan_task, suggest_correction, summarize_failure
from shell_agent.providers import PROVIDERS, select_model


class ProviderTests(unittest.TestCase):
    def test_each_service_sends_only_its_own_credentials_and_options(self):
        def capture(request):
            body = json.loads(request.content)
            self.assertEqual(request.url, model.base_url + "/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer " + key)
            self.assertEqual(body["model"], model.name)
            self.assertEqual("thinking" in body, name == "deepseek")
            self.assertEqual("response_format" in body, name not in ("anthropic", "custom"))
            if name != "openai":
                self.assertNotEqual(request.headers.get("openai-project"), "private-project")
            return httpx.Response(200, json={"choices": [{"message": {
                "role": "assistant", "content": '{"explanation":"Local preview","command":["git","status"]}'
            }}]})

        def client(**kwargs):
            return OpenAI(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(capture)))

        env = {s.variable: "fake-" + name for name, s in PROVIDERS.items() if s.variable}
        env.update(OPENAI_PROJECT_ID="private-project", OPENAI_BASE_URL="https://unrelated.invalid/v1",
                   SHELL_AGENT_BASE_URL="https://another.example/v1")
        with patch.dict(os.environ, env, clear=True), patch("shell_agent.chat.OpenAI", side_effect=client):
            for name in PROVIDERS:
                with self.subTest(provider=name):
                    model = select_model("model-id" if name == "custom" else None, name)
                    key = name if name in ("ollama", "lmstudio") else "fake-" + name
                    with chat_client(None, model) as current:
                        result = reply(current, [{"role": "user", "content": "Return JSON"}], model=model)
                    self.assertEqual(result.command, ["git", "status"])

    def test_no_forwarding_to_a_different_service_or_custom_endpoint(self):
        with patch.dict(os.environ, {"SHELL_AGENT_API_KEY": "custom-key", "SHELL_AGENT_BASE_URL": "https://a.test/v1/",
                                     "OPENAI_API_KEY": "separate", "DEEPSEEK_API_KEY": ""}, clear=True):
            a = select_model("test", "custom", "https://a.test/v1")
            b = select_model("test", "custom", "https://a.test/other")
            self.assertNotEqual(a.credential, b.credential)
            self.assertEqual(a.environment_key(), "custom-key")
            self.assertIsNone(b.environment_key())
            self.assertEqual(select_model(provider="openai").credential, ("Shell Agent V2 / openai", "OpenAI API key"))
            with self.assertRaisesRegex(ValueError, "DEEPSEEK_API_KEY"):
                select_model().require_key()
            with self.assertRaisesRegex(ValueError, "requires --provider custom"):
                select_model("test", "openai", a.base_url)
            for url in ("http://public.example", "https://user:key@example.com", "https://a.test?q=2",
                        "https://a.test#secret", "http://localhost.evil/v1", "http://localhost:99999/v1"):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    select_model("test", "custom", url)
            self.assertEqual(select_model("local", "custom", "http://[::1]:8000/v1/").base_url, "http://[::1]:8000/v1")

    def test_selected_model_survives_planning_correction_and_diagnosis(self):
        model = select_model("gpt-5.4-mini", "openai")
        answers = iter(['{"operation":"git_version"}', '{"explanation":"Correct flag","arguments":["--version"]}',
                        "The flag is invalid."])
        requests = []

        def response(request):
            self.assertEqual(request.url.host, "api.openai.com")
            self.assertEqual(request.headers["authorization"], "Bearer fixture")
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": next(answers)}}]})

        def client(**kwargs):
            return OpenAI(**kwargs, http_client=httpx.Client(transport=httpx.MockTransport(response)))

        failure = dict(proposal=dict(executable="git", arguments=["--bad"], cwd=".", policy="host"),
                       exit_code=1, stderr="unknown flag", output_truncated=False)
        with patch("shell_agent.planner.OpenAI", side_effect=client):
            plan = plan_task("Git version", model, api_key="fixture")
            fix = suggest_correction("fixture", model, "Git version", failure)
            message = summarize_failure("fixture", model, "Git version", failure)
        self.assertEqual((plan.operation, fix.arguments, message), ("git_version", ["--version"], "The flag is invalid."))
        self.assertEqual([request["model"] for request in requests], [model.name] * 3)
        self.assertNotIn("response_format", requests[-1])

    def test_custom_service_from_cli_with_mocked_local_response(self):
        with TemporaryDirectory() as root, deepseek_http_fixture(lambda _: {"operation": "git_version"}) as (env, received):
            env = dict(os.environ, **env, LOCALAPPDATA=root, XDG_STATE_HOME=root, SHELL_AGENT_API_KEY="explicit-fixture")
            result = subprocess.run(
                [sys.executable, "-m", "shell_agent", "task", "--provider", "custom", "--model", "local-id",
                 "Check Git version."], input="n\n", text=True, cwd=root, env=env, capture_output=True, timeout=30,
            )
            self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
            self.assertEqual([item["model"] for item in received], ["local-id"])
            self.assertIn("Run once?", result.stdout)

    def test_invalid_cmdlet_plan_gets_one_correction_on_the_selected_provider(self):
        model = select_model(provider="openai")
        cmdlet = json.dumps({"operation": "command", "argv": ["Get-Date"]})
        issue = "This cmdlet requires PowerShell."
        with patch("shell_agent.planner.windows_command_issue", return_value=issue), patch(
            "shell_agent.planner.model_content", return_value=cmdlet
        ) as request:
            with self.assertRaisesRegex(ValueError, "requires PowerShell"):
                plan_task("Show the current date.", model, api_key="fixture")
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args.args[1], model)
            self.assertIn(issue, request.call_args.args[2][-1]["content"])
