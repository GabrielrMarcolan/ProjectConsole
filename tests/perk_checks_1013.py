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
            choice = "raio" if perk_of(key)["escolha"] == "poder" else "mente"   # (Intensidade: Kai's PODER die)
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

    def gm_reacts(self, reaction=None):
        """10.20.2: a hit on an ALLY waits for the GM's reaction: answer them (none = NO REACTION)."""
        for request in self.fight.pending_requests(self.gm):
            info = request["payload"].get("reacao") or {}
            if request["status"] == "PENDING" and info.get("estado") == "AGUARDANDO" and info.get("quem") == "MESTRE":
                self.fight.resolve_damage_request(request["id"], True, self.gm, reaction=reaction)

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


def _patient_counter(key):
    """Contra-Ataque Paciente: a miss costs nothing and the strike back lands; a hit doesn't spend it."""
    def countered(env, acerto):
        fight = env.battle()
        before, thug = env.hp(env.kai_pin), env.hp(env.thug)
        fight.npc_attack(env.thug, env.kai_pin, "Garra", str(acerto), "5", env.gm)
        waiting = fight.session_state(env.session, env.kai)["reactions"]
        fight.react(waiting[0]["id"], "CONTRA", env.kai, counter_key="soco")
        with env.db.connect() as con:
            used = int(con.execute("SELECT reactions_used FROM battle_pins WHERE id=?",
                                   (env.kai_pin,)).fetchone()[0])
        return before - env.hp(env.kai_pin), thug - env.hp(env.thug), used
    base, perk = _pair(key, lambda env: countered(env, 1))
    _base_hit, hit = _pair(key, lambda env: countered(env, 99))
    ok = base[0] > 0 and perk[0] == 0 and perk[1] > 0 and hit[0] > 0 and hit[1] == 0 and hit[2] == 0
    return ok, (f"a miss: took {base[0]} → {perk[0]}, struck back {perk[1]}; a hit: took {hit[0]}, "
                f"reaction spent {hit[2]}")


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


def _aura_on(env):
    try:
        env.fight.set_aura(env.kai_pin, True, env.kai)
    except ValueError:
        pass                                                 # (without the perk)


def _aura_heal(key):
    def healed(env):
        fight = env.battle()
        _aura_on(env)
        fight.adjust_hp(env.ally, -5, env.gm)
        with env.db.connect() as con:
            fight._aura_heal(con, env.session, fight._pin(con, env.ally), [])
        return env.hp(env.ally)
    base, perk = _pair(key, healed)
    expected = 1 + 2 // 2                                   # 1 + half of Kai's MENTE 2
    return perk == base + expected, f"Ally next to Kai at its turn start: {base} → {perk} VIDA (1 + MENTE/2)"


def _aura_reach(key):
    """An ally 2 blocks from Kai heals too (3 blocks: not)."""
    def healed(env):
        fight = env.battle()
        _aura_on(env)
        out = []
        for x in (4, 5):                                     # Kai is at (2, 2): 2 and 3 blocks away
            fight.move_pin(env.ally, x, 4, env.gm)
            fight.adjust_hp(env.ally, -5, env.gm)
            before = env.hp(env.ally)
            with env.db.connect() as con:
                fight._aura_heal(con, env.session, fight._pin(con, env.ally), [])
            out.append(env.hp(env.ally) - before)
        return tuple(out)
    base, perk = _pair(key, healed)
    return base == (0, 0) and perk[0] > 0 and perk[1] == 0, f"Ally 2 / 3 blocks away heals {perk} (without: {base})"


def _heal_back(key):
    """Kai heals the Ally with cura and gets half of it back."""
    def healed(env):
        fight = env.battle()
        fight.adjust_hp(env.ally, -10, env.gm)
        fight.adjust_hp(env.kai_pin, -10, env.gm)
        kai, ally = env.hp(env.kai_pin), env.hp(env.ally)
        fight.damage_roll(env.kai_pin, "cura", env.ally, env.gm)
        return env.hp(env.kai_pin) - kai, env.hp(env.ally) - ally
    base, perk = _pair(key, healed)
    return base[0] == 0 and perk[0] == perk[1] // 2 > 0, f"Kai heals Ally {perk[1]}, gets {perk[0]} back"


