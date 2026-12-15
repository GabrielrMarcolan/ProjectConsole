"""Optional asynchronous Discord mission webhook integration."""
from __future__ import annotations
import json
from datetime import datetime, timezone
import os
import queue
import threading
import time
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

try:
    from . import channel
except ImportError:
    import channel


def _config_path():
    return channel.app_data_folder() / "discord_webhook.json"


def _load_config():
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, TypeError):
        return {}


_CHANNEL_KEYS = {
    "missions": ("missions_url", "LSH_DISCORD_WEBHOOK_URL"),
    "developer": ("developer_url", "LSH_DISCORD_DEV_WEBHOOK_URL"),
    "battle": ("battle_url", "LSH_DISCORD_BATTLE_WEBHOOK_URL"),
}


_SETTING_KEYS = ("url", "missions_url", "developer_url", "battle_url", "post_captures")


def _database():
    """(the open database's key "login@database", it is the players' database)."""
    try:
        from . import postgres_connection
    except ImportError:
        import postgres_connection
    try:
        host = json.loads(postgres_connection._settings_path().read_text(encoding="utf-8")).get("host")
    except (OSError, ValueError, AttributeError):
        host = ""
    return postgres_connection.database_key(), str(host or "").strip().lower() == postgres_connection.LIVE_HOST.lower()


def _scope(key):
    """(database key, it is the players' database): the PC's open database when ``key`` is None,
    else the phone game's own ``key`` (a "login@database" text, or that and the players flag)."""
    if key is None:
        return _database()
    if isinstance(key, (tuple, list)):
        return str(key[0] or ""), bool(key[1])
    return str(key or ""), False


def _settings(config=None, key=None):
    """11.0.10: the open database's webhooks. They were the PC's: a GM who
    opened another game (a test game, a D&D one, someone else's) posted its
    missions and battles in the campaign's Discord channels. Settings saved
    before 11.0.10 are the players' database's (the only one there was)."""
    config = _load_config() if config is None else config
    key, players = _scope(key)
    games = config.get("databases") if isinstance(config.get("databases"), dict) else {}
    if key and isinstance(games.get(key), dict):
        return games[key]
    if players:
        return {name: config[name] for name in _SETTING_KEYS if name in config}
    return {}


def _save_settings(_key=None, **values):
    config = _load_config()
    key, _players = _scope(_key)
    if not key:
        raise ValueError("Choose a database first: its Discord webhooks are saved with it.")
    section = dict(_settings(config, _key))
    section.update(values)
    games = config.get("databases") if isinstance(config.get("databases"), dict) else {}
    games[key] = section
    config["databases"] = games
    path = _config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def get_webhook_url(channel="missions", key=None):
    field, env_key = _CHANNEL_KEYS.get(channel, _CHANNEL_KEYS["missions"])
    settings = _settings(key=key)
    fallback = settings.get("url", "") if channel == "missions" else ""
    return os.environ.get(env_key, "").strip() or str(settings.get(field, fallback) or "").strip()


def save_webhook_url(url, channel="missions", key=None):
    url = str(url or "").strip()
    if url and not url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
        raise ValueError("Enter a Discord webhook URL beginning with https://discord.com/api/webhooks/.")
    values = {_CHANNEL_KEYS.get(channel, _CHANNEL_KEYS["missions"])[0]: url}
    if channel == "missions":
        values["url"] = url
    _save_settings(key, **values)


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


# Discord refuses a whole message whose embeds add up to more than 6000
# characters (titles, descriptions, footers, fields). The briefing used to
# pack 10 missions per message: 6 ordinary missions were already too many, so
# the whole briefing (and every message after it) was never posted.
EMBEDS_PER_MESSAGE = 10
EMBED_CHARACTERS = 5800   # under Discord's 6000, with some room


def _embed_size(embed):
    return (len(str(embed.get("title") or "")) + len(str(embed.get("description") or ""))
            + len(str((embed.get("footer") or {}).get("text") or ""))
            + len(str((embed.get("author") or {}).get("name") or ""))
            + sum(len(str(field.get("name") or "")) + len(str(field.get("value") or ""))
                  for field in embed.get("fields") or []))


def _fit_embed(embed, budget):
    """Shorten the description so the embed is at most ``budget`` characters."""
    over = _embed_size(embed) - budget
    description = str(embed.get("description") or "")
    if over > 0 and description:
        embed["description"] = description[:max(0, len(description) - over - 1)] + "…"
    return embed


