"""The GM's BATTLE page form and menu rules (no Qt).

What the PC BATTLE page offers the GM -- the create / resize ranges, the brush list, the
fog menu, the pin right-click menu, the pin editor's "only what changed" save, the add-pin
dialog, the condition choices, the REQUESTS & REACTIONS rows and the GM's reaction picker,
the NPC attack rows and editor, the condition- and terrain-type dialogs' fields and the
status-bar texts -- lives here, so the PC (qt_app) and the phone service (app/mobile) offer
the same choices with the same rules. The game rules and the GM checks stay in
``BattleService`` (``_admin``): these functions take the plain dicts ``session_state``
returns and never decide who may do what."""
from __future__ import annotations

try:
    from .battle import (
        ATTACK_CHANGED, CONDITION_PRESETS, MAX_COLS, MAX_DOOR, MAX_NPC_ATTACKS, MAX_ROWS, MIN_GRID,
        clean_condition_config,
    )
    from .fichas import ATTRIBUTE_LABELS, ATTRIBUTES, attack_text
except ImportError:
    from battle import (
        ATTACK_CHANGED, CONDITION_PRESETS, MAX_COLS, MAX_DOOR, MAX_NPC_ATTACKS, MAX_ROWS, MIN_GRID,
        clean_condition_config,
    )
    from fichas import ATTRIBUTE_LABELS, ATTRIBUTES, attack_text

# Uniform answers for a target that is gone (the phone routes use them too).
SESSION_GONE = "That battle session is no longer available."
PIN_GONE = "That pin is no longer on the map."
REQUEST_GONE = "That request was already answered."
ATTACK_GONE = ATTACK_CHANGED          # "That attack changed on the PC. Reopen the pin."

SESSION_NAME_MAX = 80                  # BattleService.create_session's limit
SESSION_DEFAULT_COLS, SESSION_DEFAULT_ROWS = 16, 10


def _pins_by_id(state):
    return {pin["id"]: pin for pin in (state or {}).get("pins") or []}


# --- sessions ---------------------------------------------------------------------

def session_form(session=None):
    """The New battle session / Map size / name dialog: name, width and height (cells)."""
    new = session is None
    session = session or {}
    return {
        "name": {"label": "Name", "max": SESSION_NAME_MAX, "placeholder": "Warehouse raid" if new else "",
                 "value": str(session.get("title") or "")},
        "cols": {"label": "Map width (cells)", "min": MIN_GRID, "max": MAX_COLS, "default": SESSION_DEFAULT_COLS,
                 "value": int(session["grid_cols"]) if session.get("grid_cols") else SESSION_DEFAULT_COLS},
        "rows": {"label": "Map height (cells)", "min": MIN_GRID, "max": MAX_ROWS, "default": SESSION_DEFAULT_ROWS,
                 "value": int(session["grid_rows"]) if session.get("grid_rows") else SESSION_DEFAULT_ROWS},
    }


def mission_battle_message(created):
    """The status bar after "Battle from a mission"."""
    return ("MISSION BATTLE MAP READY // place pins, then START BATTLE" if created
            else "THIS MISSION ALREADY HAS A BATTLE MAP // opened it")


# --- the board: brush, doors, fog -------------------------------------------------

BUILTIN_BRUSHES = (
    (None, "MOVE PINS", ""),
    ("WALL", "PAINT WALL", ""),
    ("COVER", "PAINT HALF COVER", "HALF COVER (a fence, crates): attacks go through it, but a straight shot "
                                  "across it rolls its ACERTO twice and keeps the worse"),
    ("WATER", "PAINT WATER", ""),
    ("HAZARD", "PAINT HAZARD", ""),
    ("PLACE_DOOR", "PLACE DOOR", ""),
    ("FLOOR", "ERASE TILES", ""),
    ("FOG_REVEAL", "REVEAL FOG", ""),
    ("FOG_COVER", "COVER WITH FOG", ""),
)


def brushes(terrains=()):
    """The GM's brush list: the built-in brushes, then PAINT <name> per terrain of the GM."""
    entries = [{"key": key, "label": label, "tip": tip} for key, label, tip in BUILTIN_BRUSHES]
    for item in terrains or ():
        name = item.get("name")
        if name:
            name = str(name)
            entries.append({"key": name, "label": f"PAINT {name}",
                            "tip": f"{name}: difficult terrain (2 blocks per step)"})
    return entries


def door_form():
    """PLACE DOOR's size and direction."""
    return {
        "sizes": list(range(1, MAX_DOOR + 1)), "default_size": 2,
        "size_prefix": "DOOR ", "size_suffix": " cell(s)", "size_tip": "PLACE DOOR: how many cells long the door is",
        "orientations": [{"key": False, "label": "→ sideways"}, {"key": True, "label": "↓ downwards"}],
        "orientation_tip": "PLACE DOOR: it goes from the clicked cell to the right, or down",
    }


def paint_message(result):
    """The status bar after painting tiles (None: nothing to say)."""
    skipped = (result or {}).get("skipped")
    if skipped:
        return f"MAP // {len(skipped)} cell(s) with a pin on them stayed free (a wall would trap it)"
    return None


