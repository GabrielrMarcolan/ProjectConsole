"""11.0.0: host an LSH database on this PC.

A GM creates a game from the login screen; LSH sets up a PostgreSQL server
of its own (bundled binaries, or an installed PostgreSQL in dev) under the
settings folder, with a self-signed TLS certificate, and lets players reach
it from this PC only, the LAN / same Wi-Fi, or a VPN the GM picks. A
headless ``LSH.exe --host`` keeps the server running and answers LAN
discovery (see discovery.py).

The decisions are plain functions (rendered configuration, firewall
commands, which networks may connect); ``HostServer`` runs them.
"""
from __future__ import annotations

import datetime
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

try:
    import winreg
except ImportError:            # (not Windows)
    winreg = None

try:
    from . import channel, process_env, systems
    from .postgres_connection import libpq_file_path
except ImportError:
    import channel
    import process_env
    import systems
    from postgres_connection import libpq_file_path

# 11.0.10: the dev build's host on the GM's PC sits beside the published one: its own port, discovery
# port and firewall rules (it took the published host's discovery port and rewrote / deleted its rules)
DEFAULT_PORT = 5450 if channel.is_dev() else 5440
DISCOVERY_PORT = 47322 if channel.is_dev() else 47321
SUPERUSER = "lsh_host"
REACH_MODES = ("local", "lan", "vpn")
REACH_LABELS = {"local": "THIS PC ONLY", "lan": "LAN - SAME WI-FI", "vpn": "VPN"}
SYSTEMS = tuple((s.key, s.name, s.available) for s in systems.all_systems())   # (key, label, available)
CGNAT = ipaddress.ip_network("100.64.0.0/10")
PRIVATE = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def host_folder() -> Path:
    return channel.app_data_folder() / "host"


def data_folder() -> Path:
    return host_folder() / "pgdata"


