# Phase 3b: D&D 5e spells, inventory and features with uses (plan)

Spec: `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (Phase 3: Magias, Inventory, Ficha).

Constraints: SRD 5.1 values, Portuguese terms, dev build only, no Motus change, **no migration** (everything lives in
`system_sheets.data_json`; old sheets get empty lists from `normalize`).

1. `systems/dnd5e/equipment.py` (data): 37 weapons, 12 armours + shield, class/race proficiencies. 1 lb = 0.5 kg.
2. `systems/dnd5e/rules.py`: lists `inventario`, `magias`, `recursos`, `moedas`, `concentracao`, each entry with a
   stable `id`. CA from armour, Defesa sem Armadura, carrying (FOR x 7.5 kg), 3 attunements, weapon attacks, armour
   warnings, preparation limit, cast (slot / pact / ritual / cantrip scaling / upcast), concentration (save on
   damage), features by rest. `attacks(sheet)` = typed ones + equipped weapons.
3. `sheets.py`: `add_entry/edit_entry/remove_entry` (blocked by the lock) and `act` (play: goes on when locked, except
   that a locked sheet's player can't raise quantities or coins).
4. `qt_dnd_lists.py`: MAGIAS, INVENTÁRIO, RECURSOS panels in the FICHAS page.
5. Bot: `!magia <nome>`, `!equipamentos`, `!recurso`, weapon attacks in `!rolar`.
6. Docs, full dev suite, throwaway PostgreSQL, screenshot.

Not here: spending ammunition by itself, cover and range (3c, on the board); the SRD spell texts and the rest of the
equipment (3d).