FOG_HINT = "Tip: brush REVEAL FOG / COVER WITH FOG paints cells"
_FOG_ARGS = {
    "fog_on": ({"on": True}, "UPDATING FOG"),
    "fog_off": ({"on": False}, "UPDATING FOG"),
    "reveal_all": ({"everything": True}, "REVEALING MAP"),
    "cover_all": ({"everything": False}, "COVERING MAP"),
}


def fog_menu(session):
    """The FOG menu: switch it, reveal / cover the whole map (each key → ``fog_args``)."""
    fog_on = bool(((session or {}).get("fog") or {}).get("on"))
    return [
        {"key": "fog_off", "label": "Turn fog OFF", "busy": "UPDATING FOG"} if fog_on else
        {"key": "fog_on", "label": "Turn fog ON (players only see revealed cells)", "busy": "UPDATING FOG"},
        {"key": "reveal_all", "label": "Reveal the whole map", "busy": "REVEALING MAP"},
        {"key": "cover_all", "label": "Cover the whole map", "busy": "COVERING MAP"},
    ]


def fog_args(key):
    """The ``BattleService.set_fog`` keywords of a fog menu key."""
    if key not in _FOG_ARGS:
        raise ValueError("Unknown fog action.")
    return dict(_FOG_ARGS[key][0])


# --- conditions -------------------------------------------------------------------

PIN_MENU_ROUNDS = 2                   # a preset added from the pin menu lasts 2 rounds


def condition_presets(system_key=None):
    """The preset condition names of the game system (D&D 5e has its own)."""
    if system_key != "dnd5e":
        return list(CONDITION_PRESETS)
    try:
        from .systems.dnd5e.combat import CONDITIONS
    except ImportError:
        from systems.dnd5e.combat import CONDITIONS
    return list(CONDITIONS)


def condition_choices(system_key=None, custom_types=()):
    """Presets (minus the names the GM gave rules to: listed once, with its rules), then
    the GM's own types. rounds: 2 for a preset, the type's ``turnos`` (None = ∞) else."""
    custom_types = list(custom_types or ())
    own = {item["name"] for item in custom_types}
    out = [{"name": name, "rounds": PIN_MENU_ROUNDS, "summary": "", "tip": "", "custom": False}
           for name in condition_presets(system_key) if name not in own]
    for item in custom_types:
        config = item.get("config") or {}
        out.append({"name": item["name"], "rounds": config.get("turnos"), "summary": item.get("summary") or "",
                    "tip": config.get("descricao") or item.get("summary") or "", "custom": True})
    return out


def save_message(name, passed):
    """The status bar after a condition save."""
    return f"SAVE vs {name} // {'PASSED — it ended' if passed else 'FAILED'}"


# --- the GM pin menu --------------------------------------------------------------

def _item(key, label, args=None, enabled=True, busy="", **extra):
    entry = {"key": key, "label": label, "args": dict(args or {}), "enabled": bool(enabled), "busy": busy}
    entry.update(extra)
    return entry


def _separator():
    return _item(None, "", enabled=False, separator=True)


def move_together(state, mover, other=None):
    """10.22 FOLLOW / CARRY / DROP entries done by ``mover`` (towards ``other``, the pin
    clicked; None: only mover's own). Players get these for their own pin too."""
    if mover is None:
        return []
    pins = _pins_by_id(state)
    name, items = mover["name"], []
    if mover.get("carrying"):
        load = pins.get(mover["carrying"]["pin"])
        items.append(_item("drop", f"⬇ {name}: put {load['name'] if load else 'them'} down",
                           {"pin_id": mover["id"]}, busy="DROPPING"))
    if mover.get("carried_by"):
        items.append(_item("drop", f"⬇ {name}: get down", {"pin_id": mover["id"]}, busy="GETTING DOWN"))
    if mover.get("following"):
        leader = pins.get(mover["following"])
        items.append(_item("set_follow", f"✋ {name}: stop following {leader['name'] if leader else ''}".rstrip(),
                           {"pin_id": mover["id"], "leader_id": None}, busy="STOP FOLLOWING"))
    if other is None or other["id"] == mover["id"]:
        return items
    items.append(_item("set_follow", f"👣 {name} follows {other['name']}",
                       {"pin_id": mover["id"], "leader_id": other["id"]}, busy="FOLLOWING"))
    if not mover.get("carrying") and not mover.get("carried_by") and not other.get("carried_by") \
            and not other.get("carrying"):
        items.append(_item(None, f"🫂 {name} carries {other['name']}",
                           tip="Stand next to them. The carrier walks fewer blocks (less with more VIGOR)",
                           items=[
                               _item("carry", "on the back (piggyback: hands free)",
                                     {"pin_id": mover["id"], "target_id": other["id"], "mode": "COSTAS"},
                                     busy="CARRYING"),
                               _item("carry", "in the arms (princess: in front, no weapon / punch)",
                                     {"pin_id": mover["id"], "target_id": other["id"], "mode": "COLO"},
                                     busy="CARRYING"),
                           ]))
    return items


