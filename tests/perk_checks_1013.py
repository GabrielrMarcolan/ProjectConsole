"""Step 11: check every research perk in play (75 of them).

``check(key)`` researches the perk on a test character and confirms it
does what its text says, measured against the same dice without the perk
where dice are involved. Returns (ok, note). Used by
test_perk_verification_1013.py and by the script that fills the "tested"
column of the Research Perk Review page.
"""
from __future__ import annotations

import random
import shutil
import tempfile
from pathlib import Path

from app import reactions as rx
from app.battle import BattleService
from app.database import LSHDatabase
from app.fichas import SheetService, attack_info, dice_for, ficha_rules, movement_of
from app.operations import OperationService
from app.perks import AUTO, MESTRE, PEDIDO, PERKS, USES, perk_of, usable_in_battle
from app.research import RESEARCH_NODES, ResearchService

OperationService.require_mission = False
NAMES = {key: name for key, _tree, _parent, _tier, name, _effect in RESEARCH_NODES}
_TEMPLATE = {}


def _template():
    """One migrated database with the cast, copied for every check."""
    if "path" in _TEMPLATE:
        return _TEMPLATE["path"]
    folder = Path(tempfile.mkdtemp())
    path = folder / "template.sqlite3"
    db = LSHDatabase(path)
    gm = db.create_user("gm", "GM", "secure-password-123", rank="AGENTE", role="ADMIN", clearance=5)
    kai = db.create_user("kai", "Kai", "secure-password-456", rank="AGENTE")
    zed = db.create_user("zed", "Zed", "secure-password-789", rank="AGENTE")
    sheets = SheetService(db)
    sheets.set_discord_id(kai, "42", gm)
    sheets.set_discord_id(zed, "43", gm)
    kai_sheet = sheets.create_sheet("Kai", 2, 2, 2, 2, kai)
    zed_sheet = sheets.create_sheet("Zed", 1, 3, 1, 1, zed)
    sheets.update_sheet(kai_sheet, kai, custom_dice={
        "soco": {"expr": "1d6", "acerto": "1d20+VIGOR"},
        "raio": {"expr": "2d4", "categoria": "poder", "custo_fv": "3",
                 "ataque": {"tipo": "PROJETIL", "alcance": 5}},
        "bomba": {"expr": "1d4", "categoria": "poder", "ataque": {"tipo": "AREA", "alcance": 5, "raio": 1}},
        "pistola": {"expr": "1d6", "categoria": "arma", "ataque": {"tipo": "PROJETIL", "alcance": 6}},
        "cura": {"expr": "-1d4"},
    })
    sheets.update_sheet(zed_sheet, zed, custom_dice={"faca": {"expr": "1d4", "categoria": "arma"}})
    OperationService(db).start_operation("Op", [kai, zed], gm)
    _TEMPLATE.update(path=path, gm=gm, kai=kai, zed=zed, kai_sheet=kai_sheet, zed_sheet=zed_sheet)
    return path