# ------------------------------------------------------------ certificate
def make_certificate(common_name: str = "LSH host") -> tuple[str, str]:
    """(certificate PEM, key PEM): self-signed, a CA (players use it as
    their root with verify-ca), ten years."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=5)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .sign(key, hashes.SHA256()))
    return (cert.public_bytes(serialization.Encoding.PEM).decode("ascii"),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                              serialization.NoEncryption()).decode("ascii"))


# ------------------------------------------------------------ networks
@dataclass(frozen=True)
class Adapter:
    name: str
    address: str
    prefix: int


def parse_adapters(json_text: str) -> list:
    """Adapters from PowerShell's Get-NetIPAddress | ConvertTo-Json (one
    object or a list); [] on anything else."""
    try:
        data = json.loads(json_text)
    except (TypeError, ValueError):
        return []
    if isinstance(data, dict):
        data = [data]
    found = []
    for item in data if isinstance(data, list) else []:
        try:
            found.append(Adapter(str(item["InterfaceAlias"]), str(item["IPAddress"]), int(item["PrefixLength"])))
        except (KeyError, TypeError, ValueError):
            continue
    return found


_adapter_cache = {}


def list_adapters(max_age: float = 30.0) -> list:
    """The PC's IPv4 adapters. Reading them starts PowerShell (about a
    second, which froze the dialogs and ran on every LAN scan): an answer is
    reused for ``max_age`` seconds. Changes to the server use ``max_age=0``."""
    now = time.monotonic()
    cached = _adapter_cache.get("adapters")
    if cached is not None and max_age > 0 and now - cached[0] < max_age:
        return list(cached[1])
    adapters = _read_adapters()
    _adapter_cache["adapters"] = (now, list(adapters))
    return adapters


def _read_adapters() -> list:
    command = ("Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias,IPAddress,PrefixLength "
               "| ConvertTo-Json -Compress")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, errors="replace",
                              timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return []
    return parse_adapters(done.stdout)


def adapter_cidr(adapter: Adapter) -> str:
    address = ipaddress.ip_address(adapter.address)
    if address in CGNAT:
        return str(CGNAT)            # (Tailscale and other CGNAT VPNs: the whole range)
    return str(ipaddress.ip_interface(f"{adapter.address}/{adapter.prefix}").network)


def vpn_cidr(adapter: Adapter) -> str:
    return adapter_cidr(adapter)


def lan_cidrs(adapters) -> list:
    nets = set()
    for adapter in adapters:
        try:
            address = ipaddress.ip_address(adapter.address)
        except ValueError:
            continue
        if any(address in net for net in PRIVATE):
            nets.add(ipaddress.ip_interface(f"{adapter.address}/{adapter.prefix}").network)
    return [str(net) for net in sorted(nets)]


def player_cidrs(mode: str, adapters, vpn_adapter: str = "") -> list:
    if mode == "local":
        return ["127.0.0.1/32", "::1/128"]
    if mode == "lan":
        # Any private network: the GM may host from another Wi-Fi later
        # (the password and TLS still guard every connection).
        return [str(net) for net in PRIVATE]
    if mode == "vpn":
        adapter = next((item for item in adapters if item.name == vpn_adapter), None)
        if adapter is None:
            raise ValueError(f"The network adapter {vpn_adapter!r} was not found. Is the VPN connected?")
        return [vpn_cidr(adapter)]
    raise ValueError(f"Unknown reach mode {mode!r}.")


def player_addresses(mode: str, adapters, vpn_adapter: str = "") -> list:
    """The addresses players type / the invite carries for this mode."""
    if mode == "local":
        return ["127.0.0.1"]
    if mode == "vpn":
        return [item.address for item in adapters if item.name == vpn_adapter]
    cidrs = [ipaddress.ip_network(net) for net in lan_cidrs(adapters)]
    return [item.address for item in adapters
            if any(ipaddress.ip_address(item.address) in net for net in cidrs)]


# ------------------------------------------------------------ configuration
def render_conf(port: int, mode: str) -> str:
    listen = "localhost" if mode == "local" else "*"
    return ("# Written by LSH (hosting.py): changed from the HOST dialog.\n"
            f"port = {int(port)}\n"
            f"listen_addresses = '{listen}'\n"
            "ssl = on\n"
            "ssl_cert_file = 'server.crt'\n"
            "ssl_key_file = 'server.key'\n"
            "password_encryption = 'scram-sha-256'\n"
            "max_connections = 60\n")


def render_hba(databases, cidrs) -> str:
    lines = ["# Written by LSH (hosting.py): only these connections are allowed.",
             f"host all {SUPERUSER} 127.0.0.1/32 scram-sha-256",
             f"host all {SUPERUSER} ::1/128 scram-sha-256"]
    for database, role in databases:
        for cidr in cidrs:
            lines.append(f"hostssl {database} {role} {cidr} scram-sha-256")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ firewall
def _rule_names(port: int) -> tuple:
    suffix = " (dev)" if channel.is_dev() else ""
    return f"LSH host {int(port)}{suffix}", f"LSH discovery {DISCOVERY_PORT}{suffix}"


def firewall_commands(port: int, mode: str, cidrs) -> list:
    tcp_name, udp_name = _rule_names(port)
    commands = [["netsh", "advfirewall", "firewall", "delete", "rule", f"name={tcp_name}"],
                ["netsh", "advfirewall", "firewall", "delete", "rule", f"name={udp_name}"]]
    if mode == "local":
        return commands
    remote = "LocalSubnet" if mode == "lan" else ",".join(cidrs)   # (lan: Windows keeps it current)
    for name, protocol, local_port in ((tcp_name, "TCP", port), (udp_name, "UDP", DISCOVERY_PORT)):
        commands.append(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in",
                         "action=allow", f"protocol={protocol}", f"localport={int(local_port)}",
                         f"remoteip={remote}"])
    return commands


def firewall_text(commands) -> str:
    return "\n".join(subprocess.list2cmdline(command) for command in commands) + "\n"


def _firewall_script(commands) -> str:
    """The .cmd run as administrator: a failed ``add rule`` stops it with
    an error (a failed ``delete`` is fine: there was nothing to delete)."""
    lines = ["@echo off"]
    for command in commands:
        lines.append(subprocess.list2cmdline(command))
        if "add" in command:
            lines.append("if errorlevel 1 exit /b 1")
    lines.append("exit /b 0")
    return "\r\n".join(lines) + "\r\n"


def _ps_quote(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _elevated_launch_ps(exe, arguments, verb=True) -> str:
    """PowerShell that runs ``exe`` (as administrator when ``verb``), waits
    and exits with its exit code; a refused UAC prompt or a launch error
    exits 1223 (never 0)."""
    args = ", ".join(_ps_quote(item) for item in arguments) or "@()"
    return ("try { $p = Start-Process -FilePath " + _ps_quote(exe) + " -ArgumentList " + args
            + (" -Verb RunAs" if verb else "") + " -Wait -WindowStyle Hidden -PassThru -ErrorAction Stop; "
            "if ($null -eq $p) { exit 1223 }; exit $p.ExitCode } catch { exit 1223 }")


def run_firewall(commands) -> bool:
    """Run the rules as administrator (one UAC prompt). False when refused
    or failed: the caller shows ``firewall_text`` to paste by hand."""
    script = Path(tempfile.mkdtemp(prefix="lsh-fw-")) / "rules.cmd"
    try:
        script.write_text(_firewall_script(commands), encoding="ascii")
        ps = _elevated_launch_ps("cmd.exe", ["/c", f'"{script}"'])
        done = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, errors="replace",
                              timeout=180, creationflags=NO_WINDOW)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    finally:
        try:
            script.unlink()
            script.parent.rmdir()
        except OSError:
            pass


# ------------------------------------------------------------ start with Windows
def run_key_name() -> str:
    return "LSH host" + (" (dev)" if channel.is_dev() else "")


def host_command() -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--host"]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return [str(windowless if windowless.is_file() else python), str(Path(__file__).with_name("qt_main.py")),
            "--host"]


def _autostart_wish():
    return host_folder() / "autostart.on"


def set_start_with_windows(on: bool, remember: bool = True) -> None:
    if remember:                                 # (the GM's choice, kept across upgrades)
        wish = _autostart_wish()
        if on:
            wish.parent.mkdir(parents=True, exist_ok=True)
            wish.write_text("1", encoding="ascii")
        else:
            wish.unlink(missing_ok=True)
    if winreg is None:
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, run_key_name(), 0, winreg.REG_SZ, subprocess.list2cmdline(host_command()))
        else:
            try:
                winreg.DeleteValue(key, run_key_name())
            except (FileNotFoundError, KeyError):
                pass


def start_with_windows() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, run_key_name())
        return True
    except (FileNotFoundError, KeyError, OSError):
        return False


# ------------------------------------------------------------ binaries, ports, names
def _has_server(folder: Path) -> bool:
    return all((folder / name).is_file() for name in ("initdb.exe", "pg_ctl.exe", "postgres.exe"))


def find_pg_bin():
    """PostgreSQL binaries: bundled with LSH, $LSH_PGBIN, or (dev) the
    newest installed PostgreSQL. None when there are none."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).parent / "pgsql" / "bin")
    candidates.append(Path(__file__).resolve().parents[1] / "pgsql" / "bin")
    if os.environ.get("LSH_PGBIN"):
        candidates.append(Path(os.environ["LSH_PGBIN"]))
    installed = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL"
    if installed.is_dir():
        versions = sorted((item for item in installed.iterdir() if item.name.split(".")[0].isdigit()),
                          key=lambda item: float(item.name) if re.fullmatch(r"\d+(\.\d+)?", item.name) else 0,
                          reverse=True)
        candidates.extend(item / "bin" for item in versions)
    return next((folder for folder in candidates if _has_server(folder)), None)