def pin_menu(state, pin_id, cell=None, selected_id=None, system_key=None):
    """The GM's right-click menu on the board: a door toggle at ``cell``; for a pin its
    card line, Details / edit, quick HP, Add condition, Hide / Reveal, Follow / carry
    (``selected_id``: the pin selected before) and Delete; "Add pin..." on an empty cell.
    Entries: {key, label, args, enabled, busy[, items, separator, tip]}; ``key`` names the
    BattleService call ``run_menu_action`` makes ("details" / "add_pin": the client's own
    window; None: a label or a submenu)."""
    state = state or {}
    pins = _pins_by_id(state)
    pin = pins.get(pin_id) if pin_id is not None else None
    session = state.get("session") or {}
    session_id = session.get("id")
    items = []
    door = (session.get("tiles") or {}).get(f"{cell[0]},{cell[1]}") if cell else None
    if door in ("DOOR", "DOOR_OPEN") and session_id is not None:
        items.append(_item("toggle_door", "🚪 Open door" if door == "DOOR" else "🚪 Close door",
                           {"session_id": session_id, "x": int(cell[0]), "y": int(cell[1])}, busy="DOOR"))
        items.append(_separator())
    if not pin:
        items.append(_item("add_pin", "Add pin..."))
        return items
    items.append(_item(None, f"{pin['name']} // {pin['state']}", enabled=False))
    items.append(_separator())
    items.append(_item("details", "📌 Details / edit…", {"pin_id": pin["id"]}))
    for label, delta in (("Damage 1", -1), ("Damage 5", -5), ("Heal 1", 1), ("Heal 5", 5)):
        items.append(_item("adjust_hp", label, {"pin_id": pin["id"], "delta": delta}, busy="UPDATING HP"))
    items.append(_item("update_pin", "Defeat (0 HP)", {"pin_id": pin["id"], "hp": 0}, busy="UPDATING HP"))
    items.append(_item("update_pin", "Full heal", {"pin_id": pin["id"], "hp": pin["max_hp"]}, busy="UPDATING HP"))
    conditions = []
    choices = condition_choices(system_key, state.get("condition_types") or [])
    presets = [choice for choice in choices if not choice["custom"]]
    custom = [choice for choice in choices if choice["custom"]]
    for choice in presets:
        conditions.append(_item("add_condition", choice["name"],
                                {"pin_id": pin["id"], "name": choice["name"], "rounds": choice["rounds"]},
                                busy="ADDING CONDITION"))
    if custom:
        conditions.append(_separator())
        for choice in custom:
            conditions.append(_item("add_condition", f"{choice['name']}  //  {choice['summary']}",
                                    {"pin_id": pin["id"], "name": choice["name"], "rounds": choice["rounds"]},
                                    busy="ADDING CONDITION", tip=choice["tip"]))
    items.append(_item(None, "Add condition", items=conditions))
    items.append(_item("update_pin", "Reveal to players" if pin.get("hidden") else "Hide from players",
                       {"pin_id": pin["id"], "hidden": not pin.get("hidden")}, busy="UPDATING PIN"))
    together = []
    selected = pins.get(selected_id) if selected_id not in (None, pin["id"]) else None
    together.extend(move_together(state, pin, None))
    if selected is not None:
        together.append(_separator())
        together.extend(move_together(state, selected, pin))
    others = [other for other in state.get("pins") or [] if other["id"] != pin["id"]]
    if others:
        together.append(_item(None, f"{pin['name']} follows…", items=[
            _item("set_follow", other["name"], {"pin_id": pin["id"], "leader_id": other["id"]}, busy="FOLLOWING")
            for other in others]))
    if not together:
        together.append(_item(None, "(select another pin first, then right-click this one)", enabled=False))
    items.append(_item(None, "👣 Follow / carry", items=together))
    items.append(_separator())
    items.append(_item("delete_pin", "Delete pin...", {"pin_id": pin["id"]}, busy="DELETING PIN"))
    return items


# key → (BattleService method, the args it takes before actor_id, keyword args it may take)
MENU_ACTIONS = {
    "toggle_door": ("toggle_door", ("session_id", "x", "y"), ()),
    "adjust_hp": ("adjust_hp", ("pin_id", "delta"), ()),
    "update_pin": ("update_pin", ("pin_id",), ("hp", "hidden")),
    "add_condition": ("add_condition", ("pin_id", "name", "rounds"), ()),
    "drop": ("drop", ("pin_id",), ()),
    "set_follow": ("set_follow", ("pin_id", "leader_id"), ()),
    "carry": ("carry", ("pin_id", "target_id", "mode"), ()),
    "delete_pin": ("delete_pin", ("pin_id",), ()),
}


def require_gm(battle, actor):
    """BattleService's own GM check (PermissionError "Only the GM can change battle sessions.")."""
    with battle.db.connect() as con:
        battle._admin(con, actor)