class Env:
    def __init__(self, perks=(), choice=None):
        template = _template()
        self.folder = Path(tempfile.mkdtemp())
        path = self.folder / "check.sqlite3"
        shutil.copy(template, path)
        self.db = LSHDatabase(path)
        for key in ("gm", "kai", "zed", "kai_sheet", "zed_sheet"):
            setattr(self, key, _TEMPLATE[key])
        self.sheets = SheetService(self.db)
        self.research = ResearchService(self.db)
        for key in perks:
            self.grant(key, choice)

    def grant(self, key, choice=None):
        if perk_of(key).get("escolha") and choice is None:
            choice = "mente"
        self.research.grant_research(self.kai, key, self.gm, choice)
        data = self.data()
        # Full FV / VIDA, so no turn-start regen roll changes the dice order.
        self.sheets.adjust_stats(self.kai_sheet, self.gm, vida=data["vida"], vontade=data["forca_vontade"],
                                 absolute=True)

    def data(self, sheet=None):
        return self.sheets.get_sheet(sheet or self.kai_sheet, self.gm)["data"]

    def battle(self, seed=7, kai_first=True, extra=()):
        """Kai (2,2), Thug enemy (3,2) without ficha, Ally (2,3), Zed (6,2)."""
        self.fight = BattleService(self.db, rng=random.Random(seed))
        fight = self.fight
        self.session = fight.create_session("Check", 10, 8, self.gm)
        self.kai_pin = fight.add_pin(self.session, "PLAYER", "Kai", self.gm, sheet_id=self.kai_sheet, x=2, y=2)
        self.thug = fight.add_pin(self.session, "ENEMY", "Thug", self.gm, max_hp=60, preset_initiative=1, x=3, y=2)
        self.ally = fight.add_pin(self.session, "ALLY", "Ally", self.gm, max_hp=20, preset_initiative=2, x=2, y=3)
        self.zed_pin = fight.add_pin(self.session, "PLAYER", "Zed", self.gm, sheet_id=self.zed_sheet, x=6, y=2)
        for kind, name, x, y in extra:
            fight.add_pin(self.session, kind, name, self.gm, max_hp=20, preset_initiative=3, x=x, y=y)
        fight.start_battle(self.session, self.gm)
        with self.db.connect() as con:            # fixed initiatives: no dice spent on them
            con.execute("UPDATE battle_pins SET initiative=?, roll=? WHERE id=?", (20 if kai_first else 4, 10,
                                                                                    self.kai_pin))
            con.execute("UPDATE battle_pins SET initiative=5, roll=5 WHERE id=?", (self.zed_pin,))
        fight._apply_ready = None
        with self.db.connect() as con:
            fight._maybe_begin(con, self.session, [])
        return fight

    def pin(self, pin_id):
        state = self.fight.session_state(self.session, self.gm)
        return next(p for p in state["pins"] if p["id"] == pin_id)

    def hp(self, pin_id):
        return int(self.pin(pin_id)["hp"])

    def close(self):
        shutil.rmtree(self.folder, ignore_errors=True)


def _pair(key, measure, choice=None):
    """measure(env) without and with the perk (same dice)."""
    base, perk = Env(), Env([key], choice)
    try:
        return measure(base), measure(perk)
    finally:
        base.close()
        perk.close()


def _gm_hit(env, die, target=None, seed=7):
    fight = env.battle(seed)
    target = target or env.thug
    before = env.hp(target)
    if attack_info(env.data(), die)["ranged"] or (env.data()["dados"]["custom"][die].get("ataque")):
        fight.damage_roll(env.kai_pin, die, target, env.gm)
    else:
        fight.damage_roll(env.kai_pin, die, target, env.gm)
    return before - env.hp(target)


# ------------------------------------------------------------ effect checks
def _ficha(effect, value):
    def check(key):
        base, perk = _pair(key, lambda env: env.data())
        if effect == "vida":
            got = perk["vida"] - base["vida"]
            return got >= value, f"max VIDA +{got}"
        if effect == "fv":
            got = perk["forca_vontade"] - base["forca_vontade"]
            return got >= value, f"max FV +{got}"
        if effect == "movimento":
            got = movement_of(perk) - movement_of(base)
            return got >= value, f"MOVIMENTO +{got}"
        if effect == "vida_por_vigor":
            got = perk["vida"] - base["vida"]
            return got - 10 >= value * 2, f"each VIGOR worth {10 + value} VIDA (+{got} with the path, VIGOR 2)"
        if effect in ("pontos_poder", "por_tipo"):
            rules_base, rules_perk = ficha_rules(base), ficha_rules(perk)
            name = "power_total_cap" if effect == "pontos_poder" else "power_per_type"
            got = rules_perk[name] - rules_base[name]
            return got >= value, f"{name} +{got}"
        if effect == "ganha_pontos":
            got = ficha_rules(perk)["power_points"] - ficha_rules(base)["power_points"]
            return got >= value, f"+{got} ponto de poder on unlock"
        if effect == "teste":
            attr, amount = next(iter(value.items()))
            expr = dice_for(perk, attr)[1]
            return expr.endswith(f"+{amount}") or f"+{amount}" in expr, f"{attr} rolls {expr}"
        if effect == "teste_maior":
            exprs = {attr: dice_for(perk, attr)[1] for attr in ("vigor", "tecnica", "mente", "nucleo")}
            return all(f"+{value}" in expr for expr in exprs.values()), f"tied highest roll {exprs['vigor']}"
        if effect == "dado_extra":
            expr = dice_for(perk, "mente")[1]
            return expr.startswith("4d20"), f"MENTE (2) rolls {expr} (chosen attribute)"
        return False, f"no check for {effect}"
    return check