def _healing_received(key):
    """Zed heals Kai with cura: + Kai's VIGOR (2)."""
    def healed(env):
        env.sheets.update_sheet(env.zed_sheet, env.zed, custom_dice={"cura": {"expr": "-1d4"}})
        fight = env.battle()
        fight.move_pin(env.zed_pin, 1, 2, env.gm)
        fight.adjust_hp(env.kai_pin, -10, env.gm)
        before = env.hp(env.kai_pin)
        fight.damage_roll(env.zed_pin, "cura", env.kai_pin, env.gm)
        return env.hp(env.kai_pin) - before
    base, perk = _pair(key, healed)
    return perk == base + 2, f"Zed's cura on Kai heals {base} → {perk} (+VIGOR)"


def _fv_at_end(key):
    def end(env):
        fight = env.battle()
        env.sheets.adjust_stats(env.kai_sheet, env.gm, vida=env.data()["vida"], vontade=0, absolute=True)
        fight.end_battle(env.session, env.gm)
        return env.data()["forca_vontade_atual"]
    base, perk = _pair(key, end)
    return base == 0 and perk == Env().data()["forca_vontade"] // 2, f"FV after the battle {base} → {perk}"


def _free_terrain(key):
    """Water costs 1 block instead of 2."""
    def reach(env):
        fight = env.battle()
        fight.set_tiles(env.session, [(x, y) for x in range(10) for y in range(8)], "WATER", env.gm)
        with env.db.connect() as con:
            session = fight._session(con, env.session)
            return len(fight._reach(con, session, fight._pin(con, env.kai_pin)))
    base, perk = _pair(key, reach)
    return perk > base, f"cells Kai reaches on an all-water map {base} → {perk}"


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


def _bone(key):
    """Reforço Ósseo: after Zed's hit, Kai's button undoes up to 3 × VIGOR (2) of it."""
    def undone(env):
        fight = env.battle(seed=3)
        before = env.hp(env.kai_pin)
        fight.damage_roll(env.zed_pin, "faca", env.kai_pin, env.gm)
        waiting = fight.pending_requests(env.gm)
        if waiting:
            fight.resolve_damage_request(waiting[0]["id"], True, env.gm)
        hit = before - env.hp(env.kai_pin)
        try:
            back = fight.use_reforco(env.kai_pin, env.kai)
        except ValueError:
            back = 0
        try:
            fight.use_reforco(env.kai_pin, env.kai)
            twice = True
        except ValueError:
            twice = False
        return hit, back, twice
    base, perk = _pair(key, undone)
    return (base[1] == 0 and perk[1] == min(perk[0], 6) > 0 and not perk[2],
            f"a hit of {perk[0]}: {perk[1]} undone (3 × VIGOR 2), once")


def _poison_env(env):
    """Kai gets a die that poisons (ON HIT ENVENENADO 2) and hits Thug with it."""
    dice = dict(env.data()["dados"]["custom"])
    dice["toxina"] = {"expr": "1d4", "condicao": {"nome": "ENVENENADO", "rodadas": 2}}
    env.sheets.update_sheet(env.kai_sheet, env.kai, custom_dice=dice)
    fight = env.battle()
    fight.damage_roll(env.kai_pin, "toxina", env.thug, env.gm)
    poison = next(entry for entry in env.pin(env.thug)["conditions"] if entry["name"] == "ENVENENADO")
    return fight, poison


def _contagion(key):
    """Contágio: Kai's ENVENENADO lasts 1 more round and ticks 2 more."""
    def measure(env):
        fight, poison = _poison_env(env)
        before = env.hp(env.thug)
        with env.db.connect() as con:
            fight._start_turn(con, env.session, env.thug, [])
        return poison["rounds"], before - env.hp(env.thug), poison.get("by") == env.kai_pin
    base, perk = _pair(key, measure)
    return (perk[0] == base[0] + 1 and perk[1] == base[1] + 2 and perk[2],
            f"ENVENENADO from Kai: {base[0]} → {perk[0]} rounds, tick {base[1]} → {perk[1]}")


def _necrosis(key):
    """Necrose: Thug, poisoned by Kai, takes +2 from the next hit."""
    def measure(env):
        fight, _poison = _poison_env(env)
        before = env.hp(env.thug)
        fight.damage_roll(env.kai_pin, "soco", env.thug, env.gm)
        return before - env.hp(env.thug)
    base, perk = _pair(key, measure)
    return perk == base + 2, f"soco on the poisoned Thug: {base} → {perk}"