def run_menu_action(battle, actor, key, args):
    """Do one pin menu entry, GM only (drop / set_follow / carry also let a player steer
    their own pin: this menu is the GM's, so the GM check comes first, before the key is
    looked at). ``key`` must be one of MENU_ACTIONS (anything else is a ValueError); only
    the args that call takes are passed on."""
    require_gm(battle, actor)
    if key not in MENU_ACTIONS:
        raise ValueError("Unknown menu action.")
    method, needed, optional = MENU_ACTIONS[key]
    args = dict(args or {})
    missing = [name for name in needed if name not in args]
    if missing:
        raise ValueError(f"Missing: {', '.join(missing)}.")
    call = getattr(battle, method)
    positional = [args[name] for name in needed]
    keywords = {name: args[name] for name in optional if name in args}
    if optional and not keywords:
        raise ValueError("Nothing to change.")
    return call(*positional, actor, **keywords)      # (update_pin(pin_id, actor_id, **changes) too)


# --- the pin editor ---------------------------------------------------------------

PIN_FIELDS = ("hp", "max_hp", "preset_initiative", "move_speed", "hidden", "sheet_id")


def pin_editor_base(pin):
    """The pin editor's fields as filled from a pin of ``session_state``."""
    return {
        "id": pin["id"], "hp": int(pin.get("hp", 0)), "max_hp": int(pin.get("max_hp", 1)),
        "preset_initiative": int(pin.get("preset_initiative") or 0),
        "move_speed": int(pin.get("move_speed") if pin.get("move_speed") is not None else 5),
        "hidden": bool(pin.get("hidden")), "sheet_id": pin.get("sheet_id"),
    }


def pin_changes(pin, base, edited):
    """(changes for ``update_pin``, new move speed or None): only the fields that differ from
    ``base`` (saving "hidden" must not write back an HP shown before damage arrived);
    preset 0 (ROLL d20) → None; a newly linked ficha drops ``hp`` (the ficha's VIDA wins)."""
    pin, base, edited = pin or {}, base or {}, dict(edited or {})
    speed = edited.pop("move_speed", None)
    changes = {key: value for key, value in edited.items() if key not in base or base[key] != value}
    if "preset_initiative" in changes:
        changes["preset_initiative"] = changes["preset_initiative"] or None
    if changes.get("sheet_id") and changes["sheet_id"] != pin.get("sheet_id"):
        changes.pop("hp", None)
    old_speed = int(base.get("move_speed", pin.get("move_speed") if pin.get("move_speed") is not None else 5))
    return changes, (speed if speed is not None and int(speed) != old_speed else None)


def _sent_pin_fields(sent):
    unknown = set(sent) - set(PIN_FIELDS)
    if unknown:
        raise ValueError(f"Unknown pin fields: {', '.join(sorted(unknown))}")
    out = {}
    for key, value in sent.items():
        if key == "hidden":
            out[key] = bool(value)
        elif key == "sheet_id":
            out[key] = int(value) if value not in (None, "", 0) else None
        else:
            try:
                out[key] = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a number.") from None
    return out


def save_pin(battle, pin_id, actor, sent):
    """The pin editor's SAVE with the fields ``sent`` (a field not sent keeps its stored
    value): the base is the pin as stored now, read in this call. Returns the changes made."""
    with battle.db.connect() as con:
        battle._admin(con, actor)                     # (the GM check first, before the fields are read)
        sent = _sent_pin_fields(dict(sent or {}))
        try:
            session_id = battle._pin(con, pin_id)["session_id"]
        except ValueError:
            raise ValueError(PIN_GONE) from None
    pin = _pins_by_id(battle.session_state(session_id, actor)).get(int(pin_id))
    if pin is None:
        raise ValueError(PIN_GONE)
    changes, speed = pin_changes(pin, pin_editor_base(pin), sent)
    if changes:
        battle.update_pin(pin_id, actor, **changes)
    if speed is not None:
        battle.set_move_speed(pin_id, speed, actor)
    return {"changes": changes, "move_speed": speed}


# --- add pin ----------------------------------------------------------------------

PIN_KINDS_SHOWN = ("ENEMY", "PLAYER", "ALLY")
_KIND_ENABLES = {
    # which fields each kind enables (copies also need "no ficha"; max HP needs "no ficha")
    "ENEMY": {"preset": True, "player": False, "copies": True},
    "PLAYER": {"preset": False, "player": True, "copies": False},
    "ALLY": {"preset": False, "player": False, "copies": True},
}


def _row(row):
    if row is None:
        return {}
    return row if isinstance(row, dict) else dict(row)


