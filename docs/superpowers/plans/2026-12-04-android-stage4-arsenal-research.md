# Android Stage 4 (Arsenal, resources, inventory, research) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Phone players use the PC's RESOURCES / ARSENAL page (credit grade, RESOURCES and DATA balances, the arsenal catalog with why an item is locked, the cart, 💳 BUY into a ficha or the storage, the standard loadout), a ficha's INVENTÁRIO (equip, use, load, donate, store) and the STORAGE, and the RESEARCH trees (status of every node, start a research, choices).

**Architecture:** Most rules live in `operations.OperationService`, `inventory.InventoryService` and `research.ResearchService`, all taking the acting user. One rule is computed in the PC screen today (why an arsenal item is locked / over budget, `qt_app._show_resources`): it moves into `OperationService.arsenal_offer` first, with tests pinning the old texts, and the PC screen calls it. The service exposes everything as thin endpoints (`app/mobile/resources.py`, `app/mobile/research.py`), the watcher gets a `resources` event, and the phone gets MAIS → ARSENAL & RECURSOS, STORAGE, PESQUISA, and an INVENTÁRIO section on the sheet screen.

**Tech Stack:** as stage 3.

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (sections 2, 5.1 "where a PC screen holds its own rule…", 6 rows "Research" and "Arsenal, cart, default loadout, storage, economy", 7 stage 4). Stage 3 plan for the patterns: `docs/superpowers/plans/2026-12-04-android-stage3-ficha.md`.

## Global Constraints

