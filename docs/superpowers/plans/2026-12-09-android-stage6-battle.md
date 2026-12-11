# Android Stage 6 (Tactical battle, player side) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A phone player plays their side of a live battle like on the PC: sees the board (tiles, walls, cover, water, doors, fog, pins with pictures, HP bars as the server allows), the turn order and whose turn it is, moves their pin within its reach, attacks with their ficha's dice/attacks (line / cone / area / chain targeting with the server's preview), dashes, answers reaction requests (ESQUIVA / BLOQUEIO / CONTRA-ATAQUE), rolls saves, uses perks (USAR PERK), aura and reforço, opens doors they may open, and reads the battle log — with Android notifications for "your turn" and "react now".

**Architecture:** The battle rules live in `battle.BattleService` (+ `targeting.py`, `reactions.py`) and take the acting user; `session_state(session_id, viewer_id)` already hides what a player must not see. The PC battle board (`qt_session.BattleBoard`) also decides some rules in the screen: who can move and how far (`can_move`, `move_budget`, `reach_for`, `walk_tiles`, `barrier_cells`), which cells an attack covers and what it can hit (`target_cells`, `preview`, `area_targets`, `can_fire_at`, `_caster`). Those move into a pure logic module first (spec 5.1), the PC board calls it, and the phone service returns their results. GM battle tools (create/start/end, tiles/pins/fog editing, NPC attacks, resolving damage requests, conditions) stay on the PC until stage 7.

**Tech Stack:** as stage 5 (react-native-svg already installed).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.4 "Battle and map use pan + pinch-zoom … tap-to-select", 5.5 battle-turn notifications, 6 row "Tactical battle", 7 stage 6 "player side first").

## Global Constraints

- Everything in the earlier stages' Global Constraints holds (local commits, no co-author lines; dev only; SQLite + the PG 18 throwaway cluster; dual imports; PC wording; the phone computes no rule; endpoints call the logic exactly as the PC does; never iterate DB rows; `routes.jsonable`).
- Cost policy (GM): Sonnet implementers, Opus only for Task 1 and the final review; one Sonnet review per task; re-review only after Critical/Important fixes; subagents at medium effort.
- API level `API_LEVEL = 6`, `MIN_API = 1`; app `0.6.0`, `versionCode 8` (the squads screen ships with it). Commits `add: v11.0.20-dev phones <what>` / `add: v0.6.0 <what>`.
- A player sees exactly what `session_state(session_id, uid)` gives them (no enemy HP numbers, no hidden pins, no GM presets); reach and previews come from the server.

## Review Focus

1. **Out of turn / not my pin / out of reach**: refused by the logic with its message; nothing moves. Test: Task 2.
2. **Reaction requests while the app is closed**: an Android notification "react now" that opens the battle with the request ready; answering after the deadline is refused cleanly. Test: Task 3 + Task 4.
3. **The PC and the phone agree on reach and targets**: the same cells highlighted on both for the same pin/attack (the PC board now calls the shared module). Test: Task 1 pins the old PC results.
4. **Big boards on a small screen**: pan/pinch, tap accuracy on cells, readable pins. Test: Task 4 helper tests (cell hit, transform).
5. **Battle ends / pin deleted while open**: the screen goes back to "no battle" with the server's message, no crash. Test: Task 4 store test.

---

### Task 1: Battle board rules into the logic layer (PC, Opus)

**Files:** `app/battle_view.py` (new, pure: no Qt), `app/qt_session.py` (BattleBoard calls it), tests `tests/test_battle_view_1200.py`.
Move the rule parts of `BattleBoard.can_move`, `move_budget`, `reach_for`, `walk_tiles`, `barrier_cells`, `range_pin`, `target_cells`, `preview`, `area_targets`, `can_fire_at`, `_caster` (and helpers they need) into functions that take the session state dict (as `session_state` returns it), the viewer/pin, the attack spec and the aim cell, and return cells / pin ids / reasons. Tests first pin today's results on representative boards (walls, doors, water, cover, fog, line/cone/area/chain). The PC board's behaviour must not change. Add `BattleService.reach(session_id, pin_id, viewer_id)` and `BattleService.preview(session_id, pin_id, key, aim, viewer_id)` wrappers (permission: the viewer must own the pin or be GM; data from `session_state` for that viewer so fog rules hold).
- [ ] Commit `add: v11.0.20-dev battle board rules in the logic layer`.

