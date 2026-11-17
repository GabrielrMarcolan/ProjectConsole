"""Character sheets (fichas) shared with the Discord bot.

The sheet format and the rules are exactly the bot's (discord-bot/main.py):

* VIDA = 10 + 10 x VIGOR, FORÇA DE VONTADE = 10 + 10 x MENTE.
* Attribute dice are (attribute + 1)d20. "qualitativo" keeps the best die,
  "quantitativo" adds them all. Custom dice default to quantitativo.
* Poderes (emissor / intensificador / manipulador / acumulador) may not add
  up to more than NÚCLEO.
* Equipment slots: cabeca, torso, pernas, botas, luvas, arma, plus up to two
  apetrechos.

Sheets live in the LSH database (``character_sheets``). ``data_json`` holds
the very same dictionary the bot keeps in fichas.json, so the bot can read
and write them through ``discord-bot/lsh_bridge.py`` and both sides stay in
sync. Players see and edit only the sheets whose Discord owner id matches
their own linked Discord id; the GM sees all of them.
"""
from __future__ import annotations

import copy
import json
import random
import re
from datetime import datetime, timezone

try:
    from .database import is_admin_role
    from .targeting import ability_text, clean_ability
except ImportError:
    from database import is_admin_role
    from targeting import ability_text, clean_ability


ATTRIBUTES = ("vigor", "tecnica", "mente", "nucleo")
ATTRIBUTE_LABELS = {"vigor": "VIGOR", "tecnica": "TÉCNICA", "mente": "MENTE", "nucleo": "NÚCLEO"}
POWERS = ("emissor", "intensificador", "manipulador", "acumulador")
EQUIPMENT_SLOTS = ("cabeca", "torso", "pernas", "botas", "luvas", "arma")
SLOT_LABELS = {
    "cabeca": "Cabeça", "torso": "Torso", "pernas": "Pernas", "botas": "Botas",
    "luvas": "Luvas", "arma": "Arma", "apetrechos": "Apetrechos",
}
MAX_APETRECHOS = 2
MODES = ("qualitativo", "quantitativo")
DEFAULT_MOVEMENT = 5      # blocos por turno na batalha
MAX_MOVEMENT = 30
MAX_ATTACK_RANGE = 40
NAME_PATTERN = re.compile(r"^[^\s]{1,40}$")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def calcular_stats(vigor, mente):
    """(vida, vontade) exactly as the bot computes them."""
    return 10 + (10 * int(vigor)), 10 + (10 * int(mente))


def criar_ficha_json(vigor, tecnica, mente, nucleo, dono_id):
    vida, vontade = calcular_stats(vigor, mente)
    return {
        "dono": dono_id,
        "principal": False,
        "atributos": {"vigor": int(vigor), "tecnica": int(tecnica), "mente": int(mente), "nucleo": int(nucleo)},
        "vida": vida,
        "vida_atual": vida,
        "forca_vontade": vontade,
        "forca_vontade_atual": vontade,
        "equipamentos": {
            "cabeca": None, "torso": None, "pernas": None, "botas": None,
            "luvas": None, "apetrechos": [], "arma": None,
        },
        "poderes": {power: 0 for power in POWERS},
        "dados": {
            **{attr: {"expr": f"{int(value) + 1}d20", "mod": 0, "modo": "qualitativo"}
               for attr, value in zip(ATTRIBUTES, (vigor, tecnica, mente, nucleo))},
            "custom": {},
        },
        "movimento": DEFAULT_MOVEMENT,
        "extras": {},
    }


def clean_attack(spec):
    """Optional attack of a custom die (a weapon, a power): an ability for
    the targeting engine (``targeting.py``): it starts at the attacker's pin
    and is aimed on the map. Old specs (straight / curving range, circle and
    cone shapes) are converted. None / empty -> not an attack."""
    return clean_ability(spec)


MAX_FV_COST_TEXT = 20