def free_port(start: int = DEFAULT_PORT) -> int:
    for port in range(int(start), int(start) + 200):
        try:
            for address in ("127.0.0.1", "0.0.0.0"):
                with socket.socket() as probe:
                    probe.bind((address, port))
            return port
        except OSError:
            continue
    raise OSError(f"No free port between {start} and {int(start) + 199}.")


def slug_names(display: str) -> tuple:
    plain = unicodedata.normalize("NFKD", str(display or "")).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]", "", plain)[:20] or "game"
    database = f"lsh_{slug}_{secrets.token_hex(2)}"
    return database, database + "_app"


# ------------------------------------------------------------ the server
KEYRING_NAME = "LSH DATA BANK host"


@dataclass
class HostConfig:
    port: int
    mode: str
    vpn_adapter: str = ""
    databases: list = None          # [{database, role, name, system}]

    def to_json(self):
        return {"port": int(self.port), "mode": self.mode, "vpn_adapter": self.vpn_adapter,
                "databases": list(self.databases or [])}


def _superuser_password(store=None):
    import keyring
    service = channel.keyring_service(KEYRING_NAME)
    if store is not None:
        keyring.set_password(service, SUPERUSER, store)
        return store
    value = keyring.get_password(service, SUPERUSER)
    if not value:
        raise RuntimeError("The host's administrator password is missing from Windows Credential Manager.")
    return value