def add_pin_form(users=(), sheets=()):
    """The Add pin dialog: kinds, the active players, the fichas (owner, VIDA and the
    owner's account: picking one makes the pin PLAYER for that account), ranges, labels."""
    players, by_discord = [], {}
    for user in users or ():
        user = _row(user)
        if user.get("active", True):
            players.append({"id": int(user["id"]), "name": str(user.get("display_name") or user.get("username"))})
            if user.get("discord_id"):
                by_discord[str(user["discord_id"])] = int(user["id"])
    fichas = []
    for row in sheets or ():
        row = _row(row)
        data = row.get("data") or {}
        owner = f"  //  {row.get('owner_name')}" if row.get("owner_name") else ""
        fichas.append({"id": int(row["id"]), "name": row["name"], "owner_name": row.get("owner_name"),
                       "label": f"{row['name']}{owner}", "vida": int(data.get("vida") or 10),
                       "owner_user_id": by_discord.get(str(row.get("owner_discord_id") or ""))})
    return {
        "kinds": list(PIN_KINDS_SHOWN), "default_kind": "ENEMY",
        "users": players, "sheets": fichas,
        "max_hp": {"min": 1, "max": 9999, "default": 10},
        "preset": {"min": 0, "max": 99, "default": 0, "zero_text": "ROLL d20"},
        "copies": {"min": 1, "max": 12, "default": 1,
                   "tip": "Add several copies at once, numbered (Thug 1, Thug 2...)"},
        "enables": {kind: dict(value) for kind, value in _KIND_ENABLES.items()},
        "ficha_rule": {"sets_max_hp": True, "disables_max_hp": True, "disables_copies": True,
                       "fills_empty_name": True, "owner_makes_player": True},
        "labels": {"kind": "Type", "sheet": "Ficha", "name": "Name", "player": "Player account",
                   "max_hp": "Max HP", "preset": "Enemy turn value", "copies": "How many",
                   "hidden": "Hidden from players (reveal later)", "no_player": "(not linked)",
                   "no_sheet": "(no ficha)", "sheet_tip": "Discord ficha: HP = the ficha's VIDA, shared with !stats"},
    }


def add_pin_values(form_values):
    """The add_pin keywords + names of the Add pin dialog's OK (``add_pins`` adds them)."""
    values = dict(form_values or {})
    kind = str(values.get("kind") or "ENEMY").upper()
    if kind not in PIN_KINDS_SHOWN:
        raise ValueError("Pin type must be PLAYER, ALLY or ENEMY.")
    base = str(values.get("name") or "").strip() or kind.title()
    sheet_id = values.get("sheet_id")
    sheet_id = int(sheet_id) if sheet_id not in (None, "", 0) else None
    try:
        count = int(values.get("copies") or 1)
        max_hp = int(values.get("max_hp") or 10)
        preset = int(values.get("preset_initiative") or 0)
    except (TypeError, ValueError):
        raise ValueError("Max HP, enemy turn value and how many must be numbers.") from None
    count = max(1, min(12, count))
    copies = count if kind != "PLAYER" and sheet_id is None else 1
    user_id = values.get("user_id") if kind == "PLAYER" else None
    keywords = dict(
        max_hp=max(1, min(9999, max_hp)),
        user_id=int(user_id) if user_id not in (None, "", 0) else None,
        preset_initiative=(max(0, min(99, preset)) or None) if kind == "ENEMY" else None,
        hidden=bool(values.get("hidden")), sheet_id=sheet_id,
    )
    names = [base] if copies == 1 else [f"{base} {number}" for number in range(1, copies + 1)]
    return kind, names, keywords


def add_pins(battle, session_id, actor, form_values):
    """The Add pin dialog's OK: one pin, or numbered copies (not a PLAYER, not with a ficha)."""
    kind, names, keywords = add_pin_values(form_values)
    return [battle.add_pin(session_id, kind, name, actor, **keywords) for name in names]


# --- REQUESTS & REACTIONS ---------------------------------------------------------

def _seg(text, style=None):
    return (str(text), style)


def reaction_parts(reaction, target_name):
    """The reaction line of a hit request row as [(text, style)] (None: no line)."""
    reaction = reaction or {}
    if not reaction.get("acerto"):
        return None
    state = reaction.get("estado")
    if state == "AGUARDANDO" and reaction.get("quem") == "JOGADOR":
        return [_seg(f"⏳ waiting for {target_name}'s reaction", "yellow")]
    if state == "AGUARDANDO":
        return [_seg(f"⚔ you react for {target_name}: pick it below, then ACCEPT", "yellow")]
    if state == "FEITA":
        return [_seg(str(reaction.get("texto") or ""), "green")]
    if state == "SEM" and reaction.get("motivo"):
        return [_seg(f"no reaction: {reaction['motivo']}", "grey")]
    return None