def clean_fv_cost(value):
    """Optional FORÇA DE VONTADE cost of a custom die: a whole number ('3')
    or dice ('1d4', '2d3+1'). '' / 0 / None -> '' (free). Raises ValueError."""
    text = str(value if value is not None else "").strip().lower().replace(" ", "")
    if text in ("", "0", "-", "—"):
        return ""
    if len(text) > MAX_FV_COST_TEXT:
        raise ValueError("FV cost is too long: write a number like 3 or dice like 1d4.")
    if text.isdigit():
        if int(text) > 999:
            raise ValueError("FV cost must be at most 999.")
        return str(int(text))
    if not re.fullmatch(r"(\d*d\d+|\d+)([+-](\d*d\d+|\d+))*", text):
        raise ValueError("FV cost: write a number (3) or dice (1d4, 2d3+1).")
    rolar_expr(text, "quantitativo", random.Random(0))  # validates sizes
    return text


def fv_cost_range(cost):
    """(lowest, highest) an FV cost can come out as."""
    cost = clean_fv_cost(cost)
    if not cost:
        return 0, 0
    low = high = 0
    for sign, term in re.findall(r"([+-]?)(\d*d\d+|\d+)", cost):
        factor = -1 if sign == "-" else 1
        if "d" in term:
            count, faces = term.split("d")
            count = max(1, int(count) if count else 1)
            values = (count, count * max(1, int(faces)))
        else:
            values = (int(term), int(term))
        low += factor * (values[0] if factor > 0 else values[1])
        high += factor * (values[1] if factor > 0 else values[0])
    return max(0, low), max(0, high)


def attack_text(spec):
    """'projétil · alcance 6 · para no 1º' ... ('' for none)."""
    return ability_text(spec)


def movement_of(ficha):
    try:
        value = int((ficha or {}).get("movimento", DEFAULT_MOVEMENT))
    except (TypeError, ValueError):
        value = DEFAULT_MOVEMENT
    return max(0, min(MAX_MOVEMENT, value))


def _whole(value, default=0, low=None, high=None):
    """``value`` as a whole number; anything that isn't one -> ``default``."""
    if isinstance(value, bool):
        value = default
    try:
        number = int(float(value)) if isinstance(value, (int, float, str)) else int(default)
    except (ValueError, OverflowError):
        number = int(default)
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _section(data, key):
    """``data[key]`` as a dict (a broken value becomes an empty one)."""
    if not isinstance(data.get(key), dict):
        data[key] = {}
    return data[key]


def owner_id(value):
    """A ficha's ``dono`` as the bot compares it: the Discord id as a number.
    A fichas.json with "dono": "566..." (in quotes) used to be imported as
    text, and then the bot told the owner the ficha wasn't theirs."""
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return value


