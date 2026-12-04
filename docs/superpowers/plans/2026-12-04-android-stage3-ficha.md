# Android Stage 3 (Ficha) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Phone players see and use their fichas like on the PC's FICHAS page: VIDA/FV with ± buttons, attributes and powers, rolls (attributes and custom dice, posted to Discord like the PC's), WHY THESE NUMBERS (perks, equipped items, battle conditions), edits and new/deleted fichas as requests to the GM, the GM deciding requests, ★ PRINCIPAL, and the pin picture.

**Architecture:** The rules already live in `fichas.SheetService` (`app/fichas.py`), which takes the acting user and enforces permission; the PC builds it with `SheetService(db, player_requests=True)` (`qt_app.py:2146`). The phone service exposes it as thin endpoints (`app/mobile/sheets.py`), adds a `sheets` live event to the stage-2 watcher, and the phone gets a sheets store and screens in the FICHA tab.

**Tech Stack:** as stage 2 (Python 3.14 + aiohttp; Expo SDK 58 / RN 0.88 / TS / expo-router / zustand / jest).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (sections 2, 5.1, 6 row "Fichas…", 7 stage 3). Stage 2 plan for the patterns: `docs/superpowers/plans/2026-12-04-android-stage2-chat.md`.

## Global Constraints

- Everything in the stage 2 plan's Global Constraints still holds (local commits only, no co-author, no push; dev only; SQLite tests with `import _sandbox`; dual imports; PC wording, upper-case labels, PC palette; JSON error mapping `PermissionError` → 403 `forbidden`, `ValueError` → 400 `invalid`).
- Commit messages: `add: v11.0.20-dev phones <what>` (ProjectConsole), `add: v0.3.0 <what>` (android-app).
- Every endpoint calls `SheetService(db, player_requests=True)` methods (one cached instance per game binding, like stage 2's `operations_for`) with the signed-in user's id, exactly as `qt_fichas.py` does. Rolls also call `systems.battle_service(db).queue_general_roll(result)` like `qt_fichas.FichasView.roll` (check the PC's `main.battle` is that service; use the same object the PC uses for Motus).
- API level: `API_LEVEL = 3`, `MIN_API = 1`. The phone sends `X-LSH-API: 3` (one TS constant + the Kotlin WebSocket header).
- Phone app version `0.3.0`, `versionCode 4`.
- The phone never computes VIDA/FV/limits/costs: it shows `data` and `rules` as the service returns them and sends edits; the service validates.
- Custom dice advanced fields (`ataque`, `custo_fv`, `acerto`, `categoria`, `condicao`, `si_mesmo`) are shown read-only on the phone and sent back unchanged on save; the phone edits a die's name, expression and mode, adds and removes dice. The edit screen says "Attack details: edit on the PC."

## Review Focus

1. **A player's edit is a request, not a change**: after SAVE the sheet must still show the old values and a "⏳ Waiting for the GM: <summary>" line with TAKE BACK; the GM's phone sees the request and ACCEPT/DENY changes the sheet. Test: Task 1 endpoint test for a player update returning `pending` and the sheet unchanged; Task 5 store test.
2. **Rapid ± taps**: tapping −1 five times quickly must apply five changes (the PC sends every press). Test: Task 3 store test that five `adjust` calls send five requests in order.
3. **Sheet changed on Discord / the PC while open on the phone**: the `sheets` event refreshes the open sheet; an open edit form keeps the player's edits and says the ficha changed elsewhere. Test: Task 3 store test.
4. **A player opening someone else's sheet id** (stale link, GM changed the owner): 403 → back to the list with the server's message. Test: Task 1 + Task 3.
5. **No Discord link yet**: a player with no linked Discord sees no fichas and the PC's hint text ("Your Discord is not linked yet: PREFERENCES > LINK DISCORD …"), not an empty screen. Test: Task 1 returns `discord_linked`; Task 4 helper test for the hint.

---

### Task 1: Sheet endpoints on the service (PC)

**Files:** Create `app/mobile/sheets.py`; Modify `app/mobile/__init__.py` (API_LEVEL 3), `app/mobile/server.py` (mount), `app/mobile/chat.py` only if a shared helper for the error mapping/`to_thread` is extracted (then both use it), `LSH.spec` (hiddenimport `mobile.sheets`); Test `tests/test_mobile_sheets_1200.py`.

**Interfaces:**
- Produces `sheets.add_sheet_routes(app, games)`, `sheets.sheets_for(binding) -> SheetService` (cached on the binding like `ops`; add an optional `sheets` field to `GameBinding`).
- Routes (under `/api/g/{game}/`, bearer, JSON):

| Method + path | Body | Answer |
|---|---|---|
| GET `sheets` | – | `{"sheets":[…list_sheets…], "version":s, "attribute_limit":n, "discord_linked":bool, "requests_waiting":n (GM only, else 0)}` |
| GET `sheets/{id}` | – | `{"sheet":get_sheet, "explain":explain, "my_request":<my pending request for this sheet or null>}` |
| POST `sheets` | `{"name","vigor","tecnica","mente","nucleo","owner_discord_id"?}` | `{"result": <create_sheet's return>}` (players: a pending request) |
| POST `sheets/{id}/update` | `{"attributes"?,"powers"?,"custom_dice"?,"modes"?}` + GM only `{"equipment"?,"movement_bonus"?,"resistance"?}` (ignored for players, as the PC passes None) | `{"result": <update_sheet's return>}` |
| POST `sheets/{id}/adjust` | `{"vida":int,"vontade":int}` | `{"vida_atual":n,"forca_vontade_atual":n}` |
| POST `sheets/{id}/roll` | `{"key":s}` | the roll dict (`name,label,expr,modo,details,total,text`) after `queue_general_roll` |
| POST `sheets/{id}/principal` | – | 204 |
| POST `sheets/{id}/delete` | – | `{"result": <delete_sheet's return>}` |
| POST `sheets/{id}/token` | `{"image_b64":s}` ("" removes) | 204 (body limit: this route is an upload route sized for `SheetService.MAX_TOKEN_BYTES`) |
| GET `sheet-requests` | – | `sheet_requests(uid, history=10)` |
| POST `sheet-requests/{rid}/cancel` | – | 204 |
| POST `sheet-requests/{rid}/decide` | `{"accept":bool,"note":s}` | 204 (the logic refuses non-GMs) |

- [ ] **Step 1: Failing tests** (SQLite game with a GM (role ADMIN) and two players with Discord ids linked; sheets made through `SheetService(db)` as the GM):
  - `test_player_sees_own_sheets_only`: ana's `GET sheets` lists only her sheet; the GM's lists all; `discord_linked` true for ana, false for a user without a Discord id; `GET sheets/{bia's id}` as ana → 403 `forbidden`.
  - `test_player_update_is_a_request`: ana `update` attributes → `result.pending` true; `GET sheets/{id}` still shows the old attributes and `my_request.summary`; GM `GET sheet-requests` lists it; GM `decide accept` → the sheet changes; ana `cancel` on a decided request → 400 `invalid`.
  - `test_adjust_and_roll`: `adjust {"vida":-3}` lowers `vida_atual` by 3 (not below 0); `roll {"key":"vigor"}` returns a total and a `battle_events` row of kind ROLL exists (as `queue_general_roll` writes it).
  - `test_validation`: unknown attribute → 400 with the logic's message; non-int vida → 400; bad sheet id → 400; token not PNG/JPEG → 400.
  - `test_api_level_three`: `/api/hello` answers `api == 3, min_api == 1`; `X-LSH-API: 3` accepted, `4` → 426.
  - `test_requires_session`: every route without a token → 401.
- [ ] **Step 2: Run** `python -X utf8 tests/test_mobile_sheets_1200.py` → fails.
- [ ] **Step 3: Implement.** Update stage-1/2 tests that pin `API_LEVEL` to use the constant.
- [ ] **Step 4: Run** all `tests/test_mobile_*_1200.py` → OK.
- [ ] **Step 5: Commit** `add: v11.0.20-dev phones sheet endpoints`.

### Task 2: `sheets` live event (PC)

**Files:** Modify `app/mobile/live.py`; Test `tests/test_mobile_live_1200.py`.

**Interfaces:** the watcher's pass also reads `(COUNT(*), SUM(version))` of `character_sheets` and `(COUNT(*), MAX(id))` of `sheet_requests` with `status='PENDING'` plus `MAX(decided_at)`; when either token changes it publishes `sheets` `{}` to every user subscribed to the game (`users=None`), no notify. A decided request also notifies its requester: when a `sheet_requests` row changes to ACCEPTED/DENIED (track the max `decided_at`/id seen), publish `notification`-like Android notify to the requester only: type `sheet_request`, data `{"id","status","summary"}`, notify `{"title":"FICHA","body":"<ACCEPTED|DENIED>: <summary>","tag":"sheet:<id>","open":"lsh://ficha"}`. `prime()` records these tokens.
- [ ] Tests: prime skips history; a sheet update emits `sheets` once; a GM decision emits `sheet_request` to the requester with that notify; no event on an unchanged pass.
- [ ] Run the mobile tests → OK. Commit `add: v11.0.20-dev phones sheet events`.

### Task 3: Phone sheets API and store

**Files:** Create `android-app/src/api/sheets.ts`, `android-app/src/store/sheets.ts`, `__tests__/sheets.test.ts`; Modify `src/api/client.ts` (API_LEVEL 3), `modules/lsh-link/.../LinkConnection.kt` (WebSocket `X-LSH-API` 3), `src/store/session.ts` (route `sheets` / `sheet_request` events; reset on sign-out/switch), `src/notify/route.ts` (`lsh://ficha` → `/ficha`), `package.json`/`app.json`/lockfile 0.3.0 / versionCode 4.

**Interfaces:** `sheets.ts` mirrors Task 1's table (`list()`, `get(id)`, `create(...)`, `update(id, changes)`, `adjust(id, vida, vontade)`, `roll(id, key)`, `principal(id)`, `remove(id)`, `setToken(id, b64)`, `requests()`, `cancelRequest(rid)`, `decide(rid, accept, note)`), types `Sheet`, `SheetData` (keep it loose: `Record<string, any>` for `data` except the fields the screens read: `vida, vida_atual, forca_vontade, forca_vontade_atual, atributos, poderes, dados, principal`), `Explain`, `SheetRequest`, `Roll`. `useSheets` (zustand): `list`, `version`, `attributeLimit`, `discordLinked`, `requestsWaiting`, `openId`, `open: {sheet, explain, myRequest} | null`, `lastRoll`, `changedElsewhere`, `error`; actions `refresh()`, `open(id)`, `close()`, `adjust(id, dv, dfv)` (serialised: every tap sent, in order), `roll(id, key)`, `save(id, changes)`, `create(values)`, `remove(id)`, `principal(id)`, `cancelRequest(rid)`, `decide(rid, accept, note)`, `onEvent(frame)`, `reset()`; same generation/in-flight/revoked patterns as `store/chat.ts` (a 403 on the open sheet sets `revoked`).
- [ ] Tests: Review Focus 2 (five adjusts → five requests in order), 3 (`sheets` event refreshes the open sheet; with an edit form marked dirty it sets `changedElsewhere` instead of discarding), 4 (403 → revoked/error), request flow (save returns pending → `open.myRequest` set after refresh), headers carry `X-LSH-API: 3`.
- [ ] `npm test`, `npm run typecheck` pass. Commit `add: v0.3.0 sheets api and store`.

### Task 4: FICHA tab and sheet screen

**Files:** Modify `src/app/(tabs)/ficha.tsx` (list); Create `src/app/ficha/[id].tsx` (sheet), `src/ficha/format.ts` (pure helpers) + `__tests__/fichaFormat.test.ts`; register routes in `src/app/_layout.tsx`.

**Behaviour (PC parity, `qt_fichas.py`):** list cards `NAME ★ // owner (GM only)` with `❤ vida_atual/vida  💡 fv_atual/fv`, red when VIDA ≤ 0; GM sees every ficha; the Discord hint when `discordLinked` is false (exact PC texts from `qt_fichas.py:428-431` for player and GM); NEW FICHA button (`NEW FICHA (ask the GM)` for players). Sheet screen: name ★, owner line, VIDA and FV bars with −5 −1 +1 +5, attributes with value, dice expression and a ROLL button each, powers, custom dice with ROLL, the last roll as `🎲 NAME — LABEL (expr, modo): details → total`, WHY THESE NUMBERS (collapsible: rows `what total = parts`, PERKS, EQUIPPED, IN THE BATTLE NOW, or the PC's "Research perks count on the main ficha (★) only." line), the waiting-request line with TAKE BACK, buttons ★ PRINCIPAL, EDIT, DELETE (`DELETE (ask the GM)` for players, with the PC's confirm texts), 🖼 PIN PICTURE (picks a gallery image, resizes to fit 256×256 PNG/JPEG under the 400 KB limit with expo-image-manipulator, or REMOVE). Buttons disabled when `editable` is false.
- [ ] Helper tests: `sheetLine(sheet, admin)`, `rollLine(roll)`, `explainLines(explain)` (structured lines, not HTML), `linkHint(admin)`.
- [ ] `npm test`, typecheck. Commit `add: v0.3.0 ficha screens`.

### Task 5: Edit, new ficha and requests

**Files:** Create `src/app/ficha/edit/[id].tsx`, `src/app/ficha/new.tsx`, `src/app/ficha/requests.tsx`, helpers in `src/ficha/edit.ts` + tests.

**Behaviour:** Edit: attributes (0..cap from `rules.attribute_caps`, a value already above stays), modes per attribute, powers (0..`rules.power_per_type`), custom dice list (name, expression, mode; add/remove; advanced fields shown read-only and kept), GM-only equipment slots / movement bonus / resistance hidden for players; SAVE → `save()`; for players the button reads `SEND TO THE GM` and the result toast says `📨 SENT TO THE GM // <summary>`. New: name (one word), the four attributes 0..limit, GM-only owner Discord id; the PC's help note text. Requests: players see their pending/decided requests (TAKE BACK on pending); the GM sees every pending one with ACCEPT / DENY (+ optional note) and the last decided; the FICHA tab header shows `📨 REQUESTS (n)` for the GM. `collectChanges(original, form)` sends only what changed and keeps advanced dice fields.
- [ ] Tests for `collectChanges` (unchanged advanced fields survive, removed dice disappear, unchanged sections omitted) and the attribute range rule.
- [ ] `npm test`, typecheck. Commit `add: v0.3.0 ficha edit and requests`.

### Task 6: Build 0.3.0 and docs

Mirror build (new native deps: none expected → no `prebuild --clean` unless app.json/plugins/deps changed), verify cert `fac61745…033b9c`, badging `versionCode 4`, `0.3.0`; copy to `dist` and `teste/LSH-Android-0.3.0.apk` (`git rm` 0.2.0); README.md (Etapas: 3 "em teste", "O que ele faz" gets **Ficha**), README-DEV.md (Stage 3 checklist: open my ficha; ±VIDA/FV; ROLL an attribute → shows on the phone and in Discord; edit as a player → request; GM accepts on the PC → phone updates and gets a notification; NEW FICHA request; ★ PRINCIPAL; PIN PICTURE shows on the PC's battle map; WHY THESE NUMBERS matches the PC), STATUS.md stage 3 row. Commit `add: v0.3.0 build`.
