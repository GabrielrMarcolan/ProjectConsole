"""10.22 INVENTÁRIO: items the fichas own, and the GM's catalog of items.

order.txt: equipable weapons with their buffs, made by the GM (custom
items included); the players can only equip what their ficha has (loot
the GM gives after a mission); an item can be spent (used) or given to
research for Resources / Data.

* ``item_types`` is the GM's catalog. Every item has a KIND (ARMA,
  EQUIPAMENTO, APETRECHO, CONSUMÍVEL, MATERIAL) and a spec (JSON):

  - ``ataque``  the attack an equipped item gives (a custom die: DANO,
    ACERTO, TYPE, COST, ON HIT and the targeting shape);
  - ``bonus``   while equipped: +VIDA / +FV max, +MOVIMENTO, +ACERTO on
    every attack, RESISTÊNCIA (físico / arma / poder);
  - ``uso``     a consumable's effect when USED (VIDA / FV dice back,
    a condition removed); one unit is spent;
  - ``primeiro_uso``  a cost paid the first time its attack is used in
    each battle ('1d4 VIDA': the Blood Revolver spiking its owner's hand);
  - ``cargas`` / ``troca``  the loads it can hold (blood with properties:
    extra DANO, an ON HIT condition) and the cost of changing the load.

* ``sheet_items`` is each ficha's inventory (quantity, equipped, its state:
  the load chosen).

10.23 (order.txt: "the loadout is the items you'll take: an option to add it
to the inventory; don't forget how long each item lasts and how many uses"):

* an item may have ``usos`` (uses of each unit; 0 = no limit) and ``duracao``
  (operations it lasts once given; 0 = forever): each inventory row keeps
  ``uses_left`` / ``ops_left``. A use is a 🧪 USE, or its attack used in a
  battle; the last use spends the unit. Closing an operation ages the items
  of everyone who took part; at 0 they are gone.
* 🎒 BRING MY LOADOUT puts the ARSENAL items the player bought into the
  ficha's INVENTÁRIO (``arsenal_item_id``): an arsenal item is linked to a
  catalog item (the GM's attack / bonuses), or one is made for it. The
  ARSENAL stays the owner of those copies: their durability is the
  loadout's, an item worn out / sold there leaves the inventory too, and a
  copy whose uses run out leaves the loadout.

Equipped items are written onto the ficha (``sync_sheet_items``): their
names in its EQUIPAMENTOS slots, their attacks among its dice (marked
``item``), their bonuses in ``itens.bonus``; the battle, the FICHAS page
and the Discord bot read the ficha as before.
"""
from __future__ import annotations

import json
import random
import re
from datetime import datetime, timezone

try:
    from .database import is_admin_role
    from .fichas import (
        DEFAULT_ACERTO, EQUIPMENT_SLOTS, MAX_APETRECHOS, MODES, RESISTANCE_TYPES, SLOT_LABELS, _category,
        _discord_text, check_on_hit, clean_acerto, clean_attack, clean_fv_cost, clean_on_hit, cost_note,
        cost_range, ficha_data, normalize_ficha, on_hit_text, rolar_expr, roll_cost, stats_of, tidy_expr,
        write_sheet, clean_self_hit,
    )
except ImportError:
    from database import is_admin_role
    from fichas import (
        DEFAULT_ACERTO, EQUIPMENT_SLOTS, MAX_APETRECHOS, MODES, RESISTANCE_TYPES, SLOT_LABELS, _category,
        _discord_text, check_on_hit, clean_acerto, clean_attack, clean_fv_cost, clean_on_hit, cost_note,
        cost_range, ficha_data, normalize_ficha, on_hit_text, rolar_expr, roll_cost, stats_of, tidy_expr,
        write_sheet, clean_self_hit,
    )

KINDS = ("ARMA", "EQUIPAMENTO", "APETRECHO", "CONSUMIVEL", "MATERIAL")
KIND_LABELS = {"ARMA": "ARMA", "EQUIPAMENTO": "EQUIPAMENTO", "APETRECHO": "APETRECHO",
               "CONSUMIVEL": "CONSUMÍVEL", "MATERIAL": "MATERIAL"}
WEARABLE_SLOTS = tuple(slot for slot in EQUIPMENT_SLOTS if slot != "arma")
MAX_NAME = 100            # 10.23.1: as long as an ARSENAL item's name (they are the same item)
MAX_DESCRIPTION = 600
MAX_STACK = 999
MAX_CHARGES = 8
MAX_ITEM_TYPES = 400
MAX_BONUS = 50
MAX_RESEARCH_VALUE = 999
MAX_USES = 99
MAX_DURATION = 99
BONUS_KEYS = ("vida", "fv", "movimento", "acerto", "iniciativa", "visao")
TEST_KEYS = ("vigor", "tecnica", "mente", "nucleo")
MAX_REACH = 10
NAME_RE = re.compile(r"^[^\n\r\t]{1,100}$")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _whole(value, low, high, what):
    try:
        if isinstance(value, bool):
            raise TypeError
        number = int(value if value not in (None, "") else 0)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"{what} must be a whole number.") from None
    if not low <= number <= high:
        raise ValueError(f"{what} goes from {low} to {high}.")
    return number


def _text(value, limit):
    return " ".join(str(value or "").split())[:limit]


# ------------------------------------------------------------------ specs
def clean_die(spec, con=None, what="ATTACK"):
    """An item's attack: the same fields as a custom die."""
    spec = spec if isinstance(spec, dict) else {}
    expr = str(spec.get("expr") or "").strip().replace(" ", "").lower()
    if not expr:
        raise ValueError(f"{what}: write its DANO (1d8, 2d6+TECNICA...).")
    rolar_expr(expr, "quantitativo", random.Random(0))          # validates (attributes count as 0)
    die = {"expr": expr, "modo": spec.get("modo") if spec.get("modo") in MODES else "quantitativo"}
    acerto = clean_acerto(spec.get("acerto")) if spec.get("acerto") else ""
    if acerto and acerto != DEFAULT_ACERTO:
        die["acerto"] = acerto
    category = _category(spec.get("categoria") or "fisico")
    if category != "fisico":
        die["categoria"] = category
    cost = clean_fv_cost(spec.get("custo_fv"))
    if cost:
        die["custo_fv"] = cost
    on_hit = clean_on_hit(spec.get("condicao"))
    if on_hit:
        if con is not None:
            check_on_hit(con, on_hit, what)
        die["condicao"] = on_hit
    attack = clean_attack(spec.get("ataque")) if spec.get("ataque") else None
    if attack:
        die["ataque"] = attack
    self_hit = clean_self_hit(spec.get("si_mesmo"))
    if self_hit:
        die["si_mesmo"] = self_hit
    # 10.23.1: REACH of an attack without a shape (a blade, a stun gun: 1 = an adjacent target).
    reach = _whole(spec.get("alcance_max"), 0, MAX_REACH, "REACH")
    if reach and not attack:
        die["alcance_max"] = reach
    return die


def clean_charge(charge, base_expr, con=None):
    """One load of the item ('Sangue Ácido': +1d4 DANO, ENVENENADO 2)."""
    charge = charge if isinstance(charge, dict) else {}
    name = _text(charge.get("nome"), 30)
    if not name:
        raise ValueError("A load needs a name (Sangue Ácido...).")
    entry = {"nome": name}
    extra = str(charge.get("dano") or "").strip().replace(" ", "").lower()
    if extra:
        if extra[0] not in "+-":
            extra = "+" + extra
        rolar_expr(tidy_expr((base_expr or "1d1") + extra), "quantitativo", random.Random(0))
        entry["dano"] = extra
    on_hit = clean_on_hit(charge.get("condicao"))
    if on_hit:
        if con is not None:
            check_on_hit(con, on_hit, f"Load {name}")
        entry["condicao"] = on_hit
    if charge.get("categoria"):
        entry["categoria"] = _category(charge["categoria"])
    text = _text(charge.get("efeito"), 120)
    if text:
        entry["efeito"] = text
    return entry


