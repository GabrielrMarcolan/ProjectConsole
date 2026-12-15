# Android Stage 7c (bug sweep and the last PC-only tools) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the bugs that the stage 1–7b-3 reviews parked in `android-app/STATUS.md` ("Known, not fixed yet"). Bring the last table-relevant PC-only tools to the phone: the attack shape editor (NPC attacks and ficha dice), DISCORD WEBHOOKS (GM), LINK DISCORD (every player), ADD NPC, and saving a template under a new name. Give the campaign GM screens live refresh.

**Split:** stage 7 is complete (7a 0.7.0, 7b-1 0.8.0, 7b-2 0.9.0, 7b-3 0.10.0). **7c = this plan** (0.11.0, versionCode 13, API 11). GM ask 2026-12-15: "fix bugs and if not finished yet finish making everything work".

**Stay PC-only, by design (said in STATUS):**
- TEST TOOLS (developer tools);
- IMPORT LEGACY (a one-off migration);
- SAVE MAP SNAPSHOT (a PNG on the PC's disk);
- the D&D panel (phones play Motus only, spec);
- the reaction countdown (the PC sends no deadline).

**Not changed (same as the PC):**
- notifications are not marked read when a chat is read;
- neighbour and delete edits have no undo;
- an action other than a conquest ignores the Discord option.

**Architecture:**
- **PC (Task 1):** small logic fixes, plus the attack form's two Qt-only rule tables moved into `app/targeting.py`.
- **PC (Task 2):** thin bearer routes and one new live event, `campaign`.
- **Phone (Task 3):** bug fixes, including the native 403 back-off and the crash screen.
- **Phone (Task 4):** the new screens, then build and ship.

**Tech Stack:** as 7b-3 (Python aiohttp service; Expo SDK 58 / RN 0.88 / TS / expo-router / zustand / jest; Kotlin module `modules/lsh-link`).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.1, 6, 7); deferred lists in `android-app/STATUS.md`.

## Global Constraints

- **7b-3's Global Constraints all hold:**
  - NO co-author lines.
  - Commits are `add: v11.0.20-dev phones <what>`, `add: v0.11.0 <what>` or `fix: ...`.
  - Dev only. Tests never touch:
    - the live DB (localhost:5432, cloudhost.tail138cf8.ts.net);
    - `%LOCALAPPDATA%\LSHDataBank(-dev)`;
    - ports 5440/5450/5470 or PG 5432;
    - Credential Manager;
    - the real Discord config file or any real Discord URL (fake sender, sandboxed config path).
  - Run tests through `tests/_sandbox.py` as `python tests/<file>.py`, from the ProjectConsole root with PYTHONPATH set to it.
  - Never iterate DB rows.
  - Use PC wording. The phone computes no rule. Every route needs a session.
  - GM routes refuse non-admins in the logic layer, before the body is read.
  - Hidden or missing targets get one uniform text.
