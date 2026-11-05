"""Optional asynchronous Discord mission webhook integration."""
from __future__ import annotations
import json
import os
import threading
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError


def _config_path():
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    return base / "LSHDataBank" / "discord_webhook.json"


def _load_config():
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, TypeError):
        return {}


def get_webhook_url(channel="missions"):
    key = "developer_url" if channel == "developer" else "missions_url"
    env_key = "LSH_DISCORD_DEV_WEBHOOK_URL" if channel == "developer" else "LSH_DISCORD_WEBHOOK_URL"
    config = _load_config()
    fallback = config.get("url", "") if channel == "missions" else ""
    return os.environ.get(env_key, "").strip() or str(config.get(key, fallback)).strip()


def save_webhook_url(url, channel="missions"):
    url = str(url or "").strip()
    if url and not url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
        raise ValueError("Enter a Discord webhook URL beginning with https://discord.com/api/webhooks/.")
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _load_config()
    data["developer_url" if channel == "developer" else "missions_url"] = url
    if channel == "missions": data["url"] = url
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def _danger_pt(value):
    return {"LOW": "BAIXO", "MEDIUM": "MÉDIO", "HIGH": "ALTO", "EXTREME": "ALTÍSSIMO"}.get(str(value or "").upper(), str(value or "NÃO INFORMADO"))


def _risk_emoji(value):
    return {"LOW": "🟢 Baixo", "MEDIUM": "🟡 Médio", "HIGH": "🟠 Alto", "EXTREME": "🔴 Altíssimo"}.get(str(value or "").upper(), str(value or "Não informado"))


def _mission_embed(mission, resolved=False):
    title = str(mission.get("title") or "Missão sem título")[:220]
    briefing = str(mission.get("description") or "Sem descrição")
    danger = _danger_pt(mission.get("danger"))
    enemies = mission.get("enemy_entries_json") or mission.get("enemy_entries") or "[]"
    if isinstance(enemies, str):
        try: enemies = json.loads(enemies)
        except (ValueError, TypeError): enemies = []
    if not isinstance(enemies, list): enemies = []
    recon_lines = []
    for enemy in enemies:
        if not isinstance(enemy, dict): continue
        quantity = max(1, int(enemy.get("quantity") or 1))
        line = f"{quantity} × **{enemy.get('name', 'Entidade')}**"
        if enemy.get("category"): line += f" · _{enemy['category']}_"
        if enemy.get("equipment"): line += f" · {enemy['equipment']}"
        if enemy.get("notes"): line += f" — {enemy['notes']}"
        recon_lines.append(line)
    if not recon_lines: recon_lines = ["Nenhuma entidade registrada para reconhecimento."]
    recommended = str(mission.get("recommended_team") or "Não definido")
    relocation = _risk_emoji(mission.get("relocation_risk"))
    threat_lines = str(mission.get("threats") or "Ameaças ainda não confirmadas.").splitlines() or ["Ameaças ainda não confirmadas."]
    lines = [
        briefing, "", "**Periculosidade:**", "```diff", f"- RISCO {danger}",
        *(f"+ {line}" for line in threat_lines),
        f"= Recomendado {recommended}.", "```",
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬", "**RECONHECIMENTO -**", *recon_lines,
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬", "**RECOMPENSA -**",
        str(mission.get("rewards") or "• Recompensas não confirmadas.").replace(";", "\n• "),
        "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬", f"**RISCO DE REALOCAÇÃO -** {relocation}",
    ]
    briefing_type = str(mission.get("briefing_type") or "").upper()
    prefix = "[AUTO] " if briefing_type == "AUTO" else ("[MANUAL] " if briefing_type.startswith("MANUAL") else "")
    if briefing_type == "AUTO":
        embed_color = 0xED4245  # red: automatic reconnaissance
    elif briefing_type.startswith("MANUAL"):
        embed_color = 0x3498DB  # blue: manual reconnaissance
    else:
        embed_color = (16711680 if str(mission.get("danger", "")).upper() in ("HIGH", "EXTREME")
                       else (16776444 if str(mission.get("danger", "")).upper() == "MEDIUM" else 5763719))
    embed = {
        "title": (prefix + title + (" — Concluída ✅" if resolved else ""))[:256],
        "description": "\n".join(lines)[:4000],
        "color": embed_color,
        "footer": {"text": f"CCTV - {mission.get('plot_name') or mission.get('location') or 'Local não informado'} • {mission.get('timestamp') or ''}".strip()},
    }
    if mission.get("image_url"): embed["image"] = {"url": str(mission["image_url"])[:1000]}
    if mission.get("thumbnail_url"): embed["thumbnail"] = {"url": str(mission["thumbnail_url"])[:1000]}
    return embed


def _status_embed(mission, failed=False):
    title = str(mission.get("title") or "Missão")[:240]
    report = str(mission.get("intel") or "Relatório ainda não registrado.")[:900]
    inference = str(mission.get("inferential_report") or "Sem inferência.")[:900]
    lines = ["**Informações:**", "❌ Falha registrada" if failed else "✅ Concluída",
             "✅ Conquistada" if mission.get("plot_owner") == "LSH" else "❌ Ainda não conquistada",
             "✅ Extraída" if mission.get("extracted_at") else "❌ Ainda não extraída",
             "", "**Relatório:**", "```" + report + "```", "", "**Inferência:**", "```" + inference + "```",
             "▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬▬", "**RECOMPENSA -**", str(mission.get("rewards") or "Não informada")]
    status_title = "Falha ❌" if failed else "Concluída ✅"
    return {"title": f"Frequência de dados: {title} - {status_title}"[:256],
            "description": "\n".join(lines)[:4000], "color": 16776444,
            "footer": {"text": f"CCTV - {mission.get('plot_name') or 'Local não informado'} • {mission.get('timestamp') or ''}".strip()},
            **({"image": {"url": str(mission["image_url"])[:1000]}} if mission.get("image_url") else {}),
            **({"thumbnail": {"url": str(mission["thumbnail_url"])[:1000]}} if mission.get("thumbnail_url") else {})}