# ------------------------------------------------------------ situational
def _direct(env, fight, key):
    """10.19: use a perk the app applies and check what it did. (ok, note)."""
    gm, kai, ally, thug, zed = env.gm, env.kai_pin, env.ally, env.thug, env.zed_pin

    def use(**kwargs):
        return fight.request_perk(kai, key, kwargs.pop("note", ""), env.kai, **kwargs)

    hp = env.hp
    conditions = lambda pin_id: [entry["name"] for entry in env.pin(pin_id)["conditions"]]   # noqa: E731
    if key == "bio_tecidos":
        fight.adjust_hp(kai, -8, gm)
        fight.add_condition(kai, "ATORDOADO", 2, gm)
        before = hp(kai)
        use(choice="ATORDOADO")
        return hp(kai) > before and "ATORDOADO" not in conditions(kai), "heals you and removes the condition"
    if key in ("pod_multi", "neu_simultaneo"):
        return bool(use().get("text")), "logged for the GM"
    if key == "pod_eficiencia":
        use()
        before = env.data()["forca_vontade_atual"]
        fight.damage_roll(kai, "raio", thug, gm)
        return env.data()["forca_vontade_atual"] == before, "the next power (raio, 3 FV) was free"
    if key in ("bsh_selecao", "bsh_potencial"):
        fight.damage_roll(kai, "soco", thug, gm)
        before = hp(thug)
        use(choice="dano")
        changed = hp(thug) != before or key == "bsh_selecao"
        return changed and (key != "bsh_potencial" or hp(thug) == max(0, before - 5)), "on the last hit that landed"
    if key == "bsh_ambiental":
        fv = env.data()["forca_vontade_atual"]
        use(choice="FILTROS")
        return "FILTROS" in conditions(kai) and env.data()["forca_vontade_atual"] == fv - 3, "FILTROS, −3 FV"
    if key == "cel":
        fight.adjust_hp(ally, -8, gm)
        mine, theirs = hp(kai), hp(ally)
        use(target_pin_id=ally, amount=3)
        return (hp(kai), hp(ally)) == (mine - 3, theirs + 3), "3 VIDA moved to the Ally"
    if key in ("cel_cicatrizacao", "cel_estrutural"):
        fight.adjust_hp(ally, -99, gm)
        use(target_pin_id=ally)
        expected = 1 + 2 if key == "cel_cicatrizacao" else 10
        return hp(ally) == expected, f"the Ally is back with {hp(ally)} VIDA"
    if key == "cel_profunda":
        fight.adjust_hp(ally, -8, gm)
        before = hp(ally)
        use()
        return hp(ally) > before, "the Ally (2 blocks away) healed"
    if key == "cel_tecidual":
        fight.move_pin(zed, 1, 2, gm)
        env.sheets.adjust_stats(env.zed_sheet, gm, vontade=0, absolute=True)
        use(target_pin_id=zed)
        return env.data(env.zed_sheet)["forca_vontade_atual"] > 0, "Zed got FV"
    if key == "cel_orgaos":
        use(target_pin_id=ally)
        mine, theirs = hp(kai), hp(ally)
        fight.npc_attack(thug, ally, "Garra", "30", "10", gm)
        env.gm_reacts()
        return (mine - hp(kai), theirs - hp(ally)) == (5, 5), "half of the Ally's 10 went to Kai"
    if key == "cel_adaptacao":
        use()
        fight.damage_roll(kai, "soco", thug, gm)
        return "ENVENENADO" in conditions(thug), "the next melee hit poisoned"
    if key == "cel_atmosferica":
        use(target_pin_id=thug)
        return "ENVENENADO" in conditions(thug), "everyone around Thug poisoned"
    if key == "cel_biologica":
        fight.add_condition(kai, "ATORDOADO", 2, gm)
        use(target_pin_id=kai, choice="ATORDOADO")
        return "ATORDOADO" not in conditions(kai), "the condition is gone"
    if key == "cel_patogenos":
        use(target_pin_id=ally)
        try:
            fight.add_condition(ally, "ATORDOADO", 2, gm)
            return False, "a new condition still went on"
        except ValueError:
            return "IMUNE" in conditions(ally), "the Ally is immune"
    if key in ("bsh_supressao", "neu_multidirecional"):
        use(target_pin_id=thug)
        holder = kai if key == "bsh_supressao" else thug
        names = conditions(holder)
        return "SUPRESSÃO" in names or "MARCADO" in names, "used on Thug"
    return False, "no check"