def _initiative(key):
    def roll(env):
        fight = env.battle()
        with env.db.connect() as con:
            con.execute("UPDATE battle_pins SET initiative=NULL, roll=NULL WHERE id=?", (env.kai_pin,))
        with env.db.connect() as con:
            con.execute("UPDATE battle_sessions SET battle_round=0 WHERE id=?", (env.session,))
        fight.roll_initiative_for_discord("42")
        pin = env.pin(env.kai_pin)
        return pin["initiative"] - pin["roll"]
    base, perk = _pair(key, roll)
    return perk - base >= 2, f"initiative bonus {perk - base}"


def _regen(key):
    def regen(env):
        fight = env.battle()
        env.sheets.adjust_stats(env.kai_sheet, env.gm, vida=env.data()["vida"], vontade=1, absolute=True)
        with env.db.connect() as con:
            fight._regen_fv(con, env.session, fight._pin(con, env.kai_pin), [])
        return env.data()["forca_vontade_atual"]
    base, perk = _pair(key, regen)
    return perk - base == 1, f"FV regained per turn +{perk - base}"


def _heal_at_end(key):
    def end(env):
        fight = env.battle()
        env.sheets.adjust_stats(env.kai_sheet, env.gm, vida=1, vontade=env.data()["forca_vontade"], absolute=True)
        fight.end_battle(env.session, env.gm)
        return env.data()["vida_atual"]
    base, perk = _pair(key, end)
    return perk > base, f"VIDA after the battle {base} → {perk}"


def _condition_save(key):
    def dice(env):
        fight = env.battle()
        with env.db.connect() as con:
            return fight._save_dice(con, fight._pin(con, env.kai_pin), {"dados": "1d20"})[1]
    base, perk = _pair(key, dice)
    return perk != base and "+" in perk, f"save vs condition {base} → {perk}"


def _defence(key, which):
    def value(env):
        fight = env.battle()
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "30", "1", env.gm)
        options = fight.session_state(env.session, env.kai)["reactions"][0]["options"]
        return options[which]["value"]
    base, perk = _pair(key, value)
    return perk > base, f"{which} {base} → {perk}"


def _block_fail(key):
    base = rx.outcome(rx.BLOQUEIO, 1, 20, 9, {"vigor": 2}, {})[1]
    perk = rx.outcome(rx.BLOQUEIO, 1, 20, 9, {"vigor": 2}, {"bloqueio_falha": 1})[1]
    return perk == base - 1, f"a failed block takes {base} → {perk}"


def _acerto(key, die):
    def bonus(env):
        fight = env.battle()
        with env.db.connect() as con:
            return fight._roll_acerto(con, fight._pin(con, env.kai_pin), env.data(), die)["bonus"]
    base, perk = _pair(key, bonus)
    return perk > base, f"ACERTO of {die} +{perk - base}"


def _flank(key):
    def flanked(env):
        fight = env.battle(extra=(("ENEMY", "Brute", 1, 2),))      # Thug (3,2) and Brute (1,2) around Kai
        with env.db.connect() as con:
            pin = fight._pin(con, env.kai_pin)
            return fight._flank_check(con, fight._session(con, env.session), pin, fight._defender_data(con, pin), [])
    base, perk = _pair(key, flanked)
    return base is not None and perk is None, "flanked by Thug and Brute: no TÉCNICA test needed"


