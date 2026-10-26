"""First-run PostgreSQL connection setup."""

import json
import os
import tkinter as tk

from postgres_connection import (
    _settings_path,
    _is_installed_root_certificate,
    _is_usable_ca_file,
    check_postgresql_connection,
    install_root_certificate,
    postgresql_tcp_diagnostic,
    saved_password,
    save_connection_settings,
    forget_connection_settings,
)


BG = "#070B09"
PANEL = "#0D1511"
GREEN = "#54F5A1"
WHITE = "#D9E7DE"
MUTED = "#779587"
RED = "#FF6868"

DEFAULT_CONNECTION_SETTINGS = {
    "host": "cloudhost.tail138cf8.ts.net",
    "port": "5432",
    "database": "lsh_data_bank",
    "username": "lsh_app",
    "sslmode": "verify-full",
}


class DatabaseSetupWizard:
    def __init__(self, parent):
        self.parent = parent
        self.result = None
        self.credential_warning = ""
        self.window = tk.Toplevel(parent)
        self.window.title("LSH // PostgreSQL Setup")
        self.window.configure(bg=BG)
        self.window.geometry("560x610")
        self.window.resizable(False, False)
        self.window.transient(parent)
        self.window.grab_set()
        self.window.protocol("WM_DELETE_WINDOW", self.cancel)

        self.values = {
            "host": tk.StringVar(value=DEFAULT_CONNECTION_SETTINGS["host"]),
            "port": tk.StringVar(value=DEFAULT_CONNECTION_SETTINGS["port"]),
            "database": tk.StringVar(value=DEFAULT_CONNECTION_SETTINGS["database"]),
            "username": tk.StringVar(value=DEFAULT_CONNECTION_SETTINGS["username"]),
            "password": tk.StringVar(),
            "sslmode": tk.StringVar(value=DEFAULT_CONNECTION_SETTINGS["sslmode"]),
            "sslrootcert": tk.StringVar(value=install_root_certificate()),
        }
        self.remember_params = tk.BooleanVar(value=True)
        self._load_saved_profile()
        self._build()

    def _load_saved_profile(self):
        try:
            path = _settings_path()
            if path.is_file():
                saved = json.loads(path.read_text(encoding="utf-8"))
                for name in ("host", "port", "database", "username", "sslmode", "sslrootcert"):
                    if name in saved and (
                        name != "sslrootcert"
                        or (
                            saved[name]
                            and not _is_installed_root_certificate(saved[name])
                            and _is_usable_ca_file(saved[name])
                        )
                    ):
                        self.values[name].set(str(saved[name]))
                password = saved_password(self.values["username"].get())
                if password:
                    self.values["password"].set(password)
        except ValueError as exc:
            self.credential_warning = str(exc)
        except (OSError, json.JSONDecodeError, TypeError):
            return

    def _build(self):
        tk.Label(
            self.window,
            text="POSTGRESQL CONNECTION",
            font=("Consolas", 16, "bold"),
            bg=BG,
            fg=GREEN,
        ).pack(anchor="w", padx=24, pady=(22, 4))
        tk.Label(
            self.window,
            text=(
                "Connection defaults and the root certificate are included. "
                "For verify-full, use the certificate DNS name. Tailscale must be "
                "installed, signed in, and authorized on this PC."
            ),
            wraplength=480,
            justify="left",
            font=("Consolas", 9),
            bg=BG,
            fg=MUTED,
        ).pack(anchor="w", padx=24, pady=(0, 15))

        fields = (
            ("Host name (DNS required for verify-full)", "host"),
            ("Port", "port"),
            ("Database", "database"),
            ("Username", "username"),
            ("Password", "password"),
        )
        form = tk.Frame(self.window, bg=BG)
        form.pack(fill="x", padx=24)
        for row, (label, name) in enumerate(fields):
            tk.Label(form, text=label, font=("Consolas", 9), bg=BG, fg=WHITE).grid(
                row=row, column=0, sticky="w", pady=5
            )
            entry = tk.Entry(
                form,
                textvariable=self.values[name],
                bg=PANEL,
                fg=WHITE,
                insertbackground=GREEN,
                relief="flat",
                show="*" if name == "password" else "",
            )
            entry.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5, ipady=5)
        form.columnconfigure(1, weight=1)

        row = len(fields)
        tk.Label(form, text="TLS verification", font=("Consolas", 9), bg=BG, fg=WHITE).grid(
            row=row, column=0, sticky="w", pady=5
        )
        tk.OptionMenu(form, self.values["sslmode"], "verify-full", "verify-ca", "require").grid(
            row=row, column=1, sticky="ew", padx=(12, 0), pady=5
        )
        row += 1
        tk.Label(form, text="CA certificate path (optional)", font=("Consolas", 9), bg=BG, fg=WHITE).grid(
            row=row, column=0, sticky="w", pady=5
        )
        tk.Entry(
            form,
            textvariable=self.values["sslrootcert"],
            bg=PANEL,
            fg=WHITE,
            insertbackground=GREEN,
            relief="flat",
        ).grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=5, ipady=5)

        tk.Checkbutton(
            self.window, text="Remember connection parameters on this PC",
            variable=self.remember_params, bg=BG, fg=WHITE,
            activebackground=BG, activeforeground=GREEN, selectcolor=PANEL,
            font=("Consolas", 9), anchor="w", justify="left",
        ).pack(fill="x", padx=24, pady=(10, 0))

        self.status = tk.Label(
            self.window,
            text=self.credential_warning or "Connection settings are tested before saving.",
            font=("Consolas", 9),
            bg=BG,
            fg=MUTED,
            wraplength=480,
            justify="left",
        )
        self.status.pack(fill="x", padx=24, pady=(14, 10))

        buttons = tk.Frame(self.window, bg=BG)
        buttons.pack(fill="x", padx=24, pady=(0, 20))
        tk.Button(
            buttons,
            text="CONNECT & SAVE",
            command=self.connect_and_save,
            bg=GREEN,
            fg=BG,
            relief="flat",
            font=("Consolas", 10, "bold"),
            padx=12,
            pady=8,
        ).pack(side="left")
        tk.Button(
            buttons,
            text="CANCEL",
            command=self.cancel,
            bg=PANEL,
            fg=WHITE,
            relief="flat",
            font=("Consolas", 10, "bold"),
            padx=12,
            pady=8,
        ).pack(side="right")

    def connect_and_save(self):
        try:
            port = int(self.values["port"].get().strip())
            if not 1 <= port <= 65535:
                raise ValueError("Port must be between 1 and 65535.")
            data = {
                key: value.get().strip()
                for key, value in self.values.items()
                if key != "password"
            }
            data["port"] = port
            password = self.values["password"].get()
            network_error = postgresql_tcp_diagnostic(data["host"], port)
            if network_error:
                raise ValueError(network_error)
            from urllib.parse import quote

            dsn = (
                f"postgresql://{quote(data['username'], safe='')}:"
                f"{quote(password, safe='')}@{data['host']}:{port}/"
                f"{quote(data['database'], safe='')}"
            )
            info = check_postgresql_connection({
                "LSH_DATABASE_URL": dsn,
                "LSH_DATABASE_SSLMODE": data["sslmode"],
                "LSH_DATABASE_SSLROOTCERT": data["sslrootcert"],
            })
            if self.remember_params.get():
                save_connection_settings(
                    data["host"], port, data["database"], data["username"],
                    password, data["sslmode"], data["sslrootcert"],
                )
            else:
                # Keep the current session connected without persisting credentials.
                forget_connection_settings(data["username"])
                os.environ["LSH_DATABASE_URL"] = dsn
                os.environ["LSH_DATABASE_SSLMODE"] = data["sslmode"]
                os.environ["LSH_DATABASE_SSLROOTCERT"] = data["sslrootcert"]
        except (ValueError, OSError, RuntimeError, ImportError) as exc:
            self.status.configure(text=str(exc), fg=RED)
            return
        self.result = info
        self.window.grab_release()
        self.window.destroy()

    def cancel(self):
        try:
            self.window.grab_release()
        except tk.TclError:
            pass
        self.window.destroy()


def show_database_setup(parent):
    wizard = DatabaseSetupWizard(parent)
    parent.wait_window(wizard.window)
    return wizard.result