def build_payloads(event, mission):
    """Return one or more valid Discord webhook messages, preserving every active mission."""
    if event == "operation_briefing":
        missions = list(mission.get("missions") or [])
        # Discord allows at most 10 embeds per message. Chunk missions without dropping any.
        chunks, current = [], []
        for item in missions:
            needed = 2 if item.get("completed_at") else 1
            if current and len(current) + needed > 10:
                chunks.append(current); current = []
            current.append(_mission_embed(item))
            if item.get("completed_at") and len(current) < 10:
                current.append(_status_embed(item))
        if current: chunks.append(current)
        if not chunks:
            chunks = [[{"title": "LSH // OPERAÇÃO INICIADA", "description": "Nenhuma missão disponível para esta operação.", "color": 5763719}]]
        content = f"@everyone\n**Informações atuais.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}"
        continuation = f"**Continuação das missões disponíveis.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}"
        return [{"content": content if index == 0 else continuation, "embeds": chunk}
                for index, chunk in enumerate(chunks)]
    if event in ("mission_created", "mission_resolved", "mission_failed", "mission_available"):
        embeds = [_mission_embed(mission)]
        if event == "mission_resolved": embeds.append(_status_embed(mission))
        if event == "mission_failed": embeds.append(_status_embed(mission, failed=True))
        return [{"content": f"@everyone\n**Informações atuais.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}", "embeds": embeds}]
    return [{"embeds": [{"title": str(mission.get("title") or "LSH update")[:256], "description": str(mission.get("description") or event)[:4000], "color": 0xA66EF0}]}]


def build_payload(event, mission):
    """Compatibility helper returning the first webhook message."""
    return build_payloads(event, mission)[0]


def _post(url, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "LSH-Data-Bank/10"}, method="POST")
    with urlopen(request, timeout=8) as response:
        return response.status


def build_developer_payload(event, mission):
    """Separate developer-facing status summary; never reuse the player announcement payload."""
    if event == "operation_briefing":
        missions = mission.get("missions") or []
        summary = "\n".join(f"• [{item.get('briefing_type', 'PENDING')}] {item.get('title', 'Untitled')} // plot {item.get('plot_name', '?')}" for item in missions[:30])
        if not summary: summary = "No mission reports were available for this operation."
        return {"embeds": [{"title": "LSH DEV UPDATE // OPERATION BRIEFING PUBLISHED",
                            "description": (str(mission.get("operation_title") or "Operation") + "\n\n" + summary)[:4000],
                            "color": 0xA66EF0}]}
    title = str(mission.get("title") or "Unknown mission")
    status = {"mission_created": "TEMPLATE / MISSION CREATED", "mission_resolved": "MISSION COMPLETED",
              "mission_failed": "MISSION FAILURE RECORDED", "mission_available": "MISSION AVAILABLE"}.get(event, event.upper())
    description = "\n".join([f"Event: {event}", f"Plot: {mission.get('plot_name') or mission.get('plot') or 'Not specified'}",
                               f"Danger: {_danger_pt(mission.get('danger'))}",
                               f"Relocation risk: {_risk_emoji(mission.get('relocation_risk'))}",
                               f"Outcome: {mission.get('outcome') or status}",
                               f"Rewards: {mission.get('rewards') or 'Not specified'}"])
    return {"embeds": [{"title": f"LSH DEV UPDATE // {status}: {title}"[:256],
                        "description": description[:4000], "color": 0x54DDF5}]}


def send_webhook(event, mission, url=None, channel="missions", on_error=None):
    explicit_url = bool(url)
    url = (url or get_webhook_url(channel)).strip()
    if not url: return False
    payloads = [build_developer_payload(event, mission)] if channel == "developer" else build_payloads(event, mission)
    threading.Thread(
        target=_safe_post_batch, args=(url, payloads, on_error),
        daemon=True, name="LSH-Discord-Webhook-Batch",
    ).start()
    if not explicit_url and channel == "missions":
        dev_url = get_webhook_url("developer")
        if dev_url and dev_url != url:
            dev_payload = build_developer_payload(event, mission)
            threading.Thread(
                target=_safe_post, args=(dev_url, dev_payload, on_error),
                daemon=True, name="LSH-Discord-Dev-Webhook",
            ).start()
    return True


def _report_webhook_error(on_error, error):
    if on_error:
        status = getattr(error, "code", None)
        on_error(f"HTTP {status}" if status else type(error).__name__)


def _safe_post(url, payload, on_error=None):
    try: _post(url, payload)
    except (URLError, HTTPError, OSError, ValueError) as error:
        _report_webhook_error(on_error, error)


def _safe_post_batch(url, payloads, on_error=None):
    """Post chunks sequentially so mission announcements stay in order."""
    for payload in payloads:
        try:
            _post(url, payload)
        except (URLError, HTTPError, OSError, ValueError) as error:
            _report_webhook_error(on_error, error)
            return


def test_webhook(url, channel="missions"):
    return send_webhook("webhook_test", {"title": "Webhook test", "description": "LSH Discord webhook connected."}, url=url, channel=channel)
