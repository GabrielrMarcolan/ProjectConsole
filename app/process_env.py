"""11.0.19: the environment for a program LSH starts (the update's setup,
LSH --host, a TEST COPY window).

LSH.exe unpacks itself into %TEMP%\\_MEI... and tells its own Python where through
_PYI_* variables. A program started with them passes them on, and an LSH.exe
that gets them uses that _MEI folder instead of unpacking its own: after an
update the old LSH had already deleted it ("Failed to load Python DLL").
"""
from __future__ import annotations

import os


def independent(environ=None):
    """A copy of ``environ`` (os.environ) for a program that runs on its own."""
    env = dict(os.environ if environ is None else environ)
    for name in [name for name in env if name.upper().startswith("_PYI_")]:
        del env[name]
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"      # (an LSH.exe started by it unpacks itself)
    return env