def _messages(groups, content, continuation):
    """Messages for these embed groups (a mission + its status stay together),
    each within Discord's limits; none is dropped."""
    messages, current, size = [], [], 0
    for group in groups:
        group_size = sum(_embed_size(embed) for embed in group)
        if group_size > EMBED_CHARACTERS:   # one huge mission: shorten it
            group = [_fit_embed(embed, EMBED_CHARACTERS // len(group)) for embed in group]
            group_size = sum(_embed_size(embed) for embed in group)
        if current and (len(current) + len(group) > EMBEDS_PER_MESSAGE or size + group_size > EMBED_CHARACTERS):
            messages.append(current)
            current, size = [], 0
        current.extend(group)
        size += group_size
    if current:
        messages.append(current)
    return [{"content": content if index == 0 else continuation, "embeds": chunk}
            for index, chunk in enumerate(messages)]


def build_payloads(event, mission):
    """Return one or more valid Discord webhook messages, preserving every active mission."""
    if event == "operation_briefing":
        missions = [item for item in (mission.get("missions") or []) if isinstance(item, dict)]
        groups = [[_mission_embed(item)] + ([_status_embed(item)] if item.get("completed_at") else [])
                  for item in missions]
        if not groups:
            groups = [[{"title": "LSH // OPERAÇÃO INICIADA", "description": "Nenhuma missão disponível para esta operação.", "color": 5763719}]]
        content = f"@everyone\n**Informações atuais.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}"
        continuation = f"**Continuação das missões disponíveis.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}"
        return _messages(groups, content, continuation)
    if event in ("mission_created", "mission_resolved", "mission_failed", "mission_available"):
        embeds = [_mission_embed(mission)]
        if event == "mission_resolved": embeds.append(_status_embed(mission))
        if event == "mission_failed": embeds.append(_status_embed(mission, failed=True))
        content = f"@everyone\n**Informações atuais.**\n**__Dados:__** {int(mission.get('data') or 0)}\n**__Recursos:__** {int(mission.get('resources') or 0)}"
        return _messages([embeds], content, content)
    return [{"embeds": [{"title": str(mission.get("title") or "LSH update")[:256], "description": str(mission.get("description") or event)[:4000], "color": 0xA66EF0}]}]


def build_payload(event, mission):
    """Compatibility helper returning the first webhook message."""
    return build_payloads(event, mission)[0]


RATE_LIMIT_RETRIES = 3
RATE_LIMIT_MAX_WAIT = 30.0


def _seconds(value, default=1.0):
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return default
    return seconds if seconds == seconds else default   # NaN


def _retry_after(error):
    """How long Discord asked us to wait after an HTTP 429."""
    headers = getattr(error, "headers", None) or {}
    wait = _seconds(headers.get("Retry-After"), None) if hasattr(headers, "get") else None
    if wait is None:
        try:
            wait = _seconds(json.loads(error.read().decode("utf-8") or "{}").get("retry_after"), 1.0)
        except (OSError, ValueError, AttributeError, TypeError):
            wait = 1.0
    return min(max(wait, 0.5), RATE_LIMIT_MAX_WAIT)


# 10.22: while the app runs on a TEST COPY nothing reaches Discord (the players' channels).
SUSPENDED = ""


def suspend(reason="TEST COPY"):
    """(Also in the environment: the app may have imported this module twice,
    as ``discord_webhooks`` and ``app.discord_webhooks``.)"""
    global SUSPENDED
    SUSPENDED = str(reason or "")
    if SUSPENDED:
        os.environ["LSH_DISCORD_SUSPENDED"] = SUSPENDED
    else:
        os.environ.pop("LSH_DISCORD_SUSPENDED", None)


def suspended():
    return bool(SUSPENDED or os.environ.get("LSH_DISCORD_SUSPENDED"))


def _post(url, payload):
    """Discord lets a webhook post about 5 messages every 2 seconds. A batch
    of battle events (an area attack hitting several pins) went over it: the
    6th message got HTTP 429 and every event after it was lost. Now we wait
    when Discord says the bucket is empty, and retry after a 429."""
    if suspended():
        return 204                      # (a test copy: pretend it went)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    for attempt in range(RATE_LIMIT_RETRIES + 1):
        request = Request(url, data=body, headers={"Content-Type": "application/json", "User-Agent": "LSH-Data-Bank/10"}, method="POST")
        try:
            with urlopen(request, timeout=8) as response:
                headers = getattr(response, "headers", None) or {}
                if hasattr(headers, "get") and str(headers.get("X-RateLimit-Remaining", "")).strip() == "0":
                    time.sleep(min(max(_seconds(headers.get("X-RateLimit-Reset-After"), 1.0), 0.0),
                                   RATE_LIMIT_MAX_WAIT))
                return response.status
        except HTTPError as error:
            if error.code != 429 or attempt == RATE_LIMIT_RETRIES:
                raise
            wait = _retry_after(error)
            error.close()
            time.sleep(wait)


def build_developer_payload(event, mission):
    """Separate developer-facing status summary; never reuse the player announcement payload."""
    if event == "operation_briefing":
        missions = mission.get("missions") if isinstance(mission.get("missions"), list) else []
        missions = [item for item in missions if isinstance(item, dict)]      # (broken data: skip, don't crash)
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


_OUTBOX = queue.Queue()
_WORKER = None
_WORKER_LOCK = threading.Lock()


def _enqueue(url, payloads, on_error=None):
    """Post ``payloads`` to ``url`` in the background, after everything queued
    before them (one sender, so messages keep their order)."""
    global _WORKER
    _OUTBOX.put((url, list(payloads), on_error))
    with _WORKER_LOCK:
        if _WORKER is None or not _WORKER.is_alive():
            _WORKER = threading.Thread(target=_drain_outbox, daemon=True, name="LSH-Discord-Webhooks")
            _WORKER.start()


def _drain_outbox():
    while True:
        url, payloads, on_error = _OUTBOX.get()
        try:
            _safe_post_batch(url, payloads, on_error)
        except Exception:   # never let one bad message stop every later post
            pass
        finally:
            _OUTBOX.task_done()


def send_webhook(event, mission, url=None, channel="missions", on_error=None, key=None):
    explicit_url = bool(url)
    url = (url or get_webhook_url(channel, key)).strip()
    if not url: return False
    payloads = [build_developer_payload(event, mission)] if channel == "developer" else build_payloads(event, mission)
    _enqueue(url, payloads, on_error)
    if not explicit_url and channel == "missions":
        dev_url = get_webhook_url("developer", key)
        if dev_url and dev_url != url:
            _enqueue(dev_url, [build_developer_payload(event, mission)], on_error)
    return True


def _report_webhook_error(on_error, error):
    if on_error:
        status = getattr(error, "code", None)
        on_error(f"HTTP {status}" if status else type(error).__name__)


def _clamp(payload):
    """Last guard before posting: Discord refuses the WHOLE message if any
    single piece is over its limit."""
    if not isinstance(payload, dict):
        return payload
    if payload.get("content"):
        payload["content"] = str(payload["content"])[:2000]
    for embed in payload.get("embeds") or []:
        for key, limit in (("title", 256), ("description", 4096)):
            if embed.get(key):
                embed[key] = str(embed[key])[:limit]
        if isinstance(embed.get("footer"), dict) and embed["footer"].get("text"):
            embed["footer"]["text"] = str(embed["footer"]["text"])[:2048]
    return payload


def _safe_post_batch(url, payloads, on_error=None):
    """Post chunks sequentially so mission announcements stay in order. A
    message Discord refuses (HTTP 400) is skipped and the rest still go; a
    webhook that is gone or a network failure stops the batch."""
    for payload in payloads:
        try:
            _post(url, _clamp(payload))
        except HTTPError as error:
            _report_webhook_error(on_error, error)
            if error.code != 400:
                return
        except (URLError, OSError, ValueError) as error:
            _report_webhook_error(on_error, error)
            return


def webhook_status(key=None):
    """Which channels have a webhook set (never the URL itself)."""
    return {"missions": bool(get_webhook_url("missions", key)), "developer": bool(get_webhook_url("developer", key)),
            "battle": bool(get_webhook_url("battle", key)), "captures": capture_posts_enabled(key)}


def save_webhooks(values, send_test=False, key=None):
    """Save the channels present in ``values`` ("" clears one; "captures" is
    a bool) and optionally send a test to each channel that has a URL.
    Returns the channels a test was dispatched to. Validates every URL first,
    so a bad one saves nothing."""
    channels = [name for name in ("missions", "developer", "battle") if name in values]
    urls = {name: str(values[name] or "").strip() for name in channels}
    for url in urls.values():
        if url and not url.startswith(("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")):
            raise ValueError("Enter a Discord webhook URL beginning with https://discord.com/api/webhooks/.")
    for name in channels:
        save_webhook_url(urls[name], name, key)
    if "captures" in values:
        set_capture_posts(bool(values["captures"]), key)
    sent = []
    if send_test:
        for name, label in (("battle", "battle"), ("missions", "mission"), ("developer", "developer")):
            url = urls.get(name) or (get_webhook_url(name, key) if name not in urls else "")
            if url and test_webhook(url, name):
                sent.append(label)
    return sent


def capture_posts_enabled(key=None):
    return bool(_settings(key=key).get("post_captures", True))


def set_capture_posts(enabled, key=None):
    _save_settings(key, post_captures=bool(enabled))


def _territory_label(plot_name, plot_id=None):
    """'Território 12' for numbered plots; 'Galpão do Porto (território 12)'
    for plots renamed after a conquest, so the post matches the map."""
    name = str(plot_name or "").strip()
    if not name:
        return f"Território {plot_id}" if plot_id else "um território"
    if name.isdigit():
        return f"Território {name}"
    return f"{name} (território {plot_id})" if plot_id and str(plot_id) != name else name


def build_capture_payload(plot_name, captured, plot_id=None):
    """Only LSH gains/losses are announced: those are public to players.
    (Announcing ENEMY/GOVERNMENT changes would leak hidden ownership.)"""
    label = _territory_label(plot_name, plot_id)
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if captured:
        return {"embeds": [{"title": f"🏴 LSH CONQUISTOU — {label.upper()}"[:256],
                            "description": f"**{label}** agora está sob controle da LSH.",
                            "color": 0x45DB88, "timestamp": stamp,
                            "footer": {"text": "LSH DATA BANK • mapa de operações"}}]}
    return {"embeds": [{"title": f"⚠️ LSH PERDEU — {label.upper()}"[:256],
                        "description": f"A LSH não controla mais **{label}**.",
                        "color": 0xED4245, "timestamp": stamp,
                        "footer": {"text": "LSH DATA BANK • mapa de operações"}}]}


def send_capture(plot_name, captured, on_error=None, plot_id=None, key=None):
    url = get_webhook_url("missions", key)
    if not url or not capture_posts_enabled(key):
        return False
    _enqueue(url, [build_capture_payload(plot_name, captured, plot_id)], on_error)
    return True


_KIND_PT = {"PLAYER": "jogador", "ALLY": "aliado", "ENEMY": "inimigo"}
_KIND_ICON = {"PLAYER": "🔵", "ALLY": "🟢", "ENEMY": "🔴"}


def _mention(payload):
    mention = str(payload.get("mention") or "")
    return f"<@{mention}>" if mention.isdigit() else ""


def _order_lines(order):
    lines = []
    for index, entry in enumerate(order or [], 1):
        icon = _KIND_ICON.get(entry.get("kind"), "⚪")
        lines.append(f"`{index:>2}.` {icon} **{entry.get('name', '?')}** — {entry.get('initiative', '?')}")
    return lines or ["(ninguém rolou ainda)"]


def build_battle_payload(event):
    """Discord message for one queued battle event (Portuguese, like the bot).

    Never contains HP numbers: only names, rolls, turns and states."""
    kind = str(event.get("kind") or "")
    data = event.get("payload") or {}
    mentions = []
    content = ""
    if kind == "START":
        waiting = data.get("waiting") or []
        lines = [f"Batalha **{data.get('title', '')}** começou!"]
        if waiting:
            pings = " ".join(_mention(entry) or f"**{entry.get('name')}**" for entry in waiting)
            mentions = [str(entry.get("mention")) for entry in waiting if str(entry.get("mention") or "").isdigit()]
            content = f"🎲 Rolem iniciativa: {pings}"
            lines += ["", "Use o botão **ROLAR INICIATIVA** no LSH."
                      if data.get("sistema") else
                      "Use o botão **ROLAR INICIATIVA** no LSH ou `!iniciativa` aqui no Discord."]
        if data.get("order"):
            lines += ["", "**Já rolaram:**", *_order_lines(data.get("order"))]
        embed = {"title": "⚔️ BATALHA INICIADA", "description": "\n".join(lines), "color": 0xED4245}
    elif kind == "INITIATIVE":
        suffix = " (rolado pelo mestre)" if data.get("by_gm") else ""
        embed = {"description": f"🎲 **{data.get('name')}** rolou iniciativa: **{data.get('roll')}**{suffix}",
                 "color": 0xE6C45A}
    elif kind == "ORDER":
        embed = {"title": "📜 ORDEM DE TURNO", "description": "\n".join(_order_lines(data.get("order"))),
                 "color": 0xA66EF0}
    elif kind == "TURN":
        ping = _mention(data)
        if ping:
            content = ping
            mentions = [str(data.get("mention"))]
        icon = _KIND_ICON.get(data.get("kind"), "⚪")
        reminder = ("\n👣 1 ação de movimento · ⚔ 1 ação padrão (um ataque; ou `!correr`: andar de novo) · "
                    "✨ ações livres") if data.get("kind") == "PLAYER" and not data.get("sistema") else ""
        embed = {"title": f"🎯 Rodada {data.get('round', 1)} — vez de {data.get('name')}",
                 "description": (f"{icon} {_KIND_PT.get(data.get('kind'), '')}".strip() + reminder)[:4000],
                 "color": 0x54F5A1}
    elif kind == "ROLL":
        details = ", ".join(str(item) for item in data.get("details") or [])
        embed = {"description": (f"🎲 **{data.get('name')}** — Rolagem de **{data.get('label')}** "
                                 f"({data.get('expr')}, {data.get('modo')}): {details} → **{data.get('total')}**")[:4000],
                 "color": 0x3498DB}
    elif kind == "DAMAGE":
        details = ", ".join(str(item) for item in data.get("details") or [])
        state = {"HURT": " · ferido", "DEFEATED": " · 💀 derrotado"}.get(str(data.get("state") or ""), "")
        try:
            total = int(data.get("total") or 0)
        except (TypeError, ValueError):
            total = 0
        if total < 0:
            # A healing die (negative amount): it used to say "-4 de dano".
            embed = {"description": (f"💚 **{data.get('name')}** curou **{data.get('target')}** com "
                                     f"**{data.get('label')}** ({data.get('expr')}): {details} → "
                                     f"**+{-total} de VIDA**{state}")[:4000],
                     "color": 0x45DB88}
        else:
            # Attack first, then damage.
            hit = f"🎯 ACERTO **{data.get('acerto')}** → " if data.get("acerto") not in (None, "") else ""
            embed = {"description": (f"{hit}💥 **{data.get('name')}** acertou **{data.get('target')}** com "
                                     f"**{data.get('label')}** ({data.get('expr')}): {details} → "
                                     f"**{data.get('total')} de dano**{state}")[:4000],
                     "color": 0xD03A3A}
    elif kind == "DEFEATED":
        embed = {"description": f"💀 **{data.get('name')}** foi derrotado(a)!", "color": 0x6F7D74}
    elif kind == "CONDITION":
        rounds = f" por {data.get('rounds')} rodada(s)" if data.get("rounds") else ""
        source = f" — de **{data.get('source')}**" if data.get("source") else ""      # (10.17: its origin)
        embed = {"description": f"🩸 **{data.get('name')}** está **{data.get('condition')}**{rounds}{source}"[:4000],
                 "color": 0xFF9D45}
    elif kind == "CONDITION_TICK":
        state = {"HURT": " · ferido", "DEFEATED": " · 💀 derrotado"}.get(str(data.get("state") or ""), "")
        if data.get("efeito") == "CURA":
            text = f"✨ **{data.get('name')}** recuperou **{data.get('total')}** com **{data.get('condition')}**"
        else:
            text = f"🩸 **{data.get('name')}** sofreu **{data.get('total')} de dano** de **{data.get('condition')}**"
        embed = {"description": (text + state)[:4000], "color": 0xFF9D45}
    elif kind == "SAVE":
        details = ", ".join(str(item) for item in data.get("details") or [])
        verdict = "✅ passou — a condição acabou" if data.get("passed") else "❌ falhou"
        embed = {"description": (f"🛡️ **{data.get('name')}** — save contra **{data.get('condition')}** "
                                 f"({data.get('label')}): {details} → **{data.get('total')}** / {data.get('cd')} "
                                 f"· {verdict}")[:4000],
                 "color": 0x45DB88 if data.get("passed") else 0x95A5A6}
    elif kind == "PERK":
        note = f"\n_{data.get('note')}_" if data.get("note") else ""
        # (10.16+: most perks are applied by the app, no GM approval)
        how = "" if data.get("app") else " (aprovado pelo mestre)"
        embed = {"description": (f"✨ **{data.get('name')}** usou **{data.get('perk')}**{how}"
                                 f"\n{data.get('effect') or ''}{note}")[:4000],
                 "color": 0xA66EF0}
    elif kind == "REACT":
        ping = _mention(data)
        if ping:
            content = ping
            mentions = [str(data.get("mention"))]
        embed = {"description": (f"⚔️ **{data.get('name')}** ataca **{data.get('target')}**"
                                 + (f" com **{data.get('label')}**" if data.get("label") else "")
                                 + "\nOuça a descrição do mestre e reaja no LSH ou aqui: `!reagir esquiva`, `!reagir bloqueio`, "
                                 "`!reagir contra <seu dado>` ou `!reagir nada`.")[:4000],
                 "color": 0xF0A030}
    elif kind == "REACTION":
        icon = {"ESQUIVA": "💨", "BLOQUEIO": "🛡️", "CONTRA-ATAQUE": "🔁"}.get(str(data.get("reaction")), "😶")
        if data.get("flanked"):
            text = (f"{icon} **{data.get('name')}** está flanqueado(a) e perdeu a {data.get('chosen')} "
                    f"contra **{data.get('attacker')}**")
        elif data.get("reaction") == "NENHUMA":
            text = f"😶 **{data.get('name')}** não reagiu a **{data.get('attacker')}**"
        elif "Pele de Aço" in (data.get("perks") or []):
            text = (f"🛡️ **{data.get('name')}** — Pele de Aço contra **{data.get('attacker')}**: sem rolar, "
                    "o dano cai pela metade")
        elif data.get("instinct"):
            text = (f"⚡ **{data.get('name')}** — {data.get('reaction')} sem rolar (Reação Instintiva) contra "
                    f"**{data.get('attacker')}**")
        else:
            verdict = "deu certo" if data.get("won") else "falhou"
            text = (f"{icon} **{data.get('name')}** — {data.get('reaction')} **{data.get('value')}** contra "
                    f"ACERTO **{data.get('acerto')}** de **{data.get('attacker')}**: {verdict}")
        extras = [str(name) for name in data.get("perks") or [] if name not in ("Reação Instintiva", "Pele de Aço")]
        if data.get("second"):
            extras.append("2ª reação (−2 FV)")
        if extras:
            text += " · " + " · ".join(f"✨ {item}" for item in extras)
        try:
            before, after = int(data.get("before") or 0), int(data.get("after") or 0)
        except (TypeError, ValueError):
            before = after = 0
        if before > 0:
            text += f" · dano {before} → **{after}**" if after != before else f" · dano **{before}**"
        counter = data.get("counter") if isinstance(data.get("counter"), dict) else None
        if counter:
            text += f"\n🔁 revida com **{counter.get('label')}**: **{counter.get('total')}**"
        embed = {"description": text[:4000], "color": 0x45DB88 if data.get("won") else 0x95A5A6}
    elif kind == "END":
        rounds = int(data.get("rounds") or 0)
        lines = [f"**{data.get('title', '')}** terminou" + (f" após {rounds} rodada(s)." if rounds else ".")]
        report = data.get("report") or {}
        damage = report.get("damage") or []
        if damage:
            lines += ["", "**Dano causado:**"]
            lines += [f"🔵 **{entry.get('name')}** — {int(entry.get('total') or 0)}" for entry in damage]
        down = report.get("down") or []
        lines += ["", "**Caíram:** " + ", ".join(f"💀 {name}" for name in down)] if down else (
            ["", "Ninguém caiu."] if report else [])
        embed = {"title": "🏁 BATALHA ENCERRADA", "description": "\n".join(lines)[:4000],
                 "color": 0x95A5A6}
    else:
        embed = {"description": str(data)[:4000], "color": 0x95A5A6}
    payload = {"embeds": [embed], "allowed_mentions": {"parse": [], "users": mentions}}
    if content:
        payload["content"] = content
    return payload


def send_battle_events(events, on_error=None, url=None):
    """Post queued battle events in order, on one background thread."""
    url = (url or get_webhook_url("battle")).strip()
    if not url or not events:
        return False
    _enqueue(url, [build_battle_payload(event) for event in events], on_error)
    return True


def test_webhook(url, channel="missions"):
    if channel == "battle":
        return send_battle_events([{"kind": "ROLL", "payload": {
            "name": "LSH", "label": "TESTE", "expr": "1d20", "modo": "quantitativo",
            "details": ["1d20: [20]"], "total": 20}}], url=url)
    return send_webhook("webhook_test", {"title": "Webhook test", "description": "LSH Discord webhook connected."}, url=url, channel=channel)
