"""Phone service settings: mobile.json, the self-signed certificate phones pin by fingerprint,
the admin token for the PC app's local calls, the firewall rule and start with Windows.
Mirrors hosting.py (host folder, certificate, firewall, Run key)."""
from __future__ import annotations

import ipaddress
import json
import os
import secrets
import ssl
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

try:
    import winreg
except ImportError:            # (not Windows)
    winreg = None

try:
    from .. import channel, hosting, invites
    from . import SERVICE_PORT
except ImportError:
    import channel
    import hosting
    import invites
    from mobile import SERVICE_PORT

LOOPBACK = ["127.0.0.1/32", "::1/128"]


def mobile_folder() -> Path:
    return channel.app_data_folder() / "mobile"


@dataclass
class MobileConfig:
    port: int = SERVICE_PORT
    mode: str = "vpn"
    vpn_adapter: str = ""
    games: list = field(default_factory=list)
    firewall: str = ""        # the reach the firewall rule was last applied for (see firewall_signature)


def _config_path() -> Path:
    return mobile_folder() / "mobile.json"


def load_config() -> MobileConfig:
    """The saved settings; defaults when the file is missing or damaged."""
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
        port, mode, adapter, games = data["port"], data["mode"], data["vpn_adapter"], data["games"]
        if (isinstance(port, bool) or not isinstance(port, int) or mode not in hosting.REACH_MODES
                or not isinstance(adapter, str) or not isinstance(games, list)
                or not all(isinstance(game, str) for game in games)):
            raise ValueError("bad settings")
        firewall = data.get("firewall", "")
        return MobileConfig(port, mode, adapter, list(games), firewall if isinstance(firewall, str) else "")
    except (OSError, ValueError, KeyError, TypeError):
        return MobileConfig()


def save_config(cfg: MobileConfig) -> None:
    folder = mobile_folder()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = _config_path().with_suffix(".tmp")
    temporary.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temporary, _config_path())


