"""Testes do netdiag. Não usam rede externa: mocks e localhost."""

import io
import json
import socket
import sys
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import netdiag


class ValidateHostTest(unittest.TestCase):
    def test_accepts_hostname_and_ip(self):
        self.assertEqual(netdiag.validate_host("example.com"), "example.com")
        self.assertEqual(netdiag.validate_host("host-exemplo-01"),
                         "host-exemplo-01")
        self.assertEqual(netdiag.validate_host("192.0.2.10"), "192.0.2.10")
        self.assertEqual(netdiag.validate_host("127.0.0.1"), "127.0.0.1")

    def test_rejects_shell_metacharacters_and_spaces(self):
        for bad in ("example.com; rm -rf /", "example.com && whoami",
                    "exam ple.com", "$(whoami)", "example.com|cat",
                    "-host", "host-", ".example.com", "", "   ",
                    "host_exemplo"):
            with self.assertRaises(ValueError, msg=bad):
                netdiag.validate_host(bad)

    def test_rejects_bad_port_timeout_count(self):
        for bad_port in (0, 65536, -1, "80"):
            with self.assertRaises(ValueError):
                netdiag.validate_port(bad_port)
        for bad_timeout in (0, -1, 31):
            with self.assertRaises(ValueError):
                netdiag.validate_timeout(bad_timeout)
        for bad_count in (0, 11, "4"):
            with self.assertRaises(ValueError):
                netdiag.validate_count(bad_count)


class ResolveDnsTest(unittest.TestCase):
    def test_resolve_with_mock(self):
        fake = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "",
             ("192.0.2.10", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "",
             ("192.0.2.10", 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "",
             ("192.0.2.11", 0)),
        ]
        result = netdiag.resolve_dns("example.com",
                                     resolver=lambda h, p: fake)
        self.assertTrue(result["ok"])
        self.assertEqual(result["details"]["addresses"],
                         ["192.0.2.10", "192.0.2.11"])

    def test_resolve_failure_with_mock(self):
        def broken(host, port):
            raise socket.gaierror("nome não resolvido (simulado)")

        result = netdiag.resolve_dns("inexistente.example",
                                     resolver=broken)
        self.assertFalse(result["ok"])
        self.assertEqual(result["details"]["addresses"], [])
        self.assertIn("simulado", result["error"])


class CheckTcpPortTest(unittest.TestCase):
    def test_open_port_on_localhost(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        thread = threading.Thread(
            target=lambda: server.accept()[0].close(), daemon=True)
        thread.start()
        try:
            result = netdiag.check_tcp_port("127.0.0.1", port, timeout=2)
        finally:
            server.close()
        self.assertTrue(result["ok"])
        self.assertEqual(result["details"]["state"], "open")

    def test_closed_port_on_localhost(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        result = netdiag.check_tcp_port("127.0.0.1", port, timeout=2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["details"]["state"], "closed")

    def test_timeout_with_mock(self):
        def slow(address, timeout=None):
            raise socket.timeout("tempo esgotado (simulado)")

        result = netdiag.check_tcp_port("192.0.2.10", 443, timeout=1,
                                        connector=slow)
        self.assertFalse(result["ok"])
        self.assertEqual(result["details"]["state"], "timeout")


class PingTest(unittest.TestCase):
    def test_build_command_windows(self):
        command = netdiag.build_ping_command(
            "192.0.2.10", count=4, timeout=2, system="Windows")
        self.assertEqual(command,
                         ["ping", "-n", "4", "-w", "2000", "192.0.2.10"])

    def test_build_command_linux(self):
        command = netdiag.build_ping_command(
            "example.com", count=3, timeout=2, system="Linux")
        self.assertEqual(command,
                         ["ping", "-c", "3", "-W", "2", "example.com"])

    def test_run_ping_uses_no_shell(self):
        captured = {}

        def fake_runner(command, **kwargs):
            captured["command"] = command
            captured["kwargs"] = kwargs
            return mock.Mock(returncode=0, stdout="resposta simulada", stderr="")

        result = netdiag.run_ping("192.0.2.10", count=2, timeout=1,
                                  runner=fake_runner, system="Linux")
        self.assertTrue(result["ok"])
        self.assertIs(captured["kwargs"]["shell"], False)
        self.assertEqual(captured["command"][-1], "192.0.2.10")

    def test_run_ping_failure_and_missing_binary(self):
        def no_reply(command, **kwargs):
            return mock.Mock(returncode=1, stdout="", stderr="sem resposta (simulado)")

        result = netdiag.run_ping("192.0.2.10", runner=no_reply,
                                  system="Linux")
        self.assertFalse(result["ok"])

        def missing(command, **kwargs):
            raise FileNotFoundError("ping")

        result = netdiag.run_ping("192.0.2.10", runner=missing,
                                  system="Linux")
        self.assertFalse(result["ok"])
        self.assertIn("não encontrado", result["error"])


class MainTest(unittest.TestCase):
    def test_main_dns_json_exit_ok(self):
        fake_result = {
            "check": "dns", "target": "example.com", "ok": True,
            "elapsed_ms": 1.0,
            "details": {"addresses": ["192.0.2.10"]}, "error": None,
        }
        output = io.StringIO()
        with mock.patch.object(netdiag, "resolve_dns",
                               return_value=fake_result):
            with redirect_stdout(output):
                code = netdiag.main(["dns", "example.com", "--json"])
        self.assertEqual(code, netdiag.EXIT_OK)
        self.assertEqual(json.loads(output.getvalue())["ok"], True)

    def test_main_invalid_host_exit_usage(self):
        with redirect_stderr(io.StringIO()):
            code = netdiag.main(["dns", "example.com; rm -rf /"])
        self.assertEqual(code, netdiag.EXIT_USAGE)

    def test_main_failed_check_exit_one(self):
        fake_result = {
            "check": "tcp-port", "target": "192.0.2.10", "ok": False,
            "elapsed_ms": 1.0,
            "details": {"port": 443, "state": "closed"},
            "error": "recusado (simulado)",
        }
        with mock.patch.object(netdiag, "check_tcp_port",
                               return_value=fake_result):
            with redirect_stdout(io.StringIO()):
                code = netdiag.main(["port", "192.0.2.10", "443"])
        self.assertEqual(code, netdiag.EXIT_CHECK_FAILED)


if __name__ == "__main__":
    unittest.main()
