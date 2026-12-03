"""11.0.2: opening LSH on the PC that hosts the database repairs PostgreSQL
when it started before the VPN had its address (it listens on localhost only)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os
import socket
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402
import host_repair  # noqa: E402


def _own_address():
    """This PC's own network address (no packet is sent), or None."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("192.0.2.1", 9))
        except OSError:
            return None
        address = sock.getsockname()[0]
    return None if address.startswith("127.") else address


class DetectTests(unittest.TestCase):
    def setUp(self):
        self.address = _own_address()
        if not self.address:
            self.skipTest("this PC has no network address")

    def _listen(self, *addresses):
        first = socket.socket()
        self.addCleanup(first.close)
        first.bind((addresses[0], 0))
        first.listen()
        port = first.getsockname()[1]
        for address in addresses[1:]:
            other = socket.socket()
            self.addCleanup(other.close)
            other.bind((address, port))
            other.listen()
        return port

    def test_localhost_only_on_this_pc_is_the_problem(self):
        port = self._listen("127.0.0.1")
        self.assertEqual(host_repair.stuck_address(self.address, port), self.address)

    def test_a_healthy_server_is_left_alone(self):
        port = self._listen("127.0.0.1", self.address)
        self.assertIsNone(host_repair.stuck_address(self.address, port))

    def test_a_server_that_is_off_is_not_this_problem(self):
        port = self._listen("127.0.0.1")
        socket_off = socket.socket()
        socket_off.bind(("127.0.0.1", 0))
        free = socket_off.getsockname()[1]
        socket_off.close()
        self.assertNotEqual(port, free)
        self.assertIsNone(host_repair.stuck_address(self.address, free))

    def test_another_pcs_database_is_never_touched(self):
        port = self._listen("127.0.0.1")
        self.assertIsNone(host_repair.stuck_address("192.0.2.7", port))      # (not an address of this PC)
        self.assertIsNone(host_repair.stuck_address("127.0.0.1", port))
        self.assertIsNone(host_repair.stuck_address("no-such-host.invalid", port))


class RepairTests(unittest.TestCase):
    DSN = "postgresql://u:p@cloudhost.example:5432/db"

    def setUp(self):
        host_repair._refused.clear()
        self.addCleanup(host_repair._refused.clear)
        stable = patch.object(channel, "CHANNEL", "stable")
        stable.start()
        self.addCleanup(stable.stop)

    def _run(self, stuck="100.64.0.9", service="postgresql-x64-18", restarted=True, answers=True):
        with patch("host_repair.stuck_address", return_value=stuck) as check, \
                patch("host_repair.stopped_host", return_value=None), \
                patch("host_repair.service_of_port", return_value=service), \
                patch("host_repair.restart_service", return_value=restarted) as restart, \
                patch("host_repair._answers", return_value=answers):
            return host_repair.repair(self.DSN, wait=0.2), check, restart

    def test_it_restarts_the_service_and_goes_on(self):
        result, check, restart = self._run()
        self.assertTrue(result)
        check.assert_called_once_with("cloudhost.example", 5432)
        restart.assert_called_once_with("postgresql-x64-18")

    def test_nothing_to_do(self):
        result, _check, restart = self._run(stuck=None)
        self.assertFalse(result)
        restart.assert_not_called()

    def test_a_refused_permission_explains_and_asks_only_once(self):
        with self.assertRaises(host_repair.RepairError) as caught:
            self._run(restarted=False)
        self.assertIn("administrator", str(caught.exception))
        result, _check, restart = self._run()
        self.assertFalse(result)                      # (no second Windows question this run)
        restart.assert_not_called()

    def test_a_restart_that_changes_nothing_is_said(self):
        with self.assertRaises(host_repair.RepairError) as caught:
            self._run(answers=False)
        self.assertIn("listen_addresses", str(caught.exception))

    def test_an_unknown_service_is_never_restarted(self):
        with self.assertRaises(host_repair.RepairError):
            self._run(service=None)

    def test_the_dev_build_never_restarts_anything(self):
        with patch.object(channel, "CHANNEL", "dev"):
            result, check, restart = self._run()
        self.assertFalse(result)
        check.assert_not_called()
        restart.assert_not_called()

    def test_odd_connection_strings_are_ignored(self):
        for dsn in ("", "not a dsn", "postgresql://u:p@/db", "dbname=x"):
            with patch("host_repair.stuck_address", return_value=None):
                self.assertFalse(host_repair.repair(dsn))


