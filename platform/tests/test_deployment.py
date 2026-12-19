"""Inspect only the explicitly selected, local Compose fixture."""
import json
import os
import subprocess
import unittest


@unittest.skipUnless(os.getenv("SHELL_TEAM_CHECK_DEPLOYMENT") == "1", "Requires the local Compose stack.")
class Deployment(unittest.TestCase):
    def test_private_services_and_credential_boundaries(self):
        project = os.environ["SHELL_TEAM_PROJECT"]
        ids = subprocess.check_output(
            ["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=" + project],
            text=True).splitlines()
        self.assertTrue(ids)
        services = set()
        published = {"api": "8080/tcp", "rabbitmq": "5672/tcp", "prometheus": "9090/tcp", "grafana": "3000/tcp"}
        for container in json.loads(subprocess.check_output(["docker", "inspect", *ids])):
            config = container["Config"]
            name = config["Labels"]["com.docker.compose.service"]
            services.add(name)
            bindings = container["NetworkSettings"]["Ports"]
            ports = {p for p, destinations in bindings.items() if destinations}
            self.assertEqual(ports, {published[name]} if name in published else set(), name)
            for port in ports:
                self.assertEqual({item["HostIp"] for item in bindings[port]}, {"127.0.0.1"}, name)
            keys = {pair.split("=", 1)[0] for pair in config["Env"]}
            self.assertEqual("TEAM_PLANNER_API_KEY" in keys, name == "planner", name)
            self.assertEqual("TEAM_AMQP_URL" in keys, name == "api", name)
            self.assertEqual("MYSQL_ROOT_PASSWORD" in keys, name == "mysql", name)
            self.assertFalse(keys.intersection({"SHELL_RUNNER_TOKEN", "SHELL_TEAM_TOKEN"}), name)
            if name in ("api", "planner"):
                self.assertTrue(container["HostConfig"]["ReadonlyRootfs"], name)
                self.assertEqual(config["User"], "65532:65532")
                self.assertFalse(any(mount["RW"] for mount in container["Mounts"]), name)
        self.assertTrue({"mysql", "api", "planner", "redis", "rabbitmq"}.issubset(services))


if __name__ == "__main__":
    unittest.main()