def clean_spec(kind, slot, spec, con=None):
    """(slot, spec) of an item, checked. Raises ValueError."""
    if kind not in KINDS:
        raise ValueError("Pick the item's kind: " + ", ".join(KIND_LABELS[k] for k in KINDS) + ".")
    spec = spec if isinstance(spec, dict) else {}
    if kind == "ARMA":
        slot = "arma"
    elif kind == "APETRECHO":
        slot = "apetrechos"
    elif kind == "EQUIPAMENTO":
        if slot not in WEARABLE_SLOTS:
            raise ValueError("Where is it worn? " + ", ".join(SLOT_LABELS[s] for s in WEARABLE_SLOTS) + ".")
    else:
        slot = ""
    clean = {}
    if spec.get("ataque") and kind in ("ARMA", "APETRECHO", "EQUIPAMENTO"):
        clean["ataque"] = clean_die(spec["ataque"], con)
    elif kind == "ARMA":
        raise ValueError("A weapon needs its attack (DANO at least).")
    bonus = spec.get("bonus") if isinstance(spec.get("bonus"), dict) else {}
    if slot:
        kept = {key: _whole(bonus.get(key), -MAX_BONUS, MAX_BONUS, f"+{key.upper()}")
                for key in BONUS_KEYS if bonus.get(key) not in (None, "", 0, "0")}
        resistance = bonus.get("resistencia") if isinstance(bonus.get("resistencia"), dict) else {}
        resistance = {key: _whole(resistance.get(key), 0, 20, f"RESISTÊNCIA {key.upper()}")
                      for key in RESISTANCE_TYPES if resistance.get(key) not in (None, "", 0, "0")}
        if resistance:
            kept["resistencia"] = resistance
        # 10.23.1: + an attribute's tests (a notebook: +3 TÉCNICA) and conditions it shuts out (a gas mask).
        tests = bonus.get("teste") if isinstance(bonus.get("teste"), dict) else {}
        tests = {key: _whole(tests.get(key), -MAX_BONUS, MAX_BONUS, f"+{key.upper()} tests")
                 for key in TEST_KEYS if tests.get(key) not in (None, "", 0, "0")}
        if tests:
            kept["teste"] = tests
        immune = bonus.get("imune")
        if isinstance(immune, str):
            immune = immune.replace(";", ",").split(",")
        names = []
        for name in immune or []:
            name = " ".join(str(name).split()).upper()[:24]
            if name and name not in names:
                names.append(name)
        if names:
            if con is not None:
                for name in names:
                    check_on_hit(con, {"nome": name}, "IMMUNE TO")
            kept["imune"] = names
        if kept:
            clean["bonus"] = kept
    if kind == "CONSUMIVEL":
        use = spec.get("uso") if isinstance(spec.get("uso"), dict) else {}
        effect = {}
        for key in ("vida", "fv"):
            expr = str(use.get(key) or "").strip().replace(" ", "").lower()
            if expr:
                rolar_expr(expr, "quantitativo", random.Random(0))
                effect[key] = expr
        removes = " ".join(str(use.get("remove") or "").split()).upper()[:24]
        if removes:
            effect["remove"] = removes
        if not effect:
            raise ValueError("A consumable needs what it does: VIDA back (2d4), FV back, or a condition removed.")
        clean["uso"] = effect
    if "ataque" in clean:
        first = clean_fv_cost(spec.get("primeiro_uso"))
        if first:
            clean["primeiro_uso"] = first
        charges = spec.get("cargas") if isinstance(spec.get("cargas"), list) else []
        if len(charges) > MAX_CHARGES:
            raise ValueError(f"At most {MAX_CHARGES} loads.")
        names = set()
        loads = []
        for charge in charges:
            entry = clean_charge(charge, clean["ataque"]["expr"], con)
            if entry["nome"].casefold() in names:
                raise ValueError(f"Two loads are called {entry['nome']}.")
            names.add(entry["nome"].casefold())
            loads.append(entry)
        if loads:
            clean["cargas"] = loads
            swap = clean_fv_cost(spec.get("troca"))
            if swap:
                clean["troca"] = swap
    uses = _whole(spec.get("usos"), 0, MAX_USES, "USES")
    if uses:
        clean["usos"] = uses
    duration = _whole(spec.get("duracao"), 0, MAX_DURATION, "LASTS (operations)")
    if duration:
        clean["duracao"] = duration
    return slot, clean


def spec_text(kind, slot, spec, with_kind=True):
    """One plain line for the lists: 'ARMA · hit 1d20+tecnica, damage 1d8 (ARMA) · 4 loads'
    (10.24: no emoji; ``with_kind=False`` leaves the type out, for screens that show it apart)."""
    spec = spec or {}
    parts = [KIND_LABELS.get(kind, kind)] if with_kind else []
    if slot and slot not in ("arma", "apetrechos"):
        parts.append(f"worn on {SLOT_LABELS.get(slot, slot).lower()}")
    die = spec.get("ataque")
    if die:
        parts.append(f"hit {die.get('acerto') or DEFAULT_ACERTO}, damage {die['expr']}"
                     + (f" ({die['categoria'].upper()})" if die.get("categoria") else ""))
        if die.get("custo_fv"):
            parts.append(f"cost {die['custo_fv']}")
        if die.get("condicao"):
            parts.append("on hit " + on_hit_text(die["condicao"]))
    if die and die.get("alcance_max"):
        parts.append("adjacent only" if int(die["alcance_max"]) == 1 else f"reach {die['alcance_max']}")
    bonus = spec.get("bonus") or {}
    labels = {"iniciativa": "INITIATIVE", "visao": "SIGHT IN THE FOG"}
    for key in BONUS_KEYS:
        if bonus.get(key):
            parts.append(f"{'+' if bonus[key] > 0 else ''}{bonus[key]} {labels.get(key, key.upper())}")
    for key, value in (bonus.get("resistencia") or {}).items():
        parts.append(f"RES {key.upper()} {value}")
    for key, value in (bonus.get("teste") or {}).items():
        parts.append(f"{'+' if value > 0 else ''}{value} {key.upper()} tests")
    if bonus.get("imune"):
        parts.append("immune to " + ", ".join(bonus["imune"]))
    use = spec.get("uso") or {}
    if use:
        parts.append("use: " + ", ".join(
            ([f"+{use['vida']} VIDA"] if use.get("vida") else []) + ([f"+{use['fv']} FV"] if use.get("fv") else [])
            + ([f"removes {use['remove']}"] if use.get("remove") else [])))
    if spec.get("primeiro_uso"):
        parts.append(f"1st use per battle: {spec['primeiro_uso']}")
    if spec.get("cargas"):
        parts.append(f"{len(spec['cargas'])} loads" + (f" (change: {spec['troca']})" if spec.get("troca") else ""))
    if spec.get("usos"):
        parts.append(f"{spec['usos']} use{'s' if int(spec['usos']) != 1 else ''}")
    if spec.get("duracao"):
        parts.append(f"lasts {spec['duracao']} operation{'s' if int(spec['duracao']) != 1 else ''}")
    return " · ".join(part for part in parts if part.strip())


def life_text(uses_left, ops_left):
    """'2 uses left · 1 op left' for an inventory row ('' = no limits)."""
    parts = []
    if uses_left is not None:
        parts.append(f"{int(uses_left)} use{'s' if int(uses_left) != 1 else ''} left")
    if ops_left is not None:
        parts.append(f"{int(ops_left)} op{'s' if int(ops_left) != 1 else ''} left")
    return " · ".join(parts)


# The catalog starts with the player-made item of order.txt (the GM sets its numbers).
STARTER_ITEMS = (
    {"name": "Revólver de Sangue", "kind": "ARMA", "slot": "arma",
     "description": "O revólver crava espinhos na mão de quem o empunha e faz as balas do sangue especial dele. "
                    "Na primeira vez que é usado em cada batalha, o dono toma dano (uma vez por batalha). O sangue "
                    "carregado tem as propriedades que o dono escolher; trocar o sangue custa dano de novo. "
                    "(Os números são um ponto de partida: o mestre ajusta.)",
     "spec": {"ataque": {"expr": "1d8", "acerto": "1d20+tecnica", "categoria": "arma",
                         "ataque": {"tipo": "PROJETIL", "alcance": 8}},
              "primeiro_uso": "1d4 VIDA",
              "cargas": [{"nome": "Sangue Comum", "efeito": "sem propriedade"},
                         {"nome": "Sangue Ácido", "dano": "+1d4", "condicao": "ENVENENADO 2",
                          "efeito": "corrói: envenena"},
                         {"nome": "Sangue Fervente", "condicao": "QUEIMANDO 2", "efeito": "queima"},
                         {"nome": "Sangue Coagulante", "condicao": "IMOBILIZADO 1", "efeito": "prende o alvo"},
                         {"nome": "Sangue Denso", "dano": "+2", "efeito": "bala mais pesada"}],
              "troca": "1d4 VIDA"},
     "research_resources": 0, "research_data": 2},
)


def seed_starter_items(con):
    for item in STARTER_ITEMS:
        if con.execute("SELECT 1 FROM item_types WHERE name=?", (item["name"],)).fetchone():
            continue
        slot, spec = clean_spec(item["kind"], item["slot"], item["spec"])
        con.execute(
            "INSERT INTO item_types(name,kind,slot,description,spec_json,research_resources,research_data,active,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,1,?,?)",
            (item["name"], item["kind"], slot, item["description"], json.dumps(spec, ensure_ascii=False),
             item["research_resources"], item["research_data"], _now(), _now()))


# ------------------------------------------------------------- the ficha
def _type_row(row):
    data = dict(row)
    try:
        data["spec"] = json.loads(data.pop("spec_json") or "{}")
    except ValueError:
        data["spec"] = {}
    data["active"] = bool(data.get("active"))
    data["text"] = spec_text(data["kind"], data.get("slot"), data["spec"])
    # (without its uses / duration: the STATE shows what is left of them)
    data["effect"] = spec_text(data["kind"], data.get("slot"),
                               {k: v for k, v in data["spec"].items() if k not in ("usos", "duracao")},
                               with_kind=False)
    data["kind_label"] = KIND_LABELS.get(data["kind"], data["kind"])
    return data


