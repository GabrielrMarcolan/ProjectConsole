"""The PC app's local calls to the running phone service (stdlib only, no aiohttp)."""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request

try:
    from . import API_LEVEL, config
except ImportError:
    from mobile import API_LEVEL, config

TIMEOUT_S = 3


def _call(path: str, payload: dict | None = None) -> bool:
    try:
        cfg = config.load_config()
        crt, _key = config.ensure_certificate()
        context = ssl.create_default_context(cafile=str(crt))
        context.check_hostname = False              # (pinned by the service's own certificate)
        context.verify_mode = ssl.CERT_REQUIRED
        headers = {"X-LSH-Admin": config.admin_token(), "X-LSH-API": str(API_LEVEL)}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(f"https://127.0.0.1:{cfg.port}{path}", data=data,
                                         headers=headers, method="POST")
        with urllib.request.urlopen(request, context=context, timeout=TIMEOUT_S) as response:
            return 200 <= response.status < 300
    except urllib.error.HTTPError as exc:
        exc.close()
        return False
    except Exception:
        return False


def reload() -> bool:
    """Ask the running service to re-read mobile.json (games on / off)."""
    return _call("/admin/reload", {})


def send_notice(game_id: str, title: str, body: str) -> bool:
    """Push a notice to the phones of a game."""
    return _call("/admin/notice", {"game_id": game_id, "title": title, "body": body})