def normalize_ficha(ficha):
    """Fill anything an older bot version may have left out. Never raises:
    a broken value (hand-edited fichas.json, an old format) falls back to a
    sane default, so one bad ficha can't take the battle screen or the
    FICHAS page down for everyone."""
    data = copy.deepcopy(ficha) if isinstance(ficha, dict) else {}
    attrs = _section(data, "atributos")
    for attr in ATTRIBUTES:
        attrs[attr] = _whole(attrs.get(attr), 0, 0, 999)
    vida, vontade = calcular_stats(attrs["vigor"], attrs["mente"])
    data["vida"] = _whole(data.get("vida"), vida, 0, 999999) or vida
    data["forca_vontade"] = _whole(data.get("forca_vontade"), vontade, 0, 999999) or vontade
    data["vida_atual"] = _whole(data.get("vida_atual", data["vida"]), data["vida"], 0, 999999)
    data["forca_vontade_atual"] = _whole(data.get("forca_vontade_atual", data["forca_vontade"]),
                                         data["forca_vontade"], 0, 999999)
    data["principal"] = bool(data.get("principal", False)) if isinstance(data.get("principal", False), (bool, int)) \
        else False
    data["dono"] = owner_id(data.get("dono"))
    equipment = _section(data, "equipamentos")
    for slot in EQUIPMENT_SLOTS:
        if not isinstance(equipment.get(slot), str):
            equipment[slot] = None
    if not isinstance(equipment.get("apetrechos"), list):
        equipment["apetrechos"] = []
    equipment["apetrechos"] = [str(item) for item in equipment["apetrechos"] if isinstance(item, (str, int))]
    powers = _section(data, "poderes")
    for power in POWERS:
        powers[power] = _whole(powers.get(power), 0, 0, 999)
    dice = _section(data, "dados")
    for attr in ATTRIBUTES:
        entry = _section(dice, attr)
        if not isinstance(entry.get("expr"), str):
            entry["expr"] = f"{attrs[attr] + 1}d20"
        entry.setdefault("mod", 0)
        if entry.get("modo") not in MODES:
            entry["modo"] = "qualitativo"
    custom = {}
    for name, spec in _section(dice, "custom").items():
        if isinstance(spec, (str, int)) and not isinstance(spec, bool):
            spec = {"expr": str(spec)}        # the oldest format: just the roll
        if not isinstance(spec, dict):
            continue                          # not a die at all
        spec = dict(spec)
        spec["expr"] = str(spec["expr"]) if isinstance(spec.get("expr"), (str, int)) else "1d20"
        if spec.get("modo") not in MODES:
            spec["modo"] = "quantitativo"
        if "ataque" in spec:
            try:
                usable = isinstance(spec["ataque"], dict) and clean_ability(spec["ataque"]) is not None
            except (ValueError, TypeError):
                usable = False
            if not usable:
                spec.pop("ataque")        # unreadable: a plain die, not a crash
        if "custo_fv" in spec:
            try:
                clean_fv_cost(spec["custo_fv"])
            except (ValueError, TypeError):
                spec.pop("custo_fv")
        if "custo_fv" in spec and not isinstance(spec["custo_fv"], (str, int)):
            spec.pop("custo_fv")
        custom[str(name)] = spec
    dice["custom"] = custom
    data["movimento"] = movement_of(data)
    if not isinstance(data.get("extras"), dict):
        data["extras"] = {}
    return data


DICE_EXPR_RE = re.compile(r"[+-]?(\d*d\d+|\d+)([+-](\d*d\d+|\d+))*")
DICE_TERM_RE = re.compile(r"([+-]?)(?:(\d*)d(\d+)|(\d+))")


def rolar_expr(expr, modo="quantitativo", rng=None):
    """The bot's dice parser, verbatim in behaviour: returns (details, total).

    ``NdF`` terms roll N dice of F faces (N < 1 becomes 1); plain numbers are
    flat modifiers. qualitativo keeps the best die of all the dice terms and
    adds the flat modifiers; quantitativo sums everything.
    """
    rng = rng or random
    # 'd20' = 1d20, 'D' works like 'd', and every term keeps its own sign
    # (the old parser rolled 'd20' as a flat 20, '1D8' as 9 and turned
    # '1d6-1d4' into 1d6 - 1 + 1d4).
    text = str(expr).replace(" ", "").lower()
    if not text or len(text) > 60 or not DICE_EXPR_RE.fullmatch(text):
        raise ValueError("Write the roll like 2d20, 3d6+2 or 1d4-1.")
    total, details, best = 0, [], []
    for match in DICE_TERM_RE.finditer(text):
        sign = -1 if match.group(1) == "-" else 1
        if match.group(3) is not None:
            mult = max(1, int(match.group(2) or 1))
            faces = max(1, int(match.group(3)))
            if mult > 100 or faces > 1000:
                raise ValueError("That roll is too large.")
            rolls = [rng.randint(1, faces) for _ in range(mult)]
            details.append(f"{match.group(0).lstrip('+')}: {rolls}")
            if modo == "quantitativo":
                total += sign * sum(rolls)
            elif sign > 0:
                best.append(max(rolls))
            else:
                total -= max(rolls)
        else:
            value = sign * int(match.group(4))
            details.append(str(value))
            total += value
    if modo == "qualitativo" and best:
        total = max(best) + total
    return details, total