def _state(row):
    try:
        value = json.loads(row["state_json"] or "{}")
    except (ValueError, TypeError):
        value = {}
    return value if isinstance(value, dict) else {}


def _die_for(item_type, state):
    """The custom die an equipped item puts on the ficha (with its load)."""
    spec = item_type["spec"]
    die = dict(spec["ataque"])
    loads = spec.get("cargas") or []
    load = next((entry for entry in loads if entry["nome"] == state.get("carga")), loads[0] if loads else None)
    if load:
        if load.get("dano"):
            die["expr"] = tidy_expr(die["expr"] + load["dano"])
        if load.get("condicao"):
            die["condicao"] = load["condicao"]
        if load.get("categoria"):
            die["categoria"] = load["categoria"]
        die["carga"] = load["nome"]
    if spec.get("primeiro_uso"):
        die["custo_item"] = spec["primeiro_uso"]
    return die


def sync_sheet_items(con, sheet_id, label="INVENTORY"):
    """Write the equipped items onto the ficha (slots, attacks, bonuses).
    Free text the GM typed in a slot stays unless an item takes the slot."""
    row = con.execute("SELECT * FROM character_sheets WHERE id=?", (int(sheet_id),)).fetchone()
    if not row:
        return None
    row = dict(row)
    data = ficha_data(row["data_json"])
    items = con.execute(
        "SELECT s.*, t.name, t.kind, t.slot, t.spec_json, t.description FROM sheet_items s "
        "JOIN item_types t ON t.id=s.item_type_id WHERE s.sheet_id=? AND s.equipped=1 ORDER BY s.id",
        (int(sheet_id),)).fetchall()
    old = data.get("itens") if isinstance(data.get("itens"), dict) else {}
    old_slots = old.get("slots") if isinstance(old.get("slots"), dict) else {}
    equipment = data["equipamentos"]
    # Clear what the items wrote last time (a slot the GM retyped since is theirs).
    for slot, name in old_slots.items():
        if slot == "apetrechos":
            equipment["apetrechos"] = [text for text in equipment["apetrechos"] if text not in (name or [])]
        elif equipment.get(slot) == name:
            equipment[slot] = None
    custom = data["dados"]["custom"]
    previous = {spec.get("item"): spec for spec in custom.values() if isinstance(spec, dict) and spec.get("item")}
    for name in [name for name, spec in custom.items() if isinstance(spec, dict) and spec.get("item")]:
        custom.pop(name)
    slots, bonus = {}, {}
    gadgets = []
    for item in items:
        item_type = _type_row(item)
        state = _state(item)
        slot = item_type["slot"]
        if slot == "apetrechos":
            gadgets.append(item_type["name"])
        elif slot:
            equipment[slot] = item_type["name"]
            slots[slot] = item_type["name"]
        for key, value in (item_type["spec"].get("bonus") or {}).items():
            if key == "resistencia":
                section = bonus.setdefault("resistencia", {})
                for kind, amount in value.items():
                    section[kind] = min(20, int(section.get(kind, 0)) + int(amount))
            elif key == "teste":
                section = bonus.setdefault("teste", {})
                for attr, amount in value.items():
                    section[attr] = int(section.get(attr, 0)) + int(amount)
            elif key == "imune":
                bonus["imune"] = sorted(set(bonus.get("imune") or []) | set(value))
            else:
                bonus[key] = int(bonus.get(key, 0)) + int(value)
        if item_type["spec"].get("ataque"):
            die = _die_for(item_type, state)
            die["item"] = int(item["id"])
            before = previous.get(int(item["id"])) or {}
            if before.get("pago_em") is not None:
                die["pago_em"] = before["pago_em"]           # (the first use of this battle stays paid)
            name = item_type["name"]
            while name in custom:
                name += "*"
            custom[name] = die
    if gadgets:
        equipment["apetrechos"] = (gadgets + [text for text in equipment["apetrechos"] if text not in gadgets])[
            :max(MAX_APETRECHOS, len(gadgets))]
        slots["apetrechos"] = gadgets
    data["itens"] = {"slots": slots, "bonus": bonus}
    data["vida"], data["forca_vontade"] = stats_of(data)
    write_sheet(con, row, normalize_ficha(data), label)
    return data


def _life(spec_json):
    """(uses, duration) a new unit of an item starts with (None = no limit)."""
    try:
        spec = json.loads(spec_json or "{}") if isinstance(spec_json, str) else dict(spec_json or {})
    except ValueError:
        spec = {}
    return (int(spec.get("usos") or 0) or None), (int(spec.get("duracao") or 0) or None)


def spend_use(con, item):
    """One use of an inventory row (``item``: its row joined with its type).
    An item with USES loses one; the last use spends the unit (and an
    ARSENAL copy leaves the loadout). Without USES a consumable spends a
    unit; anything else isn't spent. Returns a note ('' when nothing to say)."""
    row = con.execute("SELECT * FROM sheet_items WHERE id=?", (int(item["id"]),)).fetchone()
    if row is None:
        return ""
    row = dict(row)
    uses = row.get("uses_left")
    if uses is not None and int(uses) > 1:
        con.execute("UPDATE sheet_items SET uses_left=?, updated_at=? WHERE id=?",
                    (int(uses) - 1, _now(), int(row["id"])))
        return f"{int(uses) - 1} use{'s' if int(uses) - 1 != 1 else ''} left"
    if uses is None and item.get("kind") != "CONSUMIVEL":
        return ""
    left = int(row["quantity"]) - 1
    if left > 0:
        fresh, _duration = _life(item.get("spec_json"))
        con.execute("UPDATE sheet_items SET quantity=?, uses_left=?, updated_at=? WHERE id=?",
                    (left, fresh, _now(), int(row["id"])))
    else:
        con.execute("DELETE FROM sheet_items WHERE id=?", (int(row["id"]),))
    if left <= 0 and row.get("equipped"):
        sync_sheet_items(con, row["sheet_id"], "APP:ITEMS")
    return "used up" if uses is not None else ""


def spend_item_use(con, row_id):
    """The battle used an item's attack (its die is marked ``item``). Returns
    a log note ('' when the item has no uses to count)."""
    item = con.execute(
        "SELECT s.*, t.name, t.kind, t.slot, t.spec_json FROM sheet_items s JOIN item_types t "
        "ON t.id=s.item_type_id WHERE s.id=?", (int(row_id),)).fetchone()
    if item is None or item["uses_left"] is None:
        return ""
    note = spend_use(con, dict(item))
    return f"{item['name']}: {note}" if note else ""


def _owner_account(con, sheet):
    """The LSH account of a ficha's Discord owner, or None."""
    owner = _discord_text(sheet.get("owner_discord_id"))
    if not owner:
        return None
    row = con.execute("SELECT id, display_name FROM users WHERE discord_id=? AND active=1", (owner,)).fetchone()
    return dict(row) if row else None


def _account_fichas(con, user_id):
    row = con.execute("SELECT discord_id FROM users WHERE id=?", (int(user_id),)).fetchone()
    owner = _discord_text(row["discord_id"]) if row else ""
    if not owner:
        return []
    return [int(r["id"]) for r in con.execute("SELECT id FROM character_sheets WHERE owner_discord_id=?",
                                              (owner,)).fetchall()]


def _follow_duration(con, arsenal_id, duration):
    """The GM changed how long an ARSENAL item lasts: the copies already
    bought follow (0 = forever; a shorter limit cuts the ones that had more)."""
    for table in ("sheet_items", "storage_items"):
        if not duration:
            con.execute(f"UPDATE {table} SET ops_left=NULL WHERE arsenal_item_id=?", (int(arsenal_id),))
        else:
            con.execute(f"UPDATE {table} SET ops_left=? WHERE arsenal_item_id=? AND (ops_left IS NULL OR ops_left>?)",
                        (int(duration), int(arsenal_id), int(duration)))


def owned_arsenal_tiers(con, user_id):
    """{tier: units} of the ARSENAL items in the account's fichas (what it
    carries: the grade's tier limits count these and the cart; STORAGE doesn't)."""
    sheets = _account_fichas(con, user_id)
    if not sheets:
        return {}
    marks = ",".join("?" for _ in sheets)
    usage = {}
    for row in con.execute(
            f"SELECT a.tier, s.quantity FROM sheet_items s JOIN arsenal_items a ON a.id=s.arsenal_item_id "
            f"WHERE s.sheet_id IN ({marks})", tuple(sheets)).fetchall():
        usage[int(row["tier"])] = usage.get(int(row["tier"]), 0) + int(row["quantity"])
    return usage


def owned_arsenal_counts(con, user_id):
    """{arsenal item id: units} in the account's fichas."""
    sheets = _account_fichas(con, user_id)
    if not sheets:
        return {}
    marks = ",".join("?" for _ in sheets)
    return {int(row["arsenal_item_id"]): int(row["n"]) for row in con.execute(
        f"SELECT arsenal_item_id, SUM(quantity) AS n FROM sheet_items WHERE arsenal_item_id IS NOT NULL "
        f"AND sheet_id IN ({marks}) GROUP BY arsenal_item_id", tuple(sheets)).fetchall()}