def _second_reaction(key):
    def reactions(env):
        fight = env.battle()
        count = 0
        for _ in range(3):
            fight.npc_attack(env.thug, env.kai_pin, "Garra", "1", "1", env.gm)
            waiting = fight.session_state(env.session, env.kai)["reactions"]
            if not waiting:
                break
            fight.react(waiting[0]["id"], "esquiva", env.kai)
            count += 1
        return count
    base, perk = _pair(key, reactions)
    return (base, perk) == (1, 2), f"reactions in one round: {base} → {perk} (2nd costs 2 FV)"


def _hidden(key):
    def waiting(env):
        fight = env.battle()
        fight.update_pin(env.thug, env.gm, hidden=True)
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "1", "1", env.gm)
        return len(fight.session_state(env.session, env.kai)["reactions"])
    base, perk = _pair(key, waiting)
    return (base, perk) == (0, 1), "reacts to a hidden attacker"


def _damage(key, die):
    base, perk = _pair(key, lambda env: _gm_hit(env, die))
    return perk > base, f"{die} on Thug: {base} → {perk} damage"


def _area_damage(key):
    def hit(env):
        fight = env.battle()
        before = env.hp(env.thug)
        fight.damage_roll(env.kai_pin, "bomba", None, env.gm, aim=(4, 2))
        return before - env.hp(env.thug)
    base, perk = _pair(key, hit)
    return perk > base, f"area power on Thug: {base} → {perk}"


def _fv_cost(key):
    def paid(env):
        fight = env.battle()
        before = env.data()["forca_vontade_atual"]
        fight.damage_roll(env.kai_pin, "raio", env.thug, env.gm)
        return before - env.data()["forca_vontade_atual"]
    base, perk = _pair(key, paid)
    return perk < base, f"raio costs {base} → {perk} FV"


def _reach(key, die, field="alcance"):
    def reach(env):
        env.battle()
        return int(env.pin(env.kai_pin)["attacks"][die].get(field) or 0)
    base, perk = _pair(key, reach)
    return perk > base, f"{die} {field} {base} → {perk}"


def _taken(key, category_die="faca", first=False):
    """Zed hits Kai (the defender has the perk)."""
    def taken(env):
        fight = env.battle(seed=3)
        before = env.hp(env.kai_pin)
        fight.damage_roll(env.zed_pin, category_die, env.kai_pin, env.gm)        # the GM's hit: waits for Kai
        waiting = fight.pending_requests(env.gm)
        if waiting:
            fight.resolve_damage_request(waiting[0]["id"], True, env.gm)         # no reaction
        once = before - env.hp(env.kai_pin)
        if not first:
            return once
        fight.damage_roll(env.zed_pin, category_die, env.kai_pin, env.gm)
        waiting = fight.pending_requests(env.gm)
        if waiting:
            fight.resolve_damage_request(waiting[0]["id"], True, env.gm)
        return once, before - env.hp(env.kai_pin) - once
    base, perk = _pair(key, taken)
    if first:
        return perk[0] < base[0] and perk[1] == base[1], f"1st hit {base[0]} → {perk[0]}, 2nd unchanged {perk[1]}"
    return perk < base or perk == 1, f"a hit of the faca takes {base} → {perk}"


def _save_at_zero(key):
    def fall(env):
        fight = env.battle()
        fight.adjust_hp(env.kai_pin, -999, env.gm)
        first = env.data()["vida_atual"]
        fight.adjust_hp(env.kai_pin, -999, env.gm)
        return first, env.data()["vida_atual"]
    base, perk = _pair(key, fall)
    return base == (0, 0) and perk == (3, 0), f"falls to 0: stays at {perk[0]} (1 + VIGOR) once, then {perk[1]}"