def unlink_sheet_pins(con, row):
    """A ficha is being deleted: its battle pins keep the ficha's CURRENT
    VIDA (their own hp / max_hp columns are stale while linked)."""
    data = ficha_data(row["data_json"])
    con.execute(
        "UPDATE battle_pins SET sheet_id=NULL, hp=?, max_hp=? WHERE sheet_id=?",
        (max(0, int(data["vida_atual"])), max(1, int(data["vida"])), int(row["id"])),
    )


def ficha_data(text):
    """A stored ``data_json`` as a normalized ficha. Never raises: text that
    isn't readable JSON counts as an empty ficha, so one broken row can't take
    the battle screen, the FICHAS page or the bot down for everyone."""
    try:
        value = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        value = {}
    return normalize_ficha(value)


def dice_for(ficha, key):
    """(label, expr, modo) for an attribute or custom die of a sheet."""
    ficha = normalize_ficha(ficha)
    key = str(key)
    if key in ATTRIBUTES:
        value = ficha["atributos"][key]
        modo = ficha["dados"].get(key, {}).get("modo", "qualitativo")
        return ATTRIBUTE_LABELS[key], f"{value + 1}d20", modo
    custom = ficha["dados"]["custom"].get(key)
    if custom is None:
        raise ValueError("That attribute or custom die does not exist.")
    return key, str(custom.get("expr", "1d20")), custom.get("modo", "quantitativo")


def roll_text(name, label, expr, modo, details, total):
    return f"🎲 {name} — Rolagem de **{label}** ({expr}, {modo}): {details} → **{total}**"


