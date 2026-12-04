"""Operations-map rules shared by the PC screen and the phone service
(12.x phones stage 5): the action list a person sees, the texts for why
manual recon is unavailable, and when a change of owner goes to Discord.

Pure Python: no Qt and no database here (OperationService reads the role)."""
from __future__ import annotations

import logging

log = logging.getLogger("lsh.map_rules")

# manual_recon_availability() reason code -> the text the player reads.
MANUAL_RECON_REASONS = {
    "AVAILABLE": "Available // 1 BP, once per operation",
    "NO_OPERATION": "No active operation",
    "USED": "Already used this operation",
    "EXISTING_MANUAL": "A manual-recon mission is still active on the map",
    "SELECT_PLOT": "Select a plot",
    "PLOT_UNAVAILABLE": "Plot must border LSH territory",
}

COMPLETE_MISSION_REASON = "Mission completion is reserved for administrators/DMs."

# (label, code, cost in BP as the label shows it), in the PC's ACTION order.
MAP_ACTIONS = (
    ("MANUAL RECON // 1 BP", "manual_recon", 1),
    ("RECON GOVERNMENT // 1 BP total", "recon_government", 1),
    ("RECON ENEMY ORG // 1 BP total", "recon_enemy", 1),
    ("COMPLETE MISSION // free", "complete_mission", 0),
    ("CONQUER // 1 BP", "conquer", 1),
    ("DEFEND // 1 BP", "defend", 1),
    ("EXTRACT // 1 BP", "extract", 1),
)
ADMIN_ONLY_ACTIONS = {"complete_mission": COMPLETE_MISSION_REASON}


def map_actions_for(admin):
    """The map ACTION list for an administrator (admin=True) or a player:
    [{"code","label","cost","enabled","reason"}]; reason says why an entry
    is disabled (None when enabled)."""
    actions = []
    for label, code, cost in MAP_ACTIONS:
        reason = None if admin else ADMIN_ONLY_ACTIONS.get(code)
        actions.append({"code": code, "label": label, "cost": cost,
                        "enabled": reason is None, "reason": reason})
    return actions


def _log_error(error):
    log.warning("Discord capture post failed: %s", error)


def announce_capture(plot_name, before, after, plot_id=None, on_error=None):
    """Post a capture to the missions channel when LSH gained or lost the
    plot (any other owner change stays secret: it would leak hidden
    ownership). True when the post was queued. Never raises: failures go to
    on_error (default: logged)."""
    before, after = str(before or "").upper(), str(after or "").upper()
    if before == after or "LSH" not in (before, after):
        return False
    report = on_error or _log_error
    try:
        try:
            from .discord_webhooks import send_capture
        except ImportError:
            from discord_webhooks import send_capture
        return bool(send_capture(plot_name, after == "LSH", on_error=report, plot_id=plot_id))
    except Exception as exc:  # noqa: BLE001  (a Discord problem never breaks the game)
        report(type(exc).__name__)
        return False
