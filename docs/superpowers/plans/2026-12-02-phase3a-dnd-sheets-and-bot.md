# Phase 3a: D&D 5e sheets, rolls and the Discord bot — plan

Spec: `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (Phase 3). The GM since asked for the
Discord bot to follow the database's system (overrides the spec's "no D&D in the bot").

Constraints: SRD 5.1 values only, Portuguese terms, dev build only (`available` = dev channel); no Motus change; the
soundboard stays shared by every system.

1. `app/systems/dnd5e/rules.py` (pure): abilities, 18 skills, 9 races, 12 classes, proficiency, slots (multiclass, pact),
   PV, d20 rolls, damage (crit doubles the dice), death saves, damage/heal, rests. Tests: `test_dnd5e_rules.py`.
2. Migration 47 `system_sheets` + `app/systems/dnd5e/sheets.py` (owner = LSH account; GM sees all and locks).
   Tests: `test_dnd5e_sheets.py`.
3. `app/qt_dnd_sheets.py`: FICHAS page of a D&D database. Pages hidden until built: 2 3 5 9 11 13.
4. Bot: `lsh_bridge.system_key()`, guards (no Motus sheets / mirror on another system), `discord-bot/dnd5e.py` for
   `!ficha`, `!fichas`, `!stats`, `!dados`, `!rolar`, `!descanso`, `!comandos`; Motus-only commands say so.
5. COPY INTO DEV keeps the source's system. Docs, suite, build.

Next: 3b spells + inventory, 3c bestiary + battle, 3d content + editor.