### Task 2: Battle endpoints (PC)

**Files:** `app/mobile/battle.py`, API 6 in `app/mobile/__init__.py`, mount, `LSH.spec`, tests `tests/test_mobile_battle_1200.py`.
Read the PC callers in `qt_app.py` / `qt_session.py` / `qt_targeting.py` / `qt_perks.py` first (grep `self.battle.` / `main.battle.`). Routes (bearer): `GET battle` (the viewer's live battle: `live_battle_for(uid)` → `session_state(sid, uid)` + `session_version`, pending reaction/damage requests for the viewer via `pending_requests`, token pictures via `SheetService.tokens` as the PC loads them, terrain/condition types as needed for drawing), `GET battle/reach?pin=`, `GET battle/preview?pin=&key=&x=&y=`, `POST battle/move {pin_id,x,y}`, `POST battle/attack {pin_id,key,target_pin_id?,aim?}` (`damage_roll`), `POST battle/dash {pin_id}`, `POST battle/react {request_id,reaction,counter_key?,counter_amount?,perks?}`, `POST battle/save {...}` (`roll_save` as the PC calls it), `POST battle/roll {pin_id,key}` (`roll_for_pin`), `GET battle/perks?pin=` (`perk_options`) + `POST battle/perk {...}` (`request_perk`), `POST battle/aura {pin_id,on}`, `POST battle/reforco {pin_id}`, `POST battle/door {session_id,x,y}` (only if the logic lets players). GM-only calls refused this stage. Tests: Review Focus 1, fog (a hidden enemy pin never appears), a reaction flow end to end, API 6, every route needs a session.
- [ ] Commit `add: v11.0.20-dev phones battle endpoints`.

### Task 3: Battle events and notifications (PC)

The watcher adds a `battle` token (per live session: `session_version`, the requests table, the battle events/log max id) → `battle {session_id}` to everyone (no notify; the phone refetches what the viewer may see). Turn and reaction notifications: when the turn passes to a pin a user owns, or a reaction request targets a user's pin, publish to that user a `battle_turn` / `battle_react` event with notify `{"title":"BATALHA","body":"Sua vez: <pin>" / "Reaja: <attacker> → <pin>","tag":"battle:<sid>","open":"lsh://batalha"}` — unless the logic already writes notification rows for these (check; then map those rows' category to the same tag/open instead, like FICHAS in stage 3, never two notifications). Single statement read by index + small-table hashes; tests incl. a PG cluster run.
- [ ] Commit `add: v11.0.20-dev phones battle events`.

### Task 4: BATALHA tab (phone)

`src/api/battle.ts`, `src/store/battle.ts` (stage-5 patterns), `src/app/(tabs)/batalha.tsx` replaces the placeholder: SVG grid in board cells (tiles by terrain type colour as the PC paints them, walls/doors/water/cover, fog as the server gives it, pins with pictures (token images) or initials, HP bars only where the payload has HP, the active pin highlighted), pan/pinch/zoom reusing `src/map/geometry.ts` ideas (cell hit test tested), turn order strip (`qt_turnorder.py` texts), my pin panel (vitals, MOVE → server reach overlay → tap a cell; ATTACK → pick a die/attack from my ficha → aim → server preview overlay → CONFIRM; DASH; AURA; REFORÇO; USAR PERK (server options); ROLL SAVE / ROLL), reaction modal (ESQUIVA / BLOQUEIO / CONTRA-ATAQUE with the server's options and deadline), battle log, Toast for results; deep link `lsh://batalha` route; Review Focus 4–5 tests. API 6 (TS + Kotlin), version 0.6.0 / versionCode 8.
- [ ] Commit `add: v0.6.0 battle tab`.

### Task 5: Build 0.6.0, docs, final review

Final whole-stage review (Opus) and one fix wave; then `prebuild` only if native deps changed (else patch versionCode/versionName in the mirror), verify cert `fac61745…033b9c`, `teste/LSH-Android-0.6.0.apk`, README/README-DEV (Stage 6 checklist)/STATUS, push both repos, QR.
