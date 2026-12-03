# Phase 2: system layer + Motus Ultimatum name — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline, as Phases 0–1). Steps use `- [ ]`.

**Goal:** every database runs a named game system (Motus Ultimatum today), the app shows only that system's pages and commands, the operations map image lives in the database, a new Motus game starts with rules only, and the Phase 1 small issues are fixed.

**Architecture:** a new `app/systems/` package holds a registry of `GameSystem` descriptions (key, name, pages, console commands, `new_campaign`). `motus` describes today's app unchanged; `dnd5e` is registered as *not available yet* (Phase 3 fills it). The main window asks `system_of(db)` once and hides what the system lacks; the login refuses a database whose system this build doesn't have. The map image moves to a `campaign_assets` table (migration 46).

**Tech stack:** Python 3, PySide6, SQLite (tests) / PostgreSQL 18, unittest.

**Spec:** `docs/superpowers/specs/2026-12-01-multi-system-hosting-design.md` (Phase 2).

## Global Constraints
- Dev build only (`CHANNEL = "dev"`, version 11.0.0); never touch the live database or the stable settings.
- No change in how any Motus rule plays out; no data loss.
- "LSH DATA BANK" stays the app's name; "Motus Ultimatum" shows in the picker, title bar and sidebar.
- A new Motus database starts with rules only (perks, research tree, conditions, settings); no Arsenal/catalog items, no map image.
- Existing databases get the current `example_map.png` stored by the migration (so the table looks the same).
- Full suite (`python -m unittest discover -s tests`) green after each task.

## Review Focus
1. A database whose `lsh_instance.system` is unknown or not available yet (e.g. `dnd5e`) → login refuses it with a plain message; never opens it as Motus.
2. Map page with no image in the database → placeholder text, plots still drawable; no crash.
3. Migration 46 on a fresh database (no users) stores no map; on a database with users stores it; on a COPY INTO DEV (users arrive before 46) stores it.
4. Uploading a non-image or a >8 MB file → refused with a message, nothing stored.
5. A FOUND host whose fingerprint matches a saved entry with an old address → the saved entry follows the new address; a different fingerprint never rewrites anything.

## Rulings (made while planning)
- **Battle/sheet hooks are not moved in this phase.** The spec asks for `battle.py`/`qt_app.py` to call system hooks; with only one system, moving 330 KB of battle code behind hooks has no consumer and no test that could fail first. Phase 3 extracts each hook when the D&D test that needs it exists. Cost if wrong: Phase 3 carries that untangling.
- **No about box exists**: the system name goes in the title bar, sidebar, console VERSION/STATUS and the version tooltip. Phase 3 adds an about box (with the SRD attribution).
- **Map image stored as base64 TEXT** (as avatars and battle backgrounds already are), one row per key in `campaign_assets`.
- **Uploaded maps keep their aspect ratio**, scaled to fit the 1374×831 map area, centred.

---

### Task 1: the systems registry
**Files:** create `app/systems/__init__.py`, `app/systems/motus.py`, `app/systems/dnd5e.py`; modify `app/hosting.py` (SYSTEMS), `app/db_registry.py` (SYSTEM_LABELS), `LSH.spec`; test `tests/test_systems_1100.py`.
**Produces:** `GameSystem(key, name, short, description, available, pages: frozenset[int], console: frozenset[str], new_campaign(con))`; `get_system(key) -> GameSystem|None`; `system_of(db) -> GameSystem` (motus on any read problem or a pre-45 database); `available_systems()`; `label(key) -> str`; `refusal(info) -> str|None`; `ALL_PAGES = frozenset(range(14))`.
- [ ] Tests: motus has every page and console command; dnd5e lacks pages 2,3,5,11 and commands MAP/OPERATION(S)/MISSION(S)/ARSENAL; `system_of` returns motus for a fresh SQLite db and for a db raising on `instance_info`; `refusal({"system":"dnd5e"})` names D&D 5e; `refusal({"system":"xyz"})` names the key; `refusal({"system":"motus"})` and `refusal(None)` are None; `hosting.SYSTEMS` and `db_registry.SYSTEM_LABELS` come from the registry.
- [ ] Implement; run tests; full suite.