class SheetService:
    def __init__(self, database, rng=None):
        self.db = database
        self.rng = rng or random.SystemRandom()

    # ------------------------------------------------------------ access
    @staticmethod
    def _viewer(con, user_id):
        row = con.execute(
            "SELECT id, role, active, discord_id, display_name, username FROM users WHERE id=?",
            (int(user_id),),
        ).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return dict(row)

    @staticmethod
    def _can_edit(viewer, row):
        if is_admin_role(viewer["role"]):
            return True
        own = str(viewer.get("discord_id") or "").strip()
        return bool(own) and own == str(row["owner_discord_id"] or "")

    def _row(self, con, sheet_id, lock=False):
        sql = "SELECT * FROM character_sheets WHERE id=?"
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE"
        row = con.execute(sql, (int(sheet_id),)).fetchone()
        if not row:
            raise ValueError("Sheet not found.")
        return dict(row)

    @staticmethod
    def _pack(row, viewer=None):
        data = ficha_data(row["data_json"])
        sheet = {
            "id": int(row["id"]), "name": row["name"],
            "owner_discord_id": row["owner_discord_id"], "version": int(row["version"]),
            "updated_at": row["updated_at"], "updated_by": row.get("updated_by", ""),
            "data": data,
        }
        if viewer is not None:
            sheet["editable"] = SheetService._can_edit(viewer, row)
        return sheet

    def _save(self, con, row, data, actor_label):
        con.execute(
            "UPDATE character_sheets SET data_json=?, owner_discord_id=?, version=version+1, "
            "updated_at=?, updated_by=? WHERE id=?",
            (json.dumps(data, ensure_ascii=False), _discord_text(data.get("dono")) or None, _now(),
             actor_label, int(row["id"])),
        )

    @staticmethod
    def _label(viewer):
        return f"APP:{viewer.get('username') or viewer.get('id')}"

    # ------------------------------------------------------------- reads
    def list_sheets(self, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            rows = [dict(row) for row in con.execute(
                "SELECT * FROM character_sheets ORDER BY LOWER(name)"
            ).fetchall()]
            owners = {
                str(row["discord_id"]): row["display_name"]
                for row in con.execute(
                    "SELECT discord_id, display_name FROM users WHERE discord_id IS NOT NULL AND discord_id<>''"
                ).fetchall()
            }
        sheets = []
        for row in rows:
            if not is_admin_role(viewer["role"]) and not self._can_edit(viewer, row):
                continue
            sheet = self._pack(row, viewer)
            sheet["owner_name"] = owners.get(str(row["owner_discord_id"] or ""), "")
            sheets.append(sheet)
        return sheets

    def get_sheet(self, sheet_id, viewer_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, viewer_id)
            row = self._row(con, sheet_id)
            if not is_admin_role(viewer["role"]) and not self._can_edit(viewer, row):
                raise PermissionError("That sheet belongs to someone else.")
            return self._pack(row, viewer)

    def sheets_version(self):
        """Cheap change token: count and summed versions of every sheet."""
        with self.db.connect() as con:
            row = con.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(version),0) AS versions FROM character_sheets"
            ).fetchone()
            return f"{row['total']}:{row['versions']}"

    # ------------------------------------------------------------ writes
    def create_sheet(self, name, vigor, tecnica, mente, nucleo, actor_id, owner_discord_id=None):
        name = str(name or "").strip()
        if not NAME_PATTERN.match(name):
            raise ValueError("Sheet names are one word (no spaces), like on Discord: !ficha criar <nome>.")
        values = [int(v) for v in (vigor, tecnica, mente, nucleo)]
        if any(v < 0 or v > 20 for v in values):
            raise ValueError("Attributes must be between 0 and 20.")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            admin = is_admin_role(viewer["role"])
            owner = _discord_text(owner_discord_id) if admin and owner_discord_id else _discord_text(viewer.get("discord_id"))
            if not owner and not admin:
                raise ValueError("Link your Discord ID in PREFERENCES first, so the bot knows the sheet is yours.")
            if con.execute("SELECT 1 FROM character_sheets WHERE name=?", (name,)).fetchone():
                raise ValueError("A sheet with that name already exists.")
            data = criar_ficha_json(*values, int(owner) if owner and owner.isdigit() else owner)
            has_any = owner and con.execute(
                "SELECT 1 FROM character_sheets WHERE owner_discord_id=?", (owner,)
            ).fetchone()
            data["principal"] = bool(owner) and not has_any
            cursor = con.execute(
                "INSERT INTO character_sheets(name,owner_discord_id,data_json,version,updated_at,updated_by) "
                "VALUES(?,?,?,1,?,?) RETURNING id",
                (name, owner or None, json.dumps(data, ensure_ascii=False), _now(), self._label(viewer)),
            )
            return int(cursor.fetchone()[0])

    def update_sheet(self, sheet_id, actor_id, attributes=None, powers=None, equipment=None,
                     custom_dice=None, modes=None, owner_discord_id=None, movement=None):
        """Edit a sheet the way the bot's !ficha editar / !poder /
        !equipamentos / !dados commands do."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only edit your own sheets.")
            data = ficha_data(row["data_json"])
            if attributes:
                for attr, value in attributes.items():
                    if attr not in ATTRIBUTES:
                        raise ValueError(f"Unknown attribute {attr}.")
                    value = int(value)
                    if value < 0 or value > 20:
                        raise ValueError("Attributes must be between 0 and 20.")
                    data["atributos"][attr] = value
                    data["dados"][attr]["expr"] = f"{value + 1}d20"
                    data["dados"][attr]["mod"] = 0
                vida, vontade = calcular_stats(data["atributos"]["vigor"], data["atributos"]["mente"])
                data["vida"], data["forca_vontade"] = vida, vontade
            if powers is not None:
                values = {power: max(0, int(powers.get(power, 0))) for power in POWERS}
                if sum(values.values()) > data["atributos"]["nucleo"]:
                    raise ValueError(f"Only {data['atributos']['nucleo']} NÚCLEO points to distribute.")
                data["poderes"] = values
            elif attributes and sum(data["poderes"].values()) > data["atributos"]["nucleo"]:
                raise ValueError("Lower the poderes first: they would exceed the new NÚCLEO.")
            if equipment is not None:
                for slot in EQUIPMENT_SLOTS:
                    if slot in equipment:
                        text = str(equipment[slot] or "").strip()
                        data["equipamentos"][slot] = text[:60] or None
                if "apetrechos" in equipment:
                    items = [str(item).strip()[:60] for item in equipment["apetrechos"] if str(item).strip()]
                    if len(items) > MAX_APETRECHOS:
                        raise ValueError("At most 2 apetrechos.")
                    data["equipamentos"]["apetrechos"] = items
            if custom_dice is not None:
                cleaned = {}
                for dice_name, spec in custom_dice.items():
                    dice_name = str(dice_name).strip().replace(" ", "_")[:30]
                    expr = str(spec.get("expr") if isinstance(spec, dict) else spec).strip()
                    if not dice_name or not expr:
                        continue
                    rolar_expr(expr, "quantitativo", random.Random(0))  # validates
                    modo = spec.get("modo", "quantitativo") if isinstance(spec, dict) else "quantitativo"
                    cleaned[dice_name] = {"expr": expr, "modo": modo if modo in MODES else "quantitativo"}
                    attack = clean_attack(spec.get("ataque")) if isinstance(spec, dict) else None
                    if attack:
                        cleaned[dice_name]["ataque"] = attack
                    cost = clean_fv_cost(spec.get("custo_fv")) if isinstance(spec, dict) else ""
                    if cost:
                        cleaned[dice_name]["custo_fv"] = cost
                data["dados"]["custom"] = cleaned
            if movement is not None:
                value = int(movement)
                if not 0 <= value <= MAX_MOVEMENT:
                    raise ValueError(f"Movement must be between 0 and {MAX_MOVEMENT} blocks.")
                data["movimento"] = value
            if modes:
                for attr, modo in modes.items():
                    if attr in ATTRIBUTES and modo in MODES:
                        data["dados"][attr]["modo"] = modo
            if owner_discord_id is not None and is_admin_role(viewer["role"]):
                owner = _discord_text(owner_discord_id)
                data["dono"] = int(owner) if owner and owner.isdigit() else (owner or None)
            self._save(con, row, data, self._label(viewer))

    def adjust_stats(self, sheet_id, actor_id, vida=0, vontade=0, absolute=False):
        """The bot's ±HP / ±FV buttons: never below 0, but both may go over
        the max (sobrevida)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only change your own sheets.")
            data = ficha_data(row["data_json"])
            if absolute:
                data["vida_atual"] = max(0, int(vida))
                data["forca_vontade_atual"] = max(0, int(vontade))
            else:
                data["vida_atual"] = max(0, data["vida_atual"] + int(vida))
                data["forca_vontade_atual"] = max(0, data["forca_vontade_atual"] + int(vontade))
            self._save(con, row, data, self._label(viewer))
            return data["vida_atual"], data["forca_vontade_atual"]

    def set_principal(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only change your own sheets.")
            owner = row["owner_discord_id"]
            for other in con.execute(
                "SELECT * FROM character_sheets WHERE owner_discord_id=?", (owner,)
            ).fetchall():
                other = dict(other)
                data = ficha_data(other["data_json"])
                wanted = int(other["id"]) == int(sheet_id)
                if data.get("principal") != wanted:
                    data["principal"] = wanted
                    self._save(con, other, data, self._label(viewer))

    def delete_sheet(self, sheet_id, actor_id):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only delete your own sheets.")
            unlink_sheet_pins(con, row)
            con.execute("DELETE FROM character_sheets WHERE id=?", (int(sheet_id),))

    def roll(self, sheet_id, key, actor_id):
        """Roll an attribute or custom die of a sheet the viewer may use."""
        sheet = self.get_sheet(sheet_id, actor_id)
        label, expr, modo = dice_for(sheet["data"], key)
        details, total = rolar_expr(expr, modo, self.rng)
        return {
            "sheet_id": sheet["id"], "name": sheet["name"], "label": label, "expr": expr,
            "modo": modo, "details": details, "total": total,
            "text": roll_text(sheet["name"], label, expr, modo, details, total),
        }

    # ------------------------------------------------------- import/link
    def import_fichas(self, fichas, actor_id, overwrite=False):
        """Bring the bot's fichas.json into the database. Existing names are
        skipped unless ``overwrite`` is set. Returns (added, updated, skipped)."""
        if not isinstance(fichas, dict):
            raise ValueError("That file is not a fichas.json dictionary.")
        added = updated = skipped = 0
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can import sheets.")
            for name, ficha in fichas.items():
                name = str(name).strip()
                if not name or not isinstance(ficha, dict):
                    skipped += 1
                    continue
                data = normalize_ficha(ficha)
                owner = _discord_text(data.get("dono")) or None
                existing = con.execute("SELECT id FROM character_sheets WHERE name=?", (name,)).fetchone()
                if existing and not overwrite:
                    skipped += 1
                    continue
                if existing:
                    con.execute(
                        "UPDATE character_sheets SET data_json=?, owner_discord_id=?, version=version+1, "
                        "updated_at=?, updated_by=? WHERE id=?",
                        (json.dumps(data, ensure_ascii=False), owner, _now(), self._label(viewer), int(existing["id"])),
                    )
                    updated += 1
                else:
                    con.execute(
                        "INSERT INTO character_sheets(name,owner_discord_id,data_json,version,updated_at,updated_by) "
                        "VALUES(?,?,?,1,?,?)",
                        (name, owner, json.dumps(data, ensure_ascii=False), _now(), self._label(viewer)),
                    )
                    added += 1
        return added, updated, skipped

    def export_fichas(self, actor_id):
        """Everything in the bot's fichas.json format (GM backup)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can export every sheet.")
            return {
                row["name"]: ficha_data(row["data_json"])
                for row in con.execute("SELECT name, data_json FROM character_sheets ORDER BY id").fetchall()
            }

    def discord_owners(self, actor_id):
        """Discord owner ids found on sheets, with the LSH account linked to each."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if not is_admin_role(viewer["role"]):
                raise PermissionError("Only the GM can link Discord owners.")
            linked = {
                str(row["discord_id"]): dict(row)
                for row in con.execute(
                    "SELECT id, display_name, discord_id FROM users WHERE discord_id IS NOT NULL AND discord_id<>''"
                ).fetchall()
            }
            owners = {}
            for row in con.execute(
                "SELECT owner_discord_id, name FROM character_sheets WHERE owner_discord_id IS NOT NULL ORDER BY name"
            ).fetchall():
                owners.setdefault(str(row["owner_discord_id"]), []).append(row["name"])
            return [
                {"discord_id": owner, "sheets": names, "user": linked.get(owner)}
                for owner, names in owners.items()
            ]

    def set_discord_id(self, user_id, discord_id, actor_id):
        """Link an LSH account to a Discord user id (yourself, or anyone as GM)."""
        discord_id = _discord_text(discord_id)
        if discord_id and not discord_id.isdigit():
            raise ValueError("A Discord ID is a long number (Discord: Settings > Advanced > Developer Mode, "
                             "then right-click your name > Copy User ID).")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if int(user_id) != int(actor_id) and not is_admin_role(viewer["role"]):
                raise PermissionError("You can only link your own account.")
            if discord_id:
                taken = con.execute(
                    "SELECT display_name FROM users WHERE discord_id=? AND id<>?", (discord_id, int(user_id))
                ).fetchone()
                if taken:
                    raise ValueError(f"That Discord ID is already linked to {taken['display_name']}.")
            con.execute("UPDATE users SET discord_id=? WHERE id=?", (discord_id or None, int(user_id)))


def _discord_text(value):
    text = str(value if value is not None else "").strip()
    if text.lower() in ("", "none", "null"):
        return ""
    return text
