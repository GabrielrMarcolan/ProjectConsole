"""Secure PostgreSQL client setup wizard for LSH DATA BANK on Windows."""
from __future__ import annotations

import json
import os
import queue
import socket
import subprocess
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from urllib.parse import quote

APP_NAME = "LSH DATA BANK"
DEFAULTS = {
    "host": "cloudhost.tail138cf8.ts.net",
    "port": 5432,
    "database": "lsh_data_bank",
    "username": "lsh_app",
    "sslmode": "verify-full",
}
SERVICE_NAME = "LSH DATA BANK PostgreSQL"
BG = "#070B09"
PANEL = "#0D1511"
PANEL_LIGHT = "#111E17"
GREEN = "#54F5A1"
GREEN_DIM = "#2D9B69"
CYAN = "#54DDF5"
WHITE = "#D9E7DE"
MUTED = "#779587"
YELLOW = "#F0CA70"
RED = "#FF6868"


def config_directory() -> Path:
    base = os.environ.get("APPDATA")
    return (Path(base) if base else Path.home() / ".config") / "LSH DATA BANK"


def config_path() -> Path:
    return config_directory() / "postgres.json"


def load_config() -> dict:
    try:
        saved = json.loads(config_path().read_text(encoding="utf-8"))
        return {**DEFAULTS, **{key: saved[key] for key in DEFAULTS if key in saved}}
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)


def saved_connection_config() -> dict | None:
    path = config_path()
    if not path.is_file():
        return None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        config = {**DEFAULTS, **{key: saved[key] for key in DEFAULTS if key in saved}}
        if not all(config.get(key) for key in ("host", "database", "username")):
            raise ValueError("Saved PostgreSQL settings are incomplete. Run SETUP again.")
        return config
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("Saved PostgreSQL settings are invalid. Run SETUP again.") from exc


def saved_connection_password(config: dict) -> str:
    try:
        _, keyring, _ = _dependencies()
        password = keyring.get_password(SERVICE_NAME, config["username"])
    except Exception as exc:
        raise RuntimeError("Could not read the saved password from the Windows credential vault.") from exc
    if not password:
        raise RuntimeError("No saved password was found. Run SETUP and test the connection again.")
    return password


def _dependencies():
    try:
        import certifi
        import keyring
        import psycopg
    except ImportError as exc:
        raise RuntimeError(
            'Missing setup dependency. Run: python -m pip install "psycopg[binary]" certifi keyring'
        ) from exc
    return certifi, keyring, psycopg


def _keyring_ready(keyring) -> bool:
    try:
        priority = keyring.get_keyring().priority
        if callable(priority):
            priority = priority()
        return bool(priority and priority > 0)
    except Exception:
        return False


