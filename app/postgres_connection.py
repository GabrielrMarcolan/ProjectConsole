"""PostgreSQL connection checks for the future shared database backend."""

import os
import json
import shutil
import socket
import ssl
import sys
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

try:
    from . import channel
except ImportError:
    import channel


KEYRING_SERVICE = "LSH DATA BANK PostgreSQL"
LOGIN_KEYRING_SERVICE = "LSH DATA BANK remembered operator"
# The players' database host (its TLS certificate is issued for this name).
LIVE_HOST = "cloudhost.tail138cf8.ts.net"


def default_connection_settings():
    """What the PostgreSQL connection dialog starts with (no secrets: the
    password only ever goes to Windows Credential Manager). 11.0.0: the dev
    build starts with no host, so it never points at the players' database."""
    return {
        "host": "" if channel.is_dev() else LIVE_HOST,
        "port": "5432",
        "database": "lsh_data_bank",
        "username": "lsh_app",
        "sslmode": "verify-full",
    }


DEFAULT_CONNECTION_SETTINGS = default_connection_settings()


def _settings_path():
    return channel.app_data_folder() / "postgresql.json"

def _preferences_path():
    # 10.22.1: an extra 🧪 test window (LSH_PROFILE=test-<user>) keeps its own
    # preferences, so it never takes the GM's window places or remembered login.
    profile = "".join(ch for ch in os.environ.get("LSH_PROFILE", "") if ch.isalnum() or ch in "-_")[:40]
    if profile:
        return _settings_path().parent / "test-copy" / f"preferences-{profile}.json"
    return _settings_path().with_name("preferences.json")


def load_app_preferences():
    path = _preferences_path()
    if not path.is_file():
        return {
            "auto_connect": False, "remember_login": False, "saved_username": "", "saved_login_for": None,
            "crt_filter": False, "crt_animations": True,
            "crt_intensity": 100, "crt_grain": 40,
            "crt_vignette": 50, "crt_chroma": 25, "crt_scanlines": 45,
            "crt_scanline_thickness": 1, "crt_text_chroma": 0,
            "crt_curvature": 50,
            "map_key_collapsed": False, "map_key_x": 0.0, "map_key_y": 0.0,
            "crt_sound_power": False, "crt_sound_hum": False,
            "crt_palette": "Classic Green", "custom_themes": {},
            "map_wheel": "GOOGLE", "confirm_attack": False, "message_popups": True,
            "battle_animations": True, "smooth_scroll": True,
            "turn_panel_x": 1.0, "turn_panel_y": 0.0, "turn_panel_collapsed": False,
        }
    # A broken file (cut off, hand-edited, not an object) must not stop the
    # app from starting: it reads as the defaults and the next save fixes it.
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        values = {}
    if not isinstance(values, dict):
        values = {}
    custom_themes = values.get("custom_themes", {})
    if not isinstance(custom_themes, dict):
        custom_themes = {}
    theme_color_keys = {"bg", "panel", "accent", "text", "muted", "line", "button"}
    valid_custom_themes = {}
    for name, theme in custom_themes.items():
        if (
            not isinstance(name, str) or not name.strip()
            or name in {"Classic Green", "Amber Terminal", "Ice Blue", "Violet Neon",
                        "Cyberpunk", "Ruby Phosphor", "Monochrome"}
            or not isinstance(theme, dict) or set(theme) != theme_color_keys
            or not all(
                isinstance(color, str) and len(color) == 7
                and color.startswith("#")
                and all(character in "0123456789abcdefABCDEF" for character in color[1:])
                for color in theme.values()
            )
        ):
            continue
        valid_custom_themes[name.strip()] = dict(theme)
    palette = str(values.get("crt_palette", "Classic Green"))
    if palette not in {
        "Classic Green", "Amber Terminal", "Ice Blue", "Violet Neon",
        "Cyberpunk", "Ruby Phosphor", "Monochrome",
    } and palette not in valid_custom_themes:
        palette = "Classic Green"
    try:
        crt_intensity = int(values.get("crt_intensity", 100))
    except (TypeError, ValueError):
        crt_intensity = 100
    effect_levels = {}
    for setting, default in (
        ("crt_grain", 40), ("crt_vignette", 50),
        ("crt_chroma", 25), ("crt_scanlines", 45),
        ("crt_text_chroma", 0), ("crt_curvature", 50),
    ):
        try:
            effect_levels[setting] = max(
                0, min(100, int(values.get(setting, default)))
            )
        except (TypeError, ValueError):
            effect_levels[setting] = default
    try:
        scanline_thickness = max(
            1, min(3, int(values.get("crt_scanline_thickness", 1)))
        )
    except (TypeError, ValueError):
        scanline_thickness = 1
    def flag(key, default):
        value = values.get(key, default)
        return value if isinstance(value, bool) else default

    saved_username = values.get("saved_username", "")
    return {
        "auto_connect": flag("auto_connect", False),
        "remember_login": flag("remember_login", False),
        "saved_username": saved_username if isinstance(saved_username, str) else "",
        # (None: remembered before 11.0.8, when there was one database)
        "saved_login_for": values["saved_login_for"] if isinstance(values.get("saved_login_for"), str) else None,
        "crt_filter": flag("crt_filter", False),
        "crt_animations": flag("crt_animations", True),
        "crt_intensity": max(30, min(160, crt_intensity)),
        "crt_scanline_thickness": scanline_thickness,
        **effect_levels,
        "crt_palette": palette,
        "custom_themes": valid_custom_themes,
        "map_key_collapsed": flag("map_key_collapsed", False),
        "crt_sound_power": flag("crt_sound_power", False),
        "crt_sound_hum": flag("crt_sound_hum", False),
        "map_key_x": _fraction(values.get("map_key_x", 0.0)),
        "map_key_y": _fraction(values.get("map_key_y", 0.0)),
        # Battle map mouse wheel: GOOGLE = wheel scrolls, Ctrl+wheel zooms;
        # ZOOM = the wheel zooms (how it worked before 10.9.0).
        "map_wheel": "ZOOM" if values.get("map_wheel") == "ZOOM" else "GOOGLE",
        # Battle: ask "are you sure?" after clicking an attack's target.
        "confirm_attack": flag("confirm_attack", False),
        # Messenger: the WhatsApp-like pop-up for a new message.
        "message_popups": flag("message_popups", True),
        # 10.18: the battle map's animations, and the gliding wheel in lists and pages.
        "battle_animations": flag("battle_animations", True),
        "smooth_scroll": flag("smooth_scroll", True),
        # Battle: where the floating TURN ORDER sits on the map.
        "turn_panel_x": _fraction(values.get("turn_panel_x", 1.0)),
        "turn_panel_y": _fraction(values.get("turn_panel_y", 0.0)),
        "turn_panel_collapsed": flag("turn_panel_collapsed", False),
    }


