# Android Stage 7b-1 (GM area: people, economy, catalogs) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The GM (ADMIN/MOON) and clearance-4 managers open MAIS → GM on the phone and do what the PC's ADMINISTRATION page and the GM buttons on RESOURCES/RESEARCH do: users (list, create, edit, deactivate) and their phone sessions (list, revoke); economy (balances, signed adjust with reason, history); arsenal catalog (items create/edit/delete, tier → credit-grade rules, grade × tier limits); item types (create/edit/delete) and give/remove items on a ficha; research GM (grant with choice, revoke, edit node). Sheet approvals and squad requests already exist on the phone (stage 3/5) and are linked from the GM menu.

**Split (sizing, 2026-12-11):** stage 7b is three plans, each built fully in order. **7b-1 = this plan** (0.8.0, API 8). **7b-2 = battle GM tools** (create/resize/delete battles, start/next turn/roll missing/end, pins add/edit/delete/HP/vitals/conditions, tile/fog/door painting, background, NPC attacks, resolving requests, terrain/condition types, battle from a mission; 0.9.0, API 9). **7b-3 = map & campaign** (plots: owner/details/delete/boundaries/new, view as player, undo, GM map actions; operation start/close/join requests; mission bank, enemy register, campaign settings/NPC points/government; webhooks; audit log; 0.10.0, API 10). Sizing: the GM rules already live in the logic layer (`BattleService._admin`, `ResearchService._admin`, `InventoryService._admin`, `OperationService` actor checks, `LSHDatabase.create_user/update_user/deactivate_user` limits); what stays in `qt_app.py` is form knowledge (which grades/roles/clearances an actor may give, arsenal item form choices and suggested price, research node "also costs" choices, economy currencies and ranges). So each plan is mostly endpoints + phone screens.

**Architecture:** Task 1 moves the PC's GM form knowledge into a new `app/gm_forms.py` (no Qt) and points `qt_app.py` at it (spec 5.1). Task 2 adds thin bearer endpoints in `app/mobile/gm.py`. Tasks 3–4 add phone screens under `src/app/gm/`. Task 5 builds and ships.

**Tech Stack:** as stage 7a (Python aiohttp service; Expo SDK 58 / RN 0.88 / TS / expo-router / zustand / jest).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.1, 5.2 "The GM sees and revokes phone sessions per user … the phone app's GM area. Deactivating a user kills their sessions.", 6 row "GM tools", 7 stage 7).

## Global Constraints

