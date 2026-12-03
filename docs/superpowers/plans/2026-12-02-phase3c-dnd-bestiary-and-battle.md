# Phase 3c: D&D 5e bestiary and battle on the shared board (plan)

Spec: `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (Phase 3: Bestiário, Battle on the shared board).

Constraints: dev build only; no Motus behaviour changes (its battle suite must pass untouched); SRD 5.1 values;
Portuguese terms; 1 square = 1.5 m; unreleased migration in `DEV_MIGRATIONS`.

Approach: `DndBattleService(BattleService)` overrides the hooks. A D&D pin has no `battle_pins.sheet_id` (that is a
Motus ficha), so the Motus perks / FV / gear code finds nothing and does nothing.

1. Migration 48 (dev): `system_content` (bestiary now, SRD content in 3d), `system_pins` (pin -> D&D sheet or stat
   block), `system_battles` (shared with the players or not).
2. `systems/dnd5e/monsters.py` (pure stat block) + `content.py` (GM's bestiary in the database).
3. `systems/dnd5e/combat.py` (pure): conditions and what they do, advantage from both sides, cover, ranges, typed
   damage (resistance, vulnerability, immunity), exhaustion (also in `rules.py`).
4. Spells, attacks and monster actions gain range and shape (`forma`, `tamanho`, `alcance_m`, `condicao`).
5. `systems/dnd5e/battle.py`: no operation needed; initiative d20 + DES; action / bonus / reaction / movement; attack
   vs CA; save spells and areas through `targeting`; concentration; death saves; opportunity attacks; ammunition.
6. `qt_dnd_battle.py` (page 9 of a D&D database) and `qt_dnd_bestiary.py` (GM's editor).
7. Docs, full dev suite, fuzz, throwaway PostgreSQL, screenshot.

Not here: legendary actions are text (the GM runs them); Discord posts of D&D battles; SRD monsters (3d).