def _write_atomic(path: Path, text: str) -> None:
    """Whole file or nothing: the PC app and the service may read it while it is written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_text(text, encoding="ascii")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


# ------------------------------------------------------------ certificate and token
def _pair_loads(crt: Path, key: Path) -> bool:
    if not (crt.is_file() and key.is_file()):
        return False
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(str(crt), str(key))
        return True
    except (ssl.SSLError, OSError, ValueError):
        return False


def ensure_certificate() -> tuple:
    """(service.crt, service.key): made once; phones pin its fingerprint. Both are made again
    when either is missing or they don't load as a pair. The key is written first, so a
    reader never finds a certificate without its key. (The PHONES dialog makes them before it
    starts the service, so the two don't race.)"""
    folder = mobile_folder()
    crt, key = folder / "service.crt", folder / "service.key"
    if not _pair_loads(crt, key):
        cert_pem, key_pem = hosting.make_certificate("LSH phones")
        _write_atomic(key, key_pem)                  # (the settings folder is per-user)
        _write_atomic(crt, cert_pem)
    return crt, key


def certificate_fingerprint() -> str:
    crt, _key = ensure_certificate()
    return invites.fingerprint(invites.pem_to_der(crt.read_text(encoding="ascii")))


def admin_token() -> str:
    """The secret the PC app sends on its local calls: made once."""
    path = mobile_folder() / "admin.token"
    try:
        token = path.read_text(encoding="ascii").strip()
        if token:
            return token
    except OSError:
        pass
    _write_atomic(path, secrets.token_urlsafe(32))
    return path.read_text(encoding="ascii").strip()     # (what is on disk, if another process won)


# ------------------------------------------------------------ networks
def allowed_cidrs(cfg: MobileConfig, adapters) -> list:
    cidrs = list(hosting.player_cidrs(cfg.mode, adapters, cfg.vpn_adapter))
    return cidrs + [net for net in LOOPBACK if net not in cidrs]


def invite_hosts(cfg: MobileConfig, adapters) -> list:
    return hosting.player_addresses(cfg.mode, adapters, cfg.vpn_adapter)


# ------------------------------------------------------------ firewall
def firewall_signature(cfg: MobileConfig, cidrs) -> str:
    """What the firewall rule depends on: APPLY runs the firewall (an administrator prompt)
    only when this differs from the one saved after the last successful run."""
    return f"{int(cfg.port)}|{cfg.mode}|{cfg.vpn_adapter}|{','.join(cidrs)}"


def _rule_name(port: int) -> str:
    return f"LSH phones {int(port)}" + (" (dev)" if channel.is_dev() else "")


def _netsh(command) -> int:
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=8,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode


def firewall_rule_present(cfg: MobileConfig, runner=None) -> bool | None:
    """Whether the phone firewall rule still exists (``netsh advfirewall firewall show rule``;
    it answers non-zero when no rule has that name). None when it cannot be told: not Windows,
    netsh missing or too slow. ``runner(command) -> exit code`` is injected by tests. Read-only:
    nothing here needs administrator rights or changes the firewall."""
    command = ["netsh", "advfirewall", "firewall", "show", "rule", f"name={_rule_name(cfg.port)}"]
    try:
        if runner is None:
            if sys.platform != "win32":
                return None
            runner = _netsh
        return runner(command) == 0
    except (OSError, subprocess.SubprocessError):
        return None


def phone_firewall_commands(port: int, mode: str, cidrs) -> list:
    """The rule leaves out this PC's own addresses (127.0.0.1/32, ::1/128 from allowed_cidrs):
    loopback never crosses the firewall, and netsh rejects ::1 in remoteip, which failed the
    whole rule ("the administrator prompt was refused" after the GM accepted it)."""
    name = _rule_name(port)
    commands = [["netsh", "advfirewall", "firewall", "delete", "rule", f"name={name}"]]
    if mode == "local":
        return commands
    cidrs = [net for net in cidrs if not ipaddress.ip_network(net, strict=False).is_loopback]
    if mode != "lan" and not cidrs:
        return commands
    remote = "LocalSubnet" if mode == "lan" else ",".join(cidrs)
    commands.append(["netsh", "advfirewall", "firewall", "add", "rule", f"name={name}", "dir=in",
                     "action=allow", "protocol=TCP", f"localport={int(port)}", f"remoteip={remote}"])
    return commands


# ------------------------------------------------------------ start with Windows
def registry_off() -> bool:
    """LSH_NO_AUTOSTART=1 (sandboxes, tests, end-to-end runs): never touch the real HKCU Run key,
    whatever LOCALAPPDATA points at."""
    return os.environ.get("LSH_NO_AUTOSTART", "") not in ("", "0")


def run_key_name() -> str:
    return "LSH phones" + (" (dev)" if channel.is_dev() else "")


def service_command() -> list:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mobile-service"]
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    return [str(windowless if windowless.is_file() else python),
            str(Path(__file__).resolve().parent.parent / "qt_main.py"), "--mobile-service"]


def _autostart_wish() -> Path:
    return mobile_folder() / "autostart.on"


def set_start_with_windows(on: bool, remember: bool = True) -> None:
    if remember:                                 # (the GM's choice, kept across upgrades)
        wish = _autostart_wish()
        if on:
            wish.parent.mkdir(parents=True, exist_ok=True)
            wish.write_text("1", encoding="ascii")
        else:
            wish.unlink(missing_ok=True)
    if winreg is None or registry_off():
        return
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, hosting.RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, run_key_name(), 0, winreg.REG_SZ, subprocess.list2cmdline(service_command()))
        else:
            try:
                winreg.DeleteValue(key, run_key_name())
            except (FileNotFoundError, KeyError):
                pass


def start_with_windows() -> bool:
    if winreg is None or registry_off():
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, hosting.RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, run_key_name())
        return True
    except (FileNotFoundError, KeyError, OSError):
        return False