GAME_KEYRING = "LSH DATA BANK hosted game"


def game_password(database, store=None):
    """11.0.4: a hosted game's password, kept by the HOST too: a game
    forgotten in the picker can be put back (the players' codes still work)."""
    import keyring
    service = channel.keyring_service(GAME_KEYRING)
    if store is not None:
        keyring.set_password(service, database, store)
        return store
    return keyring.get_password(service, database)


def forget_game_password(database):
    import keyring
    try:
        keyring.delete_password(channel.keyring_service(GAME_KEYRING), database)
    except Exception:                                # (none stored)
        pass


class HostServer:
    """This PC's LSH PostgreSQL server (one per PC and channel)."""

    def __init__(self, folder=None, bin_dir=None):
        self.folder = Path(folder or host_folder())
        self.bin = Path(bin_dir) if bin_dir else find_pg_bin()
        self.data = self.folder / "pgdata"
        self.log = self.folder / "server.log"
        self.config_path = self.folder / "host.json"

    # -- helpers
    def _exe(self, name):
        if self.bin is None:
            raise RuntimeError("PostgreSQL was not found on this PC: reinstall LSH (it brings its own).")
        return str(self.bin / name)

    def _run(self, name, *args, env=None, timeout=120, check=True):
        done = subprocess.run([self._exe(name), *map(str, args)], capture_output=True, text=True, errors="replace", env=env,
                              timeout=timeout, creationflags=NO_WINDOW)
        if check and done.returncode != 0:
            raise RuntimeError(f"{name} failed: {(done.stderr or done.stdout).strip()[-600:]}")
        return done

    def initialized(self):
        return (self.data / "PG_VERSION").is_file()

    def config(self):
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
            return HostConfig(int(data["port"]), str(data["mode"]), str(data.get("vpn_adapter") or ""),
                              list(data.get("databases") or []))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save_config(self, cfg):
        self.folder.mkdir(parents=True, exist_ok=True)
        temporary = self.config_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(cfg.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, self.config_path)

    def _write_conf(self, cfg, adapters=None):
        if adapters is None and cfg.mode != "local":
            adapters = list_adapters(max_age=0)
        cidrs = player_cidrs(cfg.mode, adapters or [], cfg.vpn_adapter)
        # The GM's own LSH connects through 127.0.0.1 in every mode.
        allowed = list(dict.fromkeys(player_cidrs("local", []) + cidrs))
        (self.data / "lsh_host.conf").write_text(render_conf(cfg.port, cfg.mode), encoding="utf-8")
        pairs = [(item["database"], item["role"]) for item in cfg.databases or []]
        (self.data / "pg_hba.conf").write_text(render_hba(pairs, allowed), encoding="utf-8")
        return cidrs

    # -- lifecycle
    def init(self, port=DEFAULT_PORT, mode="local", vpn_adapter="", adapters=None):
        if mode not in REACH_MODES:
            raise ValueError(f"Unknown reach mode {mode!r}.")
        if self.initialized():
            raise RuntimeError("This PC's LSH host is already set up.")
        self.folder.mkdir(parents=True, exist_ok=True)
        port = free_port(port)
        password = _superuser_password(store=secrets.token_urlsafe(24))
        handle, pwfile = tempfile.mkstemp(prefix="lsh-pw-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(password + "\n")
            self._run("initdb.exe", "-D", self.data, "-U", SUPERUSER, "-A", "scram-sha-256", "--pwfile", pwfile,
                      "-E", "UTF8", "--locale=C", timeout=300)
        finally:
            os.unlink(pwfile)
        cert, key = make_certificate()
        (self.data / "server.crt").write_text(cert, encoding="ascii")
        (self.data / "server.key").write_text(key, encoding="ascii")
        conf = self.data / "postgresql.conf"
        text = conf.read_text(encoding="utf-8")
        if "include_if_exists = 'lsh_host.conf'" not in text:
            conf.write_text(text + "\n# LSH\ninclude_if_exists = 'lsh_host.conf'\n", encoding="utf-8")
        cfg = HostConfig(port, mode, vpn_adapter, [])
        self._write_conf(cfg, adapters)
        self.save_config(cfg)
        return cfg

    def running(self):
        if not self.initialized():
            return False
        return self._run("pg_ctl.exe", "status", "-D", self.data, check=False, timeout=30).returncode == 0

    def start(self, timeout=60):
        if self.running():
            return
        flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
        command = [self._exe("pg_ctl.exe"), "start", "-w", "-t", str(int(timeout)), "-D", str(self.data),
                   "-l", str(self.log)]
        try:
            process = subprocess.Popen(command, creationflags=flags | breakaway, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        except OSError:                      # (a job that forbids breaking away)
            process = subprocess.Popen(command, creationflags=flags, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        failed = process.wait(timeout + 30) != 0
        for _ in range(20 if failed else 1):         # (LSH --host may be starting it at the same moment)
            if self.running():
                return
            time.sleep(0.5)
        if failed or not self.running():
            tail = ""
            try:
                tail = self.log.read_text(encoding="utf-8", errors="replace")[-600:]
            except OSError:
                pass
            raise RuntimeError("The LSH host didn't start. " + tail.strip())

    def stop(self):
        if self.running():
            self._run("pg_ctl.exe", "stop", "-D", self.data, "-m", "fast", "-w", check=False, timeout=90)

    def reload(self, adapters=None):
        cfg = self.config()
        self._write_conf(cfg, adapters)
        if self.running():
            self._run("pg_ctl.exe", "reload", "-D", self.data, check=False, timeout=30)

    def set_reach(self, mode, vpn_adapter="", adapters=None):
        cfg = self.config()
        if mode not in REACH_MODES:
            raise ValueError(f"Unknown reach mode {mode!r}.")
        if adapters is None and mode != "local":
            adapters = list_adapters(max_age=0)
        player_cidrs(mode, adapters or [], vpn_adapter)   # (raises before anything changes)
        listen_changed = (cfg.mode == "local") != (mode == "local")
        cfg.mode, cfg.vpn_adapter = mode, vpn_adapter
        self.save_config(cfg)
        self.reload(adapters)
        if listen_changed and self.running():           # (listen_addresses needs a restart)
            self.stop()
            self.start()
        return cfg

    def _own_certificate(self):
        """11.0.6: named in every connection of the host itself. Left out,
        libpq checks the server against any root.crt of the PC's other
        PostgreSQL (even with sslmode=require): "certificate verify failed"."""
        return libpq_file_path(self.data / "server.crt")

    def admin_connect(self, dbname="postgres"):
        import psycopg
        return psycopg.connect(host="localhost", port=self.config().port, user=SUPERUSER,
                               password=_superuser_password(), dbname=dbname, sslmode="verify-ca",
                               sslrootcert=self._own_certificate(), connect_timeout=10, autocommit=True)

    def create_database(self, display_name, system):
        from psycopg import sql
        database, role = slug_names(display_name)
        password = secrets.token_urlsafe(24)
        with self.admin_connect() as con:
            con.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(role),
                                                                          sql.Literal(password)))
            con.execute(sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8'").format(sql.Identifier(database),
                                                                                    sql.Identifier(role)))
            con.execute(sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
        cfg = self.config()
        cfg.databases = list(cfg.databases or []) + [{"database": database, "role": role,
                                                      "name": str(display_name).strip() or database,
                                                      "system": system}]
        self.save_config(cfg)
        self.reload()
        game_password(database, store=password)
        return {"database": database, "role": role, "password": password,
                "name": str(display_name).strip() or database, "system": system}

    def drop_database(self, database):
        """Remove a hosted game for good (the GM's DELETE GAME, or one whose
        making failed half-way). Whoever is connected is cut off."""
        from psycopg import sql
        cfg = self.config()
        entry = next((item for item in cfg.databases or [] if item["database"] == database), None)
        with self.admin_connect() as con:
            con.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
            if entry:
                con.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(entry["role"])))
        cfg.databases = [item for item in cfg.databases or [] if item["database"] != database]
        self.save_config(cfg)
        forget_game_password(database)
        try:
            self.reload()
        except ValueError:
            # 11.0.10: a VPN host with the VPN off can't write who may connect (it needs the VPN's
            # address). The game is gone already (it used to be an error, and the picker kept it): its
            # line names a database and login that don't exist any more, and the next change rewrites it.
            pass

    def game(self, database):
        """The host's record of a game ({database, role, name, system}) or None."""
        cfg = self.config() if self.initialized() else None
        return next((item for item in (cfg.databases if cfg else None) or [] if item["database"] == database), None)

    def relink(self, database):
        """(password, it is new): the game's saved password, or a new one
        when it was lost (then the players need a new invite code)."""
        from psycopg import sql
        game = self.game(database)
        if game is None:
            raise ValueError("This PC doesn't host that game.")
        known = game_password(database)
        if known:
            return known, False
        password = secrets.token_urlsafe(24)
        with self.admin_connect() as con:
            con.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(game["role"]), sql.Literal(password)))
        return game_password(database, store=password), True

    def backup(self, database, target):
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "PGPASSWORD": _superuser_password(), "PGSSLMODE": "verify-ca",
               "PGSSLROOTCERT": self._own_certificate()}
        self._run("pg_dump.exe", "-h", "localhost", "-p", self.config().port, "-U", SUPERUSER, "-Fc",
                  "-f", target, database, env=env, timeout=1800)
        return target

    def certificate_pem(self):
        return (self.data / "server.crt").read_text(encoding="ascii")

    def addresses(self, adapters=None):
        cfg = self.config()
        if adapters is None and cfg.mode != "local":
            adapters = list_adapters()
        return player_addresses(cfg.mode, adapters or [], cfg.vpn_adapter)

    def invite(self, database, password, adapters=None):
        try:
            from .invites import Invite, fingerprint, pem_to_der
        except ImportError:
            from invites import Invite, fingerprint, pem_to_der
        cfg = self.config()
        entry = next(item for item in cfg.databases if item["database"] == database)
        hosts = tuple(self.addresses(adapters))
        if not hosts:            # (11.0.9: the code was made anyway, and players were told it was damaged)
            raise ValueError("Players have no address to reach this PC: connect it to the "
                             + ("VPN" if cfg.mode == "vpn" else "Wi-Fi / network")
                             + " (or change who can connect in HOST ON THIS PC), then make the code again.")
        return Invite(name=entry["name"], system=entry["system"], hosts=hosts,
                      port=cfg.port, database=database, username=entry["role"], password=password,
                      fingerprint=fingerprint(pem_to_der(self.certificate_pem())))