def _request_parts(request, pin_names):
    """The lines of one request row, each a list of (text, style) -- style None, "b", "i",
    "yellow", "purple", "orange", "green" or "grey" (the PC's colours)."""
    details = ", ".join(str(item) for item in request.get("details") or [])
    kind = request.get("kind") or "DAMAGE"
    payload = request.get("payload") or {}
    if kind == "MOVE":
        return [[_seg(request["pin_name"], "b"), _seg(" — "), _seg("OUT OF TURN", "yellow")],
                [_seg(f"wants to move to {int(payload.get('x', 0))},{int(payload.get('y', 0))}")]]
    if kind == "PERK":
        note = str(payload.get("note") or "")
        lines = [[_seg(request["pin_name"], "b"), _seg(" — "), _seg("✨ PERK", "purple")],
                 [_seg("wants to use "), _seg(request["label"], "b"), _seg(f": {payload.get('effect') or ''}")]]
        if note:
            lines.append([_seg(f"“{note}”", "i")])
        return lines
    names = [pin_names.get(int(pid), "?") for pid in payload.get("targets") or []]
    who = ", ".join(names) if kind == "ACTION" else request["target_name"]
    hit = (payload.get("reacao") or {}).get("acerto") or payload.get("acerto") or {}
    waits = bool(payload.get("rolagem")) and not payload.get("dano_rolado")
    first = [_seg(request["pin_name"], "b"), _seg(" → "), _seg(who or "—", "b")]
    if kind == "ACTION":
        first += [_seg("  "), _seg("OUT OF TURN", "yellow")]
    if kind == "ATTACK":
        first += [_seg("  "), _seg("YOUR ATTACK", "orange")]
    lines = [first]
    if hit:
        lines.append([_seg("🎯 ACERTO "), _seg(int(hit.get("total") or 0), "b"), _seg(f" ({hit.get('expr') or ''})")])
    damage = [_seg(f"💥 {request['label']} ({request['expr']}): ")]
    if waits and kind == "ACTION":
        damage.append(_seg("rolled when you accept", "i"))
    elif waits:
        damage.append(_seg("rolled after the reaction", "i"))
    else:
        damage += [_seg(f"{details} → "), _seg(request["total"], "b")]
    lines.append(damage)
    if kind == "ACTION" and payload.get("cells"):
        lines.append([_seg(f"also leaves an effect on {len(payload['cells'])} tile(s)")])
    reaction = reaction_parts(payload.get("reacao"), request["target_name"])
    if reaction is not None:
        lines.append(reaction)
    return lines


PERK_TIPS = {"neu_instintiva": "ESQUIVA / BLOQUEIO works without rolling (1x per battle)"}
PERK_TIP = "+3 on this reaction (1x per battle)"
STEEL = "bsh_resistencia"
PICKER_OPTIONS = (("NENHUMA", "none"), ("ESQUIVA", "💨 ESQUIVA"), ("BLOQUEIO", "🛡 BLOQUEIO"),
                  ("CONTRA", "🔁 CONTRA-ATAQUE"))


def reaction_picker(request, state):
    """The GM's REACTION picker for a hit on an NPC / ally the GM answers for (+ its strike
    back): options, the dice it strikes back with, whether it takes a typed amount, the
    reaction perks it may tick and for which option each tick is enabled."""
    target = _pins_by_id(state).get(request.get("target_pin_id")) or {}
    perks = list(request.get("reaction_perks") or [])
    steel = next((perk for perk in perks if perk["key"] == STEEL), None)
    ticks = [{"key": perk["key"], "name": perk["name"],
              "label": ("⚡ " if perk["key"] == "neu_instintiva" else "🧮 ") + perk["name"],
              "tip": PERK_TIPS.get(perk["key"], PERK_TIP)}
             for perk in perks if perk["key"] != STEEL]
    options = [{"key": key, "label": label} for key, label in PICKER_OPTIONS]
    if steel:
        options.append({"key": "PELE", "label": f"🛡 {steel['name'].upper()} (½ damage, no roll)"})
    dice = list(target.get("custom_dice") or [])
    every = [tick["key"] for tick in ticks]
    return {
        "options": options, "dice": dice, "takes_amount": not dice and not target.get("sheet_id"),
        "shows_amount": not target.get("sheet_id"),
        "perks": ticks,
        "perk_enabled": {"NENHUMA": [], "ESQUIVA": list(every), "BLOQUEIO": list(every),
                         "CONTRA": [key for key in every if key != "neu_instintiva"], "PELE": []},
        "dice_tip": "The attack it strikes back with",
        "amount_tip": "Damage of its strike back (it has no ficha)", "amount_suffix": " back",
    }


def picker_values(picker, choice, dice=None, amount=None, perks=()):
    """The ``resolve_damage_request`` keywords of the GM's pick (the PC picker's values())."""
    if choice in (None, "", "NENHUMA"):
        return {}
    if choice not in {option["key"] for option in picker["options"]}:
        raise ValueError("Pick a reaction from the list.")
    if choice == "PELE":
        return {"reaction": "BLOQUEIO", "perks": [STEEL]}
    out = {"reaction": choice}
    enabled = set(picker["perk_enabled"].get(choice) or ())
    wanted = set(perks or ())
    used = [tick["key"] for tick in picker["perks"] if tick["key"] in wanted and tick["key"] in enabled]
    if used:
        out["perks"] = used
    if choice == "CONTRA":
        if picker["dice"]:
            if dice in (None, ""):
                dice = picker["dice"][0]
            if dice not in picker["dice"]:
                raise ValueError("Pick one of its attacks to strike back with.")
            out["counter_key"] = dice
        elif picker["takes_amount"]:
            try:
                out["counter_amount"] = max(0, min(9999, int(amount or 0)))
            except (TypeError, ValueError):
                raise ValueError("The strike back must be a number.") from None
    return out