- Everything in the stage 2 and stage 3 plans' Global Constraints still holds (local commits only, no co-author, no push; dev only; SQLite tests with `import _sandbox`; dual imports; PC wording, upper-case labels, PC palette; `PermissionError` → 403 `forbidden`, `ValueError` → 400 `invalid`; endpoints call the logic with the signed-in user's id exactly as the PC screens do; shared helpers in `app/mobile/routes.py`).
- Commit messages: `add: v11.0.20-dev phones <what>` (ProjectConsole), `add: v0.4.0 <what>` (android-app).
- API level: `API_LEVEL = 4`, `MIN_API = 1`; the phone sends `X-LSH-API: 4` (TS constant + Kotlin WebSocket header).
- Phone app version `0.4.0`, `versionCode 5`.
- The phone never computes prices, totals, grades, tier limits, lock reasons or research availability: the service returns them (`arsenal_offer`, `cart_total`, `research_state`'s `status`/`reason`).
- GM-only tools stay on the PC in this stage (arsenal item editor, item catalog editor, GIVE/REMOVE items, economy adjustments, tier/grade settings, research grant/revoke/node editing): stage 7 (GM area). The phone hides them; the service doesn't expose them yet.

## Review Focus

1. **BUY with not enough RESOURCES/DATA**: the service refuses with its own message; the cart stays as it was and the balances don't change. Test: Task 2 endpoint test; Task 5 store test.
2. **Two phones (or phone + PC) changing the same cart / inventory**: every change is the server's; after any change elsewhere the `resources` event refreshes the open screen within a second or two. Test: Task 3 watcher test; Task 4 store test.
3. **An item that LASTS N OPERATIONS or has USES**: the phone shows the remaining value the service gives and USE updates it; a used-up item disappears as on the PC. Test: Task 2 endpoint test for use_item.
4. **Research blocked**: a node the player can't start shows the service's `reason` and no START button; START with a choice-needing perk asks for the choice first. Test: Task 2 test (start without a needed choice → 400 with the logic's message) + Task 7 helper test.
5. **No main ficha (★)**: BUY defaults to the main ficha as on the PC; with none, the phone says so (the logic's message) and offers STORAGE. Test: Task 2.

---

### Task 1: Move the arsenal lock rule into the logic layer (PC)

**Files:** Modify `app/operations.py` (new `arsenal_offer`), `app/qt_app.py` (`_show_resources` uses it); Test `tests/test_arsenal_offer_1200.py` (new).

**Interfaces:** `OperationService.arsenal_offer(user_id, include_inactive=False) -> dict` = `{"grade": str, "resources": int, "data": int, "items": [item dict + {"required_grade": str, "locked": str ("" when free), "over_budget": bool, "tier_used": int | None, "tier_cap": int | None}], "tier_grades": {tier: grade}}`, computing exactly what `qt_app._show_resources` computes today (`required_grade_for`, `_grade_index`, `tier_limit_reason`, "MORE THAN YOU HAVE" = not locked and a cost above the balance; for admins nothing is locked and over_budget is false, as the PC does).
- [ ] Tests first (pin today's behaviour): a RECRUTA sees a GRADE-AGENTE item `locked == "NEEDS GRADE AGENTE"`; a full tier gives the `tier_limit_reason` text; an item costing more than the balance has `over_budget` and no lock; an admin sees nothing locked; `include_inactive` lists inactive items only when true.
- [ ] Implement; change `_show_resources` to use the returned `required_grade`/`locked`/`over_budget`/tier numbers (same texts on screen). Run the new test file and the existing resources/arsenal tests (grep tests/ for `_show_resources`, `arsenal`), then `tests/run_all.py` is not required (the controller runs it).
- [ ] Commit `add: v11.0.20-dev arsenal offer in the logic layer`.

### Task 2: Resources, inventory and research endpoints (PC)

**Files:** Create `app/mobile/resources.py`, `app/mobile/research.py`; Modify `app/mobile/__init__.py` (API 4), `app/mobile/server.py` (mount), `LSH.spec` (hiddenimports); Test `tests/test_mobile_resources_1200.py`.

**Interfaces** (under `/api/g/{game}/`, bearer; services cached per binding: `ops` (stage 2), new `inventory` = `InventoryService(db)` and `research` = `ResearchService(db)`, as `qt_app.py:2147-2150` builds them):

| Method + path | Body | Logic call (as the PC) | Answer |
|---|---|---|---|
| GET `arsenal` | – | `arsenal_offer(uid, include_inactive=admin)`, `user_loadout`, `cart_total`, `standard_loadout`, `inventory.my_fichas(uid, own_only=True)` | `{"offer", "cart": [...], "cart_total": {"resources","data"}, "standard": [...], "fichas": [...]}` |
| POST `arsenal/cart/add` | `{"item_id"}` | `acquire_arsenal_item` | 204 |
| POST `arsenal/cart/remove` | `{"item_id"}` | `release_arsenal_item` | 204 |
| POST `arsenal/cart/clear` | – | `clear_cart` | 204 |
| POST `arsenal/buy` | `{"sheet_id": int \| 0 \| null}` (0 = STORAGE, null = main ficha) | `buy_cart` | its result |
| POST `arsenal/standard/save` | – | `save_standard_loadout` | its result |
| POST `arsenal/standard/apply` | – | `apply_standard_loadout` | its result |
| GET `economy/history` | – | `economy_history(uid, limit=50)` | `{"history": [...]}` |
| GET `sheets/{id}/inventory` | – | `inventory.inventory(sheet_id, uid)` | its result |
| POST `inventory/{row}/equip` | `{"equipped": bool}` | `equip` | its result |
| POST `inventory/{row}/use` | – | `use_item` | its result |
| POST `inventory/{row}/load` | `{"load": int}` | `set_load` | its result |
| POST `inventory/{row}/donate` | `{"quantity": int}` | `donate_item` | its result |
| POST `inventory/{row}/store` | `{"quantity": int, "shared": bool}` | `store_item` | its result |
| GET `storage` | – | `inventory.storage(uid)` | its result |
| POST `storage/{id}/take` | `{"sheet_id", "quantity"}` | `take_from_storage` | its result |
| GET `research` | – | `research_state(uid)` | its result |
| POST `research/start` | `{"node_key", "choice"?}` | `start_research(uid, node_key, choice)` | its result |
| POST `research/choice` | `{"node_key", "choice"}` | `set_choice(uid, node_key, choice, actor_id=uid)` | its result |

Read the PC callers before wiring each (`qt_app.refresh_resources`/`_show_resources` and the cart/buy/standard handlers around `qt_app.py:11334-11720`; `qt_inventory.InventoryPanel` 178-480 and the storage dialog; `qt_app._research_page`/`refresh_research` 9402-9900), and pass the same arguments.
- [ ] Failing tests first (SQLite game; a GM; two players with Discord ids, a main ficha each; arsenal items made with `save_arsenal_item`; balances with `adjust_economy` as the GM): cart add/remove/clear and `cart_total`; BUY into the main ficha moves items into its inventory and lowers the balances; BUY over budget → 400 with the logic's message and nothing changes (Review Focus 1); BUY with `sheet_id: 0` → storage; BUY with no main ficha → the logic's message (Review Focus 5); equip/use (a 1-use item disappears, Review Focus 3)/donate/store/take; another player's inventory row → 403; research state shows statuses and reasons; start with a choice-needing node and no choice → 400 (Review Focus 4); API level 4; every route needs a session.
- [ ] Implement; run all `tests/test_mobile_*_1200.py`. Commit `add: v11.0.20-dev phones arsenal, inventory, research endpoints`.

### Task 3: `resources` live event (PC)

**Files:** Modify `app/mobile/live.py`; Test `tests/test_mobile_live_1200.py`.

The watcher's single pass adds one cheap token over the tables these screens read (economy ledger/balances, `user_loadout`, standard loadouts, inventory rows, storage rows, `user_research`, `arsenal_items`); check the real table names in `app/migrations.py`. When it changes it publishes `resources` `{}` to every subscriber (`users=None`), no notify (research completion and purchases already write notification rows that the stage-2 mapping notifies). `prime()` records it.
- [ ] Tests: prime skips history; a cart add, a buy, an equip, a research start each emit one `resources`; an unchanged pass emits nothing. Commit `add: v11.0.20-dev phones resources events`.

### Task 4: Phone api + stores

**Files:** Create `src/api/resources.ts`, `src/store/resources.ts` (arsenal, cart, standard loadout, storage, economy history), `src/store/research.ts`, tests; Modify `src/api/client.ts` + Kotlin `LinkConnection.kt` (API 4), `src/store/session.ts` (route `resources` events, reset), version 0.4.0 / versionCode 4→5.

Same patterns as `store/sheets.ts` (generation guard, coalesced refresh, serial queue for repeated taps on cart +/−, errors kept per screen with `clearError`). The sheet store's open sheet also reloads its inventory on `resources` (expose `inventory` on `useSheets.opened` or a separate `useInventory(sheetId)` store — pick the simpler and say why).
- [ ] Tests: Review Focus 1 (buy refusal keeps cart and balances), 2 (a `resources` event refreshes the open screens once), serial cart taps, version/header 4. Commit `add: v0.4.0 resources and research stores`.

### Task 5: ARSENAL & RECURSOS screen

**Files:** `src/app/arsenal.tsx` (+ route), MAIS row; helpers `src/arsenal/format.ts` + tests.

PC parity (`qt_app._resources_page` and `_show_resources`): header `CREDIT GRADE: <grade>` and the balances as the PC words them (`money_html` → R/D texts); the catalog grouped by category, each item: name, tier (roman), the detail line built from the server's fields (CATEGORY · GRADE X · LASTS N OPERATIONS / PERMANENT · N USES · YOU HAVE a/b OF TIER R · INACTIVE · LOCKED: reason · MORE THAN YOU HAVE), price via the PC's `_price_text` rule (`R n · D n` or `FREE`), ADD TO CART (disabled when locked); CART list with − / remove, CLEAR, TOTAL, 💳 BUY FOR (picker: the player's fichas ★ first, STORAGE), standard loadout SAVE AS STANDARD / APPLY STANDARD; ECONOMY HISTORY list. Helper tests for the detail line, price text, roman tiers.
- [ ] Commit `add: v0.4.0 arsenal screen`.

### Task 6: INVENTÁRIO and STORAGE

**Files:** `src/app/ficha/[id].tsx` (INVENTÁRIO section), `src/app/storage.tsx` (+ route, MAIS row), helpers + tests.

PC parity (`qt_inventory.InventoryPanel`): each item with quantity, equipped mark, load/uses/durability as the service returns them; EQUIP/UNEQUIP, USE (confirm), LOAD (number), DONATE (quantity, confirm), STORE (quantity, shared yes/no); disabled when the sheet isn't editable. STORAGE: items with TAKE (pick a ficha, quantity). GIVE/REMOVE/CATALOG stay PC-only (GM).
- [ ] Helper tests; commit `add: v0.4.0 inventory and storage`.

### Task 7: PESQUISA (research)

**Files:** `src/app/research.tsx` (+ route, MAIS row), helpers + tests.

PC parity (`qt_research.py` + `qt_app._research_page`): the five trees (tree colour from `qt_research.tree_color`, copied as constants), each node with name, tier, effect, DATA cost (+ attribute cost when `attr_cost`), status (OPEN / LOCKED / ACTIVE with ops left / DONE), the service's `reason` when it can't start; START (asks for the choice when the node needs one: the choices come from the node/state data, check `perks.needs_choice` and how the PC dialog lists them); CHANGE CHOICE on done nodes that allow it (`set_choice`); the running project and DATA balance at the top; `done/total`.
- [ ] Helper tests (status line, cost line, needs-choice detection from the state data); commit `add: v0.4.0 research screen`.

### Task 8: Build 0.4.0 and docs

As stage 3 Task 6: mirror build (prebuild only if native deps/plugins changed; else patch versionCode 5 / versionName 0.4.0 in the mirror's build.gradle without a BOM), verify cert `fac61745…033b9c`, badging, copy to `dist` and `teste/LSH-Android-0.4.0.apk` (`git rm` 0.3.0); README (Etapas 4 "em teste"; "O que ele faz": **Arsenal e pesquisa**: compre itens, gerencie o inventário e o depósito, e pesquise as árvores), README-DEV Stage 4 checklist (balances match the PC; add to cart / remove; BUY into the ★ ficha → inventory + balances on the PC; BUY over budget refused; EQUIP/USE/DONATE/STORE/TAKE; research START with a choice; the PC sees every change within 2 s), STATUS stage 4 row. Commit `add: v0.4.0 build`.