# ------------------------------------------------------------ the --host process
def host_lock_path():
    return host_folder() / "host.lock"


def acquire_host_lock():
    """An open, locked file while this process is THE host process; None
    when another process holds it."""
    import msvcrt
    path = host_lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+b")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def release_host_lock(handle):
    import msvcrt
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    handle.close()


def host_process_running():
    handle = acquire_host_lock()
    if handle is None:
        return True
    release_host_lock(handle)
    return False


def _detached_flags():
    return (NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0x00000008))


def _stop_signal():
    return host_folder() / "host.stop"


def stop_host_process(timeout=20):
    """Ask the ``LSH --host`` process to end and wait for it (its lock)."""
    import time
    if not host_process_running():
        return True
    signal = _stop_signal()
    signal.parent.mkdir(parents=True, exist_ok=True)
    signal.write_text("stop", encoding="ascii")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not host_process_running():
            signal.unlink(missing_ok=True)
            return True
        time.sleep(0.2)
    return False


def ensure_host_process():
    """Start ``LSH --host`` (keeps the server up, answers discovery) unless
    one is running. False when this PC hosts nothing."""
    if not HostServer().initialized():
        return False
    if host_process_running():
        return True
    _stop_signal().unlink(missing_ok=True)
    breakaway = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
    for flags in (_detached_flags() | breakaway, _detached_flags()):
        try:
            subprocess.Popen(host_command(), creationflags=flags, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                             env=process_env.independent())   # (11.0.19: its own _MEI folder)
            return True
        except OSError:
            continue
    return False