def request_rows(state):
    """One row per pending request (the GM's state only): its lines (plain text, and as
    styled ``parts``), the amount box (default, editable), ACCEPT / DENY labels and the
    reaction picker. ``bulk`` (on every row): ACCEPT ALL / DENY ALL are offered (``bulk_labels``)."""
    state = state or {}
    requests = list(state.get("requests") or []) if state.get("admin") else []
    pin_names = {int(pin["id"]): pin["name"] for pin in state.get("pins") or []}
    rows = []
    for request in requests:
        kind = request.get("kind") or "DAMAGE"
        payload = request.get("payload") or {}
        reaction = payload.get("reacao") or {}
        parts = _request_parts(request, pin_names)
        gm_reacts = reaction.get("estado") == "AGUARDANDO" and reaction.get("quem") == "MESTRE"
        rows.append({
            "id": request["id"], "kind": kind,
            "lines": ["".join(text for text, _style in line) for line in parts], "parts": parts,
            "amount": int(reaction["dano"]) if reaction.get("estado") == "FEITA" else int(request.get("total") or 0),
            "amount_editable": kind not in ("MOVE", "PERK")
            and not (payload.get("rolagem") and not payload.get("dano_rolado")),
            "accept_label": "ACCEPT (no reaction)" if (reaction.get("estado") == "AGUARDANDO"
                                                        and reaction.get("quem") == "JOGADOR") else "ACCEPT",
            "deny_label": "CANCEL" if kind == "ATTACK" else "DENY",
            "picker": reaction_picker(request, state) if gm_reacts else None,
        })
    for row in rows:
        row["bulk"] = len(rows) > 1
    return rows


def bulk_labels(count):
    """(ACCEPT ALL, DENY ALL) button labels for ``count`` rows."""
    return f"ACCEPT ALL ({count})", "DENY ALL"


def request_gone(error):
    """Is this ``resolve_damage_request`` refusal "that request is gone / already answered"?"""
    text = str(error)
    return "already answered" in text or "no longer exists" in text


def resolve_all(battle, actor, ids, accept, amounts=None):
    """ACCEPT ALL / DENY ALL, each with its own row's amount (None: the roll); ones
    answered elsewhere meanwhile are skipped. Any other refusal (a bad amount...) is raised:
    the ones before it stay done."""
    amounts = amounts or {}
    done, skipped = [], []
    for request_id in ids:
        try:
            battle.resolve_damage_request(request_id, accept, actor, amount=amounts.get(request_id))
        except ValueError as exc:
            if not request_gone(exc):
                raise
            skipped.append(request_id)
            continue
        done.append(request_id)
    return {"done": done, "skipped": skipped}


# --- NPC attacks ------------------------------------------------------------------

NPC_ATTACKS_EMPTY = "No attacks yet: + NEW ATTACK (e.g. Garra, ACERTO 1d20+3, DANO 2d6)."
NPC_CATEGORY_LABELS = (("fisico", "FÍSICO"), ("arma", "ARMA"), ("poder", "PODER"))


def npc_attack_rows(pin, live):
    """The COMMAND box's saved attacks of a pin (no ficha): text, tooltip, shape."""
    rows = []
    labels = dict(NPC_CATEGORY_LABELS)
    for index, attack in enumerate((pin or {}).get("npc_attacks") or []):
        shape = attack.get("ataque")
        shape_text = attack_text(shape) if shape else None
        rows.append({
            "index": index, "name": attack["nome"],
            "text": f"{attack['nome']}{'  ⌖' if shape else ''}   🎯 {attack['acerto']} → 💥 {attack['dano']}",
            "tip": labels.get(attack.get("categoria"), "FÍSICO") + " · "
            + (shape_text if shape else "single target: click someone"),
            "shape_text": shape_text, "enabled": bool(live),
        })
    return rows


def duplicate_name(name):
    """Duplicate: "<name> (2)" (the name cut to fit 30)."""
    return (name or "Ataque")[:26] + " (2)"


def npc_attack_form():
    """The attack editor's fields."""
    return {
        "name": {"label": "NAME", "max": 30, "placeholder": "Garra, Tiro, Bola de fogo..."},
        "acerto": {"label": "ACERTO", "placeholder": "1d20+3 (blank = 1d20)", "tip": "To hit: the target reacts against it"},
        "dano": {"label": "DANO", "placeholder": "2d6+1 (negative heals)"},
        "categoria": {"label": "TYPE", "default": "fisico",
                      "choices": [{"key": key, "label": label} for key, label in NPC_CATEGORY_LABELS],
                      "tip": "Which RESISTÊNCIA / research applies against it"},
        "ataque": {"label": "SHAPE", "single": "single target (click someone) — change…"},
        "condicao": {"label": "ON HIT", "placeholder": "ENVENENADO 2 (blank = none)",
                     "tip": "ON HIT: the condition it leaves on whoever it hits, and for how many rounds. "
                            "Its origin is this pin."},
        "max_attacks": MAX_NPC_ATTACKS,
    }


def npc_attack_entry(name, acerto, dano, categoria, shape=None, on_hit=""):
    """The editor's SAVE as a stored attack entry."""
    entry = {"nome": name, "acerto": acerto, "dano": dano, "categoria": categoria}
    if shape:
        entry["ataque"] = shape
    if str(on_hit or "").strip():
        entry["condicao"] = on_hit
    return entry