### Task 2: login refuses a system this build lacks
**Files:** `app/qt_auth.py`; test in `tests/test_systems_1100.py`.
- [ ] Test: a SQLite db stamped `system='dnd5e'` → `_open_database` result marks it refused and `login` sets a status containing "D&D 5e" without authenticating.
- [ ] Implement `system_refusal(db)` (reads `instance_info` only when version ≥ 45); `_foreign` holds the refusal text (truthy) or False; statuses use it.

### Task 3: the main window follows the system
**Files:** `app/qt_app.py`; test in `tests/test_systems_1100.py`.
- [ ] Tests: MainWindow on a fresh SQLite db has `system.key == "motus"`, title contains "MOTUS ULTIMATUM", no page hidden for the GM by the system; `apply_system_pages(nav, system)` hides 2,3,5,11 for dnd5e; `console_help(system)` drops lines naming hidden commands; console `ARSENAL` with dnd5e answers "not part of D&D 5e".
- [ ] Implement.

### Task 4: the map image lives in the database
**Files:** `app/migrations.py` (46 `campaign_map_image`), `app/operations.py`, `app/qt_map.py`, `app/qt_app.py`; tests `tests/test_systems_1100.py`, update `tests/test_database_migrations.py`.
**Produces:** `OperationsService.map_image_stamp() -> str`, `map_image() -> bytes|None`, `set_map_image(actor_id, data: bytes) -> str`; `TerritoryMapCanvas.set_map_image(data: bytes|None)`, `.has_map_image`.
- [ ] Tests: fresh db → stamp "" and image None; db with a user before migrating 46 → image equals `img/example_map.png`; `set_map_image` by GM stores and changes the stamp; by a player → PermissionError; non-image / >8 MB → ValueError; canvas without image shows placeholder (`has_map_image` False) and `set_map_image(png)` turns it True.
- [ ] Implement; ADMIN MAP gets "MAP IMAGE..." (GM); refresh loads the image when the stamp changes; the player screen uses the same image.

### Task 5: a new Motus game starts with rules only
**Files:** `app/systems/motus.py`, `app/qt_databases.py` (`_prepare_database`); test in `tests/test_systems_1100.py`.
- [ ] Test: `new_campaign(con)` on a fresh db leaves `arsenal_items` and `item_types` empty, keeps `research_nodes` (75), `battle_condition_types`, `operation_settings`; refuses (does nothing) on a db with users.
- [ ] Implement; `_prepare_database` calls `system.new_campaign`.

### Task 6: Phase 1 small issues
**Files:** `app/hosting.py`, `app/discovery.py`, `app/qt_databases.py`, `app/qt_app.py`, `app/db_registry.py`; tests in `tests/test_hosting_1100.py`.
- [ ] `list_adapters(max_age=30)` caches the PowerShell read (test: two calls run the reader once; `max_age=0` re-reads).
- [ ] A "this PC only" host answers no discovery query (test: `answer` returns None for mode local).
- [ ] `db_registry.follow_moved_host(found)` updates the host of a saved joined entry with the same fingerprint+database and a different address (tests: moves; different fingerprint untouched; hosted entries untouched). The picker calls it on every scan.
- [ ] The CREATE wizard can't be cancelled or closed while creating (test: `reject()` while busy keeps it open).
- [ ] The login screen offers the picker again once a busy start-up ends with "DATABASE NOT CONFIGURED" (test: `_refresh` after busy→idle opens it once).

### Task 7: docs, build, verification
- [ ] README-DEV (systems package), Checklist 11.0.0 items; full suite; PostgreSQL check of migration 46 on the throwaway cluster; open a copy of the dev TEST COPY with the new code and compare counts; `build.bat`.
