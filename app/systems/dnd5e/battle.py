"""D&D battles on LSH's board. ``DndBattleService`` is the shared battle
service (maps, fog, doors, pins, turn order, conditions) with D&D's rules: no
operation needed, d20 + DES, action / bonus / reaction, attacks against the
CA, saves, areas, typed damage, concentration, death saves.

A pin is a D&D sheet, a stat block (its own copy) or neither; which one is in
``system_pins``. ``battle_pins.sheet_id`` (a Motus ficha) stays empty, so the
Motus perks, FV and gear never apply."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager

from . import combat, monsters, rules
from .content import Bestiary
from .sheets import SheetService

try:
    from battle import GM_ONLY, PIN_KINDS, BattleService, _now, _stored, clean_conditions, fog_of, hidden_by_fog, \
        initiative_order, pin_state, tiles_of
    from database import is_admin_role
    from targeting import Board, distance, line, resolve
except ImportError:                       # (imported as app.systems)
    from ...battle import GM_ONLY, PIN_KINDS, BattleService, _now, _stored, clean_conditions, fog_of, hidden_by_fog, \
        initiative_order, pin_state, tiles_of
    from ...database import is_admin_role
    from ...targeting import Board, distance, line, resolve

ACTIONS = {"correr": "correu", "desengajar": "se desengajou", "esquivar": "se esquiva", "ajudar": "ajuda",
           "esconder": "se esconde", "outra": "usou a ação"}
COSTS = {"acao": "a ação", "bonus": "a ação bônus", "reacao": "a reação"}
MAX_PINS_AT_ONCE = 20


class DndBattleService(BattleService):
    KEPT_FLAGS = (*BattleService.KEPT_FLAGS, "repete", "conc")

    def __init__(self, database, rng=None):
        super().__init__(database, rng)
        self._local = threading.local()

    @contextmanager
    def _known(self, session_id):
        """While it lasts, what the session's pins are is read once (a query
        per pin is slow over the VPN). What changes a sheet reads it again."""
        before = getattr(self._local, "bulk", None)
        with self.db.connect() as con:
            links = {int(row["pin_id"]): row for row in con.execute(
                "SELECT * FROM system_pins WHERE session_id=?", (int(session_id),)).fetchall()}
            sheets = {int(row["id"]): dict(row) for row in con.execute(
                "SELECT * FROM system_sheets WHERE system='dnd5e' AND id IN "
                "(SELECT sheet_id FROM system_pins WHERE session_id=?)", (int(session_id),)).fetchall()}
        self._local.bulk = {"links": links, "sheets": sheets}
        try:
            yield
        finally:
            self._local.bulk = before

    @contextmanager
    def _known_of(self, pin_id):
        with self.db.connect() as con:
            session_id = self._pin(con, pin_id)["session_id"]
        with self._known(session_id):
            yield

    # ------------------------------------------------------------ who a pin is
    def _link(self, con, pin):
        bulk = getattr(self._local, "bulk", None)
        if bulk is not None and int(pin["id"]) in bulk["links"]:
            row = bulk["links"][int(pin["id"])]
            block = _stored(row["data_json"], dict, {})
            return (int(row["sheet_id"]) if row["sheet_id"] else None), (monsters.normalize(block) if block else None)
        row = con.execute("SELECT sheet_id, data_json FROM system_pins WHERE pin_id=?", (int(pin["id"]),)).fetchone()
        if not row:
            return None, None
        block = _stored(row["data_json"], dict, {})
        return (int(row["sheet_id"]) if row["sheet_id"] else None), (monsters.normalize(block) if block else None)

    def _sheet_row(self, con, sheet_id, lock=False):
        bulk = getattr(self._local, "bulk", None)
        if bulk is not None and not lock and int(sheet_id) in bulk["sheets"]:
            return dict(bulk["sheets"][int(sheet_id)])
        sql = "SELECT * FROM system_sheets WHERE id=? AND system='dnd5e'"
        if lock and getattr(self.db, "is_postgres", False):
            sql += " FOR UPDATE"             # (its player may be saving it on the FICHAS page)
        row = con.execute(sql, (int(sheet_id),)).fetchone()
        if bulk is not None and row:
            bulk["sheets"][int(sheet_id)] = dict(row)
        return dict(row) if row else None

    def _who(self, con, pin, lock=False):
        """Everything the rules need of a pin, read now (``lock``: to change
        its sheet)."""
        sheet_id, block = self._link(con, pin)
        row = self._sheet_row(con, sheet_id, lock) if sheet_id else None
        conditions = clean_conditions(_stored(pin.get("conditions_json"), list, []))
        who = {"pin": pin, "sheet": None, "row": None, "block": None, "conditions": conditions,
               "have": combat.names(conditions), "hp": int(pin["hp"]), "max": int(pin["max_hp"]), "ca": 10,
               "mods": {key: 0 for key in rules.ABILITIES}, "saves": {key: 0 for key in rules.ABILITIES}, "init": 0,
               "prof": 2, "exaustao": 0, "res": (), "vul": (), "imu": (), "imu_cond": (), "squares": None}
        if row:
            data = SheetService._data(row)
            d = rules.derived(data)
            who.update(sheet=data, row=row, hp=data["pv_atual"], max=d["pv_max"], ca=d["ca"], mods=d["mods"],
                       saves=d["saves"], init=d["iniciativa"], prof=d["proficiencia"], exaustao=data["exaustao"],
                       squares=combat.squares(d["deslocamento"]), state=d["estado"])
            if data["pv_atual"] <= 0:
                who["have"] = who["have"] | {"INCONSCIENTE"}
        elif block:
            d = monsters.numbers(block)
            who.update(block=block, ca=d["ca"], mods=d["mods"], saves=d["saves"], init=d["iniciativa"],
                       prof=d["proficiencia"], res=block["resistencias"], vul=block["vulnerabilidades"],
                       imu=block["imunidades"], imu_cond=block["imune_condicoes"], squares=d["quadrados"])
        return who

    def _live_hp(self, con, pin, sheets=None):
        sheet_id, _block = self._link(con, pin)
        row = self._sheet_row(con, sheet_id) if sheet_id else None
        if row:
            data = SheetService._data(row)
            return data["pv_atual"], rules.max_hp(data), None
        return int(pin["hp"]), int(pin["max_hp"]), None

    def _perks(self, con, pin):
        """The only "perk" D&D has: the initiative bonus (DES)."""
        return {"iniciativa": self._who(con, pin)["init"]} if pin else {}

    def _write_sheet(self, con, who):
        text = json.dumps(rules.normalize(who["sheet"]), ensure_ascii=False)
        con.execute("UPDATE system_sheets SET data_json=?, version=version+1, updated_at=?, updated_by='BATALHA' "
                    "WHERE id=?", (text, _now(), int(who["row"]["id"])))
        bulk = getattr(self._local, "bulk", None)
        if bulk is not None and int(who["row"]["id"]) in bulk["sheets"]:
            bulk["sheets"][int(who["row"]["id"])]["data_json"] = text

    @staticmethod
    def _event(con, session_id, event_type, **payload):
        BattleService._event(con, session_id, event_type, sistema="dnd5e", **payload)

    def _hit_event(self, con, session, pin, target, label, total, state, formula=""):
        """What the map animates and Discord hears (never of a hidden pin)."""
        if not pin["hidden"] and not target["hidden"]:
            self._event(con, session["id"], "DAMAGE", name=pin["name"], target=target["name"], label=label,
                        total=total, state=state, expr=formula or "—", details=[str(total)])

    def _initiative_d20(self, con, pin_id):
        """A DES check: with disadvantage when exhausted, poisoned, frightened."""
        who = self._who(con, self._pin(con, pin_id))
        minus = who["exaustao"] >= 1 or bool(who["have"] & combat.BAD_CHECK)
        return rules.roll_d20(0, "desvantagem" if minus else "normal", self.rng)["natural"]

    def _set_hp(self, con, pin, value, exact=False):
        """``exact``: the GM typed that HP (temporary PV don't absorb it)."""
        who = self._who(con, pin, lock=True)
        before, value = pin_state(who["hp"], who["max"]), max(0, int(value))
        if who["sheet"] is not None:
            try:
                if value < who["hp"]:
                    kept = who["sheet"]["pv_temp"] if exact else 0
                    who["sheet"]["pv_temp"] -= kept
                    rules.damage(who["sheet"], who["hp"] - value)
                    who["sheet"]["pv_temp"] += kept
                elif value > who["hp"]:
                    rules.heal(who["sheet"], value - who["hp"])
            except ValueError:                     # (the dead don't heal)
                pass
            self._write_sheet(con, who)
            value = who["sheet"]["pv_atual"]
            self._check_concentration(con, pin, who["sheet"]["concentracao"], [])
        else:
            con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?", (value, _now(), int(pin["id"])))
        return before, pin_state(value, who["max"]), value, who["max"]

    # ------------------------------------------------------------ who sees it
    def _shared(self, con, session_id):
        row = con.execute("SELECT shared FROM system_battles WHERE session_id=?", (int(session_id),)).fetchone()
        return bool(row and row["shared"])

    def _can_view(self, con, session, viewer):
        if is_admin_role(viewer["role"]):
            return True
        if session["status"] != "BATTLE":
            return False
        return self._shared(con, session["id"]) or any(
            self._owns(con, pin, viewer) and not pin["hidden"] for pin in self._pins(con, session["id"]))

    def _live_rows(self, con):
        return [dict(row) for row in con.execute(
            "SELECT * FROM battle_sessions WHERE status='BATTLE' ORDER BY id DESC").fetchall()]

    def live_battle_on(self, con, user_id):
        viewer = self._viewer(con, user_id)
        for row in con.execute("SELECT * FROM battle_sessions WHERE status='BATTLE' ORDER BY id DESC").fetchall():
            if self._can_view(con, dict(row), viewer):
                return {"id": int(row["id"]), "title": row["title"]}
        return None

    def set_shared(self, session_id, shared, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._session(con, session_id)
            con.execute("DELETE FROM system_battles WHERE session_id=?", (int(session_id),))
            con.execute("INSERT INTO system_battles(session_id,shared) VALUES(?,?)",
                        (int(session_id), int(bool(shared))))
            self._touch(con, session_id)

    def session_version(self, session_id):
        base = super().session_version(session_id)
        if base is None:
            return None
        with self.db.connect() as con:
            row = con.execute("SELECT COALESCE(SUM(version),0) AS v FROM system_sheets WHERE id IN "
                              "(SELECT sheet_id FROM system_pins WHERE session_id=?)", (int(session_id),)).fetchone()
        return f"{base}:{row['v']}"

    def session_state(self, session_id, viewer_id):
        version = self.session_version(session_id)      # (read first: a change meanwhile only means one more load)
        with self._known(session_id):
            state = super().session_state(session_id, viewer_id)
            with self.db.connect() as con:
                rows = {int(row["id"]): row for row in self._pins(con, session_id)}
                pictures = {str(row["name"]): int(row["version"]) for row in con.execute(
                    "SELECT name, version FROM system_content WHERE system='dnd5e' AND kind='imagem'").fetchall()}
                for pin in state["pins"]:
                    row = rows.get(int(pin["id"]))
                    if row is None:
                        continue
                    pin["dnd"] = self._details(con, row, state["admin"] or pin.get("own"), pin["kind"])
                    pin["actions"] = self._actions(row) if pin.get("actions") is not None else None
                    sheet_id, _block = self._link(con, row)
                    if sheet_id and f"ficha-{sheet_id}" in pictures:
                        pin["token_sheet"], pin["token_version"] = sheet_id, pictures[f"ficha-{sheet_id}"]
                state["session"]["shared"] = self._shared(con, session_id)
        state["session"]["token"] = version
        return state

    def _details(self, con, pin, full, kind):
        who = self._who(con, pin)
        flags = self._turn(pin)
        shown = {"tipo": "ficha" if who["sheet"] else "monstro" if who["block"] else "pino",
                 "estado": who.get("state") or "", "oportunidades": flags["oport"] if full else []}
        if full or kind != "ENEMY":
            shown["ca"] = who["ca"]
        if full:
            shown["turno"] = flags
            shown["saves"], shown["mods"] = who["saves"], who["mods"]
            shown["ataques"] = [{"nome": a["nome"], "texto": a["texto"], "area": a["area"], "alcance": a["reach"],
                                 "tipo": a["kind"], "corpo": a["melee"],
                                 "descricao": a.get("descricao", "")}
                                for a in self._options(who)]
        if who["sheet"] is not None and full:
            data = who["sheet"]
            shown.update(sheet_id=int(who["row"]["id"]), pv_temp=data["pv_temp"], testes_morte=data["testes_morte"],
                         concentracao=data["concentracao"], exaustao=data["exaustao"],
                         espacos=rules.derived(data)["espacos"], espacos_usados=data["espacos_usados"],
                         pacto=rules.pact_magic(data), pacto_usado=data["pacto_usado"],
                         magias=[{"nome": s["nome"], "circulo": s["circulo"], "ritual": s["ritual"],
                                  "pronta": rules.ready(data, s), "area": combat.ability_of(s),
                                  "alvo": bool(s["ataque"] or s["save"] or s["dano"] or s["condicao"]),
                                  "raios": s["raios"],
                                  "alcance": combat.squares(s["alcance_m"])} for s in data["magias"]])
        if who["block"] and full:
            shown["bloco"] = who["block"]
        return shown

    # ------------------------------------------------------------ pins
    def _insert(self, con, session, kind, name, hp, max_hp, user_id, hidden, sheet_id, block, x=None, y=None):
        if kind not in PIN_KINDS:
            raise ValueError("O pino é PLAYER, ALLY ou ENEMY.")
        if x is None or y is None:
            x, y = self._free_cell(con, session)
        pin_id = int(con.execute(
            """INSERT INTO battle_pins(session_id,kind,name,user_id,grid_x,grid_y,hp,max_hp,hidden,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
            (int(session["id"]), kind, name[:40], user_id, int(x), int(y), int(hp), max(1, int(max_hp)),
             int(bool(hidden)), _now(), _now())).fetchone()[0])
        con.execute("INSERT INTO system_pins(pin_id,session_id,sheet_id,data_json) VALUES(?,?,?,?)",
                    (pin_id, int(session["id"]), sheet_id, json.dumps(block or {}, ensure_ascii=False)))
        events = [] if hidden else [f"{name[:40]} joined ({kind.lower()})"]
        pin = self._pin(con, pin_id)
        if session["status"] == "BATTLE" and not hidden and not self._awaits_player(con, pin):
            _roll, initiative = self._roll_pin(con, pin_id, kind, None)
            events.append(f"{pin['name']} initiative {initiative}")
        if kind == "PLAYER" and not hidden:
            self._reveal_around_players(con, session["id"])
        self._touch(con, session["id"], events)
        return pin_id

    def add_sheet(self, session_id, sheet_id, actor_id, kind="PLAYER", hidden=False):
        """A character's pin: its player acts with it."""
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)
            session, row = self._session(con, session_id), self._sheet_row(con, sheet_id)
            if row is None:
                raise ValueError("Essa ficha não existe mais.")
            if con.execute("SELECT 1 FROM system_pins WHERE session_id=? AND sheet_id=?",
                           (int(session_id), int(sheet_id))).fetchone():
                raise ValueError(f"{row['name']} já está neste mapa.")
            data = SheetService._data(row)
            return self._insert(con, session, str(kind).upper(), str(row["name"]), data["pv_atual"],
                                rules.max_hp(data), row["owner_user_id"], hidden, int(sheet_id), None)

    def add_monsters(self, session_id, name, actor_id, count=1, kind="ENEMY", hidden=False, roll_hp=False):
        count = int(count)
        if not 1 <= count <= MAX_PINS_AT_ONCE:
            raise ValueError(f"De 1 a {MAX_PINS_AT_ONCE} de uma vez.")
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)
            session = self._session(con, session_id)
            monster = Bestiary.pick(con, name)
            taken = {pin["name"] for pin in self._pins(con, session_id)}
            made = []
            for _ in range(count):
                label, number = monster["name"][:36], 1
                while label in taken:
                    number += 1
                    label = f"{monster['name'][:36]} {number}"
                taken.add(label)
                hp = monsters.roll_hp(monster["data"], self.rng) if roll_hp else monster["data"]["pv"]
                made.append(self._insert(con, session, str(kind).upper(), label, hp, hp, None, hidden, None,
                                         monster["data"]))
            return made

    def add_pin(self, session_id, kind, name, actor_id, max_hp=10, hp=None, user_id=None, preset_initiative=None,
                hidden=False, x=None, y=None, sheet_id=None):
        """A plain pin (no sheet, no stat block)."""
        if sheet_id:
            raise ValueError("Use a ficha de D&D.")
        return super().add_pin(session_id, kind, name, actor_id, max_hp, hp, user_id, preset_initiative, hidden, x, y)

    def _forget_pin(self, con, session_id, pin_id):
        super()._forget_pin(con, session_id, pin_id)
        con.execute("DELETE FROM system_pins WHERE pin_id=?", (int(pin_id),))

    def delete_session(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
        super().delete_session(session_id, actor_id)
        with self.db.connect() as con:
            for table in ("system_pins", "system_battles"):
                con.execute(f"DELETE FROM {table} WHERE session_id=?", (int(session_id),))

    def update_pin(self, pin_id, actor_id, hp_delta=None, **changes):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            linked = self._link(con, pin)[0] is not None
            if linked and (hp_delta is not None or "hp" in changes):
                hp, _max, _data = self._live_hp(con, pin)
                value = int(changes["hp"]) if "hp" in changes else hp + int(hp_delta)
                before, after, _hp, _m = self._set_hp(con, pin, value, exact="hp" in changes)
                events = []
                self._state_events(con, pin, before, after, events)
                self._touch(con, pin["session_id"], events)
        if linked:
            changes = {key: value for key, value in changes.items() if key not in ("hp", "max_hp")}
            hp_delta = None
            if not changes:
                return
        super().update_pin(pin_id, actor_id, hp_delta, **changes)

    # ------------------------------------------------------------ the turn
    def _turn(self, pin):
        """What the pin spent: {"acao", "bonus", "reacao", "ataques" left...}."""
        flags = self._flags(pin).get("dnd")
        flags = flags if isinstance(flags, dict) else {}
        return {"acao": bool(flags.get("acao")), "bonus": bool(flags.get("bonus")),
                "reacao": bool(flags.get("reacao")), "ataques": rules._int(flags.get("ataques"), 0, 0, 10),
                "atacou": bool(flags.get("atacou")), "correu": rules._int(flags.get("correu"), 0, 0, 10),
                "desengajou": bool(flags.get("desengajou")), "esquiva": bool(flags.get("esquiva")),
                "ajudado": bool(flags.get("ajudado")),
                "oport": [n for n in flags.get("oport") or [] if isinstance(n, int)],
                "recarga": [n for n in flags.get("recarga") or [] if isinstance(n, str)]}

    def _save_turn(self, con, pin, **changes):
        turn = {**self._turn(self._pin(con, pin["id"])), **changes}
        self._set_flag(con, pin, "dnd", turn)
        return turn

    def _actions(self, pin):
        turn = self._turn(pin)
        return {"standard": not turn["acao"], "extra": {}, "ran": bool(turn["correu"]), "bonus": not turn["bonus"],
                "reaction": not turn["reacao"], "attacks": turn["ataques"]}

    def _reset_actions(self, con, pin):
        self._save_turn(con, pin, acao=False, bonus=False, reacao=False, ataques=0, atacou=False, correu=0,
                        desengajou=False, esquiva=False, oport=[])

    @staticmethod
    def _fighting(session):
        return session["status"] == "BATTLE" and int(session["battle_round"] or 0) > 0

    def _spend(self, con, session, pin, admin, cost):
        """Spend the action / bonus action on the pin's turn, the reaction at
        any time. The GM is never refused."""
        if not self._fighting(session):
            return
        turn = self._turn(self._pin(con, pin["id"]))
        if cost != "reacao" and session.get("turn_pin_id") != pin["id"]:
            if admin:
                return
            raise ValueError("Espere o seu turno.")
        if turn[cost] and not admin:
            raise ValueError(f"{pin['name']} já usou {COSTS[cost]}.")
        self._save_turn(con, pin, **{cost: True})

    def _spend_attack(self, con, session, who, admin):
        """One attack: the action gives as many as the class's Ataque Extra."""
        if not self._fighting(session):
            return
        pin = who["pin"]
        turn = self._turn(self._pin(con, pin["id"]))
        if session.get("turn_pin_id") == pin["id"] and turn["acao"] and turn["ataques"] > 0:
            self._save_turn(con, pin, ataques=turn["ataques"] - 1, atacou=True)
            return
        fresh = not turn["acao"]
        self._spend(con, session, pin, admin, "acao")
        if session.get("turn_pin_id") == pin["id"] and fresh:
            count = combat.attacks_per_action(who["sheet"]) if who["sheet"] is not None else 1
            self._save_turn(con, pin, ataques=count - 1, atacou=True)

    def _speed(self, con, pin, data=None):
        who = self._who(con, pin)
        speed = super()._speed(con, pin) if who["squares"] is None else who["squares"]
        if who["have"] & combat.NO_MOVE or (who["sheet"] is not None and who["hp"] <= 0):
            return 0
        return speed // 2 if "CAÍDO" in who["have"] else speed      # (crawling costs twice as much)

    def _move_budget(self, con, session, pin):
        if session.get("turn_pin_id") == pin["id"] and pin.get("move_left") is not None:
            left = max(0, int(pin["move_left"]))
            return 0 if self._who(con, pin)["have"] & combat.NO_MOVE else left
        return self._speed(con, pin)

    def set_move_speed(self, pin_id, speed, actor_id):
        with self.db.connect() as con:
            if self._link(con, self._pin(con, pin_id)) != (None, None):
                return                             # (a sheet / stat block has its own deslocamento)
        super().set_move_speed(pin_id, speed, actor_id)

    def _able_ids(self, con, pins):
        able = set()
        for pin in initiative_order(pins):
            if pin["hidden"]:
                continue
            who = self._who(con, pin)
            # (someone dying still takes turns: the death saves)
            if (who["sheet"] is not None and who["state"] != "MORTO") or (who["sheet"] is None and who["hp"] > 0):
                able.add(pin["id"])
        return able

    def _next_actor(self, con, pins, current_id):
        able, ids = self._able_ids(con, pins), [pin["id"] for pin in initiative_order(pins)]
        if not able:
            return None
        start = ids.index(current_id) if current_id in ids else -1
        return next((ids[(start + step) % len(ids)] for step in range(1, len(ids) + 1)
                     if ids[(start + step) % len(ids)] in able), None)

    def _round_one_openers(self, con, pins):
        return []

    def start_battle(self, session_id, actor_id):
        with self.db.connect() as con:
            self._admin(con, actor_id)
            self._lock_session(con, session_id)
            session, pins = self._session(con, session_id), self._pins(con, session_id)
            if session["status"] == "BATTLE":
                raise ValueError("A batalha já começou.")
            if not any(not pin["hidden"] for pin in pins):
                raise ValueError("Coloque os pinos antes de começar.")
            events, waiting = ["Battle started"], []
            for pin in pins:
                con.execute("UPDATE battle_pins SET roll=NULL, initiative=NULL WHERE id=?", (pin["id"],))
                pin["roll"] = pin["initiative"] = None
                if pin["hidden"]:
                    continue
                if self._awaits_player(con, pin):
                    waiting.append(pin)
                    continue
                pin["roll"], pin["initiative"] = self._roll_pin(con, pin["id"], pin["kind"], pin["preset_initiative"])
                events.append(f"{pin['name']} initiative {pin['initiative']}")
            con.execute("UPDATE battle_sessions SET status='BATTLE', battle_round=0, turn_pin_id=NULL, "
                        "operation_id=NULL WHERE id=?", (int(session_id),))
            self._clear_battle_flags(con, session_id)
            self._event(con, session_id, "START", title=session["title"],
                        waiting=[{"name": pin["name"], "mention": self._mention(con, pin)} for pin in waiting],
                        order=self._public_order(con, pins))
            if waiting:
                events.append("Waiting for initiative: " + ", ".join(pin["name"] for pin in waiting))
            self._notify_battle(con, session, None, pins)
            first = self._maybe_begin(con, session_id, events)
            self._touch(con, session_id, events)
            return first

    def next_turn(self, session_id, actor_id):
        with self._known(session_id):
            return super().next_turn(session_id, actor_id)

    def _end_turn(self, con, session, pin_id, events):
        super()._end_turn(con, session, pin_id, events)
        row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(pin_id),)).fetchone() if pin_id else None
        saves = self._flags(dict(row)).get("repete") if row else None
        if not isinstance(saves, dict) or not saves:
            return
        pin = dict(row)
        who, left, gone = self._who(con, pin), {}, set()
        for name, save in saves.items():
            if name not in {known["name"] for known in who["conditions"]}:
                continue
            lines = []
            if who["hp"] > 0 and self._save_roll(who, save["ab"], int(save["cd"]), lines):
                gone.add(name)
                self._say(lines, f"{pin['name']}: {name} ended", pin)
            else:
                left[name] = save
            events.extend(lines)
        if gone:
            self._write_conditions(con, pin_id, [known for known in who["conditions"] if known["name"] not in gone])
        self._set_flag(con, pin, "repete", left)

    def _check_concentration(self, con, pin, now, events):
        """What a spell held on others ends when its caster isn't
        concentrating on it any more."""
        held = self._flags(self._pin(con, pin["id"])).get("conc")
        if not isinstance(held, dict) or held.get("magia") == now:
            return
        for target_id, name in held.get("alvos") or []:
            row = con.execute("SELECT * FROM battle_pins WHERE id=?", (int(target_id),)).fetchone()
            if not row:
                continue
            target = dict(row)
            known = clean_conditions(_stored(target.get("conditions_json"), list, []))
            kept = [c for c in known if not (c["name"] == name and c.get("by") == int(pin["id"]))]
            if len(kept) != len(known):
                self._write_conditions(con, target["id"], kept)
                self._say(events, f"{target['name']}: {name} ended", target)
        self._set_flag(con, pin, "conc", None)

    def _hold(self, con, pin, spell, targets):
        """Remember whom a concentration spell holds."""
        held = [[int(t["id"]), spell["condicao"]] for t in targets]
        self._set_flag(con, pin, "conc", {"magia": spell["nome"], "alvos": held} if held else None)

    def _start_turn(self, con, session_id, pin_id, events):
        super()._start_turn(con, session_id, pin_id, events)
        if pin_id is None:
            return
        pin = self._pin(con, pin_id)
        who = self._who(con, pin)
        if who["sheet"] is not None:
            self._check_concentration(con, pin, who["sheet"]["concentracao"], events)
        if who["sheet"] is not None and who["state"] == "INCONSCIENTE":
            events.append(f"{pin['name']}: teste contra a morte")
        back = []
        for name in self._turn(pin)["recarga"]:
            known = monsters.find_action(who["block"], name) if who["block"] else None
            if known and known["recarga"] and self.rng.randint(1, 6) >= known["recarga"]:
                back.append(name)
        if back:
            self._save_turn(con, pin, recarga=[n for n in self._turn(pin)["recarga"] if n not in back])
            events.append(GM_ONLY + f"{pin['name']} recarregou {', '.join(back)}")

    def _request_move(self, con, session, pin, viewer, x, y):
        raise PermissionError("Espere o seu turno para se mover.")

    def move_pin(self, pin_id, x, y, actor_id):
        with self.db.connect() as con:
            pin = self._pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            near = self._threats(con, session, pin) if self._fighting(session) \
                and session.get("turn_pin_id") == pin["id"] and not self._turn(pin)["desengajou"] else set()
        result = super().move_pin(pin_id, x, y, actor_id)
        if near:
            with self.db.connect() as con:
                pin = self._locked_pin(con, pin_id)
                events = []
                for other_id in sorted(near - self._threats(con, session, pin)):
                    other = self._pin(con, other_id)
                    turn = self._turn(other)
                    self._save_turn(con, other, oport=[*[n for n in turn["oport"] if n != pin["id"]], pin["id"]])
                    line_ = f"{pin['name']} sai do alcance de {other['name']}: ataque de oportunidade"
                    events.append(GM_ONLY + line_ if other["hidden"] or pin["hidden"] else line_)
                if events:
                    self._touch(con, session["id"], events)
        return result

    def _threats(self, con, session, pin):
        """The enemies that reach ``pin`` in melee and still have a reaction."""
        found = set()
        for other in self._pins(con, session["id"]):
            if other["id"] == pin["id"] or (other["kind"] == "ENEMY") == (pin["kind"] == "ENEMY"):
                continue
            who = self._who(con, other)
            if who["hp"] <= 0 or not combat.can_act(who["have"]) or self._turn(other)["reacao"]:
                continue
            melee = [a["alcance"] for a in self._options(who) if a["melee"]]
            if melee and distance(self._cell(other), self._cell(pin)) <= max(melee):
                found.add(other["id"])
        return found

    # ------------------------------------------------------------ attacks
    @staticmethod
    def _cell(pin):
        return int(pin["grid_x"]), int(pin["grid_y"])

    @staticmethod
    def _options(who):
        """The attacks / actions of a pin: name, what it does, its reach."""
        result = []
        if who["sheet"] is not None:
            for a in rules.attacks(who["sheet"]):
                result.append({**a, "kind": "ataque", "reach": max(a["alcance"], (a["distancia"] or (0, 0))[1]),
                               "melee": bool(a["alcance"]), "area": None, "partes": [(a["dano"], a["tipo"])],
                               "texto": f"{a['total']:+d} · {a['dano']} {a['tipo']}".rstrip(" ·")})
        for a in (who["block"] or {}).get("acoes", []):
            kind = "ataque" if a["bonus"] is not None else "save" if a["save"] else "texto"
            normal, longest = combat.squares(a["alcance_m"]), combat.squares(a["alcance_longo"])
            text = f"{a['bonus']:+d} · " if kind == "ataque" else f"CD {a['cd']} {a['save'].upper()} · " \
                if kind == "save" else ""
            result.append({**a, "kind": kind, "total": a["bonus"] or 0, "desvantagem": False, "municao": "",
                           "alcance": 0 if longest else normal, "distancia": (normal, longest) if longest else None,
                           "reach": longest or normal, "melee": kind == "ataque" and not longest and normal > 0,
                           "area": combat.ability_of(a) if kind == "save" else None,
                           "partes": [(a["dano"], a["tipo_dano"]), (a["dano2"], a["tipo_dano2"])],
                           "texto": (text + f"{a['dano']} {a['tipo_dano']}").strip(" ·")})
        return result

    def _say(self, events, text, *pins):
        events.append(GM_ONLY + text if any(pin["hidden"] for pin in pins) else text)

    def _target(self, con, session, pin_id, admin):
        pin = self._pin(con, pin_id)
        if int(pin["session_id"]) != int(session["id"]):
            raise ValueError("O alvo não está neste mapa.")
        if not admin and (pin["hidden"] or hidden_by_fog(fog_of(session), pin)):
            raise ValueError("Você não vê esse alvo.")
        return pin

    def _ready(self, who, admin):
        if who["hp"] <= 0:
            raise ValueError(f"{who['pin']['name']} está com 0 PV.")
        if not admin and not combat.can_act(who["have"]):
            raise ValueError(f"{who['pin']['name']} não pode agir agora.")

    def _foe_near(self, con, session, pin):
        """An enemy right there that could strike (shooting has disadvantage)."""
        for other in self._pins(con, session["id"]):
            if other["id"] != pin["id"] and (other["kind"] == "ENEMY") != (pin["kind"] == "ENEMY") and not other["hidden"] \
                    and distance(self._cell(other), self._cell(pin)) <= 1:
                who = self._who(con, other)
                if who["hp"] > 0 and combat.can_act(who["have"]):
                    return True
        return False

    def _between(self, con, session, pin, target):
        """(the wall blocks it, there is something to hide behind)."""
        tiles = self._tiles(con, session)
        cells = line(self._cell(pin), self._cell(target))[:-1]
        board = Board(session["grid_cols"], session["grid_rows"], tiles)
        people = {self._cell(p) for p in self._pins(con, session["id"])
                  if p["id"] not in (pin["id"], target["id"]) and not p["hidden"] and self._live_hp(con, p)[0] > 0}
        return (not board.clear_between(self._cell(pin), self._cell(target)),
                any(tiles.get(f"{x},{y}") == "COVER" or (x, y) in people for x, y in cells))

    def attack(self, pin_id, name, target_id, actor_id, modo="normal", cobertura=None, reacao=False, secundaria=False):
        """One attack roll against one target. ``reacao``: an opportunity
        attack; ``secundaria``: the other hand's light weapon (bonus action)."""
        with self._known_of(pin_id), self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "ATACAR")
            admin = is_admin_role(viewer["role"])
            target = self._target(con, session, target_id, admin)
            if target["id"] == pin["id"]:
                raise ValueError("Escolha outro alvo.")
            me, foe = self._who(con, pin, lock=True), self._who(con, target)
            self._ready(me, admin)
            spec = next((a for a in self._options(me) if rules.plain(a["nome"]) == rules.plain(name)), None)
            if spec is None or spec["kind"] != "ataque":
                raise ValueError("Esse ataque não existe.")
            turn = self._turn(pin)
            chance = reacao and target["id"] in turn["oport"]
            if reacao and not chance and not admin:
                raise ValueError("Não há ataque de oportunidade contra esse alvo.")
            if reacao and spec["distancia"] and not spec["melee"] and not admin:
                raise ValueError("O ataque de oportunidade é corpo a corpo.")
            far = distance(self._cell(pin), self._cell(target))
            ranged, long_range = self._reach_check(spec, far, chance)
            blocked, covered = self._between(con, session, pin, target)
            if blocked and not chance:
                raise ValueError("Sem linha de visão até o alvo.")
            if secundaria:
                if not spec.get("leve"):
                    raise ValueError("A segunda mão usa uma arma leve.")
                if not turn["atacou"] and not admin:
                    raise ValueError("Primeiro ataque com a ação.")
            if spec.get("recarga") and spec["nome"] in turn["recarga"]:
                raise ValueError(f"{spec['nome']} ainda não recarregou.")
            near = ranged and self._foe_near(con, session, pin)
            mode, reasons = combat.attack_mode(
                modo, me["have"], foe["have"], far, ranged, long_range=long_range, hostile_near=near,
                dodging=self._turn(target)["esquiva"] and combat.can_act(foe["have"]), helped=turn["ajudado"],
                exhaustion=me["exaustao"], weapon=spec["desvantagem"])
            cover = combat.COVER.get(cobertura if cobertura is not None else "meia" if covered else "", 0)
            self._ammunition(me, spec)
            # everything was checked: spend and roll
            if reacao:
                self._spend(con, session, pin, admin, "reacao")
                self._save_turn(con, pin, oport=[n for n in turn["oport"] if n != target["id"]])
            elif secundaria:
                self._spend(con, session, pin, admin, "bonus")
            else:
                self._spend_attack(con, session, me, admin)
            if turn["ajudado"]:
                self._save_turn(con, pin, ajudado=False)
            if spec.get("recarga"):
                self._save_turn(con, pin, recarga=[*turn["recarga"], spec["nome"]])
            if me["sheet"] is not None and spec["municao"]:
                self._write_sheet(con, me)
            roll = rules.roll_d20(spec["total"], mode, self.rng)
            hit = roll["critico"] or (not roll["falha"] and roll["total"] >= foe["ca"] + cover)
            critical = hit and (roll["critico"] or (far <= 1 and bool(foe["have"] & combat.CLOSE_CRITICAL)))
            events, dealt = [], 0
            head = f"{pin['name']} → {target['name']}: {spec['nome']} {roll['total']}"
            if mode != "normal":
                head += f" ({mode})"
            if not hit:
                self._say(events, head + " — errou", pin, target)
                state = pin_state(foe["hp"], foe["max"])
            else:
                parts = []
                for formula, kind in spec["partes"]:
                    if formula:
                        for key in ("for", "des") if secundaria else ():
                            if me["mods"][key] > 0:                    # (a negative modifier stays)
                                formula = formula.replace(f"+{key.upper()}", "")
                        rolled = rules.roll_damage(formula, {**me["mods"], "prof": me["prof"]}, critical, self.rng)
                        parts.append((rolled["total"], kind))
                dealt, text, state = self._deal(con, session, target, parts, critical, events)
                events.insert(0, (GM_ONLY if pin["hidden"] or target["hidden"] else "") + head
                              + (" — CRÍTICO" if critical else " — acertou") + (f", {text}" if text else ""))
                if spec.get("condicao"):
                    self._hit_condition(con, session, me, target, spec, events)
            if hit:
                self._hit_event(con, session, pin, target, spec["nome"], dealt, state, spec["dano"])
            self._touch(con, session["id"], events)
            return {"acertou": hit, "critico": critical, "total": roll["total"], "rolagens": roll["rolagens"],
                    "dano": dealt, "modo": mode, "motivos": reasons, "cobertura": cover, "texto": _plain(events[0])}

    @staticmethod
    def _reach_check(spec, far, free):
        """(it is a ranged attack, beyond the normal range)."""
        if free or not spec["reach"]:
            return False, False
        if spec["alcance"] and far <= spec["alcance"]:
            return False, False
        if spec["distancia"] and far <= spec["distancia"][1]:
            return True, far > spec["distancia"][0]
        raise ValueError(f"Fora do alcance ({spec['reach']} quadrados; o alvo está a {far}).")

    @staticmethod
    def _ammunition(who, spec):
        """One piece of the weapon's ammunition, when the sheet lists any."""
        wanted = combat.AMMUNITION.get(spec.get("municao") or "")
        if not wanted or who["sheet"] is None:
            return
        lines = [i for i in who["sheet"]["inventario"] if combat.is_ammunition(i["nome"], wanted)]
        if not lines:
            return
        line_ = next((i for i in lines if i["qtd"] > 0), None)
        if line_ is None:
            raise ValueError(f"{who['pin']['name']} está sem {lines[0]['nome']}.")
        line_["qtd"] -= 1

    def _deal(self, con, session, pin, parts, critical, events):
        """Typed damage to a pin. (what landed, the text, its state)."""
        who = self._who(con, pin, lock=True)
        total, words = 0, []
        for amount, kind in parts:
            landed, note = combat.typed_damage(amount, kind, who["res"], who["vul"], who["imu"], who["have"])
            total += landed
            words.append(f"{landed}" + (f" {kind}" if kind else "") + (f" ({note})" if note else ""))
        before = pin_state(who["hp"], who["max"])
        if who["sheet"] is not None:
            held = who["sheet"]["concentracao"]
            rules.damage(who["sheet"], min(9999, total), critical)
            if held and not who["sheet"]["concentracao"]:
                self._say(events, f"{pin['name']} perdeu a concentração em {held}", pin)
            elif total:
                save = rules.concentration_save(who["sheet"], min(9999, total), self.rng)
                if save:
                    self._say(events, f"{pin['name']}: {save['texto']}", pin)
            self._write_sheet(con, who)
            self._check_concentration(con, pin, who["sheet"]["concentracao"], events)
            after = pin_state(who["sheet"]["pv_atual"], who["max"])
            if rules.state(who["sheet"]) == "MORTO" and who["state"] != "MORTO":
                self._say(events, f"{pin['name']} morreu", pin)
        else:
            hp = max(0, who["hp"] - total)
            con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?", (hp, _now(), int(pin["id"])))
            after = pin_state(hp, who["max"])
        self._state_events(con, pin, before, after, events)
        return total, " + ".join(words), after

    def _heal(self, con, pin, amount, events):
        who = self._who(con, pin, lock=True)
        if who["sheet"] is not None:
            rules.heal(who["sheet"], amount)
            self._write_sheet(con, who)
            gained = who["sheet"]["pv_atual"] - who["hp"]
        else:
            hp = max(who["hp"], min(who["max"], who["hp"] + amount))
            con.execute("UPDATE battle_pins SET hp=?, updated_at=? WHERE id=?", (hp, _now(), int(pin["id"])))
            gained = hp - who["hp"]
        self._say(events, f"{pin['name']} recupera {gained} PV", pin)
        return gained

    def _save_roll(self, who, ability, cd, events):
        """A saving throw of a pin: True when it passes."""
        pin = who["pin"]
        mode = combat.save_mode("normal", who["have"], ability, dodging=self._turn(pin)["esquiva"],
                                exhaustion=who["exaustao"])
        label = f"{pin['name']}: resistência de {ability.upper()}"
        if mode is None:
            self._say(events, f"{label} — falha automática", pin)
            return False
        roll = rules.roll_d20(who["saves"][ability], mode, self.rng)
        passed = roll["total"] >= cd
        self._say(events, f"{label} {roll['total']} / {cd} — {'passou' if passed else 'falhou'}", pin)
        return passed

    def _inflict_on(self, con, session, source, target, name, rounds, events, repeat=None):
        """Leave a condition; ``repeat`` = (ability, CD): a save at the end of
        each of its turns ends it. False when the target is immune."""
        who, name = self._who(con, self._pin(con, target["id"])), str(name).strip().upper()
        if rules.plain(name) in {rules.plain(known) for known in who["imu_cond"]}:
            self._say(events, f"{target['name']} é imune a {name}", target)
            return False
        saves = self._flags(who["pin"]).get("repete")
        saves = dict(saves) if isinstance(saves, dict) else {}
        saves.pop(name, None)
        if repeat:
            saves[name] = {"ab": repeat[0], "cd": int(repeat[1])}
        self._set_flag(con, dict(who["pin"]), "repete", saves)
        entry = {"name": name, "rounds": rounds or None, "by": int(source["id"])}
        kept = [known for known in who["conditions"] if known["name"] != name] + [entry]
        con.execute("UPDATE battle_pins SET conditions_json=?, updated_at=? WHERE id=?",
                    (json.dumps(clean_conditions(kept), ensure_ascii=False), _now(), int(target["id"])))
        self._say(events, f"{target['name']}: {name}" + (f" ({rounds} rodadas)" if rounds else ""), target)
        if not target["hidden"]:
            self._event(con, session["id"], "CONDITION", name=target["name"], condition=name, rounds=rounds or None)
        return True

    def _hit_condition(self, con, session, me, target, spec, events):
        """What a hit (or a failed save) leaves; a save first when it has one."""
        target = self._pin(con, target["id"])
        if self._who(con, target)["hp"] <= 0:
            return False
        if spec.get("kind") == "ataque" and spec.get("save") and self._save_roll(
                self._who(con, target), spec["save"], spec["cd"], events):
            return False
        repeat = (spec["save"], spec["cd"]) if spec.get("repete") and spec.get("save") and spec.get("cd") else None
        return self._inflict_on(con, session, me["pin"], target, spec["condicao"], spec["rodadas"], events, repeat)

    # ------------------------------------------------------------ areas, saves, spells
    def _board(self, con, session, admin, everyone=False):
        """The dying can be hit too (only the dead and the beaten can't)."""
        board = super()._board(con, session, admin, everyone)
        for pin in board.pins:
            if pin["state"] == "DEFEATED" and self._link(con, pin)[0] is not None \
                    and self._who(con, pin).get("state") != "MORTO":
                pin["state"] = "HURT"
        return board

    def _hits(self, con, session, pin, spec, area, aim, targets, admin):
        """The pins an area aimed at a cell, or the chosen targets, hit."""
        if area:
            if aim is None:
                raise ValueError("Aponte no mapa.")
            shot = resolve(self._cell(pin), area, aim, self._board(con, session, admin, everyone=True), pin,
                           ignore_range=admin, empty_ok=True)
            if not shot["ok"]:
                raise ValueError(shot["error"])
            hits = [self._pin(con, hit["id"]) for hit in shot["hits"]]
            # (the engine never hits the caster; an area placed away from them does in D&D)
            if area["tipo"] == "AREA" and area["alcance"] and self._cell(pin) in shot["area"]:
                hits.append(self._pin(con, pin["id"]))
            return hits
        found = []
        for target_id in dict.fromkeys(int(t) for t in targets or ()):
            target = self._target(con, session, target_id, admin)
            far = distance(self._cell(pin), self._cell(target))
            reach = combat.squares(spec.get("alcance_m") or 0)
            if reach and far > reach:
                raise ValueError(f"Fora do alcance ({reach} quadrados; o alvo está a {far}).")
            if target["id"] != pin["id"] and self._between(con, session, pin, target)[0]:
                raise ValueError("Sem linha de visão até o alvo.")
            found.append(target)
        return found

    def _saves(self, con, session, me, targets, spec, parts, cd, events, admin):
        """Everyone hit rolls the save: full or half damage, the condition.
        (the damage -a player isn't told a hidden pin's-, the pins that got
        the condition)."""
        landed, held = 0, []
        for target in targets:
            lines = []
            passed = self._save_roll(self._who(con, target), spec["save"], cd, lines)
            events.extend(lines)
            share = [(amount // 2, kind) for amount, kind in parts] if passed else parts
            if parts and (not passed or spec["meio"]):
                extra = []
                dealt, text, state = self._deal(con, session, target, share, False, extra)
                landed += dealt if admin or not target["hidden"] else 0
                self._say(events, f"{target['name']} sofre {text}", target)
                events.extend(extra)
                self._hit_event(con, session, me["pin"], target, spec["nome"], dealt, state, spec["dano"])
            if not passed and spec["condicao"] and self._hit_condition(
                    con, session, me, target, {**spec, "kind": "save", "cd": cd}, events):
                held.append(target)
        return landed, held

    def action(self, pin_id, name, actor_id, alvos=(), aim=None):
        """A stat block's save action or text action (attacks: ``attack``)."""
        with self._known_of(pin_id), self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "AGIR")
            admin = is_admin_role(viewer["role"])
            me = self._who(con, pin)
            self._ready(me, admin)
            spec = next((a for a in self._options(me) if rules.plain(a["nome"]) == rules.plain(name)), None)
            if spec is None or spec["kind"] == "ataque":
                raise ValueError("Essa ação não existe.")
            if spec["recarga"] and spec["nome"] in self._turn(pin)["recarga"]:
                raise ValueError(f"{spec['nome']} ainda não recarregou.")
            events = []
            self._spend(con, session, pin, admin, "acao")
            self._say(events, f"{pin['name']} usa {spec['nome']}", pin)
            landed = 0
            if spec["kind"] == "save":
                targets = self._hits(con, session, pin, spec, spec["area"], aim, alvos, admin)
                if not targets and not spec["area"]:
                    raise ValueError("Escolha um alvo.")
                parts = [(rules.roll_damage(formula, {**me["mods"], "prof": me["prof"]}, rng=self.rng)["total"], kind)
                         for formula, kind in spec["partes"] if formula]
                landed, _held = self._saves(con, session, me, targets, spec, parts, spec["cd"], events, admin)
            if spec["recarga"]:
                self._save_turn(con, pin, recarga=[*self._turn(self._pin(con, pin["id"]))["recarga"], spec["nome"]])
            self._touch(con, session["id"], events)
            return {"dano": landed, "texto": _told(events, admin)}

    def cast(self, pin_id, nome, actor_id, alvos=(), aim=None, circulo=None, ritual=False, modo="normal"):
        """Cast a spell of the pin's sheet at targets or an area. Rays go
        around the targets."""
        with self._known_of(pin_id), self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "CONJURAR")
            admin = is_admin_role(viewer["role"])
            me = self._who(con, pin, lock=True)
            if me["sheet"] is None:
                raise ValueError("Esse pino não tem ficha.")
            self._ready(me, admin)
            spell = rules.find_spell(me["sheet"], nome)
            if spell is None:
                raise ValueError("Essa magia não está na ficha.")
            area = combat.ability_of(spell)
            targets = self._hits(con, session, pin, spell, area, aim, alvos, admin)
            needs = spell["ataque"] or spell["save"] or spell["dano"] or spell["condicao"]
            if needs and not targets and not area:
                raise ValueError("Escolha um alvo.")
            if spell["ataque"] and not spell["raios"] and len(targets) > 1:
                raise ValueError("Um ataque mágico tem um alvo.")
            mode, covers, close = modo, [], []
            if spell["ataque"] and targets:
                ranged = combat.squares(spell["alcance_m"]) != 1
                near = ranged and self._foe_near(con, session, pin)
                mode = []
                for number, target in enumerate(targets):
                    foe, far = self._who(con, target), distance(self._cell(pin), self._cell(target))
                    mode.append(combat.attack_mode(
                        modo, me["have"], foe["have"], far, ranged, hostile_near=near,
                        dodging=self._turn(target)["esquiva"] and combat.can_act(foe["have"]),
                        helped=self._turn(pin)["ajudado"] and not number, exhaustion=me["exaustao"])[0])
                    close.append(far <= 1 and bool(foe["have"] & combat.CLOSE_CRITICAL))
                    covers.append(2 if self._between(con, session, pin, target)[1] else 0)
            if spell["acao"] != "longa" and not ritual:
                self._spend(con, session, pin, admin, spell["acao"])
            result = rules.cast(me["sheet"], nome, circulo, ritual, mode, self.rng, close)      # (refused: all rolled back)
            self._write_sheet(con, me)
            events = []
            amount = result["dano"]["total"] if "dano" in result else 0
            kind = spell["tipo_dano"]
            self._say(events, f"{pin['name']} conjura {spell['nome']}"
                      + (" (ritual)" if ritual else f" ({result['circulo']}º círculo)" if result["circulo"] else "")
                      + (" em " + ", ".join(t["name"] for t in targets) if targets else ""), pin, *targets)
            landed, held = 0, []
            if spell["ataque"] and targets and self._turn(pin)["ajudado"]:
                self._save_turn(con, pin, ajudado=False)
            if spell["raios"]:
                landed = self._rays(con, session, pin, spell, result["raios"], targets, covers, events, admin)
                targets = []
            elif spell["ataque"] and targets:
                foe = self._who(con, targets[0])
                hit = result["critico"] or (not result["falha"] and result["total"] >= foe["ca"] + covers[0])
                self._say(events, f"ataque mágico {result['total']} — "
                          + ("CRÍTICO" if hit and result["dano_critico"] else "acertou" if hit else "errou"), pin, targets[0])
                targets = targets if hit else []
            if spell["save"]:
                landed, held = self._saves(con, session, me, targets, spell, [(amount, kind)] if amount else [],
                                           rules.spell_numbers(me["sheet"], spell)["cd"], events, admin)
            else:
                for target in targets:
                    if spell["cura"]:
                        self._heal(con, target, amount, events)
                    elif amount:
                        dealt, text, state = self._deal(con, session, target, [(amount, kind)], result["dano_critico"],
                                                        events)
                        landed += dealt if admin or not target["hidden"] else 0
                        self._say(events, f"{target['name']} sofre {text}", target)
                        self._hit_event(con, session, pin, target, spell["nome"], dealt, state, spell["dano"])
                    if spell["condicao"] and self._inflict_on(con, session, pin, target, spell["condicao"],
                                                              spell["rodadas"], events):
                        held.append(target)
            if spell["concentracao"]:
                self._check_concentration(con, pin, None, events)       # (the one before ends)
                self._hold(con, pin, spell, held)
            self._touch(con, session["id"], events)
            return {"dano": landed, "texto": result["texto"] + "\n" + _told(events[1:], admin)}

    def _rays(self, con, session, pin, spell, rays, targets, covers, events, admin):
        """Each ray / missile of a spell, around the targets (if any)."""
        total = 0
        for number, ray in enumerate(rays if targets else ()):
            target = targets[number % len(targets)]
            if spell["ataque"]:
                foe = self._who(con, self._pin(con, target["id"]))
                hit = ray["critico"] or (not ray["falha"]
                                         and ray["total"] >= foe["ca"] + covers[number % len(targets)])
                self._say(events, f"{spell['nome']} → {target['name']}: {ray['total']} — "
                          + ("CRÍTICO" if hit and ray["dano_critico"] else "acertou" if hit else "errou"), pin, target)
                if not hit:
                    continue
            if ray["dano"]["total"]:
                dealt, text, state = self._deal(con, session, self._pin(con, target["id"]),
                                                [(ray["dano"]["total"], spell["tipo_dano"])], ray["dano_critico"], events)
                total += dealt if admin or not target["hidden"] else 0
                self._say(events, f"{target['name']} sofre {text}", target)
                self._hit_event(con, session, pin, target, spell["nome"], dealt, state, spell["dano"])
        return total

    # ------------------------------------------------------------ the other actions
    def take(self, pin_id, acao, actor_id, bonus=False, alvo=None):
        """Correr, desengajar, esquivar, ajudar, esconder, levantar, outra."""
        with self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "AGIR")
            admin = is_admin_role(viewer["role"])
            me, events = self._who(con, pin), []
            self._ready(me, admin)
            if not self._fighting(session) or session.get("turn_pin_id") != pin["id"]:
                raise ValueError(f"Isso é no turno de {pin['name']}.")
            if acao == "levantar":
                return self._stand(con, session, pin, me)
            if acao not in ACTIONS:
                raise ValueError("Essa ação não existe.")
            if acao == "ajudar":
                if alvo is None:
                    raise ValueError("Escolha quem ajudar.")
                friend = self._target(con, session, alvo, admin)
                if friend["id"] == pin["id"] or distance(self._cell(pin), self._cell(friend)) > 1:
                    raise ValueError("Ajude alguém ao seu lado.")
            self._spend(con, session, pin, admin, "bonus" if bonus else "acao")
            text = f"{pin['name']} {ACTIONS[acao]}"
            if acao == "correr":
                speed = self._speed(con, pin)
                left = int(pin["move_left"] if pin.get("move_left") is not None else speed)
                con.execute("UPDATE battle_pins SET move_left=? WHERE id=?", (left + speed, int(pin["id"])))
                self._save_turn(con, pin, correu=self._turn(self._pin(con, pin["id"]))["correu"] + 1)
            elif acao == "desengajar":
                self._save_turn(con, pin, desengajou=True)
            elif acao == "esquivar":
                self._save_turn(con, pin, esquiva=True)
            elif acao == "ajudar":
                self._save_turn(con, friend, ajudado=True)
                text += f" {friend['name']}"
            elif acao == "esconder":
                roll = self._check(me, "pericia", "furtividade", "normal")
                text += f" (Furtividade {roll['total']})"
            self._say(events, text, pin)
            self._touch(con, session["id"], events)
            return {"texto": text}

    def _stand(self, con, session, pin, me):
        if "CAÍDO" not in me["have"]:
            raise ValueError(f"{pin['name']} está de pé.")
        if me["have"] & combat.NO_MOVE:
            raise ValueError(f"{pin['name']} não consegue se levantar.")
        full = me["squares"] if me["squares"] is not None else super()._speed(con, pin)
        left = int(pin["move_left"] if pin.get("move_left") is not None else full)
        # (while down each square costs two: what is left in real squares, less the half that standing costs)
        left = min(left * 2, full) - full // 2
        if left < 0:
            raise ValueError("Levantar gasta metade do deslocamento: não sobra.")
        kept = [known for known in me["conditions"] if known["name"] != "CAÍDO"]
        con.execute("UPDATE battle_pins SET conditions_json=?, move_left=? WHERE id=?",
                    (json.dumps(kept, ensure_ascii=False), left, int(pin["id"])))
        events = []
        self._say(events, f"{pin['name']} se levanta", pin)
        self._touch(con, session["id"], events)
        return {"texto": events[0]}

    def _check(self, who, kind, key, modo):
        if kind == "save" and key in rules.ABILITIES:
            fixed = combat.save_mode(modo, who["have"], key, dodging=self._turn(who["pin"])["esquiva"],
                                     exhaustion=who["exaustao"])
            if fixed is None:
                raise ValueError("Falha automática.")
            roll = rules.roll_d20(who["saves"][key], fixed, self.rng)
            return {**roll, "texto": rules._d20_text(f"Resistência de {rules.ABILITIES[key]}", roll)}
        minus = kind in ("atributo", "pericia") and bool(who["have"] & combat.BAD_CHECK)
        if who["sheet"] is not None:
            return rules.roll(who["sheet"], kind, key, modo, self.rng, minus)
        return monsters.roll(who["block"] or monsters.normalize({}), kind, key,
                             rules.with_disadvantage(modo) if minus else modo, self.rng)

    def check(self, pin_id, kind, key, actor_id, modo="normal"):
        """An ability check, skill or save, shown in the battle's log."""
        with self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "ROLAR")
            roll = self._check(self._who(con, pin), kind, key, modo)
            events = []
            secret = [pin] if not (is_admin_role(viewer["role"]) and pin["kind"] == "ENEMY") else [{"hidden": True}]
            self._say(events, f"{pin['name']} — {roll['texto']}", *secret)
            self._touch(con, session["id"], events)
            return {"total": roll["total"], "texto": f"{pin['name']} — {roll['texto']}"}

    def death_save(self, pin_id, actor_id):
        with self.db.connect() as con:
            viewer, pin, session = self._own_or_admin(con, pin_id, actor_id, "ROLAR")
            who = self._who(con, pin, lock=True)
            if who["sheet"] is None:
                raise ValueError("Esse pino não tem ficha.")
            if self._fighting(session) and session.get("turn_pin_id") != pin["id"] and not is_admin_role(viewer["role"]):
                raise ValueError("O teste contra a morte é no seu turno.")
            turn = self._turn(pin)
            if self._fighting(session) and turn["acao"] and not is_admin_role(viewer["role"]):
                raise ValueError("Já fez o teste neste turno.")
            result = rules.death_save(who["sheet"], self.rng)
            self._write_sheet(con, who)
            if self._fighting(session) and session.get("turn_pin_id") == pin["id"]:
                if who["sheet"]["pv_atual"]:            # (20: it wakes up and has its turn)
                    con.execute("UPDATE battle_pins SET move_left=? WHERE id=?",
                                (self._speed(con, self._pin(con, pin["id"])), int(pin["id"])))
                else:
                    self._save_turn(con, pin, acao=True)
            events = []
            self._say(events, f"{pin['name']} — {result['texto']}", pin)
            self._touch(con, session["id"], events)
            return {"texto": f"{pin['name']} — {result['texto']}"}

    def apply(self, pin_id, kind, amount, actor_id, tipo="", critico=False):
        """Damage / healing / temporary PV typed by hand (GM or owner)."""
        amount = rules._amount(amount)
        with self.db.connect() as con:
            viewer = self._viewer(con, actor_id)
            pin = self._locked_pin(con, pin_id)
            session = self._session(con, pin["session_id"])
            if not is_admin_role(viewer["role"]):
                if not self._owns(con, pin, viewer):
                    raise PermissionError("Só o dono do pino (ou o mestre) muda os PV.")
                self._require_view(con, session, viewer)
            events = []
            if kind == "dano":
                landed, text, _state = self._deal(con, session, pin, [(amount, tipo)], critico, events)
                self._say(events, f"{pin['name']} sofre {text}", pin)
            elif kind == "cura":
                self._heal(con, pin, amount, events)
            elif kind == "temp":
                who = self._who(con, pin, lock=True)
                if who["sheet"] is None:
                    raise ValueError("PV temporários são de quem tem ficha.")
                rules.temporary(who["sheet"], amount)
                self._write_sheet(con, who)
                self._say(events, f"{pin['name']} fica com {who['sheet']['pv_temp']} PV temporários", pin)
            else:
                raise ValueError("A ação é dano, cura ou temp.")
            self._touch(con, session["id"], events)
            return {"texto": "\n".join(_plain(text) for text in events)}


def _told(lines, admin):
    """What the one acting is told: never a hidden pin's lines (a player)."""
    return "\n".join(_plain(text) for text in lines if admin or not text.startswith(GM_ONLY))


def _plain(line_):
    return line_[len(GM_ONLY):] if line_.startswith(GM_ONLY) else line_
