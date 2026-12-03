"""11.0.2: the database host repairs itself when LSH opens on it.

After a restart, Windows may start PostgreSQL before the VPN (Tailscale) has
its address: PostgreSQL then listens on localhost only, and nobody reaches
the database through the VPN name, not even this PC. Opening LSH on that PC
finds it (the database's address is this PC's own, localhost answers, the
address doesn't) and restarts the PostgreSQL service; Windows asks for
administrator permission once. 11.0.3: the same when PostgreSQL isn't running
at all. On any other PC nothing happens.
"""
from __future__ import annotations

import re
import socket
import subprocess
import time

try:
    from . import channel
    from .hosting import NO_WINDOW, _elevated_launch_ps
except ImportError:
    import channel
    from hosting import NO_WINDOW, _elevated_launch_ps

SERVICE_NAME = re.compile(r"postgresql[\w.\-]*")
_refused = set()              # (host, port) the user said no to: not asked again until LSH restarts


class RepairError(RuntimeError):
    """The problem was found but not fixed (a plain message for the user)."""


def _answers(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def _is_own_address(address):
    """True when ``address`` belongs to a network adapter of this PC."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((address, 0))
        return True
    except OSError:
        return False


def own_addresses(host, port):
    """The addresses behind ``host`` that are this PC's own (never localhost)."""
    try:
        found = {item[4][0] for item in socket.getaddrinfo(host, int(port), socket.AF_INET, socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        return []
    return [address for address in sorted(found) if not address.startswith("127.") and _is_own_address(address)]


def stuck_address(host, port):
    """This PC's own address where the database should answer but doesn't,
    while localhost does. None on a healthy host and on every other PC."""
    if not _answers("127.0.0.1", port, timeout=0.5):
        return None
    return next((address for address in own_addresses(host, port) if not _answers(address, port)), None)


def stopped_host(host, port):
    """(address, service, its state) when this PC hosts the database and its
    PostgreSQL service isn't running. None otherwise."""
    if _answers("127.0.0.1", port, timeout=0.5):
        return None
    own = own_addresses(host, port)
    if not own or any(_answers(address, port) for address in own):
        return None
    found = off_service(port)
    return (own[0], *found) if found else None


def off_service(port):
    """(name, state) of the PostgreSQL Windows service installed for that
    port, when it isn't running."""
    script = ("$ErrorActionPreference='Stop'; Get-ChildItem HKLM:\\SOFTWARE\\PostgreSQL\\Services | ForEach-Object { "
              f"if ((Get-ItemProperty $_.PSPath).Port -eq {int(port)}) {{ $n=$_.PSChildName; "
              "Get-CimInstance Win32_Service -Filter \"Name='$n'\" | "
              "ForEach-Object { $_.Name + '|' + $_.State } } } | Select-Object -First 1")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                              errors="replace", timeout=20, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    name, _bar, state = done.stdout.strip().partition("|")
    if done.returncode != 0 or not SERVICE_NAME.fullmatch(name) or state not in ("Stopped", "Start Pending"):
        return None
    return name, state


def service_of_port(port):
    """The running PostgreSQL Windows service that listens on localhost:port."""
    script = ("$ErrorActionPreference='Stop'; $p=(Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort "
              f"{int(port)} -State Listen | Select-Object -First 1).OwningProcess; $ids=@(); "
              "while ($p -and $ids.Count -lt 6) { $ids+=$p; "
              "$p=(Get-CimInstance Win32_Process -Filter \"ProcessId=$p\").ParentProcessId }; "
              "Get-CimInstance Win32_Service -Filter \"State='Running' AND Name LIKE 'postgresql%'\" | "
              "Where-Object { $ids -contains $_.ProcessId } | Select-Object -First 1 -ExpandProperty Name")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                              errors="replace", timeout=20, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    name = done.stdout.strip()
    return name if done.returncode == 0 and SERVICE_NAME.fullmatch(name) else None


def restart_service(name):
    """Restart that service as administrator. False when Windows' question
    was refused or the restart failed."""
    if not SERVICE_NAME.fullmatch(str(name or "")):
        raise ValueError("Only a PostgreSQL service can be restarted.")
    script = _elevated_launch_ps("powershell.exe", [
        "-NoProfile", "-Command", f"try {{ Restart-Service -Name {name} -Force -ErrorAction Stop; exit 0 }} "
                                  "catch { exit 1 }"])
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                              errors="replace", timeout=180, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def repair(dsn, wait=30.0):
    """Check the database's host and repair it when needed. True: repaired;
    False: nothing to do; RepairError: found, but not fixed."""
    if channel.is_dev():                 # (the dev build never touches the players' server)
        return False
    try:
        from psycopg.conninfo import conninfo_to_dict
        info = conninfo_to_dict(str(dsn or ""))
        host, port = str(info.get("host") or ""), int(info.get("port") or 5432)
    except Exception:
        return False
    if not host or (host, port) in _refused:
        return False
    address = stuck_address(host, port)
    if not address:
        off = stopped_host(host, port)
        if not off:
            return False
        return _start(host, port, *off, wait)
    _refused.add((host, port))           # (asked once per run, whatever the answer)
    service = service_of_port(port)
    if not service:
        raise RepairError(f"This PC hosts the database, but it only answers on localhost (not on {address}), and "
                          "its Windows service wasn't found: restart PostgreSQL by hand.")
    if not restart_service(service):
        raise RepairError(f"This PC hosts the database, but PostgreSQL started before the network was ready, so "
                          f"nobody can connect. Restarting it ({service}) needs the administrator permission Windows "
                          "asked for: open LSH again and choose Yes.")
    if _wait_for(address, port, wait):
        _refused.discard((host, port))
        return True
    raise RepairError(f"PostgreSQL was restarted, but it still doesn't answer on {address}:{port}: check "
                      "listen_addresses in postgresql.conf.")


def _wait_for(address, port, wait):
    end = time.monotonic() + wait
    while not _answers(address, port):
        if time.monotonic() >= end:
            return False
        time.sleep(0.5)
    return True


def _start(host, port, address, service, state, wait):
    """Start the PostgreSQL service of the database this PC hosts."""
    _refused.add((host, port))           # (asked once per run, whatever the answer)
    if state == "Stopped" and not restart_service(service):
        raise RepairError(f"This PC hosts the database, but PostgreSQL ({service}) isn't running, so nobody can "
                          "connect. Starting it needs the administrator permission Windows asked for: open LSH "
                          "again and choose Yes.")
    if _wait_for(address, port, wait):
        _refused.discard((host, port))
        return True
    raise RepairError(f"PostgreSQL ({service}) was started, but it still doesn't answer on {address}:{port}.")