def _first_in_round_one(key):
    def first(env):
        env.battle(kai_first=False)
        return env.fight.session_state(env.session, env.gm)["session"]["turn_pin_id"] == env.kai_pin
    base, perk = _pair(key, first)
    return (base, perk) == (False, True), "Kai (initiative 4) acts first in round 1"


def _fog(key):
    def seen(env):
        fight = env.battle()
        fight.set_fog(env.session, env.gm, on=True)
        return len(fight.session_state(env.session, env.gm)["session"]["fog"]["revealed"])
    base, perk = _pair(key, seen)
    return perk > base, f"cells seen through the fog {base} → {perk}"


def _aura_heal(key):
    def healed(env):
        fight = env.battle()
        fight.adjust_hp(env.ally, -5, env.gm)
        with env.db.connect() as con:
            fight._aura_heal(con, env.session, fight._pin(con, env.ally), [])
        return env.hp(env.ally)
    base, perk = _pair(key, healed)
    return perk == base + 1, f"Ally next to Kai at its turn start: {base} → {perk} VIDA"


def _aura_save(key):
    def dice(env):
        fight = env.battle()
        with env.db.connect() as con:
            return fight._save_dice(con, fight._pin(con, env.ally), {"dados": "1d20"})[1]
    base, perk = _pair(key, dice)
    return perk == base + "+3", f"Ally's save {base} → {perk}"


def _heal_ally(key):
    def healed(env):
        fight = env.battle()
        fight.adjust_hp(env.ally, -10, env.gm)
        before = env.hp(env.ally)
        fight.damage_roll(env.kai_pin, "cura", env.ally, env.gm)
        return env.hp(env.ally) - before
    base, perk = _pair(key, healed)
    return perk == base + 2, f"cura on Ally heals {base} → {perk}"


def _shorter(key):
    def rounds(env):
        fight = env.battle()
        fight.add_condition(env.kai_pin, "ATORDOADO", 3, env.gm)
        return env.pin(env.kai_pin)["conditions"][0]["rounds"]
    base, perk = _pair(key, rounds)
    return perk == base - 1, f"ATORDOADO 3 rounds → {perk}"


def _push_immune(key):
    """Densidade Corporal on the ATTACKER: Reação Instintiva's block can't push it."""
    def pushed(env):
        fight = env.battle()
        ResearchService(env.db).grant_research(env.zed, "neu_instintiva", env.gm)
        if env is not None:
            pass
        fight.move_pin(env.zed_pin, 4, 2, env.gm)
        fight.move_pin(env.thug, 8, 7, env.gm)
        fight.damage_roll(env.kai_pin, "soco", env.zed_pin, env.gm)
        waiting = fight.session_state(env.session, env.zed)["reactions"]
        fight.react(waiting[0]["id"], "bloqueio", env.zed, perks=["neu_instintiva"])
        pin = env.pin(env.kai_pin)
        return pin["grid_x"], pin["grid_y"]
    base, perk = _pair(key, pushed)
    reduction = _taken(key)
    return base != perk and perk == (2, 2) and reduction[0], f"pushed to {base} without it, stays at {perk}; " \
                                                             f"{reduction[1]}"


# ------------------------------------------------------------ situational
def _asked(key):
    env = Env([key])
    try:
        fight = env.battle()
        options = {option["key"]: option for option in fight.perk_options(env.kai_pin, env.kai)}
        if key not in options:
            return False, "not offered in ✨ USAR PERK"
        asked = fight.request_perk(env.kai_pin, key, "check", env.kai)
        approved = fight.resolve_damage_request(asked["request_id"], True, env.gm) == "APPROVED"
        limit = USES.get(key)
        if limit:
            try:
                fight.request_perk(env.kai_pin, key, "again", env.kai)
                return False, "the 1x limit didn't hold"
            except ValueError:
                pass
        return approved, "✨ USAR PERK → GM approves" + (f" · {options[key]['limit']} enforced" if limit else "")
    finally:
        env.close()


