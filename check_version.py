"""Fail fast when the app and Windows installer versions drift apart."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app" / "qt_main.py"
INSTALLER = ROOT / "LSH-Installer.iss"


def declared(pattern: str, path: Path, label: str) -> str:
    text = path.read_text(encoding="utf-8-sig")
    match = re.search(pattern, text, re.MULTILINE)
    if not match:
        raise ValueError(f"Could not find {label} in {path.name}")
    return match.group(1)


def main() -> int:
    try:
        app_version = declared(r'^BUILD\s*=\s*[\"\']([^\"\']+)', APP, "BUILD version")
        setup_version = declared(r'^#define\s+AppVersion\s+[\"\']([^\"\']+)', INSTALLER, "AppVersion")
    except (OSError, ValueError) as exc:
        print(f"VERSION CHECK FAILED: {exc}")
        return 1
    print(f"Application version: {app_version}")
    print(f"Installer version:   {setup_version}")
    if app_version != setup_version:
        print("VERSION CHECK FAILED: update BUILD in app/qt_main.py and AppVersion in LSH-Installer.iss to match.")
        return 1
    expected = sys.argv[1] if len(sys.argv) > 1 else None
    if expected and app_version != expected:
        print(f"VERSION CHECK FAILED: build.bat builds {expected} but the app declares {app_version}.")
        return 1
    print("Version check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