class StoppedTests(unittest.TestCase):
    """11.0.3: PostgreSQL isn't running at all on the PC that hosts the database."""
    DSN = "postgresql://u:p@cloudhost.example:5432/db"

    def setUp(self):
        host_repair._refused.clear()
        self.addCleanup(host_repair._refused.clear)
        stable = patch.object(channel, "CHANNEL", "stable")
        stable.start()
        self.addCleanup(stable.stop)

    def _run(self, service=("postgresql-x64-18", "Stopped"), started=True, answers=True, own=("100.64.0.9",)):
        """``answers``: whether the server answers once it was started."""
        state = {"on": False}

        def restart(_name):
            state["on"] = started
            return started
        with patch("host_repair.own_addresses", return_value=list(own)), \
                patch("host_repair._answers", side_effect=lambda *_a, **_k: state["on"] and answers), \
                patch("host_repair.off_service", return_value=service) as look, \
                patch("host_repair.restart_service", side_effect=restart) as call:
            return host_repair.repair(self.DSN, wait=0.2), look, call

    def test_a_stopped_server_is_started(self):
        result, look, start = self._run()
        self.assertTrue(result)
        look.assert_called_once_with(5432)
        start.assert_called_once_with("postgresql-x64-18")

    def test_a_refused_permission_explains_and_asks_only_once(self):
        with self.assertRaises(host_repair.RepairError) as caught:
            self._run(started=False)
        self.assertIn("isn't running", str(caught.exception))
        self.assertIn("administrator", str(caught.exception))
        result, _look, start = self._run()
        self.assertFalse(result)
        start.assert_not_called()

    def test_a_server_that_does_not_come_up_is_said(self):
        with self.assertRaises(host_repair.RepairError) as caught:
            self._run(answers=False)
        self.assertIn("still doesn't answer", str(caught.exception))

    def test_without_a_stopped_service_for_that_port_nothing_is_started(self):
        result, _look, start = self._run(service=None)
        self.assertFalse(result)
        start.assert_not_called()

    def test_another_pc_is_never_touched(self):
        result, look, start = self._run(own=())
        self.assertFalse(result)
        look.assert_not_called()
        start.assert_not_called()

    def test_a_service_that_is_starting_is_waited_for(self):
        with patch("host_repair.own_addresses", return_value=["100.64.0.9"]), \
                patch("host_repair.off_service", return_value=("postgresql-x64-18", "Start Pending")), \
                patch("host_repair._answers", side_effect=[False, False, False, True, True]), \
                patch("host_repair.restart_service") as start:
            self.assertTrue(host_repair.repair(self.DSN, wait=5.0))
        start.assert_not_called()


class ServiceTests(unittest.TestCase):
    def test_the_stopped_service_of_a_port(self):
        class Done:
            returncode = 0
            stdout = "postgresql-x64-18|Stopped\r\n"
        with patch("host_repair.subprocess.run", return_value=Done) as run:
            self.assertEqual(host_repair.off_service(5432), ("postgresql-x64-18", "Stopped"))
            self.assertIn("5432", run.call_args[0][0][-1])
            for text in ("", "Spooler|Stopped", "postgresql-x64-18|Running", "postgresql-x64-18"):
                Done.stdout = text
                self.assertIsNone(host_repair.off_service(5432))

    def test_only_postgresql_services_can_be_restarted(self):
        for name in ("Spooler", "postgresql'; Stop-Computer; '", "", None, "postgresql x64"):
            with patch("host_repair.subprocess.run") as run, self.assertRaises(ValueError):
                host_repair.restart_service(name)
            run.assert_not_called()

    def test_the_restart_runs_as_administrator(self):
        with patch("host_repair.subprocess.run") as run:
            run.return_value.returncode = 0
            self.assertTrue(host_repair.restart_service("postgresql-x64-18"))
            run.return_value.returncode = 1223                     # (the Windows question was refused)
            self.assertFalse(host_repair.restart_service("postgresql-x64-18"))
        script = run.call_args[0][0][-1]
        self.assertIn("-Verb RunAs", script)
        self.assertIn("Restart-Service", script)
        self.assertIn("postgresql-x64-18", script)


class ConnectTests(unittest.TestCase):
    def test_the_login_repairs_before_connecting(self):
        from qt_auth import AuthController
        order = []

        class Stop(Exception):
            pass

        def database(**_kw):
            order.append("connect")
            raise Stop
        with patch("qt_auth.connection_settings", return_value=("postgresql://u:p@h:5432/d", "require", "")), \
                patch("host_repair.repair", side_effect=lambda dsn: order.append("repair")), \
                patch("qt_auth.LSHDatabase", database), self.assertRaises(Stop):
            AuthController._open_database()
        self.assertEqual(order, ["repair", "connect"])


if __name__ == "__main__":
    unittest.main()
