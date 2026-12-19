"""Consume RabbitMQ wakeups. Only an authenticated API claim permits a launch."""
import json
import re
from time import sleep
from urllib.parse import urlsplit

import worker


QUEUE = "shell-team.linux-01"


def _notification(body):
    if len(body) > 256:
        raise ValueError
    data = json.loads(body)
    if not isinstance(data, dict) or data.keys() != {"run_id", "revision"}:
        raise ValueError
    run_id, revision = data["run_id"], data["revision"]
    if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
        raise ValueError
    if type(revision) is not int or not 1 <= revision < 2**31:
        raise ValueError
    return run_id, revision


def consume_one(channel, token, snapshot):
    method, _, body = channel.basic_get(queue=QUEUE, auto_ack=False)
    if method is None:
        return False
    try:
        run_id, revision = _notification(body)
    except ValueError:
        channel.basic_reject(delivery_tag=method.delivery_tag, requeue=False)
        return True

    # A stale revision or a lost claim race has no remaining work. Transport
    # failures leave the message unacknowledged for a fresh assignment check.
    worker.poll(token, snapshot, run_id, action="claim", revision=revision)
    channel.basic_ack(delivery_tag=method.delivery_tag)
    return True


def _serve(channel, token, snapshot, once):
    channel.queue_declare(queue=QUEUE, durable=True)
    while True:
        consumed = consume_one(channel, token, snapshot)
        if once and consumed:
            return
        prepared = worker.poll(token, snapshot, action="prepare")
        if once:
            return
        if not consumed and prepared is None:
            sleep(1)


def run(url, token, snapshot, once):
    import pika

    try:
        parsed = urlsplit(url)
        loopback = parsed.hostname in ("127.0.0.1", "::1", "localhost")
        if not parsed.hostname or parsed.scheme not in ("amqp", "amqps"):
            raise ValueError
        if parsed.scheme == "amqp" and not loopback:
            raise ValueError
        parameters = pika.URLParameters(url)
    except ValueError:
        raise SystemExit("Check SHELL_TEAM_AMQP_URL. Use AMQPS outside loopback.") from None
    parameters.blocked_connection_timeout = 5
    for attempt in range(3):
        try:
            with pika.BlockingConnection(parameters) as connection:
                return _serve(connection.channel(), token, snapshot, once)
        except pika.exceptions.AMQPConnectionError:
            if once or attempt == 2:
                raise SystemExit("RabbitMQ connection failed. Check the broker and attempt status.") from None
            sleep(1)
