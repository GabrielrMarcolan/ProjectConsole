# Android Stage 5 (Operations map & squads) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Phone players use the operations map like on the PC (player side): the map image with the territories drawn on it, each plot's owner/intel/mission as the player may see it, their BP, the active operation (attendees, briefing missions, join request / leave), the map actions (MANUAL RECON, RECON GOVERNMENT / ENEMY ORG, CONQUER, DEFEND, EXTRACT), the action log, and squads (list, create, ask to join, the leader answering join requests).

**Architecture:** The rules live in `operations.OperationService` and take the acting user. Three pieces live in the PC screen today and move into the logic layer first (spec 5.1): the action list with its costs and who may use it (`qt_app` ~4160-4185), the manual-recon reason texts (`MANUAL_RECON_REASONS`, `qt_app` ~770), and the capture announcement to Discord after a conquest (`qt_app._announce_capture` → `discord_webhooks.send_capture`). The service exposes the map as thin endpoints (`app/mobile/map.py`), the watcher gets a `map` event, and the phone draws the map with `react-native-svg` (new native dependency → `prebuild --clean`).

**Tech Stack:** as stage 4, plus `react-native-svg` (via `npx expo install`).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.1, 5.4 "Battle and map use pan + pinch-zoom … tap-to-select instead of hover", 6 rows "Operations map…" and "Squads + join requests", 7 stage 5). GM map editing, mission bank, enemies, NPC points, starting/closing operations stay PC-only until stage 7.

## Global Constraints

- Everything in the stage 2–4 and polish 1 Global Constraints still holds (local commits only, no co-author, no ProjectConsole push; dev only; SQLite tests + the PG 18 cluster on port 54329 for watcher/SQL; dual imports; PC wording; the phone computes no rule; endpoints call the logic exactly as the PC does; never iterate DB rows (`_DatabaseRow` iterates keys on PostgreSQL) — read by name or index).
- API level `API_LEVEL = 5`, `MIN_API = 1`; the phone sends 5 (TS constant + Kotlin WebSocket header). App `0.5.0`, `versionCode 7`. Commits `add: v11.0.20-dev phones <what>` / `add: v0.5.0 <what>`.
- What a player may see of a plot is exactly what `list_plots(include_unrevealed=False, viewer_id=uid)` returns for them (fog of war, unrevealed plots, intel); the phone never shows more and never derives hidden facts.
- The GM on the phone sees the player view in this stage (no NPC BP acting, no COMPLETE MISSION, no editing): those stay on the PC until stage 7. The service refuses them for now.
- Map image: served by stamp; the phone caches it on disk keyed by stamp and re-downloads only when the stamp changes.

## Review Focus