def main_ficha(con, user_id):
    """The account's main ficha (★, else its first), or None."""
    sheets = _account_fichas(con, user_id)
    if not sheets:
        return None
    marks = ",".join("?" for _ in sheets)
    rows = con.execute(f"SELECT id, name, data_json FROM character_sheets WHERE id IN ({marks}) ORDER BY id",
                       tuple(sheets)).fetchall()
    main = next((row for row in rows if ficha_data(row["data_json"]).get("principal")), rows[0])
    return {"id": int(main["id"]), "name": main["name"]}


def _same_life(row, uses, ops, arsenal_id, state="{}"):
    return (row["uses_left"] == uses and row["ops_left"] == ops
            and (row["arsenal_item_id"] or None) == (arsenal_id or None)
            and (row["state_json"] or "{}") in ("{}", "") and state in ("{}", ""))


def put_units(con, sheet_id, item_type, quantity, uses, ops, arsenal_id=None, source="", state="{}"):
    """``quantity`` units of ``item_type`` into a ficha's INVENTÁRIO: a stack
    for items without a slot (the same uses / operations left), one row each
    for weapons and gear (each has its own load). Returns the first row id."""
    item_type = dict(item_type)
    quantity = int(quantity)
    if not item_type.get("slot"):
        for row in con.execute("SELECT * FROM sheet_items WHERE sheet_id=? AND item_type_id=?",
                               (int(sheet_id), int(item_type["id"]))).fetchall():
            if _same_life(row, uses, ops, arsenal_id, state):
                con.execute("UPDATE sheet_items SET quantity=?, updated_at=? WHERE id=?",
                            (min(MAX_STACK, int(row["quantity"]) + quantity), _now(), int(row["id"])))
                return int(row["id"])
        amounts = [quantity]
    else:
        amounts = [1] * quantity
    first = None
    for amount in amounts:
        cursor = con.execute(
            "INSERT INTO sheet_items(sheet_id,item_type_id,quantity,equipped,state_json,source,created_at,"
            "updated_at,uses_left,ops_left,arsenal_item_id) VALUES(?,?,?,0,?,?,?,?,?,?,?) RETURNING id",
            (int(sheet_id), int(item_type["id"]), amount, state or "{}", _text(source, 80), _now(), _now(), uses,
             ops, int(arsenal_id) if arsenal_id else None))
        new_id = int(cursor.fetchone()[0])
        first = first or new_id
    return first


def put_in_storage(con, owner_id, item_type_id, quantity, uses, ops, arsenal_id, state, added_by):
    """Units into a STORAGE (``owner_id`` None = the shared one): stacks
    with the same item, uses, operations left and load."""
    state = state or "{}"
    owner_sql = "owner_id IS NULL" if owner_id is None else "owner_id=?"
    args = () if owner_id is None else (int(owner_id),)
    for row in con.execute(f"SELECT * FROM storage_items WHERE {owner_sql} AND item_type_id=?",
                           args + (int(item_type_id),)).fetchall():
        if (row["uses_left"] == uses and row["ops_left"] == ops and (row["arsenal_item_id"] or None) ==
                (arsenal_id or None) and (row["state_json"] or "{}") == state):
            con.execute("UPDATE storage_items SET quantity=?, updated_at=?, added_by=? WHERE id=?",
                        (min(MAX_STACK, int(row["quantity"]) + int(quantity)), _now(), added_by, int(row["id"])))
            return int(row["id"])
    cursor = con.execute(
        "INSERT INTO storage_items(owner_id,item_type_id,quantity,uses_left,ops_left,arsenal_item_id,state_json,"
        "added_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id",
        (int(owner_id) if owner_id is not None else None, int(item_type_id), int(quantity), uses, ops,
         int(arsenal_id) if arsenal_id else None, state, added_by, _now(), _now()))
    return int(cursor.fetchone()[0])


def wear_items(con, user_ids):
    """An operation closed: the items with a duration in the fichas of
    everyone who took part last one operation less; at 0 they are gone (the
    player is told). 10.24: bought ARSENAL items too (they are ordinary
    items now); what sits in a STORAGE doesn't wear."""
    for user_id in {int(user_id) for user_id in user_ids}:
        sheets = _account_fichas(con, user_id)
        if not sheets:
            continue
        marks = ",".join("?" for _ in sheets)
        gone, touched = [], set()
        for row in con.execute(
                f"SELECT s.*, t.name FROM sheet_items s JOIN item_types t ON t.id=s.item_type_id "
                f"WHERE s.ops_left IS NOT NULL AND s.sheet_id IN ({marks})",
                tuple(sheets)).fetchall():
            left = int(row["ops_left"]) - 1
            if left > 0:
                con.execute("UPDATE sheet_items SET ops_left=?, updated_at=? WHERE id=?",
                            (left, _now(), int(row["id"])))
                continue
            con.execute("DELETE FROM sheet_items WHERE id=?", (int(row["id"]),))
            gone.append(row["name"] + (f" ×{row['quantity']}" if int(row["quantity"]) > 1 else ""))
            if row["equipped"]:
                touched.add(int(row["sheet_id"]))
        for sheet_id in touched:
            sync_sheet_items(con, sheet_id, "APP:ITEMS")
        if gone:
            con.execute("INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                        (user_id, "Items worn out", ("Gone after the last operation: " + ", ".join(gone))[:1000],
                         "ITEMS", _now()))


# ------------------------------------------------ 10.23.1: ARSENAL <-> catalog
# order.txt: "make all the possible items from the resources to the item
# catalogue to sync them all; if some is left because of a feature not added to
# the catalogue, add the feature". Every ARSENAL item IS a catalog item (its
# attack, bonuses, uses, how long it lasts); name, description, uses and
# duration stay the same on both sides. The built-in arsenal items get their
# rules here (a starting point: the GM changes them in the catalog). An arsenal
# item of the GM's own starts as an APETRECHO with its description.
def _arma(expr, acerto="1d20+tecnica", **extra):
    die = {"expr": expr, "acerto": acerto, "categoria": "arma"}
    die.update(extra)
    return {"ataque": die}


ARSENAL_RULES = {
    "ponto localizador global": ("APETRECHO", "apetrechos", {"bonus": {"teste": {"mente": 2}}}),
    "ponto eletrônico de comunicação via rádio": ("APETRECHO", "apetrechos", {"bonus": {"iniciativa": 2}}),
    "untraceable notebook balance air": ("APETRECHO", "apetrechos", {"bonus": {"teste": {"tecnica": 3}}}),
    "máscara de gás facial": ("EQUIPAMENTO", "cabeca", {"bonus": {"imune": ["ENVENENADO"]}}),
    "supressor de energia escura": ("APETRECHO", "apetrechos", {"bonus": {"resistencia": {"poder": 2}}}),
    "câmera dslr rikochet air": ("APETRECHO", "apetrechos", {"bonus": {"teste": {"mente": 2}, "visao": 1}}),
    "arma de fogo de pequeno calibre": ("ARMA", "arma", _arma("1d6", ataque={"tipo": "PROJETIL", "alcance": 6})),
    "arma branca leve": ("ARMA", "arma", _arma("1d4+vigor/2", alcance_max=1)),
    "arma de fogo de médio calibre": ("ARMA", "arma", _arma("1d8", ataque={"tipo": "PROJETIL", "alcance": 8})),
    "arma branca mediana": ("ARMA", "arma", _arma("1d6+vigor/2", alcance_max=1)),
    "arma de fogo de grosso calibre": ("ARMA", "arma", _arma("1d12", ataque={"tipo": "PROJETIL", "alcance": 8})),
    "arma branca pesada": ("ARMA", "arma", _arma("1d10+vigor/2", "1d20+vigor", alcance_max=1)),
    "proteção corporal leve": ("EQUIPAMENTO", "torso", {"bonus": {"resistencia": {"arma": 1, "fisico": 1}}}),
    "lanterna tática": ("APETRECHO", "apetrechos", {"bonus": {"visao": 2}}),
    "proteção corporal mediana": ("EQUIPAMENTO", "torso",
                                  {"bonus": {"movimento": -1, "resistencia": {"arma": 2, "fisico": 2}}}),
    "arma de choque": ("ARMA", "arma", _arma("1d4", alcance_max=1, condicao="ATORDOADO 1")),
    "proteção corporal pesada": ("EQUIPAMENTO", "torso",
                                 {"bonus": {"movimento": -2, "resistencia": {"arma": 3, "fisico": 3, "poder": 1}}}),
    "granada de sinestesia": ("APETRECHO", "apetrechos",
                              {**_arma("1d4", condicao="ATORDOADO 1", ataque={"tipo": "AREA", "alcance": 5, "raio": 1}),
                               "usos": 1}),
}


def _bare(spec):
    """A catalog spec with no rules yet (only uses / duration)."""
    return not any(key in (spec or {}) for key in ("ataque", "bonus", "uso", "cargas", "primeiro_uso"))


def _arsenal_links(con, type_id):
    return [dict(row) for row in con.execute("SELECT * FROM arsenal_items WHERE item_type_id=?",
                                             (int(type_id),)).fetchall()]