def _fraction(value):
    """A 0..1 position fraction; anything invalid falls back to 0."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return min(1.0, max(0.0, number)) if number == number else 0.0


def save_app_preferences(**updates):
    current = load_app_preferences()
    unknown = set(updates) - set(current)
    if unknown:
        raise ValueError("Unknown application preference.")
    current.update(updates)
    path = _preferences_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def database_key():
    """Which database LSH connects to now ("login@database", "" for none;
    not the address: the same game is reached at another one over a VPN)."""
    try:
        settings = json.loads(_settings_path().read_text(encoding="utf-8"))
        return f"{str(settings['username']).strip()}@{str(settings['database']).strip()}"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def _remembered_here(preferences):
    """11.0.8: a remembered login belongs to the database it was saved on
    (LSH used to sign in with it to any game chosen). One saved before 11.0.8
    is the players' database's (the only one there was)."""
    wanted = preferences["saved_login_for"]
    if wanted is not None:
        return wanted == database_key()
    try:
        host = json.loads(_settings_path().read_text(encoding="utf-8")).get("host")
    except (OSError, ValueError, AttributeError):
        return False
    return str(host or "").strip().lower() == LIVE_HOST.lower()


def remembered_login():
    preferences = load_app_preferences()
    if not preferences["remember_login"] or not preferences["saved_username"] or not _remembered_here(preferences):
        return None
    try:
        import keyring
    except ImportError as exc:
        raise ValueError("Credential Manager support is missing; reinstall the LSH application.") from exc
    try:
        password = keyring.get_password(channel.keyring_service(LOGIN_KEYRING_SERVICE), preferences["saved_username"])
    except keyring.errors.KeyringError as exc:
        raise ValueError("Windows Credential Manager could not read the remembered login.") from exc
    if password is None:
        raise ValueError("The remembered operator password is missing from Windows Credential Manager.")
    return preferences["saved_username"], password


def save_remembered_login(username, password, remember):
    username = str(username).strip()
    preferences = load_app_preferences()
    previous_username = preferences["saved_username"]
    try:
        import keyring
    except ImportError as exc:
        raise ValueError("Credential Manager support is missing; reinstall the LSH application.") from exc
    def forget(name):
        if not name:
            return
        try:
            keyring.delete_password(channel.keyring_service(LOGIN_KEYRING_SERVICE), name)
        except keyring.errors.PasswordDeleteError:
            pass   # nothing was stored for it

    # Exact comparison on purpose: keyring matches the stored user name
    # exactly, so 'Alice' saved earlier is a separate entry from 'alice'.
    other_previous = bool(previous_username) and previous_username != username
    try:
        if remember:
            keyring.set_password(channel.keyring_service(LOGIN_KEYRING_SERVICE), username, password)
            if other_previous:
                forget(previous_username)
        else:
            # Each one on its own: when this user had nothing stored, the
            # failed delete used to skip the previous account's, so Alice's
            # password stayed on a shared PC after Bob logged in unticked.
            forget(username)
            if other_previous:
                forget(previous_username)
    except keyring.errors.KeyringError as exc:
        raise ValueError("Windows Credential Manager could not save the remembered login.") from exc
    save_app_preferences(
        remember_login=bool(remember),
        saved_username=username if remember else "",
        saved_login_for=database_key() if remember else "",
    )


def bundled_root_certificate():
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parents[1]
    path = base / "root.crt"
    return path if path.is_file() else None


def install_root_certificate():
    source = bundled_root_certificate()
    destination = _settings_path().parent / "root.crt"
    if source is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.is_file() or not _same_file_contents(source, destination):
            shutil.copyfile(source, destination)
        if not _is_usable_ca_file(source):
            raise ValueError(f"The bundled CA certificate at {source} is invalid or unreadable.")
    elif not destination.exists():
        return ""
    if not _is_usable_ca_file(destination):
        raise ValueError(
            f"The root certificate at {destination} is invalid or unreadable. "
            "Reinstall from a valid LSH build."
        )
    return str(source or destination)


def libpq_file_path(path):
    """Return a version of ``path`` that libpq can open.

    On Windows libpq opens files through the ANSI code page, so a certificate
    under a folder with accents (``C:\\Users\\Usuário\\...``) is reported as
    "root certificate file ... does not exist" even though it is there. ASCII
    paths are returned unchanged; otherwise the 8.3 short name is used (e.g.
    ``C:\\Users\\USURIO~2\\...``) and, if the volume has no short names, the
    file is copied to an ASCII-only folder (ProgramData).
    """
    text = str(path or "").strip()
    if not text or os.name != "nt" or text.isascii():
        return text
    source = Path(text)
    if not source.is_file():
        return text
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(1024)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(source), buffer, len(buffer))
        if 0 < length < len(buffer) and buffer.value.isascii():
            return buffer.value
    except (AttributeError, OSError, ValueError):
        pass
    import hashlib

    try:
        content = source.read_bytes()
    except OSError:
        return text
    digest = hashlib.sha256(content).hexdigest()[:10]
    name = f"{source.stem}-{digest}{source.suffix}"
    if not name.isascii():
        name = f"cert-{digest}{source.suffix if source.suffix.isascii() else '.crt'}"
    for base in (os.environ.get("PROGRAMDATA", ""), os.environ.get("PUBLIC", ""), r"C:\ProgramData"):
        if not base or not base.isascii():
            continue
        destination = Path(base) / "LSHDataBank" / name
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if not destination.is_file() or destination.read_bytes() != content:
                destination.write_bytes(content)
            return str(destination)
        except OSError:
            continue
    return text


def saved_password(username):
    try:
        import keyring
    except ImportError as exc:
        raise ValueError("Credential Manager support is missing; reinstall the LSH application.") from exc
    try:
        return keyring.get_password(channel.keyring_service(KEYRING_SERVICE), str(username))
    except keyring.errors.KeyringError as exc:
        raise ValueError("Windows Credential Manager could not read the saved database password.") from exc


def _same_file_contents(first, second):
    return first.read_bytes() == second.read_bytes()


def _is_usable_ca_file(path):
    try:
        ssl.create_default_context(cafile=str(path))
        return True
    except (OSError, ssl.SSLError, ValueError):
        return False


def _is_installed_root_certificate(path):
    try:
        return Path(path).resolve() == (_settings_path().parent / "root.crt").resolve()
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _tailscale_cli():
    """Find the Tailscale CLI without requiring it to be added to PATH."""
    found = shutil.which("tailscale") or shutil.which("tailscale.exe")
    if found:
        return found
    if os.name == "nt":
        candidates = (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
        )
        return str(next((candidate for candidate in candidates if candidate.is_file()), "")) or None
    return None


def _wake_tailscale_peer(host, timeout=4):
    """Ask Tailscale to establish/refresh a peer path before declaring it offline."""
    if not str(host).lower().endswith(".ts.net"):
        return False
    cli = _tailscale_cli()
    if not cli:
        return False
    try:
        result = subprocess.run(
            [cli, "ping", "--timeout=4s", str(host)],
            capture_output=True, text=True, timeout=max(2, int(timeout) + 1), check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def postgresql_tcp_diagnostic(host, port, timeout=3):
    """Check TCP and automatically nudge a sleeping Tailscale peer once on failure."""
    def attempt():
        try:
            with socket.create_connection((host, int(port)), timeout=timeout):
                return ""
        except socket.gaierror:
            return (
                f"Cannot resolve {host}. Check the Tailscale DNS name and make sure this PC "
                "is signed in to the authorized tailnet."
            )
        except (TimeoutError, socket.timeout):
            return (
                f"No response from {host}:{port}. Check that Tailscale is connected and the "
                "database host/firewall allows inbound TCP on this port."
            )
        except ConnectionRefusedError:
            return (
                f"{host} is reachable, but TCP {port} is refusing connections. Check the "
                "PostgreSQL service and its listening address/port."
            )
        except (OSError, ValueError):
            return f"Could not connect to {host}:{port}. Check the Tailscale route and host firewall."

    error = attempt()
    if error and str(host).lower().endswith(".ts.net"):
        _wake_tailscale_peer(host)
        # The CLI may take a moment to discover/activate the route. Retry once; never
        # loop indefinitely or hide the underlying DNS/TCP/TLS/authentication failure.
        error = attempt()
    return error


def saved_connection_settings():
    path = _settings_path()
    if not path.is_file():
        return None
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        required = ("host", "port", "database", "username")
        if any(not str(settings.get(key, "")).strip() for key in required):
            raise ValueError("Saved PostgreSQL settings are incomplete.")
        password = saved_password(settings["username"])
        if password is None:
            raise ValueError("The saved PostgreSQL password is missing from Windows Credential Manager.")
        dsn = (
            f"postgresql://{quote(settings['username'], safe='')}:"
            f"{quote(password, safe='')}@{settings['host']}:{int(settings['port'])}/"
            f"{quote(settings['database'], safe='')}"
        )
        return dsn, settings.get("sslmode", "verify-full"), settings.get("sslrootcert", "")
    except ImportError as exc:
        raise ValueError("Credential Manager support is missing; reinstall the LSH application.") from exc
    except (OSError, json.JSONDecodeError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Saved PostgreSQL settings could not be read.") from exc


def save_connection_settings(host, port, database, username, password, sslmode, sslrootcert=""):
    host = str(host).strip()
    database = str(database).strip()
    username = str(username).strip()
    port = int(port)
    if not host or not database or not username or not password:
        raise ValueError("Host, database, username, and password are required.")
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    sslrootcert = str(sslrootcert).strip() or install_root_certificate()
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = {
        "host": host,
        "port": port,
        "database": database,
        "username": username,
        "sslmode": sslmode,
        "sslrootcert": str(sslrootcert).strip(),
    }
    import keyring

    try:
        keyring.set_password(channel.keyring_service(KEYRING_SERVICE), username, password)
    except keyring.errors.KeyringError as exc:
        raise RuntimeError("Windows Credential Manager could not save the database password.") from exc
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(settings, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def forget_connection_settings():
    """11.0.0: no current database any more (its saved password too)."""
    path = _settings_path()
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        settings = {}
    username = str(settings.get("username") or "")
    if username:
        try:
            import keyring
            keyring.delete_password(channel.keyring_service(KEYRING_SERVICE), username)
        except Exception:        # (nothing stored)
            pass
    path.unlink(missing_ok=True)


class PostgreSQLConnectionError(RuntimeError):
    """Raised when the configured PostgreSQL connection cannot be checked."""


def _own_game_detail(message, sqlstate, kind):
    """11.0.9: a game LSH hosts (on the GM's PC: "joined", or this one:
    "hosted"). The players' database's advice (root.crt, Tailscale, port
    5432, reinstall) is wrong there. "" for the generic advice."""
    joined = kind == "joined"
    if joined and (sqlstate == "28P01" or "password authentication failed" in message):
        return ("The game's password changed (the GM put the game back in the list or made it again): ask the GM "
                "for a new invite code and use JOIN WITH INVITE CODE.")
    if "certificate" in message:
        return ("The game's host answered with another certificate than the one saved when you joined (the GM set "
                "up hosting again, or that address is another PC now). Ask the GM for a new invite code and use "
                "JOIN WITH INVITE CODE." if joined else
                "This PC's host has another certificate than the one saved for the game: FORGET it in CHOOSE "
                "DATABASE, then OPEN it from \"hosted here\".")
    if any(word in message for word in ("refused", "timeout", "timed out", "could not translate", "no route",
                                        "unreachable", "could not connect")):
        return ("The GM's PC didn't answer: is it on, with LSH's host running, and are you on the same Wi-Fi / "
                "VPN? (CHOOSE DATABASE finds a GM's PC that got a new address on the same network.)" if joined else
                "This PC's LSH host isn't answering: CHOOSE DATABASE > HOST ON THIS PC > START.")
    return ""


def _connection_error_detail(exc, sslrootcert="", kind=""):
    message = str(exc).lower()
    sqlstate = getattr(exc, "sqlstate", "") or ""
    if kind in ("joined", "hosted"):
        own = _own_game_detail(message, sqlstate, kind)
        if own:
            return own
    if sqlstate == "28P01":
        return "PostgreSQL rejected the database password for the configured username. Update the saved connection password."
    if sqlstate == "3D000":
        return "The configured PostgreSQL database does not exist. Check the database name."
    if sqlstate == "28000":
        return "PostgreSQL rejected the configured database account or its access rules."
    if sqlstate == "42501":
        return (
            "PostgreSQL accepted the connection, but the database account lacks permission "
            "for an application operation. Check schema USAGE/CREATE privileges and table grants."
        )
    if sqlstate.startswith("08"):
        return "The PostgreSQL connection was interrupted. Check the server and network route."
    if "does not match" in message or "hostname" in message or "host name" in message:
        return (
            "The server certificate name does not match the configured host. Use "
            f"{LIVE_HOST!r} as the host, not its Tailscale IP."
        )
    if "root certificate file" in message or "root.crt" in message or "no such file" in message:
        path_detail = f" PostgreSQL was given this path: {sslrootcert}." if sslrootcert else ""
        return (
            "PostgreSQL could not open its CA certificate file."
            f"{path_detail} Reinstall the current LSH-Setup.exe or check that this file is readable."
        )
    if "unable to get local issuer" in message or "unknown ca" in message or "self signed" in message:
        return (
            "The server certificate chain is not trusted by the bundled root.crt. "
            "Install the current LSH-Setup.exe containing the matching root certificate."
        )
    # (11.0.9: "connection timeout expired" is no certificate's)
    if ("expired" in message or "not yet valid" in message) and "timeout" not in message:
        return "The server certificate is expired or not yet valid. Renew/fix the certificate on the PostgreSQL host."
    if "certificate" in message or "ssl" in message or "tls" in message:
        return (
            "TLS certificate verification failed. Confirm the installed root.crt is current "
            "and the configured host exactly matches the server certificate name."
        )
    if "timeout" in message or "timed out" in message:
        return "Connection timed out. Verify Tailscale is connected and the host allows TCP 5432."
    if "password authentication failed" in message or "senha falhou" in message:
        return "PostgreSQL rejected the database password for the configured username. Update the saved connection password."
    if "no pg_hba.conf entry" in message:
        return "PostgreSQL host access rules do not allow this client."
    return "Check that PostgreSQL is running and listening on the configured host and port."


def is_allowed_without_database(command):
    parts = command.strip().split(maxsplit=1)
    if not parts:
        return False
    action = parts[0].upper()
    if action == "EXIT":
        return len(parts) == 1
    if action == "PREFERENCES":
        return len(parts) == 1
    if action != "DATABASE":
        return False
    option = parts[1].strip().upper() if len(parts) > 1 else "STATUS"
    return option in ("STATUS", "CONNECT")


@dataclass(frozen=True)
class PostgreSQLConnectionInfo:
    database: str
    username: str
    server_version: str


def connection_settings(environ=None):
    use_default_certificate = environ is None
    if environ is None:
        environ = os.environ
        dsn = environ.get("LSH_DATABASE_URL", "").strip()
        if not dsn:
            saved = saved_connection_settings()
            if saved:
                dsn, saved_sslmode, saved_sslrootcert = saved
                sslmode = environ.get("LSH_DATABASE_SSLMODE", saved_sslmode).strip().lower()
                if saved_sslrootcert and (
                    _is_installed_root_certificate(saved_sslrootcert)
                    or not _is_usable_ca_file(saved_sslrootcert)
                ):
                    saved_sslrootcert = ""
                sslrootcert = (
                    environ.get("LSH_DATABASE_SSLROOTCERT", saved_sslrootcert).strip()
                    or (install_root_certificate() if use_default_certificate else "")
                )
                allowed_sslmodes = {"require", "verify-ca", "verify-full"}
                if sslmode not in allowed_sslmodes:
                    raise ValueError(
                        "LSH_DATABASE_SSLMODE must be one of: " + ", ".join(sorted(allowed_sslmodes))
                    )
                return dsn, sslmode, sslrootcert
    else:
        dsn = environ.get("LSH_DATABASE_URL", "").strip()
    sslmode = environ.get("LSH_DATABASE_SSLMODE", "verify-full").strip().lower()
    sslrootcert = environ.get("LSH_DATABASE_SSLROOTCERT", "").strip()
    if not sslrootcert and use_default_certificate:
        sslrootcert = install_root_certificate()
    allowed_sslmodes = {"require", "verify-ca", "verify-full"}
    if sslmode not in allowed_sslmodes:
        raise ValueError(
            "LSH_DATABASE_SSLMODE must be one of: " + ", ".join(sorted(allowed_sslmodes))
        )
    return dsn, sslmode, sslrootcert


def check_postgresql_connection(environ=None, timeout=5):
    dsn, sslmode, sslrootcert = connection_settings(environ)
    if not dsn:
        raise ValueError("Set LSH_DATABASE_URL before testing a PostgreSQL connection.")
    if sslrootcert and not _is_usable_ca_file(sslrootcert):
        raise ValueError(
            f"The CA certificate at {sslrootcert} is missing, unreadable, or not a valid PEM certificate bundle."
        )
    try:
        parsed = urlsplit(dsn)
        host = parsed.hostname or ""
        port = parsed.port or 5432
    except ValueError:
        host, port = "", 5432
    if host.lower().endswith(".ts.net"):
        network_error = postgresql_tcp_diagnostic(host, port, timeout=min(3, timeout))
        if network_error:
            raise PostgreSQLConnectionError(network_error)

    try:
        import psycopg
    except ImportError as exc:
        raise PostgreSQLConnectionError(
            "The PostgreSQL driver is missing. Install dependencies from requirements.txt."
        ) from exc

    try:
        options = {
            "connect_timeout": timeout,
            "sslmode": sslmode,
            "application_name": "LSH Data Bank",
        }
        if sslrootcert:
            options["sslrootcert"] = libpq_file_path(sslrootcert)
        with psycopg.connect(dsn, **options) as connection:
            row = connection.execute(
                """SELECT current_database(), current_user,
                          current_setting('server_version')"""
            ).fetchone()
            can_create_schema_objects = connection.execute(
                "SELECT has_schema_privilege(current_user, current_schema(), 'CREATE')"
            ).fetchone()[0]
            if not can_create_schema_objects:
                raise PostgreSQLConnectionError(
                    "The database account cannot create application tables in its schema. "
                    "Ask the database administrator to grant CREATE on the application schema."
                )
    except psycopg.Error as exc:
        if not isinstance(exc, getattr(psycopg, "OperationalError", ())):
            detail = f"PostgreSQL request failed ({type(exc).__name__})."
        else:
            detail = _connection_error_detail(exc, sslrootcert)
        raise PostgreSQLConnectionError(detail) from exc

    return PostgreSQLConnectionInfo(
        database=str(row[0]),
        username=str(row[1]),
        server_version=str(row[2]),
    )
