"""Loopback DeepSeek responses for CLI subprocess tests."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading


@contextmanager
def deepseek_http_fixture(plan_for):
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(request)
            content = json.dumps(plan_for(request))
            payload = json.dumps({
                "id": "local", "object": "chat.completion", "created": 0,
                "model": request["model"],
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": content}}],
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    with TemporaryDirectory() as hook, HTTPServer(("127.0.0.1", 0), Handler) as server:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        (Path(hook) / "sitecustomize.py").write_text(
            "from dataclasses import replace\nfrom shell_agent.providers import PROVIDERS\n"
            f"PROVIDERS['deepseek'] = replace(PROVIDERS['deepseek'], url={endpoint!r})\n",
            encoding="utf-8",
        )
        path = os.environ.get("PYTHONPATH")
        env = {
            "DEEPSEEK_API_KEY": "fixture", "NO_PROXY": "127.0.0.1", "SHELL_AGENT_BASE_URL": endpoint,
            "PYTHONPATH": os.pathsep.join([hook, path]) if path else hook,
        }
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield env, received
        finally:
            server.shutdown()
            thread.join()