def _refresh_holders(con, type_id, slot_changed=False):
    if slot_changed:
        con.execute("UPDATE sheet_items SET equipped=0 WHERE item_type_id=?", (int(type_id),))
    for sheet in con.execute("SELECT DISTINCT sheet_id FROM sheet_items WHERE item_type_id=?",
                             (int(type_id),)).fetchall():
        sync_sheet_items(con, sheet["sheet_id"], "APP:ITEMS")


def sync_arsenal_item(con, arsenal, strict=False):
    """The ARSENAL item -> its catalog item (made / linked / brought in line:
    name, description, uses, duration; the built-in rules when it has none).
    Returns the catalog row."""
    arsenal = dict(arsenal)
    row = None
    if arsenal.get("item_type_id"):
        row = con.execute("SELECT * FROM item_types WHERE id=?", (int(arsenal["item_type_id"]),)).fetchone()
    name = _text(arsenal["name"], MAX_NAME)
    if row is None:
        row = con.execute("SELECT * FROM item_types WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
    rules = ARSENAL_RULES.get(str(arsenal["name"]).strip().casefold())
    if row is None:
        kind, slot, spec = rules or ("APETRECHO", "apetrechos", {})
        cursor = con.execute(
            "INSERT INTO item_types(name,kind,slot,description,spec_json,research_resources,research_data,"
            "active,updated_at,created_at) VALUES(?,?,?,?,?,0,0,1,?,?) RETURNING id",
            (name, kind, slot, _text(arsenal.get("description"), MAX_DESCRIPTION), json.dumps({}), _now(), _now()))
        row = con.execute("SELECT * FROM item_types WHERE id=?", (int(cursor.fetchone()[0]),)).fetchone()
    row = dict(row)
    if arsenal.get("item_type_id") != row["id"]:
        con.execute("UPDATE arsenal_items SET item_type_id=? WHERE id=?", (int(row["id"]), int(arsenal["id"])))
    try:
        spec = json.loads(row["spec_json"] or "{}")
    except ValueError:
        spec = {}
    kind, slot = row["kind"], row["slot"]
    uses = int(arsenal.get("uses") or 0)
    if _bare(spec) and rules:
        kind, slot, base = rules
        spec = {**json.loads(json.dumps(base)), **{k: v for k, v in spec.items() if k in ("usos", "duracao")}}
        if not uses and base.get("usos"):
            uses = int(base["usos"])                       # (a grenade: one use)
            con.execute("UPDATE arsenal_items SET uses=? WHERE id=?", (uses, int(arsenal["id"])))
    shared = len(_arsenal_links(con, row["id"])) > 1      # (one catalog item sold as several: no name sync)
    for key, value in (("usos", uses), ("duracao", int(arsenal.get("durability_ops") or 0))):
        if not shared:
            if value:
                spec[key] = value
            else:
                spec.pop(key, None)
    try:
        slot, spec = clean_spec(kind, slot, spec)
    except ValueError:
        pass                                               # (an old spec the rules refuse now: left as it is)
    new_name, description = row["name"], row["description"]
    if not shared:
        taken = con.execute("SELECT 1 FROM item_types WHERE LOWER(name)=LOWER(?) AND id<>?",
                            (name, int(row["id"]))).fetchone()
        if taken and strict:
            raise ValueError(f"The ITEM CATALOG already has an item called {name}: pick another name "
                             "(or pick that item in \"In the inventory\").")
        new_name = row["name"] if taken else name
        description = _text(arsenal.get("description"), MAX_DESCRIPTION) or row["description"]
    packed = json.dumps(spec, ensure_ascii=False)
    if (new_name, description, kind, slot, packed) != (row["name"], row["description"], row["kind"], row["slot"],
                                                         row["spec_json"]):
        con.execute("UPDATE item_types SET name=?, description=?, kind=?, slot=?, spec_json=?, updated_at=? "
                    "WHERE id=?", (new_name, description, kind, slot, packed, _now(), int(row["id"])))
        _refresh_holders(con, row["id"], slot_changed=slot != row["slot"])
        row = dict(con.execute("SELECT * FROM item_types WHERE id=?", (int(row["id"]),)).fetchone())
    if not shared and row["name"].casefold() != name.casefold():
        # The catalog can't take the arsenal's name (another catalog item has it): the arsenal
        # item takes its catalog item's name instead, so the two stay one.
        try:
            sync_catalog_item(con, row["id"])
        except ValueError:
            # Both names taken: the catalog item that has the arsenal's name is this item, when
            # nothing else is sold as it.
            named = con.execute("SELECT * FROM item_types WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
            if named is not None and not _arsenal_links(con, named["id"]):
                con.execute("UPDATE arsenal_items SET item_type_id=? WHERE id=?",
                            (int(named["id"]), int(arsenal["id"])))
                return sync_arsenal_item(con, {**arsenal, "item_type_id": int(named["id"])})
    return row


def sync_catalog_item(con, type_id):
    """A catalog item the GM edited -> the ARSENAL item it is (name,
    description, uses, duration; only when it is that one item's)."""
    links = _arsenal_links(con, type_id)
    if len(links) != 1:
        return None
    arsenal = links[0]
    row = dict(con.execute("SELECT * FROM item_types WHERE id=?", (int(type_id),)).fetchone())
    try:
        spec = json.loads(row["spec_json"] or "{}")
    except ValueError:
        spec = {}
    uses, duration = int(spec.get("usos") or 0), int(spec.get("duracao") or 0)
    name = row["name"]
    if con.execute("SELECT 1 FROM arsenal_items WHERE LOWER(name)=LOWER(?) AND id<>?",
                   (name, int(arsenal["id"]))).fetchone():
        raise ValueError(f"It is the ARSENAL's {arsenal['name']}, and another arsenal item is called {name}: "
                         "pick another name.")
    con.execute("UPDATE arsenal_items SET name=?, description=?, uses=?, durability_ops=? WHERE id=?",
                (name, row["description"], uses, duration, int(arsenal["id"])))
    if duration != int(arsenal.get("durability_ops") or 0):
        # (the same rule as editing it in the ARSENAL: copies bought follow the new duration)
        _follow_duration(con, arsenal["id"], duration)
    return arsenal["id"]


def resync_links(con, type_id):
    """The arsenal items still linked to ``type_id`` (one left alone after the
    other was deleted / relinked: it takes the catalog item's name again)."""
    if not type_id:
        return
    for arsenal in _arsenal_links(con, type_id):
        sync_arsenal_item(con, arsenal)


def sync_all_arsenal(con):
    """Every ARSENAL item linked to its catalog item, both in line."""
    for arsenal in con.execute("SELECT * FROM arsenal_items ORDER BY id").fetchall():
        sync_arsenal_item(con, dict(arsenal))


class InventoryService:
    def __init__(self, database, rng=None):
        self.db = database
        self.rng = rng or random.SystemRandom()

    # ------------------------------------------------------------ access
    @staticmethod
    def _viewer(con, user_id):
        row = con.execute("SELECT id, role, active, discord_id, display_name FROM users WHERE id=?",
                          (int(user_id),)).fetchone()
        if not row or not row["active"]:
            raise PermissionError("Unknown or inactive account.")
        return dict(row)

    def _admin(self, con, actor_id):
        viewer = self._viewer(con, actor_id)
        if not is_admin_role(viewer["role"]):
            raise PermissionError("Only the GM manages the items.")
        return viewer

    @staticmethod
    def _sheet(con, sheet_id):
        row = con.execute("SELECT * FROM character_sheets WHERE id=?", (int(sheet_id),)).fetchone()
        if not row:
            raise ValueError("Ficha not found.")
        return dict(row)

    @staticmethod
    def _owns(viewer, sheet):
        own = str(viewer.get("discord_id") or "").strip()
        return bool(own) and own == str(sheet.get("owner_discord_id") or "")

    def _can_use(self, con, actor_id, sheet):
        viewer = self._viewer(con, actor_id)
        if not (is_admin_role(viewer["role"]) or self._owns(viewer, sheet)):
            raise PermissionError("That ficha belongs to someone else.")
        return viewer

    def _item(self, con, row_id, lock=False):
        sql = ("SELECT s.*, t.name, t.kind, t.slot, t.spec_json, t.description, t.research_resources, "
               "t.research_data, t.active FROM sheet_items s JOIN item_types t ON t.id=s.item_type_id WHERE s.id=?")
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE OF s"
        row = con.execute(sql, (int(row_id),)).fetchone()
        if not row:
            raise ValueError("That item is no longer in the inventory.")
        return dict(row)

    # ------------------------------------------------------------ catalog
    def item_types(self, actor_id, include_inactive=True):
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            rows = con.execute("SELECT * FROM item_types ORDER BY kind, LOWER(name)").fetchall()
            counts = {}
            for table in ("sheet_items", "storage_items"):       # (10.24: what's in a STORAGE is owned too)
                for row in con.execute(f"SELECT item_type_id, SUM(quantity) AS total FROM {table} "
                                       "GROUP BY item_type_id").fetchall():
                    counts[int(row["item_type_id"])] = counts.get(int(row["item_type_id"]), 0) + int(row["total"])
            sold = {}
            for row in con.execute("SELECT name, item_type_id FROM arsenal_items WHERE item_type_id IS NOT NULL"
                                   ).fetchall():
                sold.setdefault(int(row["item_type_id"]), []).append(row["name"])
        items = []
        for row in rows:
            item = _type_row(row)
            if not item["active"] and not (include_inactive and is_admin_role(viewer["role"])):
                continue
            item["owned"] = counts.get(int(item["id"]), 0)
            item["arsenal"] = sold.get(int(item["id"]), [])        # 10.23.1: sold in the ARSENAL as...
            items.append(item)
        return items

    def save_item_type(self, actor_id, name, kind, slot="", description="", spec=None, research_resources=0,
                       research_data=0, active=True, type_id=None, keep_spec=False):
        """``keep_spec`` (an edit only): ``spec`` is ignored and the stored one is kept, read inside this same
        save (so a change made meanwhile on the PC is never overwritten by a stale copy)."""
        name = _text(name, MAX_NAME)
        if not name or not NAME_RE.match(name):
            raise ValueError(f"Give the item a name (up to {MAX_NAME} letters).")
        kind = str(kind or "").upper().replace("Í", "I")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            if keep_spec and type_id is not None:
                sql = "SELECT spec_json FROM item_types WHERE id=?"
                if getattr(self.db, "is_postgres", False):
                    sql += " FOR UPDATE"
                stored = con.execute(sql, (int(type_id),)).fetchone()
                if not stored:
                    raise ValueError("That item is no longer in the catalog.")
                try:
                    spec = json.loads(stored["spec_json"] or "{}")
                except ValueError:
                    spec = {}
            slot, clean = clean_spec(kind, slot, spec, con)
            resources = _whole(research_resources, 0, MAX_RESEARCH_VALUE, "RESOURCES for research")
            data = _whole(research_data, 0, MAX_RESEARCH_VALUE, "DATA for research")
            same = con.execute("SELECT id FROM item_types WHERE LOWER(name)=LOWER(?)", (name,)).fetchone()
            if same and (type_id is None or int(same["id"]) != int(type_id)):
                raise ValueError(f"There is already an item called {name}.")
            values = (name, kind, slot, _text(description, MAX_DESCRIPTION),
                      json.dumps(clean, ensure_ascii=False), resources, data, 1 if active else 0, _now())
            if type_id is None:
                total = con.execute("SELECT COUNT(*) AS n FROM item_types").fetchone()["n"]
                if int(total) >= MAX_ITEM_TYPES:
                    raise ValueError(f"The catalog holds at most {MAX_ITEM_TYPES} items.")
                cursor = con.execute(
                    "INSERT INTO item_types(name,kind,slot,description,spec_json,research_resources,research_data,"
                    "active,updated_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id", values + (_now(),))
                return int(cursor.fetchone()[0])
            old = con.execute("SELECT * FROM item_types WHERE id=?", (int(type_id),)).fetchone()
            if not old:
                raise ValueError("That item is no longer in the catalog.")
            con.execute(
                "UPDATE item_types SET name=?,kind=?,slot=?,description=?,spec_json=?,research_resources=?,"
                "research_data=?,active=?,updated_at=? WHERE id=?", values + (int(type_id),))
            if old["slot"] != slot:
                # It goes somewhere else now: unequip it, the owner equips it again.
                con.execute("UPDATE sheet_items SET equipped=0 WHERE item_type_id=?", (int(type_id),))
            for sheet in con.execute("SELECT DISTINCT sheet_id FROM sheet_items WHERE item_type_id=?",
                                     (int(type_id),)).fetchall():
                sync_sheet_items(con, sheet["sheet_id"], "APP:ITEMS")
            sync_catalog_item(con, int(type_id))         # 10.23.1: the ARSENAL item it is, too
            return int(type_id)

    def delete_item_type(self, actor_id, type_id):
        """Deleted when no ficha has it; otherwise it is retired (kept by
        whoever has it, no longer given). Returns 'deleted' / 'retired'."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            sold = con.execute("SELECT name FROM arsenal_items WHERE item_type_id=?", (int(type_id),)).fetchone()
            if sold:
                raise ValueError(f"It is the ARSENAL's {sold['name']}: delete or deactivate it there "
                                 "(RESOURCES > CATALOG).")
            if con.execute("SELECT 1 FROM sheet_items WHERE item_type_id=? LIMIT 1", (int(type_id),)).fetchone() \
                    or con.execute("SELECT 1 FROM storage_items WHERE item_type_id=? LIMIT 1",
                                   (int(type_id),)).fetchone():
                con.execute("UPDATE item_types SET active=0, updated_at=? WHERE id=?", (_now(), int(type_id)))
                return "retired"
            con.execute("DELETE FROM item_types WHERE id=?", (int(type_id),))
            return "deleted"

    # ---------------------------------------------------------- inventory
    def inventory(self, sheet_id, actor_id):
        with self.db.connect() as con:
            sheet = self._sheet(con, sheet_id)
            viewer = self._can_use(con, actor_id, sheet)
            rows = con.execute(
                "SELECT s.*, t.name, t.kind, t.slot, t.spec_json, t.description, t.research_resources, "
                "t.research_data, t.active FROM sheet_items s JOIN item_types t ON t.id=s.item_type_id "
                "WHERE s.sheet_id=? ORDER BY s.equipped DESC, t.kind, LOWER(t.name), s.id", (int(sheet_id),)
            ).fetchall()
            account = con.execute("SELECT id, display_name FROM users WHERE discord_id=? AND active=1",
                                  (_discord_text(sheet["owner_discord_id"]),)).fetchone() \
                if sheet["owner_discord_id"] else None
        items = []
        for row in rows:
            item = _type_row({key: row[key] for key in row.keys()})
            item["id"], item["type_id"] = int(row["id"]), int(row["item_type_id"])
            item["state"] = _state(row)
            item["equipped"] = bool(row["equipped"])
            item["quantity"] = int(row["quantity"])
            keys = row.keys()
            item["uses_left"] = row["uses_left"] if "uses_left" in keys else None
            item["ops_left"] = row["ops_left"] if "ops_left" in keys else None
            item["arsenal_item_id"] = row["arsenal_item_id"] if "arsenal_item_id" in keys else None
            item["life"] = life_text(item["uses_left"], item["ops_left"])
            loads = item["spec"].get("cargas") or []
            item["load"] = item["state"].get("carga") or (loads[0]["nome"] if loads else "")
            items.append(item)
        return {"sheet_id": int(sheet_id), "sheet_name": sheet["name"], "items": items,
                "admin": is_admin_role(viewer["role"]),
                "research_account": dict(account) if account else None}

    def give_item(self, sheet_id, type_id, quantity, actor_id, source=""):
        """The GM gives a ficha an item (mission loot)."""
        quantity = _whole(quantity, 1, MAX_STACK, "Quantity")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            sheet = self._sheet(con, sheet_id)
            item_type = con.execute("SELECT * FROM item_types WHERE id=?", (int(type_id),)).fetchone()
            if not item_type:
                raise ValueError("That item is no longer in the catalog.")
            stackable = not item_type["slot"]          # weapons / gear: one row each (each has its own load)
            source = _text(source, 80)
            uses, duration = _life(item_type["spec_json"])
            if stackable:
                existing = con.execute("SELECT id, quantity FROM sheet_items WHERE sheet_id=? AND item_type_id=?",
                                       (int(sheet_id), int(type_id))).fetchone()
                if existing:
                    con.execute("UPDATE sheet_items SET quantity=?, updated_at=? WHERE id=?",
                                (min(MAX_STACK, int(existing["quantity"]) + quantity), _now(), int(existing["id"])))
                    self._log(con, sheet, f"{item_type['name']} ×{quantity}" + (f" ({source})" if source else ""))
                    return int(existing["id"])
                rows = [quantity]
            else:
                rows = [1] * quantity
            first = None
            for amount in rows:
                cursor = con.execute(
                    "INSERT INTO sheet_items(sheet_id,item_type_id,quantity,equipped,state_json,source,created_at,"
                    "updated_at,uses_left,ops_left) VALUES(?,?,?,0,'{}',?,?,?,?,?) RETURNING id",
                    (int(sheet_id), int(type_id), amount, source, _now(), _now(), uses, duration))
                new_id = int(cursor.fetchone()[0])            # (always fetched: SQLite keeps the INSERT open)
                first = first or new_id
            self._log(con, sheet, f"{item_type['name']} ×{quantity}" + (f" ({source})" if source else ""))
            return first

    @staticmethod
    def _log(con, sheet, text):
        """A notification to the ficha's player: new loot."""
        account = con.execute("SELECT id FROM users WHERE discord_id=? AND active=1",
                              (_discord_text(sheet["owner_discord_id"]),)).fetchone() \
            if sheet.get("owner_discord_id") else None
        if account:
            con.execute(
                "INSERT INTO user_notifications(user_id,title,body,category,created_at) VALUES(?,?,?,?,?)",
                (int(account["id"]), "New item", f"{sheet['name']} got {text}. FICHAS > INVENTÁRIO.", "ITEMS",
                 _now()))

    def remove_item(self, row_id, quantity, actor_id):
        quantity = _whole(quantity, 1, MAX_STACK, "Quantity")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            item = self._item(con, row_id, lock=True)
            self._take(con, item, quantity)
            sync_sheet_items(con, item["sheet_id"], "APP:ITEMS")

    @staticmethod
    def _take(con, item, quantity):
        left = int(item["quantity"]) - int(quantity)
        if left > 0:
            con.execute("UPDATE sheet_items SET quantity=?, updated_at=? WHERE id=?", (left, _now(), int(item["id"])))
        else:
            con.execute("DELETE FROM sheet_items WHERE id=?", (int(item["id"]),))
        return max(0, left)

    def equip(self, row_id, actor_id, equipped=True):
        """Equip (or take off) one item. The slot's other item comes off; two
        APETRECHOS at most."""
        with self.db.connect() as con:
            item = self._item(con, row_id, lock=True)
            sheet = self._sheet(con, item["sheet_id"])
            self._can_use(con, actor_id, sheet)
            if equipped:
                if not item["slot"]:
                    raise ValueError(f"{item['name']} isn't worn or held: USE it or keep it.")
                if item["slot"] == "apetrechos":
                    worn = con.execute(
                        "SELECT s.id FROM sheet_items s JOIN item_types t ON t.id=s.item_type_id WHERE s.sheet_id=? "
                        "AND s.equipped=1 AND t.slot='apetrechos' AND s.id<>? ORDER BY s.updated_at, s.id",
                        (int(item["sheet_id"]), int(row_id))).fetchall()
                    for extra in worn[:max(0, len(worn) - MAX_APETRECHOS + 1)]:
                        con.execute("UPDATE sheet_items SET equipped=0 WHERE id=?", (int(extra["id"]),))
                else:
                    con.execute(
                        "UPDATE sheet_items SET equipped=0 WHERE sheet_id=? AND id<>? AND item_type_id IN "
                        "(SELECT id FROM item_types WHERE slot=?)", (int(item["sheet_id"]), int(row_id), item["slot"]))
            con.execute("UPDATE sheet_items SET equipped=?, updated_at=? WHERE id=?",
                        (1 if equipped else 0, _now(), int(row_id)))
            sync_sheet_items(con, item["sheet_id"], "APP:ITEMS")
            return bool(equipped)

    def _live_pin(self, con, sheet_id):
        """The ficha's pin in a live battle (to log there), or None."""
        return con.execute(
            "SELECT p.* FROM battle_pins p JOIN battle_sessions s ON s.id=p.session_id "
            "WHERE p.sheet_id=? AND s.status='BATTLE' ORDER BY s.id DESC LIMIT 1", (int(sheet_id),)).fetchone()

    def _battle_line(self, con, sheet_id, line):
        pin = self._live_pin(con, sheet_id)
        if pin is None:
            return
        try:
            from .battle import BattleService
        except ImportError:
            from battle import BattleService
        BattleService._touch(con, pin["session_id"], [] if pin["hidden"] else [line])

    def _write_vitals(self, con, sheet, data, label):
        data = normalize_ficha(data)
        write_sheet(con, sheet, data, label)
        # A pin of this ficha in a live battle shows the same VIDA.
        con.execute("UPDATE battle_pins SET hp=? WHERE sheet_id=?", (int(data["vida_atual"]), int(sheet["id"])))

    def use_item(self, row_id, actor_id):
        """USE a consumable: its effect on the ficha, one unit spent."""
        with self.db.connect() as con:
            item = self._item(con, row_id, lock=True)
            sheet = self._sheet(con, item["sheet_id"])
            self._can_use(con, actor_id, sheet)
            spec = json.loads(item["spec_json"] or "{}")
            use = spec.get("uso") or {}
            if item["kind"] != "CONSUMIVEL" or not use:
                raise ValueError(f"{item['name']} isn't used up: equip it, keep it or give it to research.")
            data = ficha_data(sheet["data_json"])
            notes = []
            if use.get("vida"):
                _rolled, amount = rolar_expr(use["vida"], "quantitativo", self.rng, attributes=data["atributos"])
                amount = max(0, int(amount))
                data["vida_atual"] = min(int(data["vida"]), int(data["vida_atual"]) + amount)
                notes.append(f"+{amount} VIDA")
            if use.get("fv"):
                _rolled, amount = rolar_expr(use["fv"], "quantitativo", self.rng, attributes=data["atributos"])
                amount = max(0, int(amount))
                data["forca_vontade_atual"] = min(int(data["forca_vontade"]), int(data["forca_vontade_atual"]) + amount)
                notes.append(f"+{amount} FV")
            if use.get("remove"):
                removed = self._remove_condition(con, item["sheet_id"], use["remove"])
                notes.append(f"{use['remove']} removed" if removed else f"no {use['remove']} to remove")
            self._write_vitals(con, sheet, data, "APP:ITEMS")
            spent = spend_use(con, item)
            if spent:
                notes.append(spent)
            text = f"{sheet['name']} uses {item['name']}: " + ", ".join(notes)
            self._battle_line(con, item["sheet_id"], text)
            return text

    def _remove_condition(self, con, sheet_id, name):
        pin = self._live_pin(con, sheet_id)
        if pin is None:
            return False
        try:
            conditions = json.loads(pin["conditions_json"] or "[]")
        except (ValueError, TypeError):
            conditions = []
        kept = [entry for entry in conditions if str((entry or {}).get("name", "")).upper() != name]
        if len(kept) == len(conditions):
            return False
        con.execute("UPDATE battle_pins SET conditions_json=? WHERE id=?",
                    (json.dumps(kept, ensure_ascii=False), int(pin["id"])))
        return True

    def donate_item(self, row_id, quantity, actor_id):
        """Give items to research: their RESOURCES / DATA go to the ficha
        owner's LSH account. Returns {resources, data, account}."""
        quantity = _whole(quantity, 1, MAX_STACK, "Quantity")
        with self.db.connect() as con:
            item = self._item(con, row_id, lock=True)
            sheet = self._sheet(con, item["sheet_id"])
            self._can_use(con, actor_id, sheet)
            if quantity > int(item["quantity"]):
                raise ValueError(f"There are only {item['quantity']} of {item['name']}.")
            account = con.execute("SELECT id, display_name FROM users WHERE discord_id=? AND active=1",
                                  (_discord_text(sheet["owner_discord_id"]),)).fetchone() \
                if sheet["owner_discord_id"] else None
            if account is None:
                raise ValueError("This ficha has no player account linked (its Discord): research goes to a "
                                 "player's RESOURCES / DATA.")
            resources = int(item["research_resources"] or 0) * quantity
            data_points = int(item["research_data"] or 0) * quantity
            if not resources and not data_points:
                raise ValueError(f"{item['name']} is worth nothing to research (the GM sets its value).")
            user_id = int(account["id"])
            if not con.execute("SELECT 1 FROM user_economy WHERE user_id=?", (user_id,)).fetchone():
                con.execute("INSERT INTO user_economy(user_id,resources_balance,data_balance,updated_at) "
                            "VALUES(?,0,0,?)", (user_id, _now()))
            con.execute("UPDATE user_economy SET resources_balance=resources_balance+?, data_balance=data_balance+?, "
                        "updated_at=? WHERE user_id=?", (resources, data_points, _now(), user_id))
            reason = f"Research: {quantity}× {item['name']} ({sheet['name']})"
            for currency, amount in (("RESOURCES", resources), ("DATA", data_points)):
                if amount:
                    con.execute("INSERT INTO economy_ledger(user_id,currency,amount,reason,actor_id,created_at) "
                                "VALUES(?,?,?,?,?,?)", (user_id, currency, amount, reason, int(actor_id), _now()))
            if item["equipped"] and quantity >= int(item["quantity"]):
                con.execute("UPDATE sheet_items SET equipped=0 WHERE id=?", (int(row_id),))
            self._take(con, item, quantity)
            sync_sheet_items(con, item["sheet_id"], "APP:ITEMS")
            return {"resources": resources, "data": data_points, "account": account["display_name"]}

    def set_load(self, row_id, load, actor_id):
        """Change what the item is loaded with (the Blood Revolver's blood):
        pays the item's change cost (its VIDA / FV) now."""
        with self.db.connect() as con:
            item = self._item(con, row_id, lock=True)
            sheet = self._sheet(con, item["sheet_id"])
            self._can_use(con, actor_id, sheet)
            spec = json.loads(item["spec_json"] or "{}")
            loads = spec.get("cargas") or []
            wanted = next((entry for entry in loads if entry["nome"] == load), None)
            if wanted is None:
                raise ValueError(f"{item['name']} has no load called {load}.")
            state = _state(item)
            current = state.get("carga") or (loads[0]["nome"] if loads else "")
            if current == wanted["nome"]:
                return f"{item['name']} already holds {current}."
            data = ficha_data(sheet["data_json"])
            note = ""
            cost = spec.get("troca")
            if cost:
                low = cost_range(cost, data["atributos"])
                if int(data["forca_vontade_atual"]) < low["FV"][0]:
                    raise ValueError(f"Changing it costs {cost}: not enough FV.")
                if low["VIDA"][0] and int(data["vida_atual"]) <= low["VIDA"][0]:
                    raise ValueError(f"Changing it costs {cost}: it would knock {sheet['name']} out.")
                paid = roll_cost(cost, self.rng, data["atributos"])
                if paid["VIDA"] and paid["VIDA"] >= int(data["vida_atual"]):
                    raise ValueError(f"The cost came out {paid['VIDA']} VIDA: it would knock {sheet['name']} out. "
                                     "Nothing was spent.")
                if paid["FV"] > int(data["forca_vontade_atual"]):
                    raise ValueError(f"The cost came out {paid['FV']} FV: not enough. Nothing was spent.")
                data["vida_atual"] = int(data["vida_atual"]) - paid["VIDA"]
                data["forca_vontade_atual"] = int(data["forca_vontade_atual"]) - paid["FV"]
                note = cost_note(paid)
                self._write_vitals(con, sheet, data, "APP:ITEMS")
            state["carga"] = wanted["nome"]
            con.execute("UPDATE sheet_items SET state_json=?, updated_at=? WHERE id=?",
                        (json.dumps(state, ensure_ascii=False), _now(), int(row_id)))
            sync_sheet_items(con, item["sheet_id"], "APP:ITEMS")
            text = f"{sheet['name']} loads {item['name']} with {wanted['nome']}" + (f" ({note})" if note else "")
            self._battle_line(con, item["sheet_id"], text)
            return text

    # ------------------------------------------------- 10.24: STORAGE
    # order.txt: "make a storage tab, both for all the players joined storage
    # that anyone can take and contribute and a personal storage that doesn't
    # waste the items durations and keeps it safe". Nothing in a STORAGE wears.
    def my_fichas(self, actor_id, own_only=False):
        """The fichas the viewer can put items in / take them out of (the GM:
        all of them, unless ``own_only``), the main one (★) first: [{id, name, main}]."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            if is_admin_role(viewer["role"]) and not own_only:
                rows = con.execute("SELECT id, name, data_json FROM character_sheets ORDER BY LOWER(name), id"
                                   ).fetchall()
            else:
                owned = _account_fichas(con, viewer["id"])
                marks = ",".join("?" for _ in owned)
                rows = con.execute(f"SELECT id, name, data_json FROM character_sheets WHERE id IN ({marks}) "
                                   "ORDER BY id", tuple(owned)).fetchall() if owned else []
        fichas = [{"id": int(row["id"]), "name": row["name"],
                   "main": bool(ficha_data(row["data_json"]).get("principal"))} for row in rows]
        return fichas if is_admin_role(viewer["role"]) and not own_only else             sorted(fichas, key=lambda ficha: not ficha["main"])

    def storage(self, actor_id):
        """{'mine': [...], 'shared': [...]}: the viewer's STORAGE and the shared one."""
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            rows = con.execute(
                "SELECT s.*, t.name, t.kind, t.slot, t.spec_json, t.description, t.research_resources, "
                "t.research_data, t.active, u.display_name AS added_by_name FROM storage_items s "
                "JOIN item_types t ON t.id=s.item_type_id LEFT JOIN users u ON u.id=s.added_by "
                "WHERE s.owner_id IS NULL OR s.owner_id=? ORDER BY t.kind, LOWER(t.name), s.id",
                (int(viewer["id"]),)).fetchall()
        mine, shared = [], []
        for row in rows:
            item = _type_row({key: row[key] for key in row.keys()})
            item.update({"id": int(row["id"]), "type_id": int(row["item_type_id"]), "quantity": int(row["quantity"]),
                         "uses_left": row["uses_left"], "ops_left": row["ops_left"],
                         "arsenal_item_id": row["arsenal_item_id"], "added_by": row["added_by_name"] or "",
                         "life": life_text(row["uses_left"], row["ops_left"]), "state": _state(row)})
            (shared if row["owner_id"] is None else mine).append(item)
        return {"mine": mine, "shared": shared}

    def _not_in_battle(self, con, sheet):
        if self._live_pin(con, sheet["id"]) is not None:
            raise ValueError(f"{sheet['name']} is in a battle: the STORAGE is back at the base (after the fight).")

    def store_item(self, row_id, quantity, actor_id, shared=False):
        """Items from a ficha's INVENTÁRIO into its player's STORAGE (or the
        shared one). Returns a short text."""
        quantity = _whole(quantity, 1, MAX_STACK, "Quantity")
        with self.db.connect() as con:
            item = self._item(con, row_id, lock=True)
            sheet = self._sheet(con, item["sheet_id"])
            viewer = self._can_use(con, actor_id, sheet)
            self._not_in_battle(con, sheet)
            if quantity > int(item["quantity"]):
                raise ValueError(f"There are only {item['quantity']} of {item['name']}.")
            owner = None
            if not shared:
                account = _owner_account(con, sheet)
                if account is None:
                    raise ValueError(f"{sheet['name']} has no player account linked (its Discord): use the "
                                     "SHARED STORAGE.")
                owner = int(account["id"])
            put_in_storage(con, owner, item["item_type_id"], quantity, item["uses_left"], item["ops_left"],
                           item["arsenal_item_id"], item["state_json"], int(viewer["id"]))
            if item["equipped"] and quantity >= int(item["quantity"]):
                con.execute("UPDATE sheet_items SET equipped=0 WHERE id=?", (int(row_id),))
            self._take(con, item, quantity)
            sync_sheet_items(con, item["sheet_id"], "APP:ITEMS")
            where = "the SHARED STORAGE" if shared else "the STORAGE"
            return f"{item['name']} ×{quantity}: from {sheet['name']} into {where}"

    def take_from_storage(self, storage_id, sheet_id, quantity, actor_id):
        """Items from a STORAGE into a ficha's INVENTÁRIO (your own STORAGE:
        only you; the shared one: anyone)."""
        quantity = _whole(quantity, 1, MAX_STACK, "Quantity")
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            sql = ("SELECT s.*, t.name, t.slot FROM storage_items s JOIN item_types t "
                   "ON t.id=s.item_type_id WHERE s.id=?")
            if getattr(self.db, "is_postgres", False):
                sql += " FOR UPDATE OF s"                 # (two players taking the last one at once)
            row = con.execute(sql, (int(storage_id),)).fetchone()
            if row is None:
                raise ValueError("That item is no longer in the STORAGE (someone took it).")
            row = dict(row)
            if row["owner_id"] is not None and int(row["owner_id"]) != int(viewer["id"]):
                raise PermissionError("That is someone else's STORAGE.")
            if quantity > int(row["quantity"]):
                raise ValueError(f"There are only {row['quantity']} of {row['name']}.")
            sheet = self._sheet(con, sheet_id)
            self._can_use(con, actor_id, sheet)
            self._not_in_battle(con, sheet)
            account = _owner_account(con, sheet)
            if row["arsenal_item_id"] and account is not None:
                self._fits_tier(con, account, int(row["arsenal_item_id"]), quantity)
            kind = con.execute("SELECT * FROM item_types WHERE id=?", (int(row["item_type_id"]),)).fetchone()
            put_units(con, sheet["id"], kind, quantity, row["uses_left"], row["ops_left"], row["arsenal_item_id"],
                      "STORAGE", row["state_json"] or "{}")
            if quantity >= int(row["quantity"]):
                con.execute("DELETE FROM storage_items WHERE id=?", (int(storage_id),))
            else:
                con.execute("UPDATE storage_items SET quantity=quantity-?, updated_at=? WHERE id=?",
                            (quantity, _now(), int(storage_id)))
            return f"{row['name']} ×{quantity}: into {sheet['name']}'s INVENTÁRIO"

    @staticmethod
    def _fits_tier(con, account, arsenal_id, quantity):
        """The grade's limit of items of a tier carried at once (RESOURCES >
        CATALOG / ACCESS RULES) holds for items taken out of a STORAGE too."""
        item = con.execute("SELECT name, tier FROM arsenal_items WHERE id=?", (int(arsenal_id),)).fetchone()
        user = con.execute("SELECT credit_grade FROM users WHERE id=?", (int(account["id"]),)).fetchone()
        if item is None or user is None:
            return
        grade = str(user["credit_grade"] or "RECRUTA").upper()
        cap = con.execute("SELECT max_items FROM arsenal_grade_tier_limits WHERE credit_grade=? AND tier=?",
                          (grade, int(item["tier"]))).fetchone()
        if cap is None:
            return
        used = owned_arsenal_tiers(con, account["id"]).get(int(item["tier"]), 0)
        used += sum(int(r["quantity"]) for r in con.execute(
            "SELECT l.quantity FROM user_loadout l JOIN arsenal_items a ON a.id=l.item_id "
            "WHERE l.user_id=? AND a.tier=?", (int(account["id"]), int(item["tier"]))).fetchall())
        if used + int(quantity) > int(cap["max_items"]):
            raise PermissionError(f"{item['name']}: {grade} carries at most {cap['max_items']} tier "
                                  f"{item['tier']} item(s) ({used} already, the cart counts too).")
