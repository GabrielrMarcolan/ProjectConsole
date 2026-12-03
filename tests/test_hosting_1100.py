"""11.0.0 Phase 1: invite codes, the hosted server, LAN discovery, saved
databases and the database picker."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA)
import os
import shutil
import socket
import ssl
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

import channel  # noqa: E402


def _certificate():
    """(cert PEM, key PEM) of a self-signed CA certificate."""
    try:
        import hosting
        return hosting.make_certificate()
    except (ImportError, AttributeError):
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "LSH host")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now)
                .not_valid_after(now + datetime.timedelta(days=30))
                .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                .sign(key, hashes.SHA256()))
        return (cert.public_bytes(serialization.Encoding.PEM).decode(),
                key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()).decode())


class _FakePostgresTLS:
    """Answers a PostgreSQL SSLRequest with ``reply`` and, on S, a TLS
    handshake with the given certificate."""

    def __init__(self, test, reply=b"S"):
        self.cert_pem, key_pem = _certificate()
        folder = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, folder, True)
        (folder / "c.pem").write_text(self.cert_pem, encoding="ascii")
        (folder / "k.pem").write_text(key_pem, encoding="ascii")
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(folder / "c.pem", folder / "k.pem")
        self.reply = reply
        self.server = socket.socket()
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(1)
        self.port = self.server.getsockname()[1]
        test.addCleanup(self.server.close)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        try:
            con, _ = self.server.accept()
        except OSError:
            return
        with con:
            data = b""
            while len(data) < 8:
                chunk = con.recv(8 - len(data))
                if not chunk:
                    return
                data += chunk
            assert struct.unpack("!ii", data) == (8, 80877103)
            con.sendall(self.reply)
            if self.reply == b"S":
                try:
                    with self.context.wrap_socket(con, server_side=True) as tls:
                        tls.recv(1)
                except (ssl.SSLError, OSError):
                    pass


class InviteTests(unittest.TestCase):
    def _invite(self):
        from invites import Invite
        return Invite(name="Mesa do João", system="motus", hosts=("192.168.0.12", "100.70.1.2"), port=5440,
                      database="lsh_mesadojoo_ab12", username="lsh_mesadojoo_ab12_app",
                      password="s3cr3t-Pass_word", fingerprint="AB:" * 31 + "CD")

    def test_invite_round_trip(self):
        from invites import decode_invite, encode_invite
        code = encode_invite(self._invite())
        self.assertTrue(code.startswith("LSH1-"))
        self.assertNotIn("=", code)
        self.assertEqual(decode_invite(code), self._invite())

    def test_decode_tolerates_whitespace_and_case(self):
        from invites import decode_invite, encode_invite
        code = encode_invite(self._invite())
        messy = "  " + code[:20].lower() + " \n " + code[20:41] + "\r\n" + code[41:].lower() + "  "
        self.assertEqual(decode_invite(messy), self._invite())

    def test_decode_rejects_damaged_code(self):
        from invites import decode_invite, encode_invite
        code = encode_invite(self._invite())
        for bad in (code[:-6], "hello", "", "LSH1-AAAAA-BBBBB"):
            with self.assertRaises(ValueError) as caught:
                decode_invite(bad)
            self.assertTrue(str(caught.exception).startswith("This invite code is damaged"))

    def test_fingerprint_format(self):
        from invites import fingerprint, pem_to_der, short_fingerprint
        cert_pem, _ = _certificate()
        value = fingerprint(pem_to_der(cert_pem))
        self.assertRegex(value, r"^([0-9A-F]{2}:){31}[0-9A-F]{2}$")
        self.assertEqual(short_fingerprint(value), value.replace(":", "")[:8])

    def test_fetch_certificate_matches_fingerprint(self):
        from invites import fetch_server_certificate, fingerprint, pem_to_der
        fake = _FakePostgresTLS(self)
        der = fetch_server_certificate("127.0.0.1", fake.port, timeout=5)
        self.assertEqual(fingerprint(der), fingerprint(pem_to_der(fake.cert_pem)))

    def test_fetch_certificate_refused(self):
        from invites import fetch_server_certificate
        fake = _FakePostgresTLS(self, reply=b"N")
        with self.assertRaises(ConnectionError):
            fetch_server_certificate("127.0.0.1", fake.port, timeout=5)


ADAPTERS_JSON = """[
 {"InterfaceAlias": "Wi-Fi", "IPAddress": "192.168.0.12", "PrefixLength": 24},
 {"InterfaceAlias": "Tailscale", "IPAddress": "100.70.152.76", "PrefixLength": 32},
 {"InterfaceAlias": "Loopback Pseudo-Interface 1", "IPAddress": "127.0.0.1", "PrefixLength": 8},
 {"InterfaceAlias": "Ethernet 2", "IPAddress": "169.254.10.3", "PrefixLength": 16},
 {"InterfaceAlias": "Ethernet", "IPAddress": "10.1.2.3", "PrefixLength": 16}
]"""


class HostingRenderTests(unittest.TestCase):
    def test_certificate_is_a_ca_and_lasts_ten_years(self):
        import hosting
        from cryptography import x509
        cert_pem, key_pem = hosting.make_certificate()
        cert = x509.load_pem_x509_certificate(cert_pem.encode())
        self.assertTrue(cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca)
        self.assertGreaterEqual((cert.not_valid_after_utc - cert.not_valid_before_utc).days, 3649)
        self.assertIn("PRIVATE KEY", key_pem)
        self.assertEqual(cert.public_key().key_size, 2048)

    def test_parse_adapters_single_and_list(self):
        import hosting
        many = hosting.parse_adapters(ADAPTERS_JSON)
        self.assertEqual(len(many), 5)
        self.assertEqual(many[0], hosting.Adapter("Wi-Fi", "192.168.0.12", 24))
        one = hosting.parse_adapters('{"InterfaceAlias": "Wi-Fi", "IPAddress": "192.168.0.12", "PrefixLength": 24}')
        self.assertEqual(one, [hosting.Adapter("Wi-Fi", "192.168.0.12", 24)])
        self.assertEqual(hosting.parse_adapters("not json"), [])

    def test_lan_cidrs_private_only(self):
        import hosting
        self.assertEqual(hosting.lan_cidrs(hosting.parse_adapters(ADAPTERS_JSON)), ["10.1.0.0/16", "192.168.0.0/24"])

    def test_vpn_cidr_widens_tailscale(self):
        import hosting
        self.assertEqual(hosting.vpn_cidr(hosting.Adapter("Tailscale", "100.70.152.76", 32)), "100.64.0.0/10")
        self.assertEqual(hosting.vpn_cidr(hosting.Adapter("Radmin VPN", "26.10.20.30", 8)), "26.0.0.0/8")

    def test_player_cidrs_per_mode(self):
        import hosting
        adapters = hosting.parse_adapters(ADAPTERS_JSON)
        self.assertEqual(hosting.player_cidrs("local", adapters), ["127.0.0.1/32", "::1/128"])
        self.assertEqual(hosting.player_cidrs("lan", adapters), ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"])
        self.assertEqual(hosting.player_cidrs("vpn", adapters, "Tailscale"), ["100.64.0.0/10"])
        with self.assertRaises(ValueError):
            hosting.player_cidrs("vpn", adapters, "Nope")
        with self.assertRaises(ValueError):
            hosting.player_cidrs("internet", adapters)

    def test_render_conf_per_mode(self):
        import hosting
        local = hosting.render_conf(5440, "local")
        self.assertIn("port = 5440", local)
        self.assertIn("listen_addresses = 'localhost'", local)
        for line in ("ssl = on", "ssl_cert_file = 'server.crt'", "ssl_key_file = 'server.key'",
                     "password_encryption = 'scram-sha-256'", "max_connections = 60"):
            self.assertIn(line, local)
        self.assertIn("listen_addresses = '*'", hosting.render_conf(5441, "lan"))

    def test_render_hba_lines(self):
        import hosting
        text = hosting.render_hba([("db1", "r1"), ("db2", "r2")], ["192.168.0.0/24", "10.1.0.0/16"])
        lines = [line for line in text.splitlines() if line and not line.startswith("#")]
        self.assertEqual(lines, [
            "host all lsh_host 127.0.0.1/32 scram-sha-256",
            "host all lsh_host ::1/128 scram-sha-256",
            "hostssl db1 r1 192.168.0.0/24 scram-sha-256",
            "hostssl db1 r1 10.1.0.0/16 scram-sha-256",
            "hostssl db2 r2 192.168.0.0/24 scram-sha-256",
            "hostssl db2 r2 10.1.0.0/16 scram-sha-256",
        ])

    def test_firewall_command_local_only_deletes(self):
        import hosting
        commands = hosting.firewall_commands(5440, "local", ["127.0.0.1/32"])
        self.assertTrue(commands)
        self.assertTrue(all("delete" in command for command in commands))

    def test_firewall_command_lan(self):
        import hosting
        commands = hosting.firewall_commands(5440, "lan", ["192.168.0.0/24", "10.1.0.0/16"])
        adds = [command for command in commands if "add" in command]
        self.assertEqual(len(adds), 2)
        tcp = next(command for command in adds if "protocol=TCP" in command)
        udp = next(command for command in adds if "protocol=UDP" in command)
        self.assertIn("localport=5440", tcp)
        self.assertIn(f"localport={hosting.DISCOVERY_PORT}", udp)
        for command in (tcp, udp):
            self.assertIn("remoteip=LocalSubnet", command)          # (lan: Windows keeps it current)
            self.assertIn("dir=in", command)
        self.assertIn(f"name={hosting._rule_names(5440)[0]}", tcp)

    def test_firewall_text_is_pasteable(self):
        import hosting
        text = hosting.firewall_text(hosting.firewall_commands(5440, "lan", ["192.168.0.0/24"]))
        self.assertIn(f'netsh advfirewall firewall add rule "name={hosting._rule_names(5440)[0]}"', text)
        self.assertEqual(len(text.strip().splitlines()), 4)

    def test_slug_names(self):
        import hosting
        database, role = hosting.slug_names("Mesa do João!")
        self.assertRegex(database, r"^lsh_mesadojoao_[0-9a-f]{4}$")     # (accents dropped, letters kept)
        self.assertEqual(role, database + "_app")
        self.assertRegex(hosting.slug_names("")[0], r"^lsh_game_[0-9a-f]{4}$")
        self.assertRegex(hosting.slug_names("A" * 60)[0], r"^lsh_a{20}_[0-9a-f]{4}$")

    def test_free_port_skips_a_taken_one(self):
        import hosting
        taken = socket.socket()
        taken.bind(("0.0.0.0", 0))
        self.addCleanup(taken.close)
        port = taken.getsockname()[1]
        self.assertGreater(hosting.free_port(port), port)

    def test_host_command_and_run_key(self):
        import hosting
        values = {}

        class _Key:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        fake = type("W", (), {
            "HKEY_CURRENT_USER": 1, "KEY_SET_VALUE": 2, "KEY_READ": 1, "REG_SZ": 1,
            "OpenKey": staticmethod(lambda *a, **k: _Key()),
            "SetValueEx": staticmethod(lambda _k, name, _r, _t, data: values.__setitem__(name, data)),
            "DeleteValue": staticmethod(lambda _k, name: values.pop(name)),
            "QueryValueEx": staticmethod(lambda _k, name: (values[name], 1)),
        })
        with patch.object(channel, "CHANNEL", "dev"), patch.object(hosting, "winreg", fake):
            self.assertTrue(hosting.run_key_name().endswith(" (dev)"))
            hosting.set_start_with_windows(True)
            self.assertTrue(hosting.start_with_windows())
            self.assertIn("--host", values[hosting.run_key_name()])
            hosting.set_start_with_windows(False)
            self.assertFalse(hosting.start_with_windows())
        self.assertIn("--host", hosting.host_command())


class _MemoryKeyring:
    """keyring.get/set/delete_password kept in a dict for one test."""

    def __init__(self, test):
        self.values = {}
        for name, func in (("get_password", lambda service, user: self.values.get((service, user))),
                           ("set_password", lambda service, user, value: self.values.__setitem__((service, user),
                                                                                                 value)),
                           ("delete_password", lambda service, user: self.values.pop((service, user), None))):
            item = patch(f"keyring.{name}", side_effect=func)
            item.start()
            test.addCleanup(item.stop)


def _host_server(test, port=None, mode="local", adapters=None):
    """A started HostServer in a temp folder (skips without binaries)."""
    import hosting
    bin_dir = hosting.find_pg_bin()
    if bin_dir is None:
        test.skipTest("no PostgreSQL binaries on this PC")
    folder = Path(tempfile.mkdtemp(prefix="lsh-host-"))
    server = hosting.HostServer(folder, bin_dir)

    def remove():
        import time
        for _ in range(20):                  # (the stopped server's files unlock a moment later)
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                return
            time.sleep(0.5)

    test.addCleanup(remove)
    server.init(port or hosting.free_port(55440), mode, adapters=adapters or [])
    server.start()
    test.addCleanup(server.stop)
    return server


class HostServerTests(unittest.TestCase):
    def setUp(self):
        _MemoryKeyring(self)

    def test_init_start_create_connect_and_stop(self):
        import psycopg
        from database import LSHDatabase
        server = _host_server(self)
        self.assertTrue(server.running())
        made = server.create_database("Mesa Teste", "motus")
        self.assertRegex(made["database"], r"^lsh_mesateste_[0-9a-f]{4}$")
        self.assertEqual((made["name"], made["system"]), ("Mesa Teste", "motus"))
        cert = Path(tempfile.mkdtemp()) / "host.crt"
        self.addCleanup(shutil.rmtree, cert.parent, True)
        cert.write_text(server.certificate_pem(), encoding="ascii")
        port = server.config().port
        dsn = f"postgresql://{made['role']}:{made['password']}@localhost:{port}/{made['database']}"
        with patch.object(channel, "CHANNEL", "dev"):
            db = LSHDatabase(dsn=dsn, sslmode="verify-ca", sslrootcert=str(cert))
            self.assertEqual(db.instance_info()["created_by_channel"], "dev")
            db.close()
        with self.assertRaises(psycopg.OperationalError):
            psycopg.connect(dsn, sslmode="disable", connect_timeout=5).close()
        server.stop()
        self.assertFalse(server.running())

    def test_init_server_uses_a_free_port_when_taken(self):
        import hosting
        port = hosting.free_port(56440)
        taken = socket.socket()
        taken.bind(("0.0.0.0", port))
        self.addCleanup(taken.close)
        server = _host_server(self, port=port)
        self.assertGreater(server.config().port, port)

    def test_backup_writes_a_dump(self):
        server = _host_server(self)
        made = server.create_database("Backup", "motus")
        target = Path(tempfile.mkdtemp()) / "b.dump"
        self.addCleanup(shutil.rmtree, target.parent, True)
        server.backup(made["database"], target)
        self.assertGreater(target.stat().st_size, 0)

    def test_another_root_certificate_on_the_pc_does_not_matter(self):
        """11.0.6: a root.crt of some other PostgreSQL (%APPDATA%/postgresql, or
        PGSSLROOTCERT) made the host's own connections fail: libpq then checks
        the server against it ("certificate verify failed")."""
        import hosting
        server = _host_server(self)
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        (other / "root.crt").write_text(hosting.make_certificate("Other server")[0], encoding="ascii")
        with patch.dict(os.environ, {"PGSSLROOTCERT": str(other / "root.crt")}):
            made = server.create_database("Outro", "dnd5e")
            server.backup(made["database"], other / "b.dump")
            self.assertGreater((other / "b.dump").stat().st_size, 0)
            server.drop_database(made["database"])
        self.assertEqual(server.config().databases, [])

    def test_reach_change_rewrites_hba(self):
        import hosting
        server = _host_server(self)
        made = server.create_database("Rede", "motus")
        server.set_reach("lan", adapters=hosting.parse_adapters(ADAPTERS_JSON))
        hba = (server.folder / "pgdata" / "pg_hba.conf").read_text(encoding="utf-8")
        self.assertIn(f"hostssl {made['database']} {made['role']} 192.168.0.0/16 scram-sha-256", hba)
        # the GM's own LSH (127.0.0.1) still gets in, whatever the mode
        self.assertIn(f"hostssl {made['database']} {made['role']} 127.0.0.1/32 scram-sha-256", hba)
        self.assertEqual(server.config().mode, "lan")
        self.assertIn("listen_addresses = '*'",
                      (server.folder / "pgdata" / "lsh_host.conf").read_text(encoding="utf-8"))

    def test_invite_for_a_hosted_database(self):
        from invites import decode_invite, encode_invite, fingerprint, pem_to_der
        server = _host_server(self)
        made = server.create_database("Convite", "motus")
        invite = decode_invite(encode_invite(server.invite(made["database"], made["password"])))
        self.assertEqual((invite.name, invite.system, invite.hosts, invite.port),
                         ("Convite", "motus", ("127.0.0.1",), server.config().port))
        self.assertEqual(invite.fingerprint, fingerprint(pem_to_der(server.certificate_pem())))


def _config():
    import hosting
    return hosting.HostConfig(5440, "lan", "", [
        {"database": "lsh_mesa_ab12", "role": "lsh_mesa_ab12_app", "name": "Mesa", "system": "motus"},
        {"database": "lsh_dnd_cd34", "role": "lsh_dnd_cd34_app", "name": "Masmorra", "system": "dnd5e"}])


class DiscoveryTests(unittest.TestCase):
    FP = "AB:" * 31 + "CD"

    def test_answer_and_parse_round_trip(self):
        import discovery
        data = discovery.answer(discovery.QUERY, _config(), self.FP)
        found = discovery.parse_answer(data, "192.168.0.12")
        self.assertEqual([(f.name, f.system, f.database, f.port, f.address) for f in found],
                         [("Mesa", "motus", "lsh_mesa_ab12", 5440, "192.168.0.12"),
                          ("Masmorra", "dnd5e", "lsh_dnd_cd34", 5440, "192.168.0.12")])
        self.assertTrue(all(f.fingerprint == self.FP and f.channel == channel.CHANNEL for f in found))

    def test_answer_ignores_other_packets(self):
        import discovery
        for packet in (b"", b"hello", b"LSH?2", discovery.QUERY + b"x"):
            self.assertIsNone(discovery.answer(packet, _config(), self.FP))

    def test_parse_answer_rejects_garbage(self):
        import discovery
        for data in (b"", b"{", b"[]", b'{"lsh": 2}', b'{"lsh": 1, "games": "x"}', b"\xff\xfe"):
            self.assertEqual(discovery.parse_answer(data, "1.2.3.4"), [])

    def test_discovery_answer_has_no_secret(self):
        import json
        import discovery
        data = discovery.answer(discovery.QUERY, _config(), self.FP)
        payload = json.loads(data)
        self.assertEqual(set(payload), {"lsh", "channel", "port", "fingerprint", "games"})
        self.assertTrue(all(set(game) == {"name", "system", "database"} for game in payload["games"]))
        self.assertNotIn(b"password", data)
        self.assertNotIn(b"_app", data)                 # (not even the login name)

    def test_discover_finds_a_local_responder(self):
        import discovery
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        stop = threading.Event()
        responder = discovery.Responder(_config, lambda: self.FP, port=port, bind="127.0.0.1")
        thread = threading.Thread(target=responder.serve, args=(stop,), daemon=True)
        thread.start()
        self.addCleanup(stop.set)
        self.assertTrue(responder.ready.wait(5))
        found = discovery.discover(0.5, targets=["127.0.0.1"], port=port)
        self.assertEqual(sorted(f.name for f in found), ["Masmorra", "Mesa"])
        stop.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())

    def test_host_lock_is_exclusive(self):
        import hosting
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        with patch.object(hosting, "host_folder", return_value=folder):
            first = hosting.acquire_host_lock()
            self.assertIsNotNone(first)
            self.assertIsNone(hosting.acquire_host_lock())
            self.assertTrue(hosting.host_process_running())
            hosting.release_host_lock(first)
            self.assertFalse(hosting.host_process_running())
            again = hosting.acquire_host_lock()
            self.assertIsNotNone(again)
            hosting.release_host_lock(again)

    def test_qt_main_host_flag_runs_headless(self):
        import qt_main
        with patch("hosting.run_host", return_value=0) as run, patch.object(sys, "argv", ["LSH.exe", "--host"]):
            self.assertEqual(qt_main.main(), 0)
        run.assert_called_once_with()


def _wait(auth, seconds=20):
    import time
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    end = time.time() + seconds
    while time.time() < end:
        QCoreApplication.processEvents()
        if not auth.busy:
            loop = QEventLoop()
            QTimer.singleShot(30, loop.quit)
            loop.exec()
            if not auth.busy:
                return
        time.sleep(0.02)
    raise AssertionError("the request never finished: " + auth.status)


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))

    def _entry(self, name="Mesa", host="127.0.0.1", kind="hosted"):
        return {"name": name, "system": "motus", "host": host, "port": 5440, "database": "lsh_mesa_ab12",
                "username": "lsh_mesa_ab12_app", "sslmode": "verify-ca", "cert_file": "", "fingerprint": "AB",
                "kind": kind}

    def test_save_list_select_round_trip(self):
        import db_registry
        import postgres_connection
        first = db_registry.save_entry(self._entry("Primeira"), "pw-1")
        second = db_registry.save_entry(self._entry("Segunda", host="192.168.0.12"), "pw-2")
        cert = db_registry.write_certificate(second["id"], _certificate()[0])
        db_registry.update_entry(second["id"], cert_file=cert)
        db_registry.select_entry(first["id"])
        db_registry.select_entry(second["id"])
        self.assertEqual([item["name"] for item in db_registry.list_entries()], ["Segunda", "Primeira"])
        self.assertEqual(db_registry.current_id(), second["id"])
        dsn, sslmode, rootcert = postgres_connection.saved_connection_settings()
        self.assertEqual(dsn, "postgresql://lsh_mesa_ab12_app:pw-2@192.168.0.12:5440/lsh_mesa_ab12")
        self.assertEqual((sslmode, rootcert), ("verify-ca", cert))

    def test_remove_entry_forgets_password_and_cert(self):
        import db_registry
        entry = db_registry.save_entry(self._entry(), "pw")
        cert = Path(db_registry.write_certificate(entry["id"], _certificate()[0]))
        db_registry.remove_entry(entry["id"])
        self.assertIsNone(db_registry.get_entry(entry["id"]))
        self.assertIsNone(db_registry.entry_password(entry["id"]))
        self.assertFalse(cert.exists())

    def test_registry_file_has_no_password(self):
        import db_registry
        db_registry.save_entry(self._entry(), "very-secret-pw")
        self.assertNotIn("very-secret-pw", db_registry.registry_path().read_text(encoding="utf-8"))

    def test_entry_from_invite(self):
        import db_registry
        from invites import Invite
        invite = Invite("Mesa", "motus", ("10.9.9.9", "127.0.0.1"), 5440, "lsh_mesa_ab12", "lsh_mesa_ab12_app",
                        "pw", "AB:CD")
        with patch.object(db_registry, "_reachable", side_effect=lambda host, port: host == "127.0.0.1"):
            entry = db_registry.entry_from_invite(invite)
        self.assertEqual((entry["kind"], entry["host"], entry["sslmode"], entry["fingerprint"], entry["system"]),
                         ("joined", "127.0.0.1", "verify-ca", "AB:CD", "motus"))

    def test_select_database_reconnects_auth(self):
        import db_registry
        from database import LSHDatabase
        from qt_auth import AuthController
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        entry = db_registry.save_entry(self._entry(), "pw")
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
            self.assertIn("NOT CONFIGURED", auth.status)
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.LSHDatabase", lambda **_kw: LSHDatabase(folder / "x.sqlite3", initialize=False)):
            auth.selectDatabase(entry["id"])
            _wait(auth)
        self.assertEqual(db_registry.current_id(), entry["id"])
        self.assertTrue(auth.bootstrapRequired, auth.status)

    def test_set_instance_name(self):
        from database import LSHDatabase
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        db = LSHDatabase(folder / "n.sqlite3")
        db.set_instance_name("Mesa do Fulano", "motus")
        self.assertEqual((db.instance_info()["name"], db.instance_info()["system"]), ("Mesa do Fulano", "motus"))


class _FakeServer:
    """Stands in for hosting.HostServer in the wizard tests."""

    def __init__(self):
        import hosting
        self.cert_pem = _certificate()[0]
        self.cfg = hosting.HostConfig(5440, "local", "", [])
        self.ready = False
        self.started = False

    def initialized(self):
        return self.ready

    def init(self, port, mode, vpn_adapter="", adapters=None):
        self.ready = True
        self.cfg.port, self.cfg.mode, self.cfg.vpn_adapter = port, mode, vpn_adapter
        return self.cfg

    def config(self):
        return self.cfg

    def set_reach(self, mode, vpn_adapter="", adapters=None):
        self.cfg.mode, self.cfg.vpn_adapter = mode, vpn_adapter

    def start(self):
        self.started = True

    def create_database(self, name, system):
        made = {"database": "lsh_mesa_ab12", "role": "lsh_mesa_ab12_app", "password": "pw-db", "name": name,
                "system": system}
        self.cfg.databases.append({key: made[key] for key in ("database", "role", "name", "system")})
        return made

    def certificate_pem(self):
        return self.cert_pem

    def invite(self, database, password, adapters=None):
        import hosting
        from invites import Invite, fingerprint, pem_to_der
        return Invite("Mesa", "motus", tuple(hosting.player_addresses(self.cfg.mode, adapters or [],
                                                                       self.cfg.vpn_adapter)) or ("127.0.0.1",),
                      self.cfg.port, database, "lsh_mesa_ab12_app", password, fingerprint(pem_to_der(self.cert_pem)))


class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        self.addCleanup(lambda: shutil.rmtree(db_registry.certs_folder(), ignore_errors=True))

    def _auth(self):
        from qt_auth import AuthController
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
        return auth

    def _entry(self, name):
        return {"name": name, "system": "motus", "host": "127.0.0.1", "port": 5440, "database": "d_" + name,
                "username": "u", "sslmode": "verify-ca", "cert_file": "", "fingerprint": "", "kind": "hosted"}

    def _create(self, mode, firewall=True, adapters=None):
        import qt_databases
        server = _FakeServer()
        with patch("hosting.run_firewall", return_value=firewall) as run_firewall, \
                patch("hosting.set_start_with_windows") as autostart, \
                patch("hosting.ensure_host_process", return_value=True), \
                patch.object(qt_databases, "_prepare_database") as prepare:
            result = qt_databases.run_create("Mesa", "motus", mode, "Tailscale" if mode == "vpn" else "", True,
                                             server=server, adapters=adapters or [])
        return result, server, run_firewall, autostart, prepare

    def test_anonymous_lookup_runs_before_sign_in(self):
        from PySide6.QtCore import QCoreApplication
        auth = self._auth()
        results = []
        self.assertFalse(auth.run_poll("scan", lambda: 1, results.append))            # (needs a session)
        self.assertTrue(auth.run_poll("scan", lambda: 5, results.append, anonymous=True))
        auth._workers.waitForDone(5000)
        for _ in range(20):
            QCoreApplication.processEvents()
        self.assertEqual(results, [5])

    def test_picker_lists_saved_entries_newest_first(self):
        import db_registry
        import qt_databases
        old = db_registry.save_entry(self._entry("Antiga"), "pw")
        new = db_registry.save_entry(self._entry("Nova"), "pw")
        db_registry.mark_current(old["id"])
        db_registry.mark_current(new["id"])
        picker = qt_databases.DatabasePicker(self._auth())
        self.addCleanup(picker.close)
        texts = [picker.saved_list.item(row).text() for row in range(picker.saved_list.count())]
        self.assertEqual(len(texts), 2)
        self.assertIn("Nova", texts[0])
        self.assertIn("Antiga", texts[1])

    def test_picker_offers_create_when_empty(self):
        import qt_databases
        picker = qt_databases.DatabasePicker(self._auth())
        self.addCleanup(picker.close)
        self.assertTrue(picker.create_button.isDefault())
        self.assertFalse(picker.empty_hint.isHidden())

    def test_picker_found_list_filters_channel(self):
        import discovery
        import qt_databases
        picker = qt_databases.DatabasePicker(self._auth())
        self.addCleanup(picker.close)
        picker._found_loaded([
            discovery.Found("192.168.0.12", 5440, "Mesa Dev", "motus", "lsh_a", "AB", channel.CHANNEL),
            discovery.Found("192.168.0.13", 5440, "Mesa Outra", "motus", "lsh_b", "CD", "other")])
        self.assertEqual(picker.found_list.count(), 1)
        self.assertIn("Mesa Dev", picker.found_list.item(0).text())

    def test_wizard_run_create_saves_entry_and_returns_invite(self):
        import db_registry
        from invites import decode_invite
        result, server, _firewall, autostart, prepare = self._create("local")
        entry = result["entry"]
        self.assertTrue(server.started)
        self.assertEqual((entry["kind"], entry["host"], entry["port"], entry["sslmode"], entry["system"]),
                         ("hosted", "127.0.0.1", __import__("hosting").DEFAULT_PORT, "verify-ca", "motus"))
        self.assertTrue(Path(entry["cert_file"]).is_file())
        self.assertEqual(db_registry.entry_password(entry["id"]), "pw-db")
        self.assertEqual(decode_invite(result["invite_code"]).password, "pw-db")
        autostart.assert_called_once_with(True)
        prepare.assert_called_once()

    def test_wizard_reports_refused_firewall(self):
        import hosting
        adapters = hosting.parse_adapters(ADAPTERS_JSON)
        result, _server, run_firewall, _a, _p = self._create("lan", firewall=False, adapters=adapters)
        run_firewall.assert_called_once()
        self.assertFalse(result["firewall_ok"])
        self.assertIn("netsh advfirewall firewall add rule", result["firewall_text"])

    def test_wizard_local_mode_skips_firewall(self):
        result, _server, run_firewall, _a, _p = self._create("local")
        run_firewall.assert_not_called()
        self.assertTrue(result["firewall_ok"])

    def test_join_rejects_fingerprint_mismatch(self):
        import db_registry
        import qt_databases
        from invites import Invite, encode_invite, fingerprint, pem_to_der
        expected = fingerprint(pem_to_der(_certificate()[0]))
        code = encode_invite(Invite("Mesa", "motus", ("127.0.0.1",), 5440, "lsh_m", "lsh_m_app", "pw", expected))
        other = pem_to_der(_certificate()[0])
        with patch("db_registry._reachable", return_value=True):
            with self.assertRaises(ValueError) as caught:
                qt_databases.run_join(code, fetch=lambda host, port: other)
        self.assertIn("doesn't match", str(caught.exception))
        self.assertEqual(db_registry.list_entries(), [])

    def test_join_saves_the_entry_and_certificate(self):
        import db_registry
        import qt_databases
        from invites import Invite, encode_invite, fingerprint, pem_to_der
        der = pem_to_der(_certificate()[0])
        code = encode_invite(Invite("Mesa", "motus", ("127.0.0.1",), 5440, "lsh_m", "lsh_m_app", "pw-j",
                                    fingerprint(der)))
        with patch("db_registry._reachable", return_value=True):
            entry = qt_databases.run_join(code, fetch=lambda host, port: der)
        self.assertEqual((entry["kind"], entry["database"], entry["username"]), ("joined", "lsh_m", "lsh_m_app"))
        self.assertTrue(Path(entry["cert_file"]).is_file())
        self.assertEqual(db_registry.entry_password(entry["id"]), "pw-j")

    def test_join_rejects_an_invite_for_another_found_game(self):
        import discovery
        import qt_databases
        from invites import Invite, encode_invite
        code = encode_invite(Invite("Mesa", "motus", ("127.0.0.1",), 5440, "lsh_m", "lsh_m_app", "pw", "AB"))
        found = discovery.Found("127.0.0.1", 5440, "Outra", "motus", "lsh_other", "AB", channel.CHANNEL)
        with self.assertRaises(ValueError):
            qt_databases.run_join(code, found=found, fetch=lambda host, port: b"")

    def test_login_window_shows_database_line(self):
        import db_registry
        from qt_app import LoginWindow
        entry = db_registry.save_entry(self._entry("Mesa do Fulano"), "pw")
        db_registry.mark_current(entry["id"])
        auth = self._auth()
        with patch("qt_app.LoginWindow.choose_database"):
            window = LoginWindow(auth)
        self.addCleanup(window.close)
        self.assertIn("Mesa do Fulano", window.database_line.text())
        self.assertEqual(window.configure.text(), "ADVANCED CONNECTION...")

    def test_login_window_offers_the_picker_when_nothing_is_configured(self):
        from PySide6.QtCore import QCoreApplication
        from qt_app import LoginWindow
        auth = self._auth()
        with patch("qt_app.LoginWindow.choose_database") as choose:
            window = LoginWindow(auth)
            self.addCleanup(window.close)
            for _ in range(5):
                QCoreApplication.processEvents()
            choose.assert_not_called()                  # (a window nobody sees offers nothing)
            window.show()
            for _ in range(5):
                QCoreApplication.processEvents()
            window._refresh()
            for _ in range(5):
                QCoreApplication.processEvents()
        choose.assert_called_once()


class ResumeHostingTests(unittest.TestCase):
    """An upgrade runs the old uninstaller (--host-stop): the new version
    brings the host and its autostart back by itself."""

    def setUp(self):
        import hosting
        self.values = {}
        values = self.values

        class _Key:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        fake = type("W", (), {
            "HKEY_CURRENT_USER": 1, "KEY_SET_VALUE": 2, "KEY_READ": 1, "REG_SZ": 1,
            "OpenKey": staticmethod(lambda *a, **k: _Key()),
            "SetValueEx": staticmethod(lambda _k, name, _r, _t, data: values.__setitem__(name, data)),
            "DeleteValue": staticmethod(lambda _k, name: values.pop(name)),
            "QueryValueEx": staticmethod(lambda _k, name: (values[name], 1)),
        })
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for item in (patch.object(hosting, "winreg", fake), patch.object(hosting, "host_folder", return_value=folder)):
            item.start()
            self.addCleanup(item.stop)

    def test_stop_hosting_keeps_the_autostart_wish(self):
        import hosting
        hosting.set_start_with_windows(True)
        with patch.object(hosting.HostServer, "stop"):
            hosting.stop_hosting()
        self.assertFalse(hosting.start_with_windows())
        with patch.object(hosting.HostServer, "initialized", return_value=True), \
                patch.object(hosting, "ensure_host_process", return_value=True) as ensure:
            hosting.resume_hosting()
        self.assertTrue(hosting.start_with_windows())
        ensure.assert_called_once()

    def test_turning_autostart_off_is_remembered(self):
        import hosting
        hosting.set_start_with_windows(True)
        hosting.set_start_with_windows(False)
        with patch.object(hosting.HostServer, "initialized", return_value=True), \
                patch.object(hosting, "ensure_host_process", return_value=True):
            hosting.resume_hosting()
        self.assertFalse(hosting.start_with_windows())

    def test_resume_does_nothing_without_a_host(self):
        import hosting
        with patch.object(hosting.HostServer, "initialized", return_value=False), \
                patch.object(hosting, "ensure_host_process") as ensure:
            hosting.resume_hosting()
        ensure.assert_not_called()


class ReviewFixTests(unittest.TestCase):
    """Phase 1 review fixes."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))

    # 1. a refused / failed elevation is a failure
    def test_elevated_launch_failure_is_not_success(self):
        import subprocess
        import hosting
        script = hosting._elevated_launch_ps(r"C:\nope\missing-lsh.exe", [], verb=False)
        done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=60)
        self.assertNotEqual(done.returncode, 0)

    def test_firewall_script_stops_on_a_failed_rule(self):
        import hosting
        text = hosting._firewall_script(hosting.firewall_commands(5440, "lan", ["192.168.0.0/16"]))
        lines = text.splitlines()
        adds = [i for i, line in enumerate(lines) if " add rule " in line]
        self.assertEqual(len(adds), 2)
        for index in adds:
            self.assertEqual(lines[index + 1].strip(), "if errorlevel 1 exit /b 1")

    def test_run_firewall_false_when_powershell_fails(self):
        import hosting
        failed = type("Done", (), {"returncode": 1223, "stdout": "", "stderr": ""})()
        with patch("hosting.subprocess.run", return_value=failed):
            self.assertFalse(hosting.run_firewall(hosting.firewall_commands(5440, "lan", ["192.168.0.0/16"])))

    # 2. the --host process can be stopped
    def test_stop_hosting_stops_the_host_process(self):
        import hosting
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)

        class _Server:
            stopped = []

            def __init__(self, *a, **k):
                pass

            def initialized(self):
                return True

            def start(self):
                pass

            def running(self):
                return True

            def stop(self):
                _Server.stopped.append(True)

            def config(self):
                return _config()

            def certificate_pem(self):
                return _certificate()[0]

        class _Responder:
            def __init__(self, *a, **k):
                pass

            def serve(self, stop):
                stop.wait()

        with patch.object(hosting, "host_folder", return_value=folder), \
                patch.object(hosting, "HostServer", _Server), patch("discovery.Responder", _Responder), \
                patch.object(hosting, "set_start_with_windows"):
            thread = threading.Thread(target=hosting.run_host, kwargs={"check_every": 30, "poll": 0.1},
                                      daemon=True)
            thread.start()
            for _ in range(50):
                if hosting.host_process_running():
                    break
                threading.Event().wait(0.1)
            self.assertTrue(hosting.host_process_running())
            hosting.stop_hosting()
            thread.join(10)
            self.assertFalse(thread.is_alive())
            self.assertFalse(hosting.host_process_running())
            self.assertTrue(_Server.stopped)
            self.assertFalse((folder / "host.stop").exists())

    # 6. a second game doesn't change the host's reach
    def test_second_game_keeps_the_hosts_reach(self):
        import qt_databases
        server = _FakeServer()
        server.ready = True
        server.cfg.mode = "lan"
        adapters = __import__("hosting").parse_adapters(ADAPTERS_JSON)
        with patch("hosting.run_firewall", return_value=True), patch("hosting.set_start_with_windows"), \
                patch("hosting.ensure_host_process", return_value=True), \
                patch.object(qt_databases, "_prepare_database"), \
                patch.object(server, "set_reach") as set_reach:
            result = qt_databases.run_create("B", "motus", "local", "", True, server=server, adapters=adapters)
        set_reach.assert_not_called()
        self.assertEqual(server.cfg.mode, "lan")
        self.assertIn("192.168.0.12", result["addresses"])

    def test_wizard_shows_the_existing_hosts_reach(self):
        import hosting
        import qt_databases
        cfg = hosting.HostConfig(5440, "vpn", "Tailscale", [])
        with patch.object(hosting.HostServer, "initialized", return_value=True), \
                patch.object(hosting.HostServer, "config", return_value=cfg), \
                patch("hosting.list_adapters", return_value=hosting.parse_adapters(ADAPTERS_JSON)):
            wizard = qt_databases.CreateDatabaseWizard(auth=None)
        self.addCleanup(wizard.close)
        self.assertEqual(wizard.mode(), "vpn")
        self.assertFalse(any(button.isEnabled() for button in wizard.reach.buttons()))

    # 7. LAN = any private network (the GM may host from another Wi-Fi)
    def test_lan_allows_every_private_range(self):
        import hosting
        self.assertEqual(hosting.player_cidrs("lan", []), ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"])
        commands = hosting.firewall_commands(5440, "lan", hosting.player_cidrs("lan", []))
        self.assertTrue(all("remoteip=LocalSubnet" in command for command in commands if "add" in command))

    # 8. FORGET the current database really forgets it
    def test_forget_current_database_clears_the_connection(self):
        import db_registry
        import postgres_connection
        entry = db_registry.save_entry({"name": "M", "system": "motus", "host": "127.0.0.1", "port": 5440,
                                        "database": "d", "username": "u", "sslmode": "verify-ca",
                                        "kind": "joined"}, "pw")
        db_registry.select_entry(entry["id"])
        self.assertIsNotNone(postgres_connection.saved_connection_settings())
        db_registry.remove_entry(entry["id"])
        self.assertIsNone(postgres_connection.saved_connection_settings())

    def test_forget_current_database_disconnects_auth(self):
        import db_registry
        from qt_auth import AuthController
        entry = db_registry.save_entry({"name": "M", "system": "motus", "host": "127.0.0.1", "port": 5440,
                                        "database": "d", "username": "u", "sslmode": "verify-ca",
                                        "kind": "joined"}, "pw")
        db_registry.mark_current(entry["id"])
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
        auth._db = object.__new__(type("Fake", (), {"close": lambda self: None}))
        auth.forgetDatabase(entry["id"])
        self.assertIsNone(auth._db)
        self.assertTrue(auth.status.startswith("DATABASE NOT CONFIGURED"))

    # 9. no network address: a plain refusal, not a "damaged" invite
    def test_create_refuses_without_a_network_address(self):
        import qt_databases
        server = _FakeServer()
        with self.assertRaises(ValueError) as caught:
            qt_databases.run_create("Mesa", "motus", "lan", "", True, server=server, adapters=[])
        self.assertIn("network", str(caught.exception))
        self.assertFalse(server.ready)


class DeleteGameTests(unittest.TestCase):
    """11.0.4: the host deletes a game for good; a forgotten one is never lost."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

        class Shared:                                # (one server for the class: initdb takes a while)
            addCleanup = staticmethod(cls.addClassCleanup)

            @staticmethod
            def skipTest(reason):
                raise unittest.SkipTest(reason)
        _MemoryKeyring(Shared)
        cls.server = _host_server(Shared)

    def setUp(self):
        import db_registry
        import hosting

        def drop_all():
            for game in self.server.config().databases:
                self.server.drop_database(game["database"])
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        self.addCleanup(lambda: shutil.rmtree(db_registry.certs_folder(), ignore_errors=True))
        self.addCleanup(drop_all)
        for target in ("hosting.ensure_host_process", "hosting.set_start_with_windows"):
            item = patch(target)
            item.start()
            self.addCleanup(item.stop)
        real = hosting.HostServer
        item = patch("hosting.HostServer", lambda *a, **k: real(self.server.folder, self.server.bin))
        item.start()
        self.addCleanup(item.stop)

    def _create(self, name="Mesa velha"):
        import qt_databases
        return qt_databases.run_create(name, "motus", "local", server=self.server)["entry"]

    def _databases(self):
        with self.server.admin_connect() as con:
            names = {row[0] for row in con.execute("SELECT datname FROM pg_database").fetchall()}
            roles = {row[0] for row in con.execute("SELECT rolname FROM pg_roles").fetchall()}
        return names, roles

    def _auth(self):
        from qt_auth import AuthController
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
        return auth

    def test_delete_removes_everything_and_keeps_a_backup(self):
        import db_registry
        import hosting
        import qt_databases
        entry, other = self._create(), self._create("Outra")
        db_registry.select_entry(entry["id"])
        target = Path(tempfile.mkdtemp()) / "mesa.dump"
        self.addCleanup(shutil.rmtree, target.parent, True)
        held = db_registry.entry_database(entry["id"])            # (someone still connected)
        with held.connect() as con:
            con.execute("SELECT 1")
        result = qt_databases.run_delete(entry["database"], target)
        held.close()
        self.assertTrue(result["was_current"])
        self.assertGreater(target.stat().st_size, 1000)
        names, roles = self._databases()
        self.assertNotIn(entry["database"], names)
        self.assertNotIn(entry["username"], roles)
        self.assertIn(other["database"], names)
        self.assertIsNone(db_registry.get_entry(entry["id"]))
        self.assertIsNone(hosting.game_password(entry["database"]))
        self.assertFalse(Path(entry["cert_file"]).exists())
        self.assertEqual([g["database"] for g in self.server.config().databases], [other["database"]])
        self.assertNotIn(entry["database"], (self.server.data / "pg_hba.conf").read_text(encoding="utf-8"))
        self._open(other).close()

    def _open(self, entry):
        import db_registry
        database = db_registry.entry_database(entry["id"])
        self.addCleanup(database.close)
        return database

    def test_a_stopped_host_starts_when_its_game_opens(self):
        import hosting
        entry = self._create()
        self.server.stop()
        self.assertFalse(self.server.running())
        hosting.ensure_game("lsh_not_here_0000")
        self.assertFalse(self.server.running())
        hosting.ensure_game(entry["database"])
        self.assertTrue(self.server.running())
        self._open(entry).instance_info()

    def test_the_login_starts_the_host_of_the_game_it_opens(self):
        import db_registry
        from qt_auth import AuthController
        entry = self._create()
        db_registry.mark_current(entry["id"])
        order = []

        class Stop(Exception):
            pass

        def database(**_kw):
            order.append("connect")
            raise Stop
        with patch("qt_auth.connection_settings", return_value=("postgresql://u:p@127.0.0.1:5440/d", "require", "")), \
                patch("hosting.ensure_game", side_effect=lambda name: order.append(name)), \
                patch("host_repair.repair"), patch("qt_auth.LSHDatabase", database), self.assertRaises(Stop):
            AuthController._open_database()
        self.assertEqual(order, [entry["database"], "connect"])

    def test_this_pcs_own_games_are_not_found_on_the_network(self):
        import db_registry
        import discovery
        import qt_databases
        entry = self._create()
        db_registry.remove_entry(entry["id"])
        picker = qt_databases.DatabasePicker(self._auth())
        self.addCleanup(picker.close)
        picker._found_loaded([discovery.Found("127.0.0.1", 5440, "Mesa velha", "motus", entry["database"], "AB",
                                              channel.CHANNEL)])
        self.assertEqual(picker.found_list.count(), 0)

    def test_a_busy_lsh_says_so_instead_of_doing_nothing(self):
        import qt_databases
        self._create()
        auth = self._auth()
        picker = qt_databases.DatabasePicker(auth)
        self.addCleanup(picker.close)
        auth._busy = True
        with patch.object(qt_databases, "_ask_error") as said, patch.object(auth, "selectDatabase") as select:
            picker._open()
        auth._busy = False
        said.assert_called_once()
        select.assert_not_called()

    def test_another_game_keeps_the_autostart_choice(self):
        import qt_databases
        self._create()
        for on in (True, False):
            with patch("hosting.start_with_windows", return_value=on), patch("hosting.list_adapters", return_value=[]):
                wizard = qt_databases.CreateDatabaseWizard(None)
            self.addCleanup(wizard.close)
            self.assertEqual(wizard.autostart.isChecked(), on)

    def test_a_failed_backup_deletes_nothing(self):
        import qt_databases
        entry = self._create()
        with patch.object(type(self.server), "backup", side_effect=RuntimeError("no space")):
            with self.assertRaises(RuntimeError):
                qt_databases.run_delete(entry["database"], Path("x.dump"))
        self.assertIn(entry["database"], self._databases()[0])

    def test_only_this_hosts_games_can_be_deleted(self):
        import qt_databases
        for name in ("lsh_data_bank", "postgres", ""):
            with self.assertRaises(ValueError):
                qt_databases.run_delete(name)
        self.assertIn("postgres", self._databases()[0])

    def test_a_forgotten_game_can_be_put_back_with_the_same_password(self):
        import db_registry
        import qt_databases
        entry = self._create()
        password = db_registry.entry_password(entry["id"])
        qt_databases.forget_entry(entry["id"], db_registry.remove_entry)
        self.assertEqual([g["name"] for g in qt_databases.unlisted_games(self.server)], ["Mesa velha"])
        back, reset = qt_databases.run_relink(entry["database"])
        self.assertFalse(reset)
        self.assertEqual(db_registry.entry_password(back["id"]), password)
        self.assertEqual(qt_databases.unlisted_games(self.server), [])
        self.assertEqual(self._open(back).instance_info()["name"], "Mesa velha")

    def test_a_game_whose_password_is_lost_gets_a_new_one(self):
        import db_registry
        import hosting
        import qt_databases
        entry = self._create()
        old = db_registry.entry_password(entry["id"])
        db_registry.remove_entry(entry["id"])                     # (forgotten before 11.0.4)
        hosting.forget_game_password(entry["database"])
        back, reset = qt_databases.run_relink(entry["database"])
        self.assertTrue(reset)
        self.assertNotEqual(db_registry.entry_password(back["id"]), old)
        self.assertEqual(self._open(back).instance_info()["system"], "motus")

    def test_a_game_that_could_not_be_made_leaves_nothing(self):
        import db_registry
        import qt_databases
        with patch.object(qt_databases, "_prepare_database", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self._create()
        self.assertEqual((self.server.config().databases, db_registry.list_entries()), ([], []))
        self.assertFalse([n for n in self._databases()[0] if n.startswith("lsh_mesa")])

    def test_the_picker_deletes_after_the_name_is_typed(self):
        import db_registry
        import qt_databases
        entry = self._create()
        dialog = qt_databases.DeleteGameDialog("Mesa velha", entry["database"])
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.delete_button.isEnabled())
        dialog.name.setText("mesa")
        self.assertFalse(dialog.delete_button.isEnabled())
        dialog.name.setText("Mesa velha")
        self.assertTrue(dialog.delete_button.isEnabled())
        self.assertTrue(dialog.backup.isChecked())
        auth = self._auth()
        picker = qt_databases.DatabasePicker(auth)
        self.addCleanup(picker.close)
        picker.delete_game(entry["database"], None)
        _wait(auth, 60)
        self.assertEqual((picker.saved_list.count(), db_registry.list_entries()), (0, []))
        self.assertNotIn(entry["database"], self._databases()[0])

    def test_the_picker_shows_unlisted_games_and_puts_them_back(self):
        import db_registry
        import qt_databases
        entry = self._create()
        db_registry.remove_entry(entry["id"])
        auth = self._auth()
        picker = qt_databases.DatabasePicker(auth)
        self.addCleanup(picker.close)
        self.assertEqual(picker.saved_list.count(), 1)
        self.assertIn("not in your list", picker.saved_list.item(0).text())
        self.assertTrue(picker.delete_button.isEnabled())
        self.assertFalse(picker.standard_button.isEnabled())
        self.assertFalse(picker.forget_button.isEnabled())
        with patch.object(auth, "selectDatabase") as select:
            picker._open()
            _wait(auth, 60)
        select.assert_called_once()
        self.assertEqual(db_registry.list_entries()[0]["database"], entry["database"])

    def test_the_players_database_can_never_be_deleted_here(self):
        import db_registry
        import qt_databases
        db_registry.save_entry({"name": "LSH (Tailscale)", "system": "motus", "host": "cloudhost", "port": 5432,
                                "database": "lsh_data_bank", "username": "u", "sslmode": "verify-full",
                                "kind": "manual"}, "pw")
        picker = qt_databases.DatabasePicker(self._auth())
        self.addCleanup(picker.close)
        self.assertFalse(picker.delete_button.isEnabled())
        self.assertTrue(picker.forget_button.isEnabled())


class FreshInstallTests(unittest.TestCase):
    """11.0.5: a new (dev) install has no dead ends."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))

    def test_the_host_window_without_a_host_only_offers_to_create(self):
        import qt_databases
        made = []
        with patch("hosting.list_adapters", return_value=[]), patch("hosting.start_with_windows", return_value=False), \
                patch("hosting.HostServer.initialized", return_value=False):
            dialog = qt_databases.HostDialog(None, on_create=lambda: made.append(1))
        self.addCleanup(dialog.close)
        self.assertFalse(any(button.isEnabled() for button in dialog.host_buttons))
        self.assertFalse(dialog.mode.isEnabled() or dialog.autostart.isEnabled())
        self.assertFalse(dialog.create_button.isHidden())
        dialog.create_button.click()
        self.assertEqual(made, [1])

    def test_the_host_window_with_a_host_has_everything(self):
        import hosting
        import qt_databases
        with patch("hosting.list_adapters", return_value=[]), patch("hosting.start_with_windows", return_value=False), \
                patch("hosting.HostServer.initialized", return_value=True), \
                patch("hosting.HostServer.running", return_value=True), \
                patch("hosting.HostServer.config", return_value=hosting.HostConfig(5440, "local", "", [])):
            dialog = qt_databases.HostDialog(None)
        self.addCleanup(dialog.close)
        self.assertTrue(all(button.isEnabled() for button in dialog.host_buttons))
        self.assertTrue(dialog.create_button.isHidden())

    def _published(self):
        """A saved game of the published LSH on this PC (what dev may copy)."""
        import db_registry
        import keyring
        with patch.object(channel, "CHANNEL", "stable"):
            entry = db_registry.save_entry({"name": "LSH (Tailscale)", "system": "motus", "host": "cloudhost", "port": 5432,
                                            "database": "lsh_data_bank", "username": "u", "sslmode": "verify-full",
                                            "kind": "manual"}, "pw-live")
            path = db_registry.registry_path()
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        self.assertIsNotNone(keyring)
        return entry

    def test_dev_copies_from_the_published_list(self):
        import db_registry
        import qt_copy_dev
        entry = self._published()
        with patch.object(channel, "CHANNEL", "dev"), patch("test_copy.copy_info", return_value=None):
            self.assertEqual(db_registry.list_entries(), [])
            self.assertEqual([e["name"] for e in db_registry.published_entries()], ["LSH (Tailscale)"])
            dialog = qt_copy_dev.CopyDialog(auth=None)
            self.addCleanup(dialog.close)
            self.assertEqual(dialog.source.currentData(), ("published", entry["id"]))
            self.assertIn("published", dialog.source.currentText().lower())
            with patch("db_registry.LSHDatabase", create=True), patch("database.LSHDatabase") as opened:
                db_registry.published_database(entry["id"])
        self.assertIn("pw-live", opened.call_args.kwargs["dsn"])
        self.assertFalse(opened.call_args.kwargs["initialize"])

    def test_the_published_build_never_lists_them_twice(self):
        import db_registry
        self._published()
        with patch.object(channel, "CHANNEL", "stable"):
            self.assertEqual(db_registry.published_entries(), [])

    def test_a_private_copy_of_a_published_database(self):
        import qt_copy_dev
        entry = self._published()
        calls = []

        class Auth:
            def openTestCopy(self, *args):
                calls.append(args)
        with patch.object(channel, "CHANNEL", "dev"), patch("test_copy.copy_info", return_value=None):
            dialog = qt_copy_dev.CopyDialog(Auth())
            self.addCleanup(dialog.close)
            dialog.username.setText("gm")
            dialog.password.setText("secret")
            dialog._copy()
        self.assertEqual(calls, [(True, "gm", "secret", f"published:{entry['id']}")])
        self.assertTrue(dialog.opening)

    def test_a_startup_entry_without_a_host_removes_itself(self):
        import hosting
        with patch("hosting.acquire_host_lock", return_value=object()), patch("hosting.release_host_lock"), \
                patch("hosting.HostServer.initialized", return_value=False), \
                patch("hosting.set_start_with_windows") as startup:
            self.assertEqual(hosting.run_host(), 1)
        startup.assert_called_once_with(False, remember=False)


class CopyIntoDevTests(unittest.TestCase):
    GM_PW = "secure-password-123"

    def setUp(self):
        _MemoryKeyring(self)
        dev = patch.object(channel, "CHANNEL", "dev")      # (COPY INTO DEV exists only in dev builds)
        dev.start()
        self.addCleanup(dev.stop)

    def _source(self, server):
        """A published-looking PostgreSQL database at schema 41 on the test host."""
        from database import LSHDatabase
        from migrations import apply_migrations
        made = server.create_database("Live", "motus")
        cert = Path(tempfile.mkdtemp()) / "c.crt"
        self.addCleanup(shutil.rmtree, cert.parent, True)
        cert.write_text(server.certificate_pem(), encoding="ascii")
        dsn = f"postgresql://{made['role']}:{made['password']}@localhost:{server.config().port}/{made['database']}"
        source = LSHDatabase(dsn=dsn, sslmode="verify-ca", sslrootcert=str(cert), initialize=False)
        self.addCleanup(source.close)
        with source.connect() as con:
            apply_migrations(con, True, up_to=41)
        gm = source.create_user("gm", "Mestre", self.GM_PW, rank="AGENTE", role="ADMIN", clearance=5)
        source.create_user("ana", "Ana", "secure-password-456", rank="AGENTE")
        source.create_document("Relatorio", "GENERAL", "GENERAL", 1, "corpo", gm)
        return source

    def _counts(self, db):
        from migrations import current_version
        with db.connect() as con:
            return (current_version(con), con.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"],
                    con.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"])

    def test_copy_into_dev_from_an_old_published_database(self):
        import copy_dev
        import db_registry
        from qt_auth import foreign_database
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        server = _host_server(self)
        source = self._source(server)
        before = self._counts(source)
        with patch.object(channel, "CHANNEL", "dev"):
            entry = copy_dev.copy_into_dev(source, "gm", self.GM_PW, "Copia da mesa", server=server)
            target = db_registry.entry_database(entry["id"])
            self.addCleanup(target.close)
            self.assertFalse(foreign_database(target))
            info = target.instance_info()
            self.assertEqual((info["created_by_channel"], info["name"], info["system"]),
                             ("dev", "Copia da mesa", "motus"))
            version, users, documents = self._counts(target)
            self.assertEqual((users, documents), before[1:])
            from migrations import MIGRATIONS
            self.assertEqual(version, MIGRATIONS[-1].version)
            gm = target.authenticate("gm", self.GM_PW)
            self.assertIsNotNone(gm)
            target.create_document("Novo", "GENERAL", "GENERAL", 1, "corpo", gm["id"])   # (sequences reset)
            self.assertEqual(self._counts(target)[2], before[2] + 1)
        self.assertEqual(self._counts(source), before)
        self.assertEqual(entry["kind"], "hosted")

    def _check_copy(self, source, before):
        import copy_dev
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        server = self._server
        with patch.object(channel, "CHANNEL", "dev"):
            entry = copy_dev.copy_into_dev(source, "gm", self.GM_PW, "Copia", server=server)
            target = db_registry.entry_database(entry["id"])
            self.addCleanup(target.close)
            self.assertEqual(self._counts(target)[1:], before[1:])
            gm = target.authenticate("gm", self.GM_PW)
            target.create_document("Novo", "GENERAL", "GENERAL", 1, "corpo", gm["id"])
            self.assertEqual(target.instance_info()["created_by_channel"], "dev")

    def test_copy_into_dev_from_a_latest_schema_database(self):
        from migrations import apply_migrations
        self._server = _host_server(self)
        source = self._source(self._server)
        with source.connect() as con:
            apply_migrations(con, True)                       # (has lsh_instance, a TEXT id)
        self._check_copy(source, self._counts(source))

    def test_copy_into_dev_from_a_test_copy(self):
        from database import LSHDatabase
        self._server = _host_server(self)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        source = LSHDatabase(folder / "copy.sqlite3")
        gm = source.create_user("gm", "Mestre", self.GM_PW, rank="AGENTE", role="ADMIN", clearance=5)
        source.create_user("ana", "Ana", "secure-password-456", rank="AGENTE")
        source.create_document("Relatorio", "GENERAL", "GENERAL", 1, "corpo", gm)
        self._check_copy(source, self._counts(source))

    def test_a_failed_copy_leaves_nothing_behind(self):
        import copy_dev
        import db_registry
        server = _host_server(self)
        source = self._source(server)
        databases = len(server.config().databases)
        with patch.object(channel, "CHANNEL", "dev"), \
                patch.object(copy_dev, "_copy_rows", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                copy_dev.copy_into_dev(source, "gm", self.GM_PW, "Falha", server=server)
        self.assertEqual(len(server.config().databases), databases)
        self.assertEqual(db_registry.list_entries(), [])
        with server.admin_connect() as admin:
            names = [row[0] for row in admin.execute("SELECT datname FROM pg_database").fetchall()]
        self.assertFalse(any(name.startswith("lsh_falha_") for name in names))

    def test_copy_dialog_lists_saved_databases_and_the_test_copy(self):
        import db_registry
        import qt_copy_dev
        from PySide6.QtWidgets import QApplication
        QApplication.instance() or QApplication([])
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        entry = db_registry.save_entry({"name": "Live", "system": "motus", "host": "h", "port": 5432,
                                        "database": "d", "username": "u", "sslmode": "verify-full",
                                        "kind": "manual"}, "pw")
        with patch("test_copy.copy_info", return_value={"made_at": "2026-12-02T00:53:46+00:00", "rows": "1812"}):
            dialog = qt_copy_dev.CopyDialog(auth=None, entry_id=entry["id"])
        self.addCleanup(dialog.close)
        sources = [dialog.source.itemData(row) for row in range(dialog.source.count())]
        self.assertIn(("test-copy", None), sources)
        self.assertIn(("entry", entry["id"]), sources)
        self.assertEqual(dialog.source.currentData(), ("entry", entry["id"]))       # (the one picked in the list)
        self.assertTrue(dialog.private.isChecked())
        dialog.source.setCurrentIndex(sources.index(("test-copy", None)))
        self.assertFalse(dialog.private.isEnabled())                                # (a copy of the copy: hosted only)
        self.assertTrue(dialog.hosted.isChecked())

    def test_copy_into_dev_needs_the_gm(self):
        import copy_dev
        server = _host_server(self)
        source = self._source(server)
        databases = len(server.config().databases)
        with patch.object(channel, "CHANNEL", "dev"):
            with self.assertRaises(PermissionError):
                copy_dev.copy_into_dev(source, "ana", "secure-password-456", "Copia", server=server)
        self.assertEqual(len(server.config().databases), databases)


class Phase1MinorFixTests(unittest.TestCase):
    """11.0.0 Phase 2: the small Phase 1 issues."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _MemoryKeyring(self)
        import db_registry
        self.addCleanup(lambda: db_registry.registry_path().unlink(missing_ok=True))
        self.addCleanup(lambda: shutil.rmtree(db_registry.certs_folder(), ignore_errors=True))

    # 1. the network adapters are read once, not on every scan / dialog
    def test_adapters_are_cached(self):
        import hosting
        hosting._adapter_cache.clear()
        self.addCleanup(hosting._adapter_cache.clear)
        with patch("hosting._read_adapters", return_value=hosting.parse_adapters(ADAPTERS_JSON)) as read:
            first = hosting.list_adapters()
            second = hosting.list_adapters()
            self.assertEqual(first, second)
            self.assertEqual(read.call_count, 1)
            hosting.list_adapters(max_age=0)
            self.assertEqual(read.call_count, 2)

    # 2. a "this PC only" host isn't listed on the network
    def test_a_this_pc_only_host_answers_no_scan(self):
        import discovery
        import hosting
        local = hosting.HostConfig(5440, "local", "", _config().databases)
        self.assertIsNone(discovery.answer(discovery.QUERY, local, "AB"))
        self.assertIsNotNone(discovery.answer(discovery.QUERY, _config(), "AB"))

    # 3. the GM's PC got a new address: a joined game follows it
    def _joined(self, host="192.168.0.12", fingerprint="AB:CD", kind="joined"):
        import db_registry
        return db_registry.save_entry({"name": "Mesa", "system": "motus", "host": host, "port": 5440,
                                       "database": "lsh_mesa_ab12", "username": "u", "sslmode": "verify-ca",
                                       "fingerprint": fingerprint, "kind": kind}, "pw")

    def _found(self, address="192.168.0.40", fingerprint="AB:CD", database="lsh_mesa_ab12", port=5440):
        import discovery
        return discovery.Found(address, port, "Mesa", "motus", database, fingerprint, channel.CHANNEL)

    def _moves(self, found, old_answers=False, real="AB:CD"):
        import db_registry
        with patch("invites.fingerprint", return_value=real):
            return db_registry.moved_hosts([found], reachable=lambda host, port: old_answers,
                                           fetch=lambda host, port: b"der")

    def test_a_joined_game_follows_its_host_to_a_new_address(self):
        import db_registry
        entry = self._joined()
        moves = self._moves(self._found())
        self.assertEqual(moves, [(entry["id"], "192.168.0.40", 5440)])
        self.assertEqual(db_registry.get_entry(entry["id"])["host"], "192.168.0.12")    # (a check only)
        db_registry.move_entry(*moves[0])
        self.assertEqual(db_registry.get_entry(entry["id"])["host"], "192.168.0.40")
        self.assertEqual(db_registry.entry_password(entry["id"]), "pw")

    def test_an_address_that_still_works_is_kept(self):
        self._joined(host="100.101.1.2")             # (Tailscale: the LAN address fails away from home)
        self.assertEqual(self._moves(self._found(), old_answers=True), [])

    def test_a_scan_answer_alone_is_not_proof(self):
        self._joined()                               # (anyone on the Wi-Fi can copy the fingerprint)
        self.assertEqual(self._moves(self._found(), real="EE:FF"), [])

    def test_an_unreachable_new_address_moves_nothing(self):
        import db_registry
        self._joined()

        def refuse(host, port):
            raise OSError("refused")
        self.assertEqual(db_registry.moved_hosts([self._found()], reachable=lambda h, p: False, fetch=refuse), [])

    def test_another_certificate_or_game_never_moves(self):
        self._joined()
        for found in (self._found(fingerprint="EE:FF"), self._found(fingerprint=""),
                      self._found(database="lsh_other")):
            self.assertEqual(self._moves(found), [])

    def test_this_pcs_own_games_never_move(self):
        self._joined(host="127.0.0.1", kind="hosted")
        self.assertEqual(self._moves(self._found()), [])

    def test_the_current_game_reconnects_to_the_new_address(self):
        import db_registry
        import postgres_connection
        entry = self._joined()
        db_registry.select_entry(entry["id"])
        db_registry.move_entry(entry["id"], "192.168.0.40", 5440)
        self.assertIn("@192.168.0.40:5440/", postgres_connection.saved_connection_settings()[0])

    # 5. CREATE can't be cancelled half-way (the game would exist, unseen)
    def test_the_create_wizard_stays_open_while_creating(self):
        import qt_databases
        from PySide6.QtWidgets import QDialog

        class _Auth:
            calls = []

            def run_background(self, operation, success, failure):
                self.calls.append((operation, success, failure))
                return True

        auth = _Auth()
        with patch("hosting.list_adapters", return_value=[]):
            wizard = qt_databases.CreateDatabaseWizard(auth)
        self.addCleanup(wizard.close)
        wizard.name.setText("Mesa")
        for button in wizard.reach.buttons():
            button.setChecked(button.property("mode") == "local")
        wizard.show()
        with patch("hosting.find_pg_bin", return_value=Path("C:/pg/bin")):
            wizard.create.click()
        self.assertEqual(len(auth.calls), 1)
        self.assertFalse(wizard.cancel_button.isEnabled())
        wizard.reject()
        self.assertTrue(wizard.isVisible())
        wizard._failed(RuntimeError("x"))
        self.assertTrue(wizard.cancel_button.isEnabled())
        wizard.reject()
        self.assertEqual(wizard.result(), QDialog.DialogCode.Rejected)
        self.assertFalse(wizard.isVisible())

    # 7. a PC that played before 11.0.0: its one connection becomes the first saved game
    def test_the_connection_saved_before_11_becomes_the_first_entry(self):
        import db_registry
        import postgres_connection
        self.addCleanup(postgres_connection.forget_connection_settings)
        with patch("postgres_connection.install_root_certificate", return_value=""):
            postgres_connection.save_connection_settings(postgres_connection.LIVE_HOST, 5432, "lsh_data_bank",
                                                         "lsh_app", "pw-live", "verify-full")
        entry = db_registry.adopt_saved_connection()
        self.assertEqual(entry["name"], "LSH (Tailscale)")
        self.assertEqual((entry["host"], entry["port"], entry["database"], entry["username"], entry["system"]),
                         (postgres_connection.LIVE_HOST, 5432, "lsh_data_bank", "lsh_app", "motus"))
        self.assertEqual(entry["sslmode"], "verify-full")
        self.assertEqual(db_registry.entry_password(entry["id"]), "pw-live")
        self.assertEqual(db_registry.current_id(), entry["id"])
        self.assertIsNone(db_registry.adopt_saved_connection())          # (once: the list isn't empty now)
        self.assertEqual(len(db_registry.list_entries()), 1)

    def test_nothing_saved_nothing_adopted(self):
        import db_registry
        self.assertIsNone(db_registry.adopt_saved_connection())
        self.assertEqual(db_registry.list_entries(), [])

    # 6. (11.0.1) a saved game that can't be reached never opens the picker by itself
    def test_a_failed_connection_does_not_open_the_picker(self):
        from PySide6.QtCore import QCoreApplication
        from qt_app import LoginWindow
        from qt_auth import AuthController
        with patch("qt_auth.remembered_login", return_value=None), \
                patch("qt_auth.connection_settings", return_value=("", "require", "")):
            auth = AuthController()
            self.addCleanup(auth.close)
            _wait(auth)
        auth._set_status("DATABASE ERROR // OperationalError: connection timeout")
        with patch("qt_app.LoginWindow.choose_database") as choose:
            window = LoginWindow(auth)
            self.addCleanup(window.close)
            window.show()
            for _ in range(5):
                QCoreApplication.processEvents()
        choose.assert_not_called()

    # 8. (11.0.1) the standard database: opened every time LSH starts
    def test_the_standard_database_opens_at_every_start(self):
        import db_registry
        import postgres_connection
        live = self._joined(host="100.64.0.1")
        other = self._joined(host="192.168.0.9")
        db_registry.select_entry(live["id"])
        db_registry.prepare_startup()
        self.assertEqual(db_registry.standard_id(), live["id"])          # (the one in use, the first time)
        db_registry.select_entry(other["id"])                            # another game, this time only
        db_registry.prepare_startup()
        self.assertEqual(db_registry.current_id(), live["id"])
        self.assertIn("@100.64.0.1:", postgres_connection.saved_connection_settings()[0])
        db_registry.set_standard(other["id"])
        db_registry.prepare_startup()
        self.assertEqual(db_registry.current_id(), other["id"])

    def test_the_first_standard_is_the_players_game_not_a_test_one(self):
        import db_registry
        import postgres_connection
        live = self._joined(host=postgres_connection.LIVE_HOST)
        test = self._joined(host="127.0.0.1", kind="hosted")
        db_registry.select_entry(test["id"])                 # (a game hosted to try things, open right now)
        db_registry.prepare_startup()
        self.assertEqual(db_registry.standard_id(), live["id"])
        self.assertEqual(db_registry.current_id(), live["id"])

    def test_forgetting_the_standard_database_clears_it(self):
        import db_registry
        entry = self._joined()
        db_registry.set_standard(entry["id"])
        db_registry.remove_entry(entry["id"])
        self.assertIsNone(db_registry.standard_id())
        db_registry.prepare_startup()                                    # (nothing saved: nothing happens)
        self.assertIsNone(db_registry.standard_id())

    def test_a_standard_database_without_its_password_keeps_the_current_one(self):
        import db_registry
        live, other = self._joined(host="100.64.0.1"), self._joined(host="192.168.0.9")
        db_registry.select_entry(live["id"])
        db_registry.set_standard(other["id"])
        with patch("db_registry.entry_password", return_value=None):
            db_registry.prepare_startup()
        self.assertEqual(db_registry.current_id(), live["id"])

    def test_the_old_connection_becomes_the_standard_database(self):
        import db_registry
        import postgres_connection
        self.addCleanup(postgres_connection.forget_connection_settings)
        with patch("postgres_connection.install_root_certificate", return_value=""):
            postgres_connection.save_connection_settings(postgres_connection.LIVE_HOST, 5432, "lsh_data_bank",
                                                         "lsh_app", "pw-live", "verify-full")
        db_registry.prepare_startup()
        self.assertEqual(db_registry.get_entry(db_registry.standard_id())["name"], "LSH (Tailscale)")

    def test_the_picker_sets_the_standard_database(self):
        import db_registry
        import qt_databases
        first, second = self._joined(host="100.64.0.1"), self._joined(host="192.168.0.9")

        class _Auth:
            def run_poll(self, *_a, **_k):
                return False
        picker = qt_databases.DatabasePicker(_Auth())
        self.addCleanup(picker.close)
        for row in range(picker.saved_list.count()):
            if picker.saved_list.item(row).data(qt_databases.Qt.ItemDataRole.UserRole) == second["id"]:
                picker.saved_list.setCurrentRow(row)
        picker.standard_button.click()
        self.assertEqual(db_registry.standard_id(), second["id"])
        marked = [picker.saved_list.item(row).text() for row in range(picker.saved_list.count())
                  if "STANDARD" in picker.saved_list.item(row).text()]
        self.assertEqual(len(marked), 1)
        self.assertNotEqual(first["id"], second["id"])


if __name__ == "__main__":
    unittest.main()
