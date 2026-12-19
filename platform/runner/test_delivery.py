"""Exercise queue boundaries without RabbitMQ or API credentials."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch

import delivery
import worker


ID = "a" * 32
MESSAGE = {"run_id": ID, "revision": 2}
JOB = {**MESSAGE, "action": "claim"}


class DeliveryTests(TestCase):
    def setUp(self):
        self.channel = Mock()
        self.message = Mock(delivery_tag=7), None, json.dumps(MESSAGE).encode()
        self.channel.basic_get.return_value = self.message
        jobs = patch.object(worker, "jobs", return_value=[JOB])
        process = patch.object(worker, "process")
        self.jobs = jobs.start()
        self.process = process.start()
        self.addCleanup(jobs.stop)
        self.addCleanup(process.stop)

    def consume(self):
        return delivery.consume_one(self.channel, "token", "snapshot")

    def test_ack_after_processing_and_recheck_on_redelivery(self):
        self.process.side_effect = lambda *_: self.channel.basic_ack.assert_not_called()
        self.jobs.side_effect = [[JOB], []]
        self.assertTrue(self.consume())
        self.jobs.assert_called_once_with("token", ID)
        self.channel.basic_get.assert_called_once_with(queue=delivery.QUEUE, auto_ack=False)
        self.channel.basic_ack.assert_called_once_with(delivery_tag=7)
        self.assertTrue(self.consume())
        self.assertEqual(self.channel.basic_ack.call_count, 2)
        self.process.assert_called_once_with("token", JOB, "snapshot")

    def test_malformed_notification_rejected_without_lookup(self):
        for body in (b"bad", b"[]", b"{}", b" " * 257, b"\xff",
                     json.dumps({**MESSAGE, "revision": True}).encode(),
                     json.dumps({**MESSAGE, "run_id": ""}).encode(),
                     json.dumps({**MESSAGE, "argv": ["other"]}).encode()):
            with self.subTest(body=body):
                self.channel.basic_get.return_value = self.message[:2] + (body,)
                self.assertTrue(self.consume())
                self.channel.basic_reject.assert_called_once_with(delivery_tag=7, requeue=False)
                self.channel.basic_reject.reset_mock()
        self.channel.basic_ack.assert_not_called()
        self.jobs.assert_not_called()

    def test_only_live_claim_for_this_revision_can_proceed(self):
        self.jobs.return_value = [
            {**JOB, "run_id": "b" * 32}, {**JOB, "revision": 3},
            {**JOB, "action": "prepare"}, {**JOB, "action": "cancel"},
        ]
        self.consume()
        self.process.assert_not_called()
        self.channel.basic_ack.assert_called_once_with(delivery_tag=7)

    def test_claim_conflict_is_final_but_transport_loss_leaves_delivery_pending(self):
        self.process.side_effect = [TimeoutError, worker.APIError(503), worker.APIError(409)]
        with self.assertRaises(TimeoutError):
            self.consume()
        with self.assertRaises(worker.APIError):
            self.consume()
        self.channel.basic_ack.assert_not_called()
        self.channel.basic_reject.assert_not_called()
        self.consume()
        self.channel.basic_ack.assert_called_once_with(delivery_tag=7)

    def test_empty_queue_polls_only_for_preparation(self):
        self.channel.basic_get.return_value = None, None, None
        preparing = {**JOB, "action": "prepare", "run_id": "b" * 32}
        self.jobs.return_value = [JOB, preparing]
        delivery._serve(self.channel, "token", "snapshot", once=True)
        self.channel.queue_declare.assert_called_once_with(queue=delivery.QUEUE, durable=True)
        self.channel.basic_ack.assert_not_called()
        self.process.assert_called_once_with("token", preparing, "snapshot")
