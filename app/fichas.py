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
except ImportError:
    from database import is_admin_role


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
AREA_SHAPES = ("CIRCULO", "CONE")
MAX_AREA_RADIUS = 10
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
    """Optional attack shape of a custom die (a weapon, a power):
    ``{"alcance": blocks forward, "curva": can bend around walls,
    "lateral": blocks it may drift sideways when it curves}``.
    Area attacks (emissor powers) add ``"area": "CIRCULO"|"CONE"`` and
    ``"raio"``: a circle lands on a cell in range (alcance 0 = around the
    attacker), a cone of ``raio`` blocks opens from the attacker. Every pin
    inside is hit by one roll.
    None / empty -> not range-limited."""
    if not isinstance(spec, dict) or not spec:
        return None
    try:
        reach = int(spec.get("alcance") or 0)
        side = int(spec.get("lateral") or 0)
        radius = int(spec.get("raio") or 0)
    except (TypeError, ValueError):
        raise ValueError("Attack range, sideways blocks and area radius must be whole numbers.")
    area = str(spec.get("area") or "").strip().upper()
    area = {"CIRCLE": "CIRCULO", "CÍRCULO": "CIRCULO", "CIRC": "CIRCULO"}.get(area, area)
    if area not in AREA_SHAPES:
        area = None
    if area == "CONE":
        return {"alcance": 0, "curva": False, "lateral": 0, "area": "CONE",
                "raio": max(1, min(MAX_AREA_RADIUS, radius or 3))}
    if reach < 1 and not area:
        return None
    curve = bool(spec.get("curva")) and reach > 0 and not area
    cleaned = {
        "alcance": max(0, min(MAX_ATTACK_RANGE, reach)),
        "curva": curve,
        "lateral": max(0, min(MAX_ATTACK_RANGE, side)) if curve else 0,
    }
    if area:
        cleaned.update(area="CIRCULO", raio=max(1, min(MAX_AREA_RADIUS, radius or 1)))
    return cleaned


def attack_text(spec):
    """'alcance 6, reto' / 'alcance 4, curva 2 p/ lado' / 'círculo raio 2,
    alcance 6' / 'cone 4' (or '' for none)."""
    spec = clean_attack(spec)
    if not spec:
        return ""
    if spec.get("area") == "CONE":
        return f"área: cone de {spec['raio']} bloco(s)"
    if spec.get("area") == "CIRCULO":
        if not spec["alcance"]:
            return f"área: círculo raio {spec['raio']} em volta de si"
        return f"área: círculo raio {spec['raio']}, alcance {spec['alcance']}"
    if spec["curva"]:
        return f"alcance {spec['alcance']}, curva {spec['lateral']} p/ lado"
    return f"alcance {spec['alcance']}, reto"


def movement_of(ficha):
    try:
        value = int((ficha or {}).get("movimento", DEFAULT_MOVEMENT))
    except (TypeError, ValueError):
        value = DEFAULT_MOVEMENT
    return max(0, min(MAX_MOVEMENT, value))


def normalize_ficha(ficha):
    """Fill anything an older bot version may have left out."""
    data = copy.deepcopy(ficha) if isinstance(ficha, dict) else {}
    attrs = data.setdefault("atributos", {})
    for attr in ATTRIBUTES:
        attrs[attr] = int(attrs.get(attr) or 0)
    vida, vontade = calcular_stats(attrs["vigor"], attrs["mente"])
    data["vida"] = int(data.get("vida") or vida)
    data["forca_vontade"] = int(data.get("forca_vontade") or vontade)
    data["vida_atual"] = int(data.get("vida_atual", data["vida"]))
    data["forca_vontade_atual"] = int(data.get("forca_vontade_atual", data["forca_vontade"]))
    data.setdefault("principal", False)
    equipment = data.setdefault("equipamentos", {})
    for slot in EQUIPMENT_SLOTS:
        equipment.setdefault(slot, None)
    if not isinstance(equipment.get("apetrechos"), list):
        equipment["apetrechos"] = []
    powers = data.setdefault("poderes", {})
    for power in POWERS:
        powers[power] = int(powers.get(power) or 0)
    dice = data.setdefault("dados", {})
    for attr in ATTRIBUTES:
        entry = dice.setdefault(attr, {})
        entry.setdefault("expr", f"{attrs[attr] + 1}d20")
        entry.setdefault("mod", 0)
        entry.setdefault("modo", "qualitativo")
    if not isinstance(dice.get("custom"), dict):
        dice["custom"] = {}
    data["movimento"] = movement_of(data)
    data.setdefault("extras", {})
    return data


def rolar_expr(expr, modo="quantitativo", rng=None):
    """The bot's dice parser, verbatim in behaviour: returns (details, total).

    ``NdF`` terms roll N dice of F faces (N < 1 becomes 1); plain numbers are
    flat modifiers. qualitativo keeps the best die of all the dice terms and
    adds the flat modifiers; quantitativo sums everything.
    """
    rng = rng or random
    tokens = re.findall(r"(\d+d\d+|\+?\-?\d+)", str(expr).replace(" ", ""))
    total, details, best = 0, [], []
    for token in tokens:
        if "d" in token:
            mult, faces = token.lower().split("d")
            mult = max(1, int(mult) if mult else 1)
            faces = max(1, int(faces))
            if mult > 100 or faces > 1000:
                raise ValueError("That roll is too large.")
            rolls = [rng.randint(1, faces) for _ in range(mult)]
            details.append(f"{token}: {rolls}")
            if modo == "quantitativo":
                total += sum(rolls)
            else:
                best.append(max(rolls))
        else:
            value = int(token)
            details.append(str(value))
            total += value
    if not tokens:
        raise ValueError("Write the roll like 2d20, 3d6+2 or 1d4-1.")
    if modo == "qualitativo" and best:
        total = max(best) + total
    return details, total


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
        data = normalize_ficha(json.loads(row["data_json"] or "{}"))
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
            data = normalize_ficha(json.loads(row["data_json"]))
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
                data["vida_atual"] = min(data["vida_atual"], vida)
                data["forca_vontade_atual"] = min(data["forca_vontade_atual"], vontade)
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
        """The bot's ±HP / ±FV buttons: VIDA stays within 0..max, FV never
        goes below 0 (the bot lets it go above max on purpose)."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            row = self._row(con, sheet_id, lock=True)
            if not self._can_edit(viewer, row):
                raise PermissionError("You can only change your own sheets.")
            data = normalize_ficha(json.loads(row["data_json"]))
            if absolute:
                data["vida_atual"] = max(0, min(data["vida"], int(vida)))
                data["forca_vontade_atual"] = max(0, int(vontade))
            else:
                data["vida_atual"] = max(0, min(data["vida"], data["vida_atual"] + int(vida)))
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
                data = normalize_ficha(json.loads(other["data_json"]))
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
            con.execute("UPDATE battle_pins SET sheet_id=NULL WHERE sheet_id=?", (int(sheet_id),))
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
                row["name"]: normalize_ficha(json.loads(row["data_json"]))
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
