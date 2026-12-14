"""11.0.20 phones stage 7b-2: the GM's BATTLE page form and menu rules live in
app/battle_gm.py (no Qt), so the PC page and the phone endpoints offer the same menus,
rows and forms. These pin what the PC BATTLE page offered before the move, plus the two
atomic BattleService calls (edit / fire a saved NPC attack by index)."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from battle import BattleService  # noqa: E402
from database import LSHDatabase  # noqa: E402
from fichas import SheetService  # noqa: E402
from operations import OperationService  # noqa: E402
import battle_gm  # noqa: E402

OperationService.require_mission = False
PASSWORD = "secure-password-000"
CHANGED = "That attack changed on the PC. Reopen the pin."
GARRA = {"nome": "Garra", "acerto": "1d20+3", "dano": "2d4", "categoria": "fisico"}
ONDA = {"nome": "Onda", "acerto": "1d20", "dano": "1d6", "categoria": "poder",
        "ataque": {"tipo": "LINHA", "alcance": 8, "largura": 3}}


class _Dice:
    def __init__(self, *values):
        self.values = list(values)

    def randint(self, low, high):
        return self.values.pop(0) if self.values else low


def _pin(pid, name, **extra):
    pin = {"id": pid, "name": name, "kind": "ENEMY", "state": "INTACT", "hp": 10, "max_hp": 10,
           "hidden": False, "sheet_id": None, "carrying": None, "carried_by": None, "following": None}
    pin.update(extra)
    return pin


def _labels(items):
    return [item["label"] for item in items]


def _sub(items, label):
    return next(item for item in items if item["label"] == label)["items"]


class FormTests(unittest.TestCase):
    def test_session_form(self):
        form = battle_gm.session_form()
        self.assertEqual((form["name"]["max"], form["cols"]["min"], form["cols"]["max"], form["cols"]["value"],
                          form["rows"]["min"], form["rows"]["max"], form["rows"]["value"]),
                         (80, 4, 40, 16, 4, 30, 10))
        form = battle_gm.session_form({"title": "Docas", "grid_cols": 12, "grid_rows": 8})
        self.assertEqual((form["name"]["value"], form["cols"]["value"], form["rows"]["value"]), ("Docas", 12, 8))

    def test_brushes_and_door(self):
        entries = battle_gm.brushes([{"name": "LAMA", "color": "#123456"}, {"name": ""}])
        self.assertEqual([e["key"] for e in entries],
                         [None, "WALL", "COVER", "WATER", "HAZARD", "PLACE_DOOR", "FLOOR", "FOG_REVEAL", "FOG_COVER",
                          "LAMA"])
        self.assertEqual(_labels(entries)[:3], ["MOVE PINS", "PAINT WALL", "PAINT HALF COVER"])
        self.assertTrue(entries[2]["tip"].startswith("HALF COVER (a fence, crates)"))
        self.assertEqual(entries[-1], {"key": "LAMA", "label": "PAINT LAMA",
                                       "tip": "LAMA: difficult terrain (2 blocks per step)"})
        door = battle_gm.door_form()
        self.assertEqual((door["sizes"], door["default_size"]), ([1, 2, 3, 4, 5, 6], 2))
        self.assertEqual(door["orientations"], [{"key": False, "label": "→ sideways"},
                                                {"key": True, "label": "↓ downwards"}])

    def test_fog_menu(self):
        off = battle_gm.fog_menu({"fog": {"on": False}})
        self.assertEqual(_labels(off), ["Turn fog ON (players only see revealed cells)", "Reveal the whole map",
                                        "Cover the whole map"])
        self.assertEqual(battle_gm.fog_args(off[0]["key"]), {"on": True})
        on = battle_gm.fog_menu({"fog": {"on": True}})
        self.assertEqual(on[0]["label"], "Turn fog OFF")
        self.assertEqual(battle_gm.fog_args(on[0]["key"]), {"on": False})
        self.assertEqual(battle_gm.fog_args("reveal_all"), {"everything": True})
        self.assertEqual(battle_gm.fog_args("cover_all"), {"everything": False})
        with self.assertRaises(ValueError):
            battle_gm.fog_args("drop_table")

    def test_condition_choices(self):
        custom = [{"name": "ENVENENADO", "summary": "1d4 dmg", "config": {"turnos": 3, "descricao": "ugh"}},
                  {"name": "SANGRANDO", "summary": "1 dmg", "config": {"turnos": None}}]
        choices = battle_gm.condition_choices("motus", custom)
        names = [c["name"] for c in choices]
        self.assertNotIn("ENVENENADO", names[:-2])                    # listed once: with its rules
        self.assertEqual(names[-2:], ["ENVENENADO", "SANGRANDO"])
        self.assertTrue(all(c["rounds"] == 2 and not c["custom"] for c in choices[:-2]))
        self.assertEqual([(c["rounds"], c["tip"]) for c in choices[-2:]], [(3, "ugh"), (None, "1 dmg")])

    def test_messages(self):
        self.assertEqual(battle_gm.save_message("ENVENENADO", True), "SAVE vs ENVENENADO // PASSED — it ended")
        self.assertEqual(battle_gm.save_message("X", False), "SAVE vs X // FAILED")
        self.assertIsNone(battle_gm.paint_message({}))
        self.assertEqual(battle_gm.paint_message({"skipped": [[1, 1], [2, 2]]}),
                         "MAP // 2 cell(s) with a pin on them stayed free (a wall would trap it)")
        self.assertEqual(battle_gm.mission_battle_message(True),
                         "MISSION BATTLE MAP READY // place pins, then START BATTLE")
        self.assertEqual(battle_gm.mission_battle_message(False),
                         "THIS MISSION ALREADY HAS A BATTLE MAP // opened it")
        self.assertEqual(battle_gm.npc_attack_message({"label": "Garra", "acerto": 14, "total": 5,
                                                       "targets": ["Kai"]}), "⚔ Garra: ACERTO 14, 5 damage → Kai")
        self.assertEqual(battle_gm.npc_attack_message({"label": "Garra", "acerto": 14, "total": None,
                                                       "targets": ["Kai"], "waiting": True}),
                         "⚔ Garra: ACERTO 14 → Kai // waiting for the reaction (an ally's: pick it in REQUESTS & "
                         "REACTIONS), then the damage is rolled")

    def test_type_forms(self):
        form = battle_gm.condition_type_form()
        keys = [field["key"] for field in form["fields"]]
        self.assertEqual(keys, ["name", "efeito", "fixo", "dados", "modo", "turnos", "save_on", "save_dados",
                                "save_cd", "save_auto", "descricao"])
        config = battle_gm.condition_config({"efeito": "DANO", "fixo": 1, "dados": " 1d4 ", "modo": "quantitativo",
                                             "turnos": 0, "save_on": True, "save_dados": "", "save_cd": 12,
                                             "save_auto": True, "descricao": " x "})
        self.assertEqual(config, {"efeito": "DANO", "fixo": 1, "dados": "1d4", "modo": "quantitativo",
                                  "turnos": None, "save": {"dados": "1d20", "cd": 12, "auto": True},
                                  "descricao": "x"})
        self.assertIsNone(battle_gm.condition_config({"save_on": False, "save_dados": "vigor"})["save"])
        values = battle_gm.condition_values(None)
        self.assertEqual((values["name"], values["efeito"], values["save_on"]), ("", "NENHUM", False))
        terrain = battle_gm.terrain_type_form()
        self.assertEqual((terrain["name"]["max"], terrain["color"]["default"]), (20, "#6b8e23"))

    def test_npc_rows_and_form(self):
        pin = {"id": 1, "npc_attacks": [GARRA, ONDA]}
        rows = battle_gm.npc_attack_rows(pin, True)
        self.assertEqual(rows[0]["text"], "Garra   🎯 1d20+3 → 💥 2d4")
        self.assertEqual(rows[0]["tip"], "FÍSICO · single target: click someone")
        self.assertTrue(rows[1]["text"].startswith("Onda  ⌖   🎯"))
        self.assertTrue(rows[1]["tip"].startswith("PODER · "))
        self.assertIsNotNone(rows[1]["shape_text"])
        self.assertFalse(any(row["enabled"] for row in battle_gm.npc_attack_rows(pin, False)))
        form = battle_gm.npc_attack_form()
        self.assertEqual(form["name"]["max"], 30)
        self.assertEqual([c["key"] for c in form["categoria"]["choices"]], ["fisico", "arma", "poder"])
        self.assertEqual(battle_gm.duplicate_name("A" * 30), "A" * 26 + " (2)")


class PinMenuTests(unittest.TestCase):
    def state(self, *pins, tiles=None, types=()):
        return {"session": {"id": 7, "tiles": tiles or {}}, "pins": list(pins), "admin": True,
                "condition_types": list(types)}

    def test_plain_pin(self):
        thug, kai = _pin(1, "Thug"), _pin(2, "Kai", kind="PLAYER")
        items = battle_gm.pin_menu(self.state(thug, kai), 1)
        self.assertEqual([i["label"] for i in items if not i.get("separator")],
                         ["Thug // INTACT", "📌 Details / edit…", "Damage 1", "Damage 5", "Heal 1", "Heal 5",
                          "Defeat (0 HP)", "Full heal", "Add condition", "Hide from players", "👣 Follow / carry",
                          "Delete pin..."])
        self.assertFalse(items[0]["enabled"])
        damage = next(i for i in items if i["label"] == "Damage 5")
        self.assertEqual((damage["key"], damage["args"]), ("adjust_hp", {"pin_id": 1, "delta": -5}))
        full = next(i for i in items if i["label"] == "Full heal")
        self.assertEqual((full["key"], full["args"]), ("update_pin", {"pin_id": 1, "hp": 10}))
        hide = next(i for i in items if i["label"] == "Hide from players")
        self.assertEqual(hide["args"], {"pin_id": 1, "hidden": True})
        together = _sub(items, "👣 Follow / carry")
        self.assertEqual(_labels(together), ["Thug follows…"])
        self.assertEqual(together[0]["items"][0]["args"], {"pin_id": 1, "leader_id": 2})
        conditions = _sub(items, "Add condition")
        self.assertEqual(conditions[0]["key"], "add_condition")
        self.assertEqual(conditions[0]["args"]["rounds"], 2)

    def test_hidden_pin_and_custom_conditions(self):
        types = [{"name": "SANGRANDO", "summary": "1 dmg", "config": {"turnos": 3}}]
        items = battle_gm.pin_menu(self.state(_pin(1, "Thug", hidden=True), types=types), 1)
        self.assertIn("Reveal to players", _labels(items))
        reveal = next(i for i in items if i["label"] == "Reveal to players")
        self.assertEqual(reveal["args"], {"pin_id": 1, "hidden": False})
        conditions = _sub(items, "Add condition")
        self.assertTrue(conditions[-2].get("separator"))
        self.assertEqual(conditions[-1]["label"], "SANGRANDO  //  1 dmg")
        self.assertEqual(conditions[-1]["args"], {"pin_id": 1, "name": "SANGRANDO", "rounds": 3})
        together = _sub(items, "👣 Follow / carry")
        self.assertEqual(_labels(together), ["(select another pin first, then right-click this one)"])
        self.assertFalse(together[0]["enabled"])

    def test_carrying_following(self):
        ana = _pin(1, "Ana", kind="PLAYER", carrying={"pin": 2, "mode": "COSTAS"}, following=3)
        bob = _pin(2, "Bob", kind="ALLY", carried_by=1)
        cid = _pin(3, "Cid", kind="ALLY")
        state = self.state(ana, bob, cid)
        together = _sub(battle_gm.pin_menu(state, 1), "👣 Follow / carry")
        self.assertEqual(_labels(together)[:2], ["⬇ Ana: put Bob down", "✋ Ana: stop following Cid"])
        self.assertEqual(together[1]["args"], {"pin_id": 1, "leader_id": None})
        # Cid selected before, Ana right-clicked: Cid follows Ana; Ana carries someone: no carry entry
        together = _sub(battle_gm.pin_menu(state, 1, selected_id=3), "👣 Follow / carry")
        self.assertEqual(_labels(together), ["⬇ Ana: put Bob down", "✋ Ana: stop following Cid", "",
                                             "👣 Cid follows Ana", "Ana follows…"])
        # Ana selected, Cid right-clicked: Ana is carrying, so no carry submenu
        self.assertNotIn("🫂 Ana carries Cid", _labels(battle_gm.move_together(state, ana, cid)))
        # two free pins: the carry submenu with both modes
        free = battle_gm.move_together(state, cid, _pin(4, "Dan"))
        carry = _sub(free, "🫂 Cid carries Dan")
        self.assertEqual([(c["key"], c["args"]["mode"]) for c in carry], [("carry", "COSTAS"), ("carry", "COLO")])
        self.assertEqual(_labels(battle_gm.move_together(state, bob, None)), ["⬇ Bob: get down"])

    def test_door_cell_and_empty_cell(self):
        state = self.state(_pin(1, "Thug"), tiles={"3,4": "DOOR", "5,5": "DOOR_OPEN"})
        items = battle_gm.pin_menu(state, None, cell=(3, 4))
        self.assertEqual([(i["key"], i["label"]) for i in items if not i.get("separator")],
                         [("toggle_door", "🚪 Open door"), ("add_pin", "Add pin...")])
        self.assertEqual(items[0]["args"], {"session_id": 7, "x": 3, "y": 4})
        self.assertEqual(battle_gm.pin_menu(state, 1, cell=(5, 5))[0]["label"], "🚪 Close door")
        self.assertEqual(_labels(battle_gm.pin_menu(state, None, cell=(0, 0))), ["Add pin..."])

    def test_run_menu_action_allow_list(self):
        calls = []

        class Fake:
            class db:                                       # (the GM check: actor 9 is the GM)
                @staticmethod
                def connect():
                    import contextlib
                    return contextlib.nullcontext(None)

            @staticmethod
            def _admin(_con, actor):
                if actor != 9:
                    raise PermissionError("Only the GM can change battle sessions.")

            def update_pin(self, pin_id, actor, **changes):
                calls.append(("update_pin", pin_id, actor, changes))

            def set_follow(self, pin_id, leader_id, actor):
                calls.append(("set_follow", pin_id, leader_id, actor))

        fake = Fake()
        battle_gm.run_menu_action(fake, 9, "update_pin", {"pin_id": 1, "hidden": True, "name": "evil", "x": 1})
        battle_gm.run_menu_action(fake, 9, "set_follow", {"pin_id": 1, "leader_id": None, "junk": 3})
        self.assertEqual(calls, [("update_pin", 1, 9, {"hidden": True}), ("set_follow", 1, None, 9)])
        for key in ("details", "add_pin", "db", "__class__", "end_battle"):
            with self.assertRaises(ValueError):
                battle_gm.run_menu_action(fake, 9, key, {"pin_id": 1})
        with self.assertRaises(ValueError):
            battle_gm.run_menu_action(fake, 9, "set_follow", {"pin_id": 1})       # leader_id missing
        with self.assertRaises(ValueError):
            battle_gm.run_menu_action(fake, 9, "update_pin", {"pin_id": 1})       # nothing to change
        with self.assertRaises(PermissionError):                                  # GM check before the key
            battle_gm.run_menu_action(fake, 5, "no_such_key", {})
        self.assertEqual(len(calls), 2)


class PinEditorAndRequestTests(unittest.TestCase):
    def test_pin_changes(self):
        pin = {"id": 1, "hp": 4, "max_hp": 10, "sheet_id": None, "move_speed": 5}
        base = {"id": 1, "hp": 10, "max_hp": 10, "preset_initiative": 3, "move_speed": 5, "hidden": False,
                "sheet_id": None}
        edited = {"hp": 10, "max_hp": 10, "preset_initiative": 3, "hidden": True, "sheet_id": None, "move_speed": 5}
        self.assertEqual(battle_gm.pin_changes(pin, base, edited), ({"hidden": True}, None))
        self.assertEqual(battle_gm.pin_changes(pin, base, dict(edited, preset_initiative=0, move_speed=7)),
                         ({"hidden": True, "preset_initiative": None}, 7))
        changes, _speed = battle_gm.pin_changes(pin, base, dict(edited, hp=8, sheet_id=42))
        self.assertEqual(changes, {"hidden": True, "sheet_id": 42})          # the ficha's VIDA wins
        changes, _speed = battle_gm.pin_changes(dict(pin, sheet_id=42), dict(base, sheet_id=None),
                                                dict(edited, hp=8, sheet_id=42))
        self.assertEqual(changes["hp"], 8)                                     # not newly linked: kept
        self.assertEqual(battle_gm.pin_changes(pin, {}, {"hp": 3}), ({"hp": 3}, None))   # no base: all

    def test_add_pin_values(self):
        kind, names, kw = battle_gm.add_pin_values({"kind": "ENEMY", "name": " Thug ", "copies": 3,
                                                    "preset_initiative": 0, "user_id": 5})
        self.assertEqual((kind, names), ("ENEMY", ["Thug 1", "Thug 2", "Thug 3"]))
        self.assertEqual((kw["preset_initiative"], kw["user_id"], kw["max_hp"]), (None, None, 10))
        kind, names, kw = battle_gm.add_pin_values({"kind": "ALLY", "copies": 2, "preset_initiative": 4})
        self.assertEqual((names, kw["preset_initiative"]), (["Ally 1", "Ally 2"], None))
        _kind, names, kw = battle_gm.add_pin_values({"kind": "PLAYER", "copies": 4, "user_id": 5})
        self.assertEqual((names, kw["user_id"]), (["Player"], 5))
        _kind, names, kw = battle_gm.add_pin_values({"kind": "ENEMY", "copies": 4, "sheet_id": 3,
                                                     "preset_initiative": 6})
        self.assertEqual((names, kw["sheet_id"], kw["preset_initiative"]), (["Enemy"], 3, 6))
        with self.assertRaises(ValueError):
            battle_gm.add_pin_values({"kind": "DRAGON"})

    def test_add_pin_form(self):
        users = [{"id": 1, "username": "a", "display_name": "Ana", "active": True, "discord_id": "77"},
                 {"id": 2, "username": "b", "display_name": "", "active": True},
                 {"id": 3, "username": "c", "display_name": "Old", "active": False, "discord_id": "88"}]
        sheets = [{"id": 9, "name": "Kai", "owner_name": "Ana", "owner_discord_id": "77", "data": {"vida": 30}},
                  {"id": 8, "name": "Npc", "owner_discord_id": "88", "data": {}}]
        form = battle_gm.add_pin_form(users, sheets)
        self.assertEqual(form["kinds"], ["ENEMY", "PLAYER", "ALLY"])
        self.assertEqual(form["users"], [{"id": 1, "name": "Ana"}, {"id": 2, "name": "b"}])
        self.assertEqual([(s["label"], s["vida"], s["owner_user_id"]) for s in form["sheets"]],
                         [("Kai  //  Ana", 30, 1), ("Npc", 10, None)])
        self.assertEqual((form["max_hp"], form["copies"]["max"], form["preset"]["zero_text"]),
                         ({"min": 1, "max": 9999, "default": 10}, 12, "ROLL d20"))
        self.assertEqual(form["enables"]["PLAYER"], {"preset": False, "player": True, "copies": False})

    def _request(self, rid, kind="DAMAGE", **extra):
        request = {"id": rid, "kind": kind, "pin_name": "Raiva", "target_name": "Ana", "label": "soco",
                   "expr": "1d6", "details": ["4"], "total": 4, "target_pin_id": 2, "payload": {}}
        request.update(extra)
        return request

    def rows(self, *requests, pins=()):
        return battle_gm.request_rows({"admin": True, "pins": list(pins) or [_pin(2, "Ana"), _pin(3, "Thug")],
                                       "requests": list(requests)})

    def test_request_rows_kinds(self):
        rows = self.rows(
            self._request(1, "MOVE", payload={"x": 3, "y": 4}),
            self._request(2, "PERK", label="Cura", payload={"effect": "heals 5", "note": "on Ana"}),
            self._request(3, "ACTION", payload={"targets": [2, 3], "rolagem": True, "cells": [[1, 1], [1, 2]]}),
            self._request(4, "ATTACK"),
            self._request(5, "DAMAGE", payload={"acerto": {"total": 15, "expr": "1d20+2"}}),
        )
        self.assertEqual(rows[0]["lines"], ["Raiva — OUT OF TURN", "wants to move to 3,4"])
        self.assertEqual(rows[1]["lines"], ["Raiva — ✨ PERK", "wants to use Cura: heals 5", "“on Ana”"])
        self.assertEqual(rows[2]["lines"], ["Raiva → Ana, Thug  OUT OF TURN", "💥 soco (1d6): rolled when you accept",
                                            "also leaves an effect on 2 tile(s)"])
        self.assertEqual(rows[3]["lines"], ["Raiva → Ana  YOUR ATTACK", "💥 soco (1d6): 4 → 4"])
        self.assertEqual(rows[4]["lines"], ["Raiva → Ana", "🎯 ACERTO 15 (1d20+2)", "💥 soco (1d6): 4 → 4"])
        self.assertEqual([r["amount_editable"] for r in rows], [False, False, False, True, True])
        self.assertEqual([r["deny_label"] for r in rows], ["DENY", "DENY", "DENY", "CANCEL", "DENY"])
        self.assertEqual([r["accept_label"] for r in rows], ["ACCEPT"] * 5)
        self.assertTrue(all(r["bulk"] for r in rows) and all(r["picker"] is None for r in rows))
        self.assertEqual(rows[3]["parts"][0][-1], ("YOUR ATTACK", "orange"))
        self.assertEqual(battle_gm.bulk_labels(5), ("ACCEPT ALL (5)", "DENY ALL"))
        self.assertEqual(battle_gm.request_rows({"admin": False, "requests": [self._request(1)]}), [])

    def test_request_without_a_total_shows_zero(self):
        rows = self.rows(self._request(1, total=None), self._request(2))
        self.assertEqual([r["amount"] for r in rows], [0, 4])

    def test_request_rows_reaction_states(self):
        hit = {"total": 12, "expr": "1d20+1"}
        waiting_player = {"acerto": hit, "estado": "AGUARDANDO", "quem": "JOGADOR"}
        waiting_gm = {"acerto": hit, "estado": "AGUARDANDO", "quem": "MESTRE"}
        done = {"acerto": hit, "estado": "FEITA", "texto": "Ana blocks", "dano": 2}
        none = {"acerto": hit, "estado": "SEM", "motivo": "already reacted"}
        rows = self.rows(
            self._request(1, payload={"reacao": waiting_player, "rolagem": True}),
            self._request(2, payload={"reacao": waiting_gm, "rolagem": True}),
            self._request(3, payload={"reacao": done}),
            self._request(4, payload={"reacao": none}),
        )
        self.assertEqual(rows[0]["lines"], ["Raiva → Ana", "🎯 ACERTO 12 (1d20+1)", "💥 soco (1d6): rolled after the reaction",
                                            "⏳ waiting for Ana's reaction"])
        self.assertEqual(rows[0]["accept_label"], "ACCEPT (no reaction)")
        self.assertFalse(rows[0]["amount_editable"])
        self.assertEqual(rows[1]["lines"][-1], "⚔ you react for Ana: pick it below, then ACCEPT")
        self.assertIsNotNone(rows[1]["picker"])
        self.assertEqual((rows[2]["lines"][-1], rows[2]["amount"]), ("Ana blocks", 2))
        self.assertEqual((rows[3]["lines"][-1], rows[3]["amount"]), ("no reaction: already reacted", 4))
        self.assertEqual(rows[3]["parts"][-1], [("no reaction: already reacted", "grey")])
        self.assertIsNone(battle_gm.reaction_parts({"estado": "FEITA"}, "Ana"))            # no ACERTO: no line

    def test_picker_values(self):
        request = {"target_pin_id": 3, "reaction_perks": [
            {"key": "bsh_resistencia", "name": "Pele de Aço"}, {"key": "neu_instintiva", "name": "Reação"},
            {"key": "neu_calculo", "name": "Cálculo"}]}
        no_ficha = battle_gm.reaction_picker(request, {"pins": [_pin(3, "Thug")]})
        self.assertEqual([o["key"] for o in no_ficha["options"]], ["NENHUMA", "ESQUIVA", "BLOQUEIO", "CONTRA", "PELE"])
        self.assertEqual(no_ficha["options"][-1]["label"], "🛡 PELE DE AÇO (½ damage, no roll)")
        self.assertEqual(no_ficha["perk_enabled"]["CONTRA"], ["neu_calculo"])
        self.assertEqual(no_ficha["perk_enabled"]["ESQUIVA"], ["neu_instintiva", "neu_calculo"])
        values = battle_gm.picker_values
        self.assertEqual(values(no_ficha, "NENHUMA"), {})
        self.assertEqual(values(no_ficha, "PELE"), {"reaction": "BLOQUEIO", "perks": ["bsh_resistencia"]})
        self.assertEqual(values(no_ficha, "ESQUIVA", perks=["neu_calculo", "neu_instintiva"]),
                         {"reaction": "ESQUIVA", "perks": ["neu_instintiva", "neu_calculo"]})
        self.assertEqual(values(no_ficha, "CONTRA", amount=6, perks=["neu_instintiva"]),
                         {"reaction": "CONTRA", "counter_amount": 6})          # instintiva: not on CONTRA
        self.assertEqual(values(no_ficha, "BLOQUEIO"), {"reaction": "BLOQUEIO"})
        dice = battle_gm.reaction_picker({"target_pin_id": 3},
                                         {"pins": [_pin(3, "Ally", sheet_id=5, custom_dice=["Soco", "Tiro"])]})
        self.assertEqual(values(dice, "CONTRA"), {"reaction": "CONTRA", "counter_key": "Soco"})
        self.assertEqual(values(dice, "CONTRA", dice="Tiro", amount=9), {"reaction": "CONTRA", "counter_key": "Tiro"})
        with self.assertRaises(ValueError):
            values(dice, "CONTRA", dice="Bomba")
        sheet_only = battle_gm.reaction_picker({"target_pin_id": 3}, {"pins": [_pin(3, "Ally", sheet_id=5)]})
        self.assertEqual(values(sheet_only, "CONTRA", amount=9), {"reaction": "CONTRA"})
        with self.assertRaises(ValueError):
            values(dice, "PELE")                                                # no Pele de Aço there

    def test_resolve_all_skips_answered(self):
        sent = []

        class Fake:
            def resolve_damage_request(self, rid, accept, actor, amount=None):
                if rid == 2:
                    raise ValueError("That damage request was already answered.")
                sent.append((rid, accept, actor, amount))

        result = battle_gm.resolve_all(Fake(), 9, [1, 2, 3], True, {1: None, 3: 7})
        self.assertEqual(result, {"done": [1, 3], "skipped": [2]})
        self.assertEqual(sent, [(1, True, 9, None), (3, True, 9, 7)])

    def test_resolve_all_raises_other_refusals(self):
        sent = []

        class Fake:
            def resolve_damage_request(self, rid, accept, actor, amount=None):
                if rid == 2:
                    raise ValueError("The amount must be a number.")
                if rid == 4:
                    raise ValueError("That damage request no longer exists.")
                sent.append(rid)

        self.assertEqual(battle_gm.resolve_all(Fake(), 9, [4, 1], True), {"done": [1], "skipped": [4]})
        with self.assertRaisesRegex(ValueError, "The amount must be a number."):
            battle_gm.resolve_all(Fake(), 9, [1, 2, 3], True, {2: "x"})
        self.assertEqual(sent, [1, 1])                     # (3 not reached: the bad one stops the batch)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.temp.name) / "gm.sqlite3")
        self.gm = self.db.create_user("gm", "GM", PASSWORD, rank="AGENTE", role="ADMIN", clearance=5)
        self.kai = self.db.create_user("kai", "Kai", PASSWORD, rank="AGENTE")
        self.sheets = SheetService(self.db)
        self.sheets.set_discord_id(self.kai, "42", self.gm)
        self.sheet = self.sheets.create_sheet("Kai", 2, 2, 1, 1, self.kai)
        OperationService(self.db).start_operation("Op", [self.kai], self.gm)
        self.battle = BattleService(self.db, rng=_Dice(15))
        self.session = self.battle.create_session("Docas", 12, 8, self.gm)
        self.me = self.battle.add_pin(self.session, "PLAYER", "Kai", self.gm, sheet_id=self.sheet, x=5, y=3)
        self.thug = self.battle.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=20, preset_initiative=1,
                                        x=1, y=3)

    def tearDown(self):
        self.temp.cleanup()

    def pin(self, pin_id):
        state = self.battle.session_state(self.session, self.gm)
        return next((p for p in state["pins"] if p["id"] == pin_id), None)

    def attacks(self):
        return [a["nome"] for a in self.pin(self.thug)["npc_attacks"]]

    def test_save_pin_keeps_fields_not_sent(self):
        self.battle.adjust_hp(self.thug, -6, self.gm)                      # damage after the form opened
        result = battle_gm.save_pin(self.battle, self.thug, self.gm, {"hidden": True, "preset_initiative": 0})
        self.assertEqual(result["changes"], {"hidden": True, "preset_initiative": None})
        pin = self.pin(self.thug)
        self.assertEqual((pin["hp"], pin["hidden"], pin["preset_initiative"]), (14, True, None))
        battle_gm.save_pin(self.battle, self.thug, self.gm, {"move_speed": 7})
        self.assertEqual(self.pin(self.thug)["move_speed"], 7)
        with self.assertRaises(PermissionError):
            battle_gm.save_pin(self.battle, self.thug, self.kai, {"hidden": False})
        with self.assertRaises(PermissionError):                              # GM check before the fields
            battle_gm.save_pin(self.battle, self.thug, self.kai, {"bogus": 1})
        with self.assertRaisesRegex(ValueError, "Unknown pin fields"):
            battle_gm.save_pin(self.battle, self.thug, self.gm, {"name": "Boss"})
        with self.assertRaisesRegex(ValueError, "That pin is no longer on the map."):
            battle_gm.save_pin(self.battle, 9999, self.gm, {"hidden": False})

    def test_add_pins_and_menu_action(self):
        ids = battle_gm.add_pins(self.battle, self.session, self.gm, {"kind": "ENEMY", "name": "Rato", "copies": 2})
        self.assertEqual([self.pin(pid)["name"] for pid in ids], ["Rato 1", "Rato 2"])
        battle_gm.run_menu_action(self.battle, self.gm, "update_pin", {"pin_id": ids[0], "hidden": True})
        self.assertTrue(self.pin(ids[0])["hidden"])
        battle_gm.run_menu_action(self.battle, self.gm, "adjust_hp", {"pin_id": ids[0], "delta": -5})
        self.assertEqual(self.pin(ids[0])["hp"], 5)
        with self.assertRaises(PermissionError):
            battle_gm.run_menu_action(self.battle, self.kai, "update_pin", {"pin_id": ids[0], "hidden": False})

    def test_menu_action_refuses_a_player_on_their_own_pin(self):
        bob = self.battle.add_pin(self.session, "ALLY", "Bob", self.gm, x=6, y=3)
        self.battle.start_battle(self.session, self.gm)              # live: Kai may steer his own pin
        self.battle.roll_initiative_for_discord("42")
        for _ in range(6):                                               # Kai's turn
            if self.battle.session_state(self.session, self.gm)["session"]["turn_pin_id"] == self.me:
                break
            self.battle.next_turn(self.session, self.gm)
        before = (self.pin(self.me), self.pin(bob))
        for key, args in (("set_follow", {"pin_id": self.me, "leader_id": bob}),
                          ("carry", {"pin_id": self.me, "target_id": bob, "mode": "COSTAS"}),
                          ("drop", {"pin_id": self.me})):
            with self.assertRaises(PermissionError, msg=key) as caught:
                battle_gm.run_menu_action(self.battle, self.kai, key, args)
            self.assertEqual(str(caught.exception), "Only the GM can change battle sessions.")
        self.assertEqual((self.pin(self.me), self.pin(bob)), before)
        # (the same calls are allowed to the player directly, on their own pin: the menu is the GM's)
        self.battle.set_follow(self.me, bob, self.kai)

    def test_resolve_all_skips_a_really_answered_request(self):
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("42")
        state = self.battle.session_state(self.session, self.gm)
        self.assertEqual(battle_gm.resolve_all(self.battle, self.gm, [987654], True),
                         {"done": [], "skipped": [987654]})
        self.assertIsNotNone(state)

    def test_edit_npc_attack(self):
        self.battle.set_npc_attacks(self.thug, [GARRA, ONDA], self.gm)
        edit = self.battle.edit_npc_attack
        edit(self.thug, None, {"nome": "Mordida", "dano": "1d4"}, self.gm)                 # new
        self.assertEqual(self.attacks(), ["Garra", "Onda", "Mordida"])
        edit(self.thug, 0, dict(GARRA, nome=battle_gm.duplicate_name("Garra")), self.gm, expected_name="Garra",
             copy=True)                                                                     # duplicate
        self.assertEqual(self.attacks(), ["Garra", "Onda", "Mordida", "Garra (2)"])
        # a stale index: the PC reordered / removed meanwhile -> uniform message, nothing saved
        before = self.pin(self.thug)["npc_attacks"]
        for index, name in ((1, "Garra"), (9, "Garra"), (-1, "Garra")):
            with self.assertRaises(ValueError) as caught:
                edit(self.thug, index, {"nome": "X", "dano": "1"}, self.gm, expected_name=name)
            self.assertEqual(str(caught.exception), CHANGED)
        with self.assertRaises(ValueError) as caught:
            edit(self.thug, 1, None, self.gm, expected_name="Garra")                       # delete, stale
        self.assertEqual(str(caught.exception), CHANGED)
        self.assertEqual(self.pin(self.thug)["npc_attacks"], before)
        # keep_shape: the phone's edit keeps the stored ataque (and can't send another one)
        edit(self.thug, 1, {"nome": "Onda 2", "acerto": "1d20+1", "dano": "2d6", "categoria": "poder",
                            "ataque": {"tipo": "AREA", "raio": 1}}, self.gm, expected_name="Onda", keep_shape=True)
        onda = self.pin(self.thug)["npc_attacks"][1]
        self.assertEqual((onda["nome"], onda["dano"], onda["ataque"]["tipo"]), ("Onda 2", "2d6", "LINHA"))
        edit(self.thug, 0, {"nome": "Garra", "dano": "2d4", "ataque": ONDA["ataque"]}, self.gm,
             expected_name="Garra", keep_shape=True)
        self.assertNotIn("ataque", self.pin(self.thug)["npc_attacks"][0])        # had none: stays single target
        edit(self.thug, 2, None, self.gm, expected_name="Mordida")                          # delete
        self.assertEqual(self.attacks(), ["Garra", "Onda 2", "Garra (2)"])
        with self.assertRaises(PermissionError):
            edit(self.thug, 0, None, self.kai, expected_name="Garra")
        with self.assertRaises(ValueError):                                                 # still checked
            edit(self.thug, 0, {"nome": "Garra", "dano": ""}, self.gm, expected_name="Garra")

    def test_fire_npc_attack(self):
        self.battle.set_npc_attacks(self.thug, [GARRA, ONDA], self.gm)
        self.battle.start_battle(self.session, self.gm)
        self.battle.roll_initiative_for_discord("42")
        with self.assertRaises(ValueError) as caught:
            self.battle.fire_npc_attack(self.thug, 0, "Onda", self.me, None, self.gm)     # reordered on the PC
        self.assertEqual(str(caught.exception), CHANGED)
        with self.assertRaises(ValueError) as caught:
            self.battle.fire_npc_attack(self.thug, 5, "Garra", self.me, None, self.gm)
        self.assertEqual(str(caught.exception), CHANGED)
        with self.assertRaises(PermissionError):
            self.battle.fire_npc_attack(self.thug, 0, "Garra", self.me, None, self.kai)
        self.battle.rng = _Dice(*([10] * 20))
        result = self.battle.fire_npc_attack(self.thug, 0, "Garra", self.me, None, self.gm)
        self.assertEqual((result["label"], result["targets"]), ("Garra", ["Kai"]))
        self.assertEqual(result["acerto"], 13)                                              # 1d20+3 with 10


if __name__ == "__main__":
    unittest.main()
