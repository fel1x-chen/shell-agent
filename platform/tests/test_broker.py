"""Run first against an empty, disposable pilot queue on the Linux worker."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_team import SUBMIT, TASK, TeamAPI, decision


@unittest.skipUnless(sys.platform == "linux" and os.getenv("SHELL_TEAM_BROKER_TEST") == "1",
                     "Requires a disposable RabbitMQ instance and native Linux isolation.")
class Broker(TeamAPI):
    def test_duplicate_delivery_after_unacknowledged_launch(self):
        import delivery
        import pika
        import worker

        directory = Path(os.environ["SHELL_TEAM_TOKENS"])
        token = (directory / "linux-01.jwt").read_text().strip()
        url = (directory / "worker.env").read_text().strip().split("=", 1)[1]
        queue = delivery.QUEUE
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        snapshot = Path(temp.name)
        (snapshot / "app.log").write_bytes(TASK["cases"][0]["input"].encode())
        with closing(pika.BlockingConnection(pika.URLParameters(url))) as connection:
            channel = connection.channel()
            info = channel.queue_declare(queue, durable=True).method
            self.assertEqual((info.consumer_count, info.message_count), (0, 0))
            request = {"workspace_id": "count", "argv": TASK["argv"]}
            run = self.call("alice", SUBMIT, request, key=uuid4().hex, status=201)
            run_id = run["run_id"]
            path = "/runs/" + run_id
            worker.poll(token, snapshot, run_id)
            approval = decision(self.call("bob", path))

            def approve(i):
                return self.http(("bob", "carol")[i % 2], path + "/decisions", approval)[0]

            with ThreadPoolExecutor(max_workers=32) as pool:
                self.assertEqual(sorted(pool.map(approve, range(100))), [200] + [409] * 99)
            deadline = monotonic() + 10
            while not channel.queue_declare(queue, passive=True).method.message_count:
                if monotonic() >= deadline:
                    self.fail("Approved job was not delivered")
                sleep(.1)
            message, props, body = channel.basic_get(queue)
            self.assertEqual(json.loads(body), {"run_id": run_id, "revision": 1})
            self.assertEqual(props.delivery_mode, 2)
            channel.basic_nack(message.delivery_tag, requeue=True)

            # Drop the channel before RabbitMQ receives the acknowledgment.
            popen = worker.engine.subprocess.Popen
            approved = [str(Path(TASK["argv"][0]).resolve()), *TASK["argv"][1:]]

            def launches():
                # The preflight probe also starts a process. Count the reviewed payload only.
                return [list(c.args[0][-len(approved):]) for c in starts.call_args_list
                        if "/usr/bin/prlimit" in c.args[0]]

            with patch.object(worker.engine.subprocess, "Popen", wraps=popen) as starts:
                with patch.object(channel, "basic_ack", side_effect=lambda **kw: channel.close()):
                    self.assertTrue(delivery.consume_one(channel, token, snapshot))
                self.assertEqual(launches(), [approved])
                second = connection.channel()
                envelope, _, again = second.basic_get(queue)
                self.assertTrue(envelope.redelivered)
                self.assertEqual(again, body)
                second.basic_nack(envelope.delivery_tag, requeue=True)
                for _ in range(99):
                    second.basic_publish("", queue, body)
                for _ in range(100):
                    self.assertTrue(delivery.consume_one(second, token, snapshot))
                self.assertFalse(delivery.consume_one(second, token, snapshot))
                self.assertEqual(launches(), [approved])
            result = self.call("alice", path)["result"]
            self.assertEqual(result["verification"], "passed")
            history = self.call("auditor", path + "/events")["events"]
            self.assertEqual([e["event"] for e in history],
                             ["submitted", "prepared", "approved", "launch_intent", "reported"])


if __name__ == "__main__":
    unittest.main()