- Everything in the earlier stages' Global Constraints holds: NO co-author lines; commits `add: v11.0.20-dev phones <what>` / `add: v0.8.0 <what>` / `fix: ...`; dev only (`channel.CHANNEL = "dev"`), never the live DB (localhost:5432, cloudhost.tail138cf8.ts.net), never `%LOCALAPPDATA%\LSHDataBank(-dev)`, ports 5440/5450/5470, PG 5432 or Credential Manager in tests; tests through `tests/_sandbox.py`; run as `python tests/<file>.py` from the ProjectConsole root with PYTHONPATH set to it; never iterate DB rows (read by name or index); PC wording; the phone computes no rule; every route needs a session; `routes.jsonable`; `routes.logic` turns PermissionError/ValueError into 403/400.
- GM routes refuse non-admins **in the logic layer** (the route never decides who is a GM, except where the logic has no actor parameter — then the route calls a `gm_forms.require_admin(user)` helper that raises the PC's "Administrator privileges are required.").
- A target that is missing or out of reach answers one uniform message per kind (users: "That account is no longer available."; phone sessions: "That phone session is no longer available."). A write route must not tell hidden from missing.
- **Passwords:** create/edit send the password once in the request body; it is never logged, never echoed in any response, never stored on the phone (not in zustand persistence, not in SecureStore, cleared from the form after the request). No response may carry `password_hash`.
- Cost policy: Sonnet implementers at medium effort; Opus for Task 1 and the final review; one Sonnet review per task; re-review only after Critical/Important; one final review + one fix wave; the full PC suite once (Task 5, ProjectConsole root, PYTHONPATH set, not while a subagent edits PC files; a flaky access violation in `test_test_windows_10221` → run that file and the files after it separately).
- `API_LEVEL = 8`, `MIN_API = 1`; app `0.8.0`, `versionCode 10` (TS `src/api/client.ts` + Kotlin `LinkConnection.kt` + `package.json` + `app.json`).
- PC-only in 7b-1: DISCORD WEBHOOKS, TEST TOOLS, the audit log (7b-3), LINK DISCORD OWNERS.
- Who sees what (as the PC): the GM menu shows for admins and clearance-4 managers; managers see USERS only (the db limits them to AGENT accounts up to their clearance and grade); everything else is admin-only.

## Review Focus

1. **A clearance 1–3 agent or a manager hitting an admin route** (economy, arsenal, item types, give/remove, research GM, phone sessions): 403 with the logic's message, nothing changed. Test: Task 2.
2. **Password leak:** no response of any `gm/*` route contains `password` or `password_hash`; the service log line for create/edit has no password; the phone store never keeps it. Test: Task 2 (response scan) + Task 3 store test.
3. **Last administrator / manager limits:** demoting or deactivating the last active admin, a manager editing an admin or giving clearance/grade above their own → the db's message, nothing changed. Test: Task 1 + Task 2.
4. **Deactivate kills phone sessions:** after `POST gm/users/{id}/deactivate` that user's tokens for this game answer 401/4401 at once (not after 60 days). Revoking a session id from another game, an already revoked one or a nonexistent one → the uniform message. Test: Task 2.
5. **Research grant that needs a choice** (power / attribute nodes) without one, or with a choice not offered → the logic's message; the phone asks first using the server's `choice_options`. Test: Task 2 + Task 4.
6. **The open user/item disappears** (deactivated or deleted on the PC while its edit screen is open on the phone): save answers the uniform message, the screen goes back to the list with it, no crash. Test: Task 3 store test.

---

### Task 1: GM form knowledge into the logic layer (PC, Opus)

**Files:** Create `app/gm_forms.py` (no Qt); modify `app/qt_app.py` (callers import from it); test `tests/test_gm_forms_1201.py`.

**Produces (exact names):**
- `require_admin(user)` → PermissionError "Administrator privileges are required." for non-admins; `can_manage_users(user) -> bool` (admin or clearance ≥ 4, the test used at qt_app 2945/3029/3150).
- `grades_you_can_give(user, keep=None) -> list[str]` (moved from `_grades_you_can_give`, same result).
- `user_form(user, target=None) -> dict` `{ranks, grades, divisions (with "" first), clearance_max, roles, defaults}` — the create dialog uses the 6-rank list it shows today, the edit dialog `USER_RANKS`; keep both exactly (`ranks_create`, `ranks_edit` if they differ).
- `arsenal_item_form(ops) -> dict` — the choices `_arsenal_item_form` builds (branches/tiers with labels, categories, icons, item types for "becomes", durability/uses ranges) and `suggested_price(...)` if the PC computes it in the dialog (move the formula, PC calls it).
- `research_node_form() -> dict` — cost range 0–50 and the "Also costs" choices (`""` → "none (DATA only)", each attribute → "+ 1 <label> from the main ficha").
- `ECONOMY_CURRENCIES = ("RESOURCES", "DATA")`, `ECONOMY_RANGE = (-1000000, 1000000)` and `check_economy_adjust(currency, amount)` → ValueError with plain text for a bad currency / out of range (the PC spinbox never allowed it; `adjust_economy` keeps its own checks).
- `item_type_form(...)` only if `qt_inventory.py`'s type editor holds choices the logic doesn't already expose (kinds, slots); otherwise skip and note it.

- [ ] Step 1: tests pinning today's results (grades for admin / L4 with each grade / keep; ranks/roles/clearance ranges for admin vs L4; arsenal form choices equal to what the dialog lists; research choices; economy checks). Run → FAIL (no module).
- [ ] Step 2: implement `app/gm_forms.py`; point `qt_app.py` (`_grades_you_can_give`, `create_user`, `_show_edit_user`, `_arsenal_item_form`, `_edit_research_node`, `_choose_economy_adjustment`) at it. PC behaviour unchanged.
- [ ] Step 3: new tests pass + existing user/arsenal/research tests (`grep -l "create_user\|update_user\|arsenal\|grant_research" tests/`) pass.
- [ ] Step 4: commit `add: v11.0.20-dev GM form rules in the logic layer`.

### Task 2: GM endpoints and events (PC)

**Files:** `app/mobile/gm.py` (`add_gm_routes(app, games)`), mount in `server.py`, API 8 in `app/mobile/__init__.py`, `LSH.spec` hiddenimport, watcher token in `live.py` if a change is not yet covered; test `tests/test_mobile_gm_1201.py`.

Routes (bearer, under `/api/g/{game}/`):
- `GET gm` → `{is_admin, can_manage_users, pending: {sheet_requests, squad_requests}}` (counts from the existing logic calls; a non-manager gets 403).
- Users: `GET gm/users` (`list_users`, no hashes), `GET gm/users/form?target=`, `POST gm/users {username, display_name, password, rank, credit_grade, division, clearance, role}`, `PUT gm/users/{id} {display_name, rank, credit_grade, division, clearance, role, password?}`, `POST gm/users/{id}/deactivate` (db `deactivate_user`, then `sessions.revoke_user(game, id)`).
- Phone sessions (admin only): `GET gm/users/{id}/phones` (`SessionStore.list(game)` filtered to the user: id, device, created, last_seen), `POST gm/phones/{sid}/revoke` (only a live session of THIS game; otherwise the uniform message).
- Economy (admin): `GET gm/economy` (`economy_balances(viewer)` + currencies/range), `POST gm/economy/adjust {user_id, currency, amount, reason}` → new balance, `GET gm/economy/{uid}/history`.
- Arsenal catalog (admin): `GET gm/arsenal` (items incl. inactive, tier grade requirements, grade × tier limits, `arsenal_item_form`), `POST gm/arsenal/items`, `PUT gm/arsenal/items/{id}`, `DELETE gm/arsenal/items/{id}`, `PUT gm/arsenal/tier-grade {tier, required_grade}`, `PUT gm/arsenal/grade-limit {credit_grade, tier, max_items}`.
- Item types and give/remove (admin; `InventoryService` checks): `GET gm/item-types`, `POST gm/item-types`, `PUT gm/item-types/{id}`, `DELETE gm/item-types/{id}`, `POST gm/sheets/{sid}/give {type_id, quantity, source}`, `POST gm/inventory/{row}/remove {quantity}`.
- Research GM (admin; `ResearchService` checks): `GET gm/research?user=` (the target's `research_state` incl. `needs_choice`/`choice_options`), `POST gm/research/grant {user_id, node_key, choice?}`, `POST gm/research/revoke {user_id, node_key}`, `PUT gm/research/nodes/{key} {name, effect, data_cost, attr_cost}` + `GET gm/research/form`.
- Events: users changes (create/edit/deactivate: id, active, role, clearance, grade, division, display_name) reach phones as `users {}` (admins and managers refetch; a deactivated user's sockets close via the session revoke). Economy/arsenal/item-type/research changes reuse the stage-4 tokens if they already cover them; add what's missing to the same single statement read by index.

- [ ] Tests: Review Focus 1–5; every route needs a session; API 8 in hello; JSON-safe payloads; events fire on PC create/edit/deactivate (SQLite + one PG 54329 cluster run behind the disk guard, data deleted afterwards).
- [ ] Commit `add: v11.0.20-dev phones GM endpoints`.

### Task 3: GM area and users on the phone

`src/api/gm.ts`, `src/store/gm.ts` (stage-5 patterns; refetch on `users`; revoked-on-403/400 for the open user like fichas; the password lives only in the form's local state and is cleared after the request), MAIS entry **GM** shown when the signed-in user is an admin or clearance ≥ 4 (from the session's user), `src/app/gm/index.tsx` (menu by `GET gm`: USERS, ECONOMY, ARSENAL CATALOG, ITEM TYPES, RESEARCH (GM), SHEET REQUESTS (n) → existing `ficha/requests`, SQUAD REQUESTS (n) → existing `squads`), `gm/users.tsx` (table as the PC: username, display name, rank, grade, division, clearance, role, active; CREATE USER), `gm/user/[id].tsx` (edit form from `gm/users/form`, "Leave blank to keep current password", DEACTIVATE with "Deactivate <username>?", PHONES list with REVOKE for admins), `gm/user/new.tsx`. Toast results. Review Focus 2 + 6 store tests. API 8 (TS + Kotlin), 0.8.0 / versionCode 10.
- [ ] jest + typecheck pass. Commit `add: v0.8.0 GM area and users`.

### Task 4: Economy, catalogs and research GM on the phone

`gm/economy.tsx` (balances list; ADJUST: operator, currency, signed amount, reason; HISTORY per operator), `gm/arsenal.tsx` (items incl. inactive; NEW / EDIT / DELETE "Delete '<name>'?"; ACCESS RULES: tier → grade and grade × tier limits), `gm/arsenal-item.tsx` (form from the server; suggested price shown as the server computes it), `gm/item-types.tsx` + edit form, GIVE ITEM / REMOVE on a ficha's inventory for admins (from the existing ficha inventory screen: GIVE opens type + quantity + source; REMOVE asks the quantity), `gm/research.tsx` (pick an operator → their tree as the player screen shows it, GRANT (asks the choice from `choice_options` first) / REVOKE ("Remove <name> and everything researched under it from this agent? No DATA is returned.") / EDIT node). Review Focus 5 test.
- [ ] jest + typecheck pass. Commit `add: v0.8.0 GM economy, catalogs and research`.

### Task 5: Build 0.8.0, docs, final review

Final whole-stage review (Opus) + one fix wave; full PC suite once; patch versionCode/versionName in the mirror (no native dep change → no prebuild); assembleRelease (background); verify cert `fac61745…033b9c` with apksigner; `teste/LSH-Android-0.8.0.apk` (`git rm` 0.7.0); README (PT, player-facing: GM area), README-DEV (Stage 7b-1 checklist), STATUS (7b split rows); rulings appended to `android-rulings.md`; push both repos; QR in `dist/` via segno and sent; restart the dev phone service and check `/api/hello` with `X-LSH-API: 8`.
