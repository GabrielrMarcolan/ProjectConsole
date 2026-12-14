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

# A plot's fill per owner (the PC map's colours; the default custom colour is LSH's).
OWNER_COLORS = {
    "NEUTRAL": "#e6c45a",
    "LSH": "#45db88",
    "ENEMY": "#ed4245",
    "GOVERNMENT": "#a678df",
}

# (name, code, fixed cost in BP, label suffix), in the PC's ACTION order.
# The faction recons cost 1 BP for the whole attending group ("total").
MAP_ACTIONS = (
    ("MANUAL RECON", "manual_recon", 1, ""),
    ("RECON GOVERNMENT", "recon_government", 1, " total"),
    ("RECON ENEMY ORG", "recon_enemy", 1, " total"),
    ("COMPLETE MISSION", "complete_mission", 0, ""),
    ("CONQUER", "conquer", 1, ""),
    ("DEFEND", "defend", 1, ""),
    ("EXTRACT", "extract", 1, ""),
)
# Actions whose cost the GM sets (operation_settings key): what they charge.
COST_SETTINGS = {"conquer": "conquer_cost", "defend": "defend_cost", "extract": "extraction_cost"}
ADMIN_ONLY_ACTIONS = {"complete_mission": COMPLETE_MISSION_REASON}


def _cost_text(cost, suffix):
    return "free" if cost == 0 else f"{cost} BP{suffix}"


def map_actions_for(admin, costs=None):
    """The map ACTION list for an administrator (admin=True) or a player:
    [{"code","label","cost","enabled","reason"}]; reason says why an entry
    is disabled (None when enabled). costs = the operation settings
    (conquer_cost, defend_cost, extraction_cost; a missing one counts as the
    default 1 BP): the label shows what the action really charges."""
    costs = costs or {}
    actions = []
    for name, code, cost, suffix in MAP_ACTIONS:
        if code in COST_SETTINGS:
            cost = int(costs.get(COST_SETTINGS[code], cost))
        reason = None if admin else ADMIN_ONLY_ACTIONS.get(code)
        actions.append({"code": code, "label": f"{name} // {_cost_text(cost, suffix)}", "cost": cost,
                        "enabled": reason is None, "reason": reason})
    return actions


def _log_error(error):
    log.warning("Discord capture post failed: %s", error)


def capture_announcement_applies(before, after):
    """True when an owner change may go to Discord: LSH gained or lost the plot
    (any other change stays secret: it would leak hidden ownership)."""
    before, after = str(before or "").upper(), str(after or "").upper()
    return before != after and "LSH" in (before, after)


def announce_capture(plot_name, before, after, plot_id=None, on_error=None, send=None):
    """Post a capture to the missions channel when LSH gained or lost the
    plot (capture_announcement_applies). True when the post was queued. Never
    raises: failures go to on_error (default: logged). send = the poster
    (default: discord_webhooks.send_capture; tests pass their own)."""
    if not capture_announcement_applies(before, after):
        return False
    after = str(after or "").upper()
    report = on_error or _log_error
    try:
        if send is None:
            try:
                from .discord_webhooks import send_capture as send
            except ImportError:
                from discord_webhooks import send_capture as send
        return bool(send(plot_name, after == "LSH", on_error=report, plot_id=plot_id))
    except Exception as exc:  # noqa: BLE001  (a Discord problem never breaks the game)
        report(type(exc).__name__)
        return False