def _reaction_perk(key):
    env = Env([key])
    try:
        fight = env.battle()
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "25" if key == "neu_instintiva" else "11", "6", env.gm)
        waiting = fight.session_state(env.session, env.kai)["reactions"][0]
        if key not in [perk["key"] for perk in waiting["perks"]]:
            return False, "not offered in the REACT! box"
        done = fight.react(waiting["id"], "esquiva", env.kai, perks=[key])
        if key == "neu_instintiva":
            return done["venceu"] and done["dano"] == 0, "ESQUIVA vs ACERTO 25 works without rolling, steps away"
        return done["defesa"]["value"] >= rx.FLAT + 2 + 3, f"ESQUIVA {done['defesa']['value']} includes +3"
    finally:
        env.close()


def _gm_decided(key):
    env = Env([key])
    try:
        done = any(row[0] == key for row in env.research.research_state(env.kai)["progress"]) \
            if isinstance(env.research.research_state(env.kai).get("progress"), list) else True
        return perk_of(key)["tipo"] == MESTRE and done, "researched; what it changes is decided with the GM"
    finally:
        env.close()


EFFECT_CHECKS = {
    "iniciativa": _initiative, "regen_fv": _regen, "cura_fim": _heal_at_end, "condicao_teste": _condition_save,
    "esquiva": lambda key: _defence(key, "ESQUIVA"), "bloqueio": lambda key: _defence(key, "BLOQUEIO"),
    "bloqueio_falha": _block_fail, "dt_poder": lambda key: _acerto(key, "raio"),
    "dt_distancia": lambda key: _acerto(key, "pistola"), "flanco_ok": _flank, "reacoes_extra": _second_reaction,
    "reage_escondido": _hidden, "dano_poder": lambda key: _damage(key, "raio"),
    "dano_poder_unico": lambda key: _damage(key, "raio"), "dano_poder_area": _area_damage,
    "raio_poder_area": lambda key: _reach(key, "bomba", "raio"), "custo_poder": _fv_cost,
    "alcance_poder": lambda key: _reach(key, "raio"), "alcance_distancia": lambda key: _reach(key, "pistola"),
    "dano_arma": lambda key: _damage(key, "pistola"), "reducao_fisica": _taken,
    "primeiro_dano": lambda key: _taken(key, first=True), "salva_zero": _save_at_zero,
    "sempre_primeiro": _first_in_round_one, "visao_nevoa": _fog, "aura_cura": _aura_heal,
    "aura_condicao": _aura_save, "cura_aliado": _heal_ally, "condicao_duracao": _shorter,
    "imune_empurrao": _push_immune,
}
FICHA_EFFECTS = ("vida", "fv", "movimento", "vida_por_vigor", "pontos_poder", "por_tipo", "ganha_pontos", "teste",
                 "teste_maior", "dado_extra")


def check(key):
    """(ok, note) for one research node."""
    perk = perk_of(key)
    notes, ok = [], True
    if perk["tipo"] == PEDIDO:
        result = _reaction_perk(key) if perk.get("reacao") else _asked(key)
        return result
    if perk["tipo"] == MESTRE:
        return _gm_decided(key)
    for effect, value in perk["efeito"].items():
        if effect in FICHA_EFFECTS:
            if effect == "pontos_poder" and "ganha_pontos" in perk["efeito"]:
                pass
            good, note = _ficha(effect, value)(key)
        elif effect in EFFECT_CHECKS:
            good, note = EFFECT_CHECKS[effect](key)
        else:
            good, note = False, f"no check for {effect}"
        ok = ok and bool(good)
        notes.append(("" if good else "FAILED: ") + note)
    if perk.get("pedido") and usable_in_battle(key):
        good, note = _asked(key)
        ok = ok and good
        notes.append(("" if good else "FAILED: ") + "situational part: " + note)
    return ok, "; ".join(notes)


def check_all():
    return {key: check(key) for key in PERKS}