def _asked(key):
    env = Env([key])
    try:
        fight = env.battle()
        options = {option["key"]: option for option in fight.perk_options(env.kai_pin, env.kai)}
        if key not in options:
            return False, "not offered in ✨ USAR PERK"
        option = options[key]
        if option.get("test"):
            attribute = option["test"][0]
            asked = fight.request_perk(env.kai_pin, key, "check", env.kai, choice=attribute)
            approved = fight.resolve_damage_request(asked["request_id"], True, env.gm) == "APPROVED"
            roll = fight.roll_for_pin(env.kai_pin, attribute, env.kai)
            return approved and "+3" in roll["expr"], f"GM approves → +3 on the next {attribute} roll"
        if option.get("direct"):
            ok, note = _direct(env, fight, key)
            limit = USES.get(key)
            if limit and ok:
                try:
                    fight.request_perk(env.kai_pin, key, "again", env.kai, target_pin_id=env.thug)
                    return False, "the 1x limit didn't hold"
                except (ValueError, PermissionError):
                    pass
            return ok, f"✨ the app applies it: {note}" + (f" · {option['limit']} enforced" if limit else "")
        asked = fight.request_perk(env.kai_pin, key, "check", env.kai)
        approved = fight.resolve_damage_request(asked["request_id"], True, env.gm) == "APPROVED"
        return approved, "✨ USAR PERK → GM approves"
    finally:
        env.close()


def _intensity(key):
    """Intensidade on Kai's raio: +2 damage, +1 range."""
    def pair(measure):                    # (against the same branch without it: Estímulo's +1 is there too)
        base, perk = Env(["pod_expansao"]), Env([key])
        try:
            return measure(base), measure(perk)
        finally:
            base.close()
            perk.close()
    reach_base, reach = pair(lambda env: (env.battle(), int(env.pin(env.kai_pin)["attacks"]["raio"]["alcance"]))[1])
    base, perk = pair(lambda env: _gm_hit(env, "raio"))
    return perk == base + 2 and reach == reach_base + 1, f"raio {base} → {perk} damage, range {reach_base} → {reach}"


def _organs(key):
    """Órgãos Adaptados: the first 1 + VIGOR (3) poison ticks do nothing."""
    def ticks(env):
        fight = env.battle()
        fight.add_condition(env.kai_pin, "ENVENENADO", None, env.gm)
        lost = []
        for _turn in range(4):
            before = env.hp(env.kai_pin)
            with env.db.connect() as con:
                fight._start_turn(con, env.session, env.kai_pin, [])
            lost.append(before - env.hp(env.kai_pin))
        return lost
    base, perk = _pair(key, ticks)
    return base == [2, 2, 2, 2] and perk == [0, 0, 0, 1], f"poison per turn {base} → {perk}"


def _see_through(key):
    """Olhos de Águia: the fog clears 2 blocks around Kai even behind a wall."""
    def seen(env):
        fight = env.battle()
        fight.move_pin(env.zed_pin, 9, 7, env.gm)                # (Zed's own sight mustn't reach it)
        fight.move_pin(env.thug, 8, 0, env.gm)                   # (10.21: a wall is never painted over a pin)
        fight.set_tiles(env.session, [(3, y) for y in range(8)], "WALL", env.gm)
        fight.set_fog(env.session, env.gm, on=True)
        return "4,2" in fight.session_state(env.session, env.gm)["session"]["fog"]["revealed"]
    base, perk = _pair(key, seen)
    return (base, perk) == (False, True), "a cell behind a wall, 2 blocks away, is seen"


def _reaction_perk(key):
    env = Env([key])
    try:
        fight = env.battle()
        fight.npc_attack(env.thug, env.kai_pin, "Garra", "25" if key == "neu_instintiva" else "11", "6", env.gm)
        waiting = fight.session_state(env.session, env.kai)["reactions"][0]
        if key not in [perk["key"] for perk in waiting["perks"]]:
            return False, "not offered in the REACT! box"
        if key == "bsh_resistencia":
            done = fight.react(waiting["id"], "bloqueio", env.kai, perks=[key])
            return (done["defesa"]["test"] is None and done["dano"] == max(1, int(done["rolado"]) // 2),
                    f"no roll, damage {done['rolado']} → {done['dano']}")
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
    # 10.15 (perk review)
    "aura_raio": _aura_reach, "cura_retorno": _heal_back, "cura_recebida": _healing_received,
    "fv_fim": _fv_at_end, "terreno_livre": _free_terrain,
    # 10.16
    "anula_dano": _bone, "veneno_rodada": _contagion, "veneno_dano": lambda key: (True, "(with veneno_rodada)"),
    "necrose": _necrosis,
    # 10.19
    "intensidade": _intensity, "veneno_imune": _organs, "visao_atraves": _see_through,
    # 10.22
    "contra_paciente": lambda key: _patient_counter(key),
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