def ensure_game(database):
    """11.0.4: opening a game this PC hosts starts its server (it may be
    stopped, or LSH opened before the host process had it up)."""
    server = HostServer()
    if database and server.game(database) is not None and not server.running():
        server.start()
        ensure_host_process()


def run_host(stop=None, check_every=30, poll=1.0):
    """``LSH --host``: start the server, keep it up, answer discovery,
    until ``stop`` is set or the ``host.stop`` signal file appears."""
    import threading
    try:
        from . import discovery
        from .invites import fingerprint, pem_to_der
    except ImportError:
        import discovery
        from invites import fingerprint, pem_to_der
    handle = acquire_host_lock()
    if handle is None:
        return 0                                     # (another host process is on duty)
    import time
    stop = stop or threading.Event()
    _stop_signal().unlink(missing_ok=True)
    try:
        server = HostServer()
        if not server.initialized():
            set_start_with_windows(False, remember=False)     # (a startup entry left by a host that is gone)
            return 1
        server.start()
        responder = discovery.Responder(server.config, lambda: fingerprint(pem_to_der(server.certificate_pem())))
        threading.Thread(target=responder.serve, args=(stop,), daemon=True).start()
        next_check = time.monotonic() + check_every
        while not stop.wait(poll):
            if _stop_signal().exists():
                break
            if time.monotonic() >= next_check:
                next_check = time.monotonic() + check_every
                try:
                    if not server.running():
                        server.start()
                except Exception:
                    pass                             # (try again at the next check)
        return 0
    finally:
        stop.set()
        release_host_lock(handle)


def stop_hosting():
    """Uninstall / ``LSH --host-stop``: stop the server and take LSH out of
    Windows' startup (the GM's wish stays: an upgrade's new version puts it
    back, see resume_hosting)."""
    try:
        stop_host_process()                          # (or it would start the server again)
        HostServer().stop()
    finally:
        set_start_with_windows(False, remember=False)
        _stop_signal().unlink(missing_ok=True)
    return 0


def resume_hosting():
    """Opening LSH on a PC that hosts: the host process runs, and autostart
    is back if the GM wanted it (an upgrade's uninstall removed it)."""
    if not HostServer().initialized():
        return False
    if _autostart_wish().is_file() and not start_with_windows():
        set_start_with_windows(True)
    return ensure_host_process()