def npc_attack_message(result):
    """The status bar after an NPC attack."""
    what = f"⚔ {result['label']}"
    if result.get("acerto") is not None:
        what += f": ACERTO {result['acerto']}"
    if result.get("total") is not None:
        what += f", {result['total']} damage"
    if result.get("targets"):
        what += " → " + ", ".join(result["targets"])
    if result.get("waiting"):
        what += (" // waiting for the reaction (an ally's: pick it in REQUESTS & REACTIONS), then the damage "
                 "is rolled")
    return what


# --- condition and terrain types --------------------------------------------------

CONDITION_EFFECT_CHOICES = (("NENHUM", "Nothing (just a marker)"), ("DANO", "Damage each turn"),
                            ("CURA", "Healing each turn"))
CONDITION_MODE_CHOICES = (("quantitativo", "quantitativo (sum the dice)"), ("qualitativo", "qualitativo (best die)"))


def condition_type_form():
    """The Conditions editor's fields (in order). ``enabled_by``: the field is on only
    while that one is (efeito ≠ NENHUM / the save box ticked)."""
    save_dice = [{"key": key, "label": f"{ATTRIBUTE_LABELS[key]} (ficha)"} for key in ATTRIBUTES]
    save_dice.append({"key": "1d20", "label": "1d20"})
    return {"title": "Conditions", "fields": [
        {"key": "name", "type": "text", "label": "Name", "max": 24, "placeholder": "SANGRANDO"},
        {"key": "efeito", "type": "choice", "label": "Each turn", "default": "NENHUM",
         "choices": [{"key": key, "label": label} for key, label in CONDITION_EFFECT_CHOICES]},
        {"key": "fixo", "type": "int", "label": "Fixed amount", "min": 0, "max": 999, "default": 0,
         "enabled_by": "efeito"},
        {"key": "dados", "type": "text", "label": "Dice", "placeholder": "1d4  (empty = no dice)",
         "enabled_by": "efeito"},
        {"key": "modo", "type": "choice", "label": "Dice mode", "default": "quantitativo",
         "choices": [{"key": key, "label": label} for key, label in CONDITION_MODE_CHOICES],
         "enabled_by": "efeito"},
        {"key": "turnos", "type": "int", "label": "Lasts", "min": 0, "max": 99, "default": 0,
         "zero_text": "∞  until saved / removed", "suffix": " turns", "tip": "Counts the affected pin's own turns"},
        {"key": "save_on", "type": "bool", "label": "Save", "text": "Can be shaken off with a save", "default": False},
        {"key": "save_dados", "type": "choice", "label": "Save roll", "editable": True, "default": ATTRIBUTES[0],
         "choices": save_dice, "tip": "An attribute uses the pin's ficha dice; or type dice like 1d20+2",
         "enabled_by": "save_on"},
        {"key": "save_cd", "type": "int", "label": "Save needs", "min": 1, "max": 999, "default": 12,
         "prefix": "≥ ", "enabled_by": "save_on"},
        {"key": "save_auto", "type": "bool", "label": "", "text": "Roll it by itself at the end of each of its turns",
         "tip": "Off: the player presses SAVE on their turn (once per round)", "default": False,
         "enabled_by": "save_on"},
        {"key": "descricao", "type": "text", "label": "Notes", "max": 200},
    ]}


def condition_config(values):
    """The editor's fields → the condition config ``save_condition_type`` takes."""
    values = dict(values or {})
    save = None
    if values.get("save_on"):
        save = {"dados": str(values.get("save_dados") or "").strip() or "1d20",
                "cd": int(values.get("save_cd") or 12), "auto": bool(values.get("save_auto"))}
    return {"efeito": values.get("efeito") or "NENHUM", "fixo": int(values.get("fixo") or 0),
            "dados": str(values.get("dados") or "").strip(), "modo": values.get("modo") or "quantitativo",
            "turnos": int(values.get("turnos") or 0) or None, "save": save,
            "descricao": str(values.get("descricao") or "").strip()}


def condition_values(item=None):
    """A condition type (or None: a new one) → the editor's fields."""
    item = item or {"id": None, "name": "", "config": clean_condition_config({})}
    config = item["config"]
    save = config.get("save")
    return {"name": item["name"], "efeito": config["efeito"], "fixo": int(config["fixo"]),
            "dados": config["dados"], "modo": config["modo"], "turnos": int(config["turnos"] or 0),
            "save_on": bool(save), "save_dados": save["dados"] if save else None,
            "save_cd": int(save["cd"]) if save else None, "save_auto": bool(save.get("auto")) if save else False,
            "descricao": config.get("descricao") or ""}


def terrain_type_form():
    """The TERRAIN TYPES dialog: a name and a colour each."""
    return {
        "title": "TERRAIN TYPES",
        "intro": "Your own difficult terrains. Each one is painted with its colour and costs 2 blocks per "
                 "step, like WATER (Adaptação Orgânica walks them for 1).",
        "name": {"max": 20, "placeholder": "Name (e.g. LAMA)"},
        "color": {"default": "#6b8e23", "title": "Terrain colour"},
        "tips": {"new": "Start a new terrain (nothing selected)",
                 "save": "Saves the selected terrain, or adds a new one when none is selected",
                 "delete": "Deletes the selected terrain: the tiles painted with it become floor"},
    }