class SetupWizard:
    """Modal wizard. Safe to call as SetupWizard(root, on_complete=callback)."""

    def __init__(self, parent=None, on_complete=None):
        self.parent = parent
        self.on_complete = on_complete
        self.window = tk.Toplevel(parent) if parent is not None else tk.Tk()
        self.window.title("LSH DATA BANK // CLIENT SETUP")
        self.window.geometry("760x600")
        self.window.minsize(640, 520)
        self.window.configure(bg=BG)
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)
        self.window.bind("<Escape>", lambda _event: self.cancel())
        self.on_close = None

        self.config = load_config()
        self.values = {
            "host": str(self.config["host"]),
            "port": str(self.config["port"]),
            "database": str(self.config["database"]),
            "username": str(self.config["username"]),
        }
        self.password = ""
        self.page = 0
        self.busy = False
        self.results = []
        self._queue = queue.Queue()
        self._build()
        self._render()
        if parent is not None:
            self.window.transient(parent)
            self.window.grab_set()
            self.window.focus_force()

    def _build(self):
        outer = tk.Frame(self.window, bg=BG, padx=18, pady=16)
        outer.pack(fill="both", expand=True)
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(2, weight=1)

        banner = tk.Frame(outer, bg=PANEL, highlightbackground=GREEN_DIM, highlightthickness=1)
        banner.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tk.Label(banner, text="⬡  LSH DATA BANK", bg=PANEL, fg=GREEN,
                 font=("Consolas", 16, "bold")).pack(anchor="w", padx=15, pady=(10, 2))
        tk.Label(banner, text="POSTGRESQL CLIENT PROVISIONING // SECURE SETUP",
                 bg=PANEL, fg=CYAN, font=("Consolas", 9)).pack(anchor="w", padx=16, pady=(0, 10))

        self.stage = tk.Label(outer, text="", bg=BG, fg=MUTED, anchor="w",
                              font=("Consolas", 9))
        self.stage.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.content = tk.Frame(outer, bg=PANEL, highlightbackground="#1D4733", highlightthickness=1)
        self.content.grid(row=2, column=0, sticky="nsew")
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)

        footer = tk.Frame(outer, bg=BG)
        footer.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        footer.columnconfigure(0, weight=1)
        self.status = tk.Label(footer, text="SETUP // READY", bg=BG, fg=MUTED,
                               anchor="w", font=("Consolas", 8))
        self.status.grid(row=0, column=0, sticky="ew")
        self.back_btn = self._button(footer, "BACK", self.back, PANEL_LIGHT, WHITE)
        self.back_btn.grid(row=0, column=1, padx=(5, 0))
        self.next_btn = self._button(footer, "NEXT", self.next, GREEN_DIM, WHITE)
        self.next_btn.grid(row=0, column=2, padx=(5, 0))

    def _button(self, parent, text, command, bg, fg):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                         activebackground=GREEN_DIM, activeforeground=WHITE,
                         disabledforeground=MUTED, relief="flat", bd=0,
                         font=("Consolas", 9, "bold"), padx=15, pady=8,
                         cursor="hand2")

    def _clear(self):
        for child in self.content.winfo_children():
            child.destroy()

    def _label(self, parent, text, fg=WHITE, size=10, bold=False, **kwargs):
        return tk.Label(parent, text=text, bg=PANEL, fg=fg,
                        font=("Consolas", size, "bold" if bold else "normal"), **kwargs)

    def _entry(self, parent, variable, show=None):
        return tk.Entry(parent, textvariable=variable, show=show, bg=BG, fg=WHITE,
                        insertbackground=GREEN, relief="flat", bd=1, highlightthickness=1,
                        highlightbackground=GREEN_DIM, highlightcolor=GREEN,
                        font=("Consolas", 10))

    def _render(self):
        self._clear()
        labels = ["WELCOME", "SERVER SETTINGS", "CREDENTIALS", "DIAGNOSTICS", "COMPLETE"]
        self.stage.configure(text=f"STAGE {self.page + 1:02d} / 05   //   {labels[self.page]}")
        self.back_btn.configure(state="disabled" if self.page == 0 or self.busy else "normal")
        self.next_btn.configure(state="disabled" if self.busy else "normal")
        if self.page == 0:
            self._welcome()
        elif self.page == 1:
            self._settings()
        elif self.page == 2:
            self._credentials()
        elif self.page == 3:
            self._diagnostics()
        else:
            self._complete()
        if self.page == 3:
            self.next_btn.configure(text="RUN TESTS", command=self.run_tests)
        elif self.page == 4:
            self.next_btn.configure(text="FINISH", command=self.finish)
        else:
            self.next_btn.configure(text="NEXT", command=self.next)

    def _welcome(self):
        f = tk.Frame(self.content, bg=PANEL, padx=22, pady=22)
        f.pack(fill="both", expand=True)
        self._label(f, "CLIENT INITIALIZATION", fg=GREEN, size=14, bold=True).pack(anchor="w", pady=(0, 14))
        self._label(f, "This wizard configures this computer to connect to the LSH PostgreSQL server.",
                    wraplength=650, justify="left").pack(anchor="w", pady=(0, 12))
        for line in (
            "01  Tailscale must be installed and connected to the correct tailnet.",
            "02  This machine's Tailscale IP must be authorized by the server administrator.",
            "03  TLS hostname and certificate verification will remain enabled.",
            "04  Password storage uses the operating system's credential vault.",
        ):
            self._label(f, line, fg=CYAN, wraplength=650, justify="left").pack(anchor="w", pady=5)
        self._label(f, "This wizard does not change server firewall rules or migrate SQLite records.",
                    fg=YELLOW, wraplength=650, justify="left").pack(anchor="w", pady=(18, 0))

    def _settings(self):
        f = tk.Frame(self.content, bg=PANEL, padx=22, pady=18)
        f.pack(fill="both", expand=True)
        self._label(f, "SERVER CONNECTION", fg=GREEN, size=13, bold=True).pack(anchor="w", pady=(0, 12))
        self.setting_vars = {}
        for label, key in (("Server hostname", "host"), ("Port", "port"),
                           ("Database", "database"), ("Username", "username")):
            row = tk.Frame(f, bg=PANEL)
            row.pack(fill="x", pady=6)
            self._label(row, label, fg=MUTED, width=18, anchor="w").pack(side="left")
            var = tk.StringVar(value=self.values[key])
            self.setting_vars[key] = var
            self._entry(row, var).pack(side="left", fill="x", expand=True, ipady=6)
        self._label(f, "SSL mode     verify-full  //  REQUIRED", fg=GREEN).pack(anchor="w", pady=(12, 4))
        self._label(f, "Use the DNS hostname matching the server certificate, not the raw Tailscale IP.",
                    fg=YELLOW, wraplength=650, justify="left").pack(anchor="w", pady=(8, 0))

    def _save_visible_settings(self):
        if not hasattr(self, "setting_vars"):
            return True
        try:
            self.values = {key: var.get().strip() for key, var in self.setting_vars.items()}
            port = int(self.values["port"])
            if not self.values["host"] or not self.values["database"] or not self.values["username"] or not 1 <= port <= 65535:
                raise ValueError
            self.config = {
                "host": self.values["host"], "port": port,
                "database": self.values["database"], "username": self.values["username"],
                "sslmode": "verify-full",
            }
            return True
        except (ValueError, KeyError):
            messagebox.showerror("Invalid settings", "Enter a valid hostname, port, database, and username.",
                                 parent=self.window)
            return False

    def _credentials(self):
        f = tk.Frame(self.content, bg=PANEL, padx=22, pady=22)
        f.pack(fill="both", expand=True)
        self._label(f, "DATABASE CREDENTIALS", fg=GREEN, size=13, bold=True).pack(anchor="w", pady=(0, 12))
        self._label(f, "Enter the PostgreSQL password for the configured account.",
                    wraplength=650, justify="left").pack(anchor="w", pady=(0, 10))
        self.password_var = tk.StringVar(value=self.password)
        self._label(f, "Password", fg=MUTED).pack(anchor="w")
        self.password_entry = self._entry(f, self.password_var, show="●")
        self.password_entry.pack(fill="x", ipady=8, pady=(5, 8))
        self.show_var = tk.BooleanVar(value=False)
        tk.Checkbutton(f, text="Show password", variable=self.show_var,
                       command=lambda: self.password_entry.configure(show="" if self.show_var.get() else "●"),
                       bg=PANEL, fg=WHITE, selectcolor=BG, activebackground=PANEL,
                       activeforeground=GREEN, font=("Consolas", 9)).pack(anchor="w")
        self._label(f, "The password is never written to the settings file or diagnostic logs.",
                    fg=MUTED, wraplength=650, justify="left").pack(anchor="w", pady=(14, 0))

    def _diagnostics(self):
        f = tk.Frame(self.content, bg=PANEL, padx=22, pady=18)
        f.pack(fill="both", expand=True)
        self._label(f, "CONNECTION DIAGNOSTICS", fg=GREEN, size=13, bold=True).pack(anchor="w", pady=(0, 8))
        self._label(f, "Each check reports its own result. A TCP connection alone is not considered success.",
                    fg=MUTED, wraplength=650, justify="left").pack(anchor="w", pady=(0, 10))
        self.result_frame = tk.Frame(f, bg=PANEL)
        self.result_frame.pack(fill="both", expand=True)
        if not self.results:
            self._label(self.result_frame, "Ready to test DNS, Tailscale CLI, TCP 5432, TLS, and PostgreSQL login.",
                        wraplength=650, justify="left").pack(anchor="w", pady=8)
        else:
            for name, status, detail in self.results:
                row = tk.Frame(self.result_frame, bg=PANEL)
                row.pack(fill="x", pady=3)
                self._label(row, f"[{status}]", fg=GREEN if status == "PASS" else RED,
                            width=8, anchor="w").pack(side="left")
                self._label(row, name, fg=CYAN, width=18, anchor="w").pack(side="left")
                self._label(row, detail, fg=WHITE, wraplength=410, justify="left").pack(
                    side="left", fill="x", expand=True)
        self._label(f, "Fix failed checks, then select RUN TESTS again. TLS verification is never disabled.",
                    fg=YELLOW, wraplength=650, justify="left").pack(anchor="w", pady=(8, 0))

    def _complete(self):
        f = tk.Frame(self.content, bg=PANEL, padx=22, pady=22)
        f.pack(fill="both", expand=True)
        self._label(f, "CLIENT CONFIGURATION SAVED", fg=GREEN, size=14, bold=True).pack(anchor="w", pady=(0, 12))
        self._label(f, "This computer has verified the PostgreSQL connection.",
                    wraplength=650, justify="left").pack(anchor="w", pady=(0, 10))
        for label, key in (("Host", "host"), ("Port", "port"), ("Database", "database"), ("Username", "username")):
            self._label(f, f"{label:<12} {self.config[key]}", fg=CYAN).pack(anchor="w", pady=3)
        self._label(f, "TLS mode     verify-full", fg=GREEN).pack(anchor="w", pady=3)
        self._label(f, "Application records remain in local SQLite until the shared backend is implemented.",
                    fg=YELLOW, wraplength=650, justify="left").pack(anchor="w", pady=(14, 0))

    def next(self):
        if self.busy:
            return
        if self.page == 1 and not self._save_visible_settings():
            return
        if self.page == 2:
            self.password = self.password_var.get()
            if not self.password:
                messagebox.showerror("Password required", "Enter the database password to continue.",
                                     parent=self.window)
                return
        if self.page < 4:
            self.page += 1
            self._render()

    def back(self):
        if self.busy or self.page == 0:
            return
        if self.page == 1 and not self._save_visible_settings():
            return
        if self.page == 3 and hasattr(self, "password_var"):
            self.password = self.password_var.get()
        self.page -= 1
        self._render()

    def run_tests(self):
        if self.busy:
            return
        if not self._save_visible_settings():
            return
        if hasattr(self, "password_var"):
            self.password = self.password_var.get()
        if not self.password:
            messagebox.showerror("Password required", "Go back and enter the database password.",
                                 parent=self.window)
            return
        self.busy = True
        self.back_btn.configure(state="disabled")
        self.next_btn.configure(state="disabled", text="TESTING...")
        for child in self.result_frame.winfo_children():
            child.destroy()
        self._label(self.result_frame, "Running checks...", fg=CYAN).pack(anchor="w")
        threading.Thread(
            target=self._test_worker,
            args=(dict(self.config), self.password, self._queue),
            daemon=True,
        ).start()
        self.window.after(100, self._poll)

    @staticmethod
    def _test_worker(config, password, result_queue):
        results = []
        host, port = config["host"], config["port"]
        try:
            addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
            results.append(("DNS resolution", "PASS", ", ".join(addresses)))
        except Exception as exc:
            results.append(("DNS resolution", "FAIL", str(exc)[:200]))
            result_queue.put(results)
            return

        try:
            tailscale_cli = shutil.which("tailscale")
            if not tailscale_cli:
                for candidate in (
                    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
                    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
                ):
                    if candidate.is_file():
                        tailscale_cli = str(candidate)
                        break
            if not tailscale_cli:
                raise FileNotFoundError("Tailscale CLI was not found")
            proc = subprocess.run([tailscale_cli, "status"], capture_output=True, text=True,
                                  timeout=5, check=False,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode == 0:
                results.append(("Tailscale CLI", "PASS", "Tailscale reports status successfully"))
            else:
                results.append(("Tailscale CLI", "FAIL", "Tailscale is unavailable or disconnected"))
        except (OSError, subprocess.TimeoutExpired):
            results.append(("Tailscale CLI", "FAIL", "CLI not found or timed out; check Tailscale manually"))

        try:
            with socket.create_connection((host, port), timeout=5):
                results.append(("TCP port 5432", "PASS", "Server port is reachable"))
        except Exception as exc:
            results.append(("TCP port 5432", "FAIL", str(exc)[:200]))

        try:
            certifi, keyring, psycopg = _dependencies()
            if not _keyring_ready(keyring):
                raise RuntimeError("No supported secure credential-store backend is available.")
            with psycopg.connect(
                host=host, port=port, dbname=config["database"], user=config["username"],
                password=password, sslmode="verify-full", sslrootcert=certifi.where(),
                connect_timeout=6, application_name="LSH Data Bank Setup",
                options="-c statement_timeout=5000",
            ) as conn:
                row = conn.execute(
                    "SELECT current_database(), current_user, inet_client_addr(), ssl, version, cipher "
                    "FROM pg_stat_ssl WHERE pid = pg_backend_pid()"
                ).fetchone()
            if not row or not row[3]:
                results.append(("PostgreSQL + TLS", "FAIL", "Connection opened but TLS was not confirmed"))
                result_queue.put(results)
                return
            results.append(("PostgreSQL + TLS", "PASS",
                            f"DB={row[0]}; user={row[1]}; client={row[2]}; {row[4]}"))
            result_queue.put((results, ("ok", config, password)))
        except Exception as exc:
            message = str(exc).replace(password, "[REDACTED]")[:250]
            lower = message.lower()
            if "no pg_hba.conf entry" in lower:
                message = "Server pg_hba.conf has not authorized this client's Tailscale IP."
            elif "password authentication failed" in lower:
                message = "Password authentication failed. Check username and password."
            elif "certificate" in lower or "ssl" in lower:
                message = "TLS/certificate verification failed: " + message
            elif "timeout" in lower or "could not connect" in lower:
                message = "PostgreSQL connection failed or timed out: " + message
            results.append(("PostgreSQL + TLS", "FAIL", message))
            result_queue.put(results)

    def _poll(self):
        try:
            result = self._queue.get_nowait()
        except queue.Empty:
            if self.busy:
                self.window.after(100, self._poll)
            return
        self.busy = False
        config = password = None
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], tuple) and result[1][0] == "ok":
            result, payload = result
            _, config, password = payload
        self.results = result
        if config is not None:
            try:
                certifi, keyring, _ = _dependencies()
                keyring.set_password(SERVICE_NAME, config["username"], password)
                # Validate that the secret is actually retrievable before declaring success.
                if keyring.get_password(SERVICE_NAME, config["username"]) != password:
                    raise RuntimeError("Credential vault did not return the saved credential.")
                # The CA bundle path is resolved dynamically by postgres_connection;
                # PyInstaller one-file extraction paths can change between launches.
                self.config = config
                self._save_config()
                self.page = 4
                self.status.configure(text="SETUP // VERIFIED AND SAVED", fg=GREEN)
            except Exception as exc:
                self.results.append(("Credential storage", "FAIL", str(exc)[:200]))
                self.page = 3
                self.status.configure(text="SETUP // COULD NOT SAVE SECURELY", fg=YELLOW)
        else:
            self.page = 3
            self.status.configure(text="SETUP // REVIEW FAILED CHECKS", fg=YELLOW)
        self._render()

    def _save_config(self):
        directory = config_directory()
        directory.mkdir(parents=True, exist_ok=True)
        path = config_path()
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.config, indent=2), encoding="utf-8")
        try:
            os.chmod(temp, 0o600)
        except OSError:
            pass
        temp.replace(path)

    def finish(self):
        if self.on_complete:
            self.on_complete(dict(self.config))
        self.window.destroy()

    def cancel(self):
        if self.busy:
            if not messagebox.askyesno("Cancel setup", "A connection test is running. Close the wizard anyway?",
                                       parent=self.window):
                return
        self.window.destroy()


def launch_setup_wizard(parent=None, on_complete=None):
    return SetupWizard(parent, on_complete=on_complete)