1. **Fog of war**: a plot the player hasn't revealed shows only what `list_plots` gives them (no owner/mission leak through any endpoint, event or cache). Test: Task 2 endpoint test with two players.
2. **Acting without BP / not an attendee / no active operation**: the action is refused with the logic's message; nothing is spent. Test: Task 2.
3. **Conquest announced once**: a phone conquest posts the capture to Discord exactly like a PC conquest (once, same text), and a failed webhook doesn't fail the conquest. Test: Task 1 + Task 2.
4. **Big map image on a slow connection**: the phone shows the plots on a plain background until the image arrives, never blocks the screen, and never re-downloads an unchanged image. Test: Task 4 store test.
5. **Tap accuracy on small plots**: tapping inside a polygon selects that plot (point-in-polygon on the server's boundary coordinates, scaled with the view); tapping empty map clears the selection. Test: Task 5 helper test.

---

### Task 1: Map rules into the logic layer (PC)

**Files:** `app/operations.py` (or a new pure module `app/map_rules.py` if cleaner), `app/qt_app.py` (uses them), tests `tests/test_map_rules_1200.py`.

**Interfaces:** `OperationService.map_actions(user_id) -> list[{"code","label","cost","enabled","reason"}]` (the PC's list and labels, admin-only COMPLETE MISSION disabled for players with the PC's tooltip text as `reason`); `MANUAL_RECON_REASONS` moved to the logic module (qt_app imports it); `OperationService.announce_capture(result, plot_before, actor_id)` or an equivalent hook that runs `discord_webhooks.send_capture` with the PC's rule (`_announce_capture`: only when LSH gained or lost the plot), callable from the PC screen and the phone endpoint (the PC keeps its status-bar message from the return value). Tests pin today's texts and the announce rule (mock `send_capture`).
- [ ] Commit `add: v11.0.20-dev map rules in the logic layer`.

### Task 2: Map, operation and squad endpoints (PC)

**Files:** `app/mobile/map.py`, `app/mobile/__init__.py` (API 5), `server.py` mount, `LSH.spec`, tests `tests/test_mobile_map_1200.py`.

Routes (bearer; read the PC callers first: `qt_app.refresh_map` ~12621, `_show_map_plots`, `perform_map_action` ~13598, `_manual_recon_state`, the operation panel (join request / leave / attendees / briefing), action history, squads page (grep `create_squad`, `request_squad_join`, `respond_squad_join`, `pending_squad_requests`, `squads`)):
`GET map` (plots for the viewer, the viewer's point balances, active operation as the viewer may see it, online user ids, map image stamp, `map_actions(uid)`, manual recon availability for the selected plot on request `?plot=id`); `GET map/image?stamp=` (base64 bytes + stamp; 304-like `{"unchanged": true}` when the stamp matches); `POST map/action` `{"action", "plot_id"?}` (manual_recon → `recon(..., manual=True)`, recon_government/recon_enemy → `faction_recon`, conquer/defend → `perform_territory_action` (+ the announce hook on a successful conquest; DEFEND's success question: the PC asks the acting user "Did the defense succeed?" — send `success` from the phone the same way), extract → `extract_plot`; complete_mission and any NPC acting refused for now); `GET map/history` (`action_history`); `POST operation/join` / `operation/leave` (`request_to_join_operation`, `leave_operation`); `GET squads`, `POST squads` (create), `POST squads/{id}/join`, `GET squads/requests` (`pending_squad_requests`), `POST squads/requests/{id}` `{"accept"}` (`respond_squad_join`). Answers through `routes.jsonable`.
- [ ] Tests: Review Focus 1 (two players: unrevealed plot data absent), 2 (no BP / no operation / not attendee → 400 with the logic's text, balances unchanged), 3 (conquest → announce called once with the PC's args; webhook failure doesn't fail the action), squads flow, image stamp caching, API 5, every route needs a session.
- [ ] Commit `add: v11.0.20-dev phones map, operation, squads endpoints`.

### Task 3: `map` live event (PC)

The watcher's pass adds a token over plots (incl. boundaries/owner/reveal), operations (status, attendees, join requests), operation_actions, point balances, squads/members/join requests, mission pings, the map image stamp; publishes `map` `{}` to everyone (no notify). Single statement read by index + Python hashes for small tables, as in stage 4. Tests incl. a PG cluster run. Commit `add: v11.0.20-dev phones map events`.

### Task 4: Phone api + stores

`src/api/map.ts`, `src/store/map.ts` (map data, image by stamp cached on disk with expo-file-system, selected plot, actions, history, operation), `src/store/squads.ts`; `map`/`resync` events refresh; API 5 (TS + Kotlin), version 0.5.0 / versionCode 7. Same patterns as stage 4 (generation, coalescing, serial action queue, per-area load errors, RESET_CODE). Tests incl. Review Focus 4. Commit `add: v0.5.0 map and squads stores`.

### Task 5: MAPA tab

`npx expo install react-native-svg`; `src/app/(tabs)/mapa.tsx` replaces the placeholder: the map image (cached file) with an SVG overlay of the plot polygons in image coordinates (owner colours as the PC (`qt_map.py` PlotShapeItem colours), labels, mission pings), pan + pinch-zoom (react-native gesture handling already installed with expo-router? check; otherwise plain `ScrollView` zoom or `react-native-gesture-handler` if present — no new native dep beyond svg unless the plan is updated), tap-to-select with a tested `hitPlot(point, plots, transform)` (Review Focus 5), the legend (PC `MapLegend` texts), the BP / operation header. Commit `add: v0.5.0 map tab`.

### Task 6: Plot panel, actions and operation

Plot detail sheet (the PC's info panel text from server fields: owner, intel, mission, neighbours as the viewer may see), the action picker from `map_actions` (cost, disabled reason), MANUAL RECON availability reason, DEFEND's "Did the defense succeed?" yes/no, results via the Toast; the operation panel (attendees with online dots, briefing missions, REQUEST TO JOIN / LEAVE), ACTION LOG. Commit `add: v0.5.0 map actions and operation`.

### Task 7: ESQUADRÕES

`src/app/squads.tsx` (+ MAIS row): squads with members and leader, CREATE SQUAD, ASK TO JOIN, the leader's pending requests ACCEPT/DENY; the squad chat is already in CHAT. PC texts. Commit `add: v0.5.0 squads`.

### Task 8: Build 0.5.0 and docs

`prebuild --clean` (react-native-svg), verify cert `fac61745…033b9c` and badging, `teste/LSH-Android-0.5.0.apk` (`git rm` 0.4.1), README (Etapas 5 em teste; **Mapa e esquadrões**), README-DEV Stage 5 checklist, STATUS. Commit `add: v0.5.0 build`.