- **The phone never receives a webhook URL.** It sees only set / not set per channel.
- **Chat retries carry a key.** Every phone chat send carries `client_id` (a random string, at most 64 characters). The service answers a repeat of the same `(sender, client_id)` within 10 minutes with the first message's id, without saving again. This is kept in memory, so there is no DB migration.
- **No DB migration in this stage.**
- **Cost policy:**
  - Sonnet implementers at medium effort.
  - Opus only for the final review.
  - One Sonnet review per task; a re-review only after Critical/Important findings.
  - One final review plus one fix wave.
  - The full PC suite once (Task 4, after the fix wave). If the discover run crashes in `test_test_windows_10221`, run that file and the 5 after it separately.
  - PostgreSQL once (Task 2's runner on the throwaway PG 18 cluster at 54329). Disk guard: abort under 1 GB free. Delete the data afterwards.
- **Versions:** `API_LEVEL = 11`, `MIN_API = 1`; app `0.11.0`, `versionCode 13`. Set them in TS `src/api/client.ts`, Kotlin `LinkConnection.kt`, `package.json` and `app.json`.

## Review Focus

1. **A player or a clearance-4 manager on `gm/discord/*`:** 403 before the body is read; nothing is saved; no URL appears in any answer, log line or error text. Test: Task 2.
2. **A retried chat send (same `client_id`):** one stored message, the same id answered twice, one live notification. A different `client_id`, or a different sender with the same key, gets a new message. Test: Task 2.
3. **Attack shape round trip:** the spec from the form (all 14 fields, any TYPE) is saved through `targeting.clean_ability` and reads back equal. Out-of-range numbers are clamped exactly as the PC dialog does. A die or NPC attack saved without `ataque` keeps the stored one. Test: Task 1 + Task 2.
4. **LINK DISCORD:**
   - The code is for the caller's own account only. A player can only unlink themself.
   - A second code makes the first one fail, as on the PC.
   - The status flips once the bot redeems the code.
   - Test: Task 2.
5. **Live `campaign` event:** a settings / bank / enemy / NPC-points change on the PC or from another phone refreshes an open GM screen within one watcher tick. Players never receive the event. Test: Task 2 (watcher) + Task 3 (store).

---

### Task 1: PC logic fixes and attack form rules (PC)

**Files:**
- Modify:
  - `app/targeting.py`, `app/qt_targeting.py`;
  - `app/mobile/server.py`;
  - `app/mobile/gm.py`, `app/mobile/documents.py`;
  - `app/campaign_gm.py`, `app/qt_app.py`;
  - `app/discord_webhooks.py`;
  - `app/mobile/live.py`;
  - `app/qt_phones.py`, `app/mobile/config.py`.
- Test: `tests/test_bug_sweep_1215.py`.

**Produces:**
- `targeting.KIND_HINTS` (moved verbatim from qt_targeting).
- `targeting.field_needed(spec: dict, key: str) -> bool` replaces the `FIELD_NEEDS` lambdas, with the same results for every key.
- `targeting.attack_form(spec: dict | None) -> dict`, shaped as `{fields: [{key, label, kind: "choice"|"number", choices?: [{key, label}], min?, max?, step?, tip}], kinds: [{key, label, hint, fields: [...KIND_FIELDS[k]], preset: PRESETS[k]}], spec: clean_ability(spec) or BASE}`.
  - The field labels and tips are AttackDialog's texts, as listed in qt_targeting.py:225-239 and the `_spin` tips.
  - AttackDialog reads its labels, hints and needs from here.
- `discord_webhooks.webhook_status() -> {"missions": bool, "developer": bool, "battle": bool, "captures": bool}`. It never returns a URL.
- `discord_webhooks.save_webhooks(values: dict, send_test: bool) -> list[str]`, the PC dialog's `operation()` moved:
  - only keys present in `values` change;
  - `""` clears a channel;
  - `captures` is a bool;
  - the result is the channels a test was sent to.
  - `configure_webhooks` calls it.
- `campaign_gm.start_operation(...)` result gains `error: str | None`. `qt_app._operation_started` shows "MISSION WEBHOOK IS NOT CONFIGURED" only when no webhook is set. A failed post shows "BRIEFING POST FAILED: <error>".
- `mobile/server.py` `errors` middleware: a database connection failure answers 503 `game_offline` "The game is offline right now.":
  - on PostgreSQL, psycopg `OperationalError` / `InterfaceError`;
  - on SQLite, `sqlite3.OperationalError` "unable to open";
  - `ConnectionError` / `OSError` from the DB layer.
  - Everything else stays 500.
- `mobile/gm.py` and `mobile/documents.py` `_text`: an empty or blank required string answers the PC dialog's wording for that field. Find it in qt_app; for an empty reason it is the dialog's own refusal. If the PC has none, use "{what} is required.". A non-string still answers "must be text".
- `mobile/live.py` message cursor, PostgreSQL id gap: keep the ids seen in the last 60 s. Each tick reads `id > last_id - 200` and skips the ids already seen, so a lower id committed after a higher one still notifies once.
- Firewall drift:
  - `mobile/config.py` `firewall_rule_present(cfg) -> bool | None` runs `netsh advfirewall firewall show rule name=<the rule>`. It answers None when netsh is unavailable, and tests inject the runner.
  - `qt_phones.py` shows "The phone firewall rule is missing. Press APPLY to add it again." when it is False.
  - Nothing elevates on its own.

- [ ] Step 1: Write the tests (they fail first):
  - `field_needed` equals the old lambdas for each of `KINDS` × every key;
  - `attack_form(None)["spec"] == BASE`;
  - `attack_form(spec)` round-trips `clean_ability`;
  - `webhook_status` holds no URL substring;
  - `save_webhooks({"battle": ""}, False)` keeps missions and clears battle (sandboxed config path);
  - the start-operation error is returned;
  - the `errors` middleware maps a fake `OperationalError` to 503 `game_offline`;
  - `_text("", "The reason")` gives the PC wording;
  - the live cursor sees id 5 committed after id 6 exactly once;
  - `firewall_rule_present` with a fake runner.
  Run: `python tests/test_bug_sweep_1215.py` → FAIL.
- [ ] Step 2: Implement it, and point qt_targeting / qt_app / qt_phones at the moved code. PC behaviour is unchanged except the briefing text.
- [ ] Step 3: Run the new tests, plus `grep -l "targeting\|discord_webhooks\|live\b\|campaign_gm" tests/` → PASS.
- [ ] Step 4: Commit `fix: v11.0.20-dev phones bug sweep logic`.

### Task 2: Routes, live `campaign` event, API 11 (PC)

**Files:**
- `app/mobile/gm_campaign.py`, `app/mobile/chat.py`, `app/mobile/sheets.py`, `app/mobile/gm_battle.py`;
- new `app/mobile/discord.py` (`add_discord_routes`, mounted in `server.py`, hiddenimport in `LSH.spec`);
- `app/mobile/live.py`, `app/mobile/__init__.py` (API 11).

Tests: `tests/test_mobile_bug_sweep_1215.py` and `tests/pg_bug_sweep_1215.py`.

**Consumes:** Task 1's names.

**Routes** (bearer, under `/api/g/{game}/`):
- **`GET gm/discord`** → `webhook_status()`. **`PUT gm/discord {missions?, developer?, battle?, captures?, test?}`** → `{sent, status}`.
  - Admin check first (`gm_forms.require_admin`).
  - The URL validation error is the logic's text, with no URL echoed back.
- **`GET me/discord`** → `{linked: bool}`.
  - `POST me/discord/code` → `{code, minutes: 10}` (`create_link_code(own id)`).
  - `DELETE me/discord` → `set_discord_id(own, "", own)`.
- **`GET attack-form`** → `targeting.attack_form(None)`, for any session.
- **NPC attacks and ficha dice keep or clean `ataque`:**
  - The NPC attack save (7b-2 `edit_npc_attack`) and the ficha die save run any `ataque` through `clean_ability`. An omitted `ataque` keeps the stored one.
  - Where the ficha save does not yet accept a die's `ataque` from the phone, it now does, with the same rule the PC sheet editor applies.
- **Chat send:** `client_id` per Global Constraints. The duplicate map is per service, pruned after 10 minutes.
- **Audit:** the phone's limit is capped at `audit.LIMIT` (100); `MAX_AUDIT` goes away.
- **Battle request notifications** link `lsh://gm/battle/{sid}?tab=requests`.
- **Live `campaign` frame, admins only:** a token hashed from the settings, the mission bank rows, the enemy registry and the NPC point balances, read by alias. It is sent when the token changes.

- [ ] Tests:
  - Review Focus 1, 2, 3 (route level), 4;
  - hello says API 11;
  - every new route needs a session;
  - the `campaign` frame goes to an admin socket and not to a player's;
  - `?tab=requests` is in the request link;
  - audit `limit=500` gives at most 100 rows.
  - Run SQLite, plus one PG 54329 run of `pg_bug_sweep_1215.py` (chat duplicate, cursor gap, campaign token) behind the disk guard, deleting the data afterwards.
- [ ] Commit `add: v11.0.20-dev phones bug sweep routes`.

### Task 3: Phone bug fixes (phone + native)

Each fix carries a jest test where the code is TS:

1. **Kotlin `LinkConnection.kt`:** on HTTP 403, back off 30 s → 60 → 120 → 300 s (capped). Reset after any success. Keep the other outcomes as they are.
2. **Crash screen:**
   - The crash file (`plugins/withCrashFile.js`) is `filesDir/lsh-crash.txt`.
   - Add `readCrash(): string | null` and `clearCrash()` to `LshLinkModule.kt` and `modules/lsh-link/index.ts`.
   - New `src/crash/CrashGate.tsx`, mounted in the root layout. On start, if there is a crash text it shows "LSH closed unexpectedly last time." with the text, COPY and CONTINUE. CONTINUE clears the file.
   - jest uses the module mock.
3. **`src/chat/avatars.ts`:** `clearAvatars()` runs on every game switch and sign-out, in `src/store/session.ts` reset.
4. **`LinkService.kt` notifications:** each tag gets its own PendingIntent request code (the tag's hashCode), so tapping an older notification opens its own chat.
5. **`src/ui/feedback.ts` / `Toast.tsx`:** each `feedback()` call gets a nonce in the key, so an identical repeat restarts the timer.
6. **GM battle:**
   - (a) A door tap toggles the door even with a pin selected (`selectTap` order: door before move).
   - (b) Paint and fog each get their own busy flag, separate from the other actions.
   - (c) `GmPanels` re-reads the pin menu and the attacks only when the selected pin id changes, or when the board version changes *and* that pin's row changed.
   - (d) `[sid].tsx` opens the REQUESTS tab when `tab=requests` is in the route params.
   - (e) A failed refresh after the board has loaded shows the error banner (kept until the next success).
   - (f) `readBackground` holds one in-flight read per session, so two triggers don't download twice. A failed read sets an error.
7. **GM campaign:**
   - `campaign.tsx` resets a field only when that field has no unsaved typing.
   - A refused bank EDIT re-reads the bank and closes the form when the mission is gone. Otherwise the form stays open with the error shown inside it.
   - `gmCampaign` refetches the loaded settings, bank, enemies, NPC points and audit on the `campaign` frame and on `resync` (audit included).
   - The `campaign` frame is fanned out in `session.ts`.
   - The plot colour note: when the server sends `note`, the palette management (chips, ADD TO PALETTE, remove) shows under it, so "below" is true.
8. **GM users:**
   - A refused user save keeps the screen open with the message. It already does; add a test.
   - A `users` frame that drops the caller's own manager rights re-reads and leaves the USERS screen when it is refused.
   - The phones list shows `created` / `last_seen` as local date and time (the chat time formatter).
9. **Ficha:**
   - The edit screen that goes back on a deleted or refused ficha always alerts. With no store text it says "That ficha is no longer available.".
   - `sheets.ts` does not set "Could not load the fichas." while a sheet is open.
10. **Live refresh of ECONOMY, ARSENAL CATALOG and ITEM TYPES:** they refetch on `resources` while open.

- [ ] jest + `npx tsc --noEmit` pass. Kotlin compiles in Task 4's build.
- [ ] Commit `fix: v0.11.0 phone bug sweep`.

### Task 4: New phone screens, build 0.11.0, docs, final review

- **Attack shape editor**, `src/battle/AttackShapeForm.tsx`:
  - It builds from `GET attack-form`, with TYPE chips. A kind's preset fills its fields; the server rule decides what the kind shows.
  - ALL OPTIONS shows every field; the hint text comes from the server.
  - Number fields are steppers within min/max, with step 2 for width.
  - ATTACK ON/OFF sends `ataque: null`.
  - It is used in the NPC attack form (7b-2, replacing the read-only shape line) and the ficha die editor (replacing "attack details are PC-only").
- **DISCORD WEBHOOKS**, a GM menu entry:
  - three channels shown as SET / NOT SET;
  - a URL field to replace a channel and CLEAR to empty it;
  - the captures toggle;
  - SAVE, and SAVE AND SEND TEST (the PC's result text).
- **LINK DISCORD** on the FICHA tab header for every user:
  - not linked → GET CODE, which shows the code and "on Discord type !vincular <code> (in any channel or in a DM to the bot). It works once, for 10 minutes." Then it polls `me/discord` every 5 s for 10 minutes;
  - linked → UNLINK, with the PC's confirm if it has one.
- **ADD NPC** on NPC POINTS: name + balance, sent to the existing `PUT gm/campaign/npc-points`.
- **Template save under a new name:** the template name is editable. A changed name saves a new template and keeps the old one (the PC's behaviour), with the note "Saving under a new name creates a copy.".
- **Versions:** API 11 and 0.11.0 / versionCode 13.
- **Build and ship:**
  - Final review (Opus) plus one fix wave, then the full PC suite once.
  - Mirror to `C:\nb\lsh-android` (robocopy /E with absolute /XD; hash-check every `.kt`).
  - No prebuild: the new module functions need no new native dependency or config. Patch `build.gradle` to vc13 / 0.11.0 without a BOM, then run assembleRelease in the background.
  - Check the cert `fac61745…033b9c` with apksigner and the version with aapt2.
  - Add `teste/LSH-Android-0.11.0.apk` and `git rm` 0.10.0.
- **Docs:**
  - README (PT, player-facing);
  - README-DEV (a Stage 7c checklist);
  - STATUS (7c row; fixed bugs moved to the bug table; remaining known issues; the PC-only list);
  - rulings appended to `android-rulings.md`.
- **Finish:**
  - Push both repos.
  - QR via segno to `dist/qr-0.11.0.png`, and send it.
  - Restart the dev phone service and check `/api/hello` with `X-LSH-API: 11`.
- [ ] jest (attack form preset/clamp/null; webhooks never stores a URL in state after save; link-code poll stops on linked/timeout; ADD NPC; template rename note) + typecheck. Commit `add: v0.11.0 attack editor, Discord tools, ADD NPC`, then `add: v0.11.0 test build and docs`.
