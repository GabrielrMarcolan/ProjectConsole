# LSH Android — rulings made during implementation

Decisions taken on the GM's behalf while building each stage (collected from the build ledgers on 2026-12-11, which were then deleted). Each says what it costs if wrong.

## 2026-12-03-android-stage1-foundation

- Ruling: work IN PLACE in ProjectConsole (branch main, many uncommitted GM changes) and android-app; NO commits, stash, checkout, reset, add — the GM commits themselves (standing instruction) and a worktree from HEAD (11.0.11) would lose ~7 versions of uncommitted work — cost if wrong: GM must review a mixed working tree; nothing lost.
- Ruling: BASE/HEAD are tree snapshots from `snap.sh pc|android` (throwaway index -> write-tree; android uses a private bare git dir in this workspace). Review packages via `snap.sh pkg`. — keeps review-by-diff without touching git state — cost if wrong: snapshot misses a gitignored file (android: node_modules/android/.expo/dist/keys excluded on purpose).
- Ruling: every dispatch forbids git commands that write (add/commit/stash/checkout/reset/clean) and touching the live DB.
- | T10 Step 2 | needs the no-space mirror from T13 Step 1 | ordering inside plan | Ruling: T10 creates C:\nb\lsh-android mirror itself — needed to compile — cost: none |
- | T10 | Kotlin has no unit tests (plan says so) | rubric may flag | Ruling: plan mandates; verified on device in T13 checklist — cost: native bugs found late |
- | T13 Step 4 | the GM runs the phone checklist | not a subagent step | Ruling: controller hands checklist to GM at the end |
- Ruling: run tests as `python tests/<file>.py` (python -m unittest tests.x breaks _sandbox) — rules.md updated — cost: none.
- Ruling: full suite (~18 min, shared machine) only at T7 and T8 and final; tasks 3-6 run their own test files — they add new modules nothing else imports — cost: a cross-module break surfaces at T7.
- Ruling: run the android-app track (T9-T12) in parallel with the Python track (T6-T8) — disjoint folders, no shared files — cost if wrong: none beyond CPU contention.
- Ruling: restart detection gap (bus ids restart at 1, so after>latest misses once the new bus passes the old id) -> T7 runner seeds EventBus ids from a per-start base int(time.time()*1000) (EventBus(start_id=...)), so old cursors fall below the ring and resync via since()==None — small, removes the gap — cost: ids are large ints (fine in JSON/JS up to 2^53).
- Ruling: CrashGate (Nox crash screen) not in the stage-1 plan -> deferred; withCrashFile still writes lsh-crash.txt natively.
- Ruling: after a 4401 sign-out the app lands on SAVED GAMES (token gone, tap -> login) — acceptable reading of "to login" — cost: one extra tap.
- Ruling: fix wave waits for the T13 APK build to finish (it writes android-app README), then ONE fix subagent takes the full list incl. before-players items (stopSelf w/o creds, atomic cert/key/token writes, deny-by-default /api/g/*, socket refusal banner, README checklist additions); then rebuild the APK — cost: one extra APK build.
- Task final: Ruling: N1 is load-bearing (every app open) -> smallest change: LinkHub.connect does not rewind when after == 0 (keeps the open socket and its cursor); applied by resuming the fix-wave implementer; APK rebuild restarted after it (stopped the in-flight rebuild) — cost: one Kotlin compile + one APK build.
- Task final: N1 fixed (rewind removed; Kotlin BUILD SUCCESSFUL 4m53s covering B1+N1; jest 57, typecheck clean). FOUND: README/robocopy /XD android also skipped modules\lsh-linkndroid -> earlier mirror compiles of edited Kotlin (fix wave, maybe T10 fix round) compiled OLD sources; the first APK (T13) may hold old native code. Ruling: final rebuild excludes only the top-level android dir (absolute /XD path) + diff-verifies every .kt in the mirror against android-app before Gradle; README build step corrected by the rebuild agent — cost: none.

## 2026-12-04-android-polish-1

- Ruling: the read bug is fixed on BOTH the PC messenger (unfocused window) and the phone (app not active) — the GM's wording ("leave the tab open on the messenger") fits either; the PC change is limited to not marking read while the window is inactive — cost: a PC behaviour change the GM didn't name explicitly.
- Ruling: saved accounts keep tokens only, never passwords (spec 5.2).
- Ruling: icons drawn with the PC's own qt_icons code rendered to PNG (no react-native-svg, no prebuild); five new tab glyphs in the same style.
- Ruling: other "make it pretty" work waits until all stages are done (GM: "maybe after everything is done").
- Ruling: Task 2 (APP) runs in parallel with Task 1 (PC) — different repos, no shared files — cost: none.
- Ruling: Task 4 waits for Task 3 (both commit in android-app; parallel commits in one repo risk index clashes).
- GM (2026-12-04): 'use the lsh icon, not Nox's'. Ruling: Task 4 also makes the launcher/adaptive/monochrome/splash/favicon assets from ProjectConsole/icon.ico (largest frame 256px); Task 5 build must run prebuild --clean (launcher icons are generated at prebuild) and re-verify the debug keystore/cert.
- Task 4: implementer DONE_WITH_CONCERNS PC 9b35836 / APP 7c9596a. Ruling: field named icon_key (not icon) accepted — keeps the PC editor's raw 'Auto' choice; launcher icon needs prebuild --clean at Task 5 (planned); splash unused (no splash entry) accepted; controller viewed the rendered tab glyphs + launcher: OK.
- Ruling: fix wave = I1 (queue/poll lane + re-mark in update + Qt test) + M2 (re-read AppState in useEffect) + M3 (remove any account whose id differs) + M4 (cart icon inactive) + optional T3 hardening (clear TOKEN in LinkPrefs when JS disables background) since Kotlin compiles in this build anyway. Late 4401 concern closed.

## 2026-12-04-android-stage2-chat

- Ruling: run on main in both repos with local commits only, no push — the GM works on main, stage 1 landed on main, and memory says I may commit (no co-author, no push) — cost if wrong: commits can be squashed/moved by the GM.
- Ruling: plan treated as approved without the GM reading it — the GM delegated overnight and chose subagent-driven for stage 1; the plan follows the approved spec's stage 2 — cost if wrong: rework of the parts the GM dislikes.
- Ruling: stage-1 bug fixes done inline before this plan (PC f8abc35: D&D games refused for phones, firewall wording, START WITH WINDOWS tooltip, quiet VPN-missing log; APP aa7e27e: clearer D&D message) — small, tested, outside this plan.
- | T6 self | Kotlin changes only compile at T7 | Ruling: T6 implementer must compile Kotlin via the mirror gradle task `:lsh-link:compileReleaseKotlin`? not possible without prebuild; Kotlin verified at T7 build — cost: a Kotlin error found late (T7 fixes it) |
- Ruling: MAX_UPLOAD -> 48 MiB (4 x 8 MB base64 + JSON must fit; the spec allows 4 files of 8 MB) — folded into the fix round — cost: 8 MiB more accepted body.
- Ruling: base64 checks, hiddenimport, ids:[] behaviour accepted — defensive and needed for the packaged build.
- Ruling: DB errors stay 500 for now (deferred minor: map OperationalError/OSError to 503 game_offline).
- Task 1: review: spec ✅ with deviations (thumb "YWJj", server-computed size_bytes, LSH.spec hiddenimport) — Ruling: all three accepted (protect the PC's chat view from bad previews; size trusted by logic). Important: MAX_UPLOAD 40 MiB < advertised 4x8 MiB -> fix (compute from logic limits + test).
- Ruling: reviewer Minor 1 (mark read on every ?after poll) enters the loop — it breaks "exactly as the PC screen does" (qt_app marks read only when rows) — cost: one line.
- Ruling: only 403 forbidden (removed from the chat) closes an open chat; a 400 invalid from send() keeps the chat open and shows the message — the brief's "403/400" was meant for losing access (Review Focus 4), a validation error must not throw the player out — cost: none. Carry into the Task 3 fix round (or Task 4 if review is clean).
- Ruling: reviewer Minor 1 (formatTime) enters the loop — server now_iso() is local time with numeric offset; Brazil/Florida players would see wrong times — real correctness bug.
- Ruling: sortConversations compares last_message_at as raw strings — real bug: PCs in Brazil (-03:00) and Florida (-05:00) write now_iso() with their own offsets, so string order is wrong. Fold into Task 5 dispatch (sort by parsed instant, id tiebreak).
- Task 5: implementer DONE_WITH_CONCERNS, commit 7b9b0e3. Concerns: cameraPermission:false omitted (would block CAMERA app-wide, breaking QR) — Ruling: accepted; photos sent as original (>8 MB refused); only typechecked (device checks at T7).
- Ruling: big gallery photos are re-encoded (fit 2560, JPEG 0.85) instead of refused — phone adaptation, players shouldn't know the 8 MB limit — cost: a resized photo instead of the original.
- Ruling: FILE-picked images also get a thumbnail (PC parity); size text decimal fix — folded into round 1 (cheap).
- Ruling: notifications carry the game id (Kotlin appends ?game=<key>); cold/warm start restores THAT game; never open a chat id under the wrong game — cost: small Kotlin + TS change.
- Ruling: bare lsh://chat remembered too; pending route cleared on failed auto-restore; WebSocket X-LSH-API -> 2 and MAIS footer from one constant (rules.md requires 2) — all folded into round 1.
- Ruling: fix I1 by a store `revoked` cid set only on a real 403; screens navigate back only for their own revoked cid; navMode replace only when currentPath is a chat — covers OS-tap pushes too.
- Ruling: re-review out-of-scope note (stacked A loses openId after B closes -> no live messages in A) is a real live-chat bug in Task 6's area -> round 3: re-open on focus.
- Ruling: Task 7 (build verification + docs) gets no separate task review — its only code is docs, reviewed in the final whole-branch review — cost: a doc mistake caught one step later.
- Ruling: fix wave = Important 1+2 + cheap minors (chats event re-checks a vanished open chat; clearAvatars on reset; refresh() in-flight guard; send timeout 300 s). Left: same-actor-two-chats tag mapping, 426 wording, duplicate on send retry, deferred T1–T6 minors per reviewer triage.
- Final: parked — avatar cache race across reset — Ruling: real but narrow window (switching games while pictures load); no second fix wave; fix with the next touch of avatars.ts — cost: a wrong profile picture until the app restarts.

## 2026-12-04-android-stage3-ficha

- Ruling: plan treated as approved without the GM reading it (same delegation as stage 2) — cost: rework if the GM wants the Ficha tab different.
- Ruling: phone edits only name/expression/mode of custom dice; advanced attack fields read-only and preserved ("edit on the PC") — a phone attack editor is large and the PC keeps it — cost: players must use the PC for attack details.
- Ruling: API_LEVEL 3 (new endpoints; a 0.3 phone vs a stage-2 service must say "update LSH on the PC"), MIN_API stays 1.
- Task 2: implementer DONE (3d1a525). Controller finding: duplicate notify (logic already writes FICHAS notification rows) -> Ruling: sheet_request has no notify; FICHAS rows map to tag fichas:<id>, open lsh://ficha. Fixed 7e8fefb. Review dispatched on 1fafe18..7e8fefb.
- Task 3: implementer DONE cbc449b; data field named opened (action open); no requests list in store (T5 calls api); navMode navigate for /ficha. Ruling: accepted.
- Ruling: a 400 on the open sheet's detail fetch = sheet gone -> same as 403 (revoked, back); save/adjust/roll 400 keep it open.
- Task 6: DONE 5249cb6 (build 7m34s, no prebuild, cert fac61745…033b9c, vc4 0.3.0, 41,379,847 bytes). Ruling: no separate task review (docs only; covered by the final review).
- Ruling: fix wave = 2 + live.py read-order (3) + error cleared on loadOpen success (4) + list-fetch failure shown (5) + single alert on refusal (6) + neutral WS 426 text + README-DEV note that Discord rolls need the GM's LSH open (7) + rename test_api_level_two. Left: stage-2 phones' FICHAS link (dev-only), the rest per triage.
- Final: parked — refusal alert with the edit screen open may show no alert (was two) — Ruling: rare (sheet deleted/refused while editing), the player still lands back on the list; no second fix wave; fix with a single alert owner in the store next time ficha screens are touched — cost: no explanation why the screen closed in that case.
- Final: parked — list-failure text shares the store `error` field (could show on an open sheet) — Ruling: rare, harmless text; fix later.

## 2026-12-04-android-stage4-arsenal-research

- Ruling: plan treated as approved (same delegation) — cost: rework if the GM wants these screens different.
- Ruling: the arsenal lock/over-budget rule moves from qt_app._show_resources into OperationService.arsenal_offer and the PC uses it (spec 5.1) — cost: a regression on the PC RESOURCES page if the pinning tests miss something.
- Ruling: GM tools (item editors, give/remove, economy adjust, research grant/revoke/edit) stay PC-only until stage 7.
- Ruling: stage 4 runs while the GM hasn't yet tested 0.2/0.3 on a device — screens are independent tabs; a device bug found later in shared code (stores, session) is fixed in all stages at once.
- Ruling: carry into Task 2: rename arsenal_offer_for -> _arsenal_offer_for (private; phone must call arsenal_offer(user_id)); JSON-safe payloads (dates, int keys).
- Task 2: implementer DONE 9c37ee1 (interrupted by usage limit, resumed). Deviations: load takes the load NAME (as set_load/PC); no-main-ficha BUY goes to STORAGE (logic behaviour, not an error); POSTs wrap {"result"}; GET arsenal adds standard_total + limits. Ruling: all accepted (they follow the logic / avoid phone-side computation); Review Focus 5 reworded: no main ficha -> STORAGE, the phone shows where it went.
- Ruling: Task 6 extracts the arsenal toast into src/ui/Toast.tsx with a ~4 s auto-dismiss and uses it in arsenal, inventory and storage (Task 7 research too) — one feedback pattern.
- Task 7: NEEDS_CONTEXT — research_state lacks needs_choice/choice_options (rule only in perks.needs_choice). Ruling: the implementer adds them to research.research_state (logic layer, read-only addition, tested) then builds the screen.
- Ruling: final review + fix wave BEFORE Task 8's build (one build instead of two) — cost: none.
- Ruling: fix wave = I1-3 (cart_summary static method in OperationService per reviewer, PC uses it, arsenal endpoint adds line_* + cart_short) + M4 (history times via formatTime) + M5 (token covers users grade/role/active, tier grade requirements, research_nodes, item_types) + M6 (wanted flags off on blur) + M7 (server sends item effect text + NEW flag as the PC computes them; phone shows them) + T5 slotsLine header + T6 storage endpoint returns fichas (phone drops useSheets.list) + T7 duplicate error. Left: M8 quantity default (note), other deferred per triage.

## 2026-12-04-android-stage5-map-squads

- Ruling: plan approved under the same delegation — cost: rework if the GM wants the map different.
- Ruling: map action list, MANUAL_RECON_REASONS and the capture announcement move from qt_app into the logic layer first (spec 5.1).
- Ruling: react-native-svg for the map overlay (spec 5.4 named skia; svg is lighter for polygons) — cost: a later swap if battle needs skia.
- Ruling: GM map tools stay PC-only until stage 7.
- Ruling: map_actions returns real costs and labels built from them, PC uses it too (identical text at default settings) — the PC label was silently wrong after a GM edit; cost: a visible PC change only when costs differ from default.
- Ruling: map-tab fix round verified by the controller (tests 336 + typecheck; fixed a leftover ref type error b603e99) instead of a re-review — budget; image space confirmed equal to the PC (1374x831, fit+centre).
- Ruling: the squads screen (Task 7) postponed; PC squad endpoints/events are ready.

## 2026-12-09-android-stage6-battle

- Ruling: add POST battle/initiative (PC players roll their own initiative, qt_app.py:7933) — Task 2 missed it; Task 2 implementer adds the route, Task 4 adds the button in its fix round — cost if wrong: one extra route.
- Fix wave: PC c99c6b6, APP 1c00033 (all 9 items). Ruling: BATTLE STARTED uses tag battle:<newest BATTLE sid> — the row names no session; a later turn push replacing it on Android is acceptable (newer info) — cost if wrong: the start notice vanishes when a turn notice arrives.
- Ruling: GM (admin) tokens can only view the battle on the phone (play routes 403) — the spec keeps GM battle tools on the PC until stage 7 — cost if wrong: a GM who wants to move a pin from the phone must use the PC.

## 2026-12-09-check-and-finish

- Stage 5 Task 7 (squads): DONE 688b6cb (339 tests). Ruling: no separate task review — covered by the combined stage-5 final review after the PG/e2e checks (cost policy). user.is_admin = server is_admin_role → equivalent.
- e2e: BLOCKED — Nox_Lite is x86_64 (APK arm64 only), Nox_Pixel never booted on this PC (RAM/CPU/RDP). Emulators grew ~1.8 GB (left alone: GM's emulators). Ruling: rely on the GM's real-phone checklist — cost if wrong: phone-only bugs found by the GM instead of me.

## 2026-12-11-android-stage7a-documents

- Ruling: stage 7 split into 7a (documents) and 7b (GM area) — documents' rules mostly already lived in the logic layer, while the GM area has ~65 qt_app functions with admin/clearance checks plus the GM side of qt_session — cost if wrong: two plans instead of one.
- Ruling: work on main in both repos, local commits, push at the end (the parent session's brief) — cost: commits can be moved by the GM.
- Ruling: plan executed without the GM reading it (delegated, as earlier stages) — cost: rework if the GM wants documents different.
- Ruling: plain NEW DOCUMENT keeps the PC's "any division" and the template form keeps "clearance up to your own even for admins" — PC behaviour kept exactly — cost: phones inherit two PC quirks.
- Ruling: the logic refuses values the PC form never allowed (not a whole number, out of range, not a choice, bad rank/division/clearance, template not found) — the phone can send anything — cost: none.
- Ruling: version history lists versions without their text (as the PC) — cost: no old text on the phone.
- Ruling (withdrawn by the final review): PUT/DELETE would use the db's messages as the PC did — that let a phone tell a hidden document from a missing one; now edit/delete/restore go through access-checked rules in app/documents.py (the PC too; the console DELETE of a hidden id now says "Document not found or access denied.") — cost: one PC console message changed.
- Ruling: the native bridge sent a body only for POST; fixed for PUT in LshLinkModule.kt (compiled at the 0.7.0 build) — cost: none.
- Ruling: per-row RESTORE on the phone instead of RESTORE SELECTED — phone list — cost: none.
- Ruling: Task 2's PostgreSQL run done by its implementer (throwaway PG 18 on 54329, disk-guarded, data deleted); no separate re-review for that round (the Important was a missing run) — cost: none seen.
- Ruling: Task 3 dispatched while Task 2 was in review (different repos) — cost: none (no route shape changed).
- Ruling: final fix wave = the two permission leaks + names instead of user ids + template options shape + huge reference numbers + templates route active-user check + package.json 0.7.0 + the from-template stale-pick race — cost: one wave across both repos.
- Parked (left for later, none blocks the test): type filter chips are a fixed list; "Created at" shows the raw stored time; a template name can't be changed while editing (the PC saves a copy); >18-digit numeric titles can't be opened by number; one user lookup per history row.
- Ruling: the first full PC suite run overlapped the fix wave's edits (mixed code) — stopped and rerun on the final code — cost: ~20 min.
- Full PC suite (final code): every test passed (1477 in the discover run + test_test_windows_10221 20/20 and the 5 files after it, 27, run separately). Ruling: the discover run died with an access violation inside test_test_windows_10221's LoginWindowTests (a Qt worker thread in sqlite connect; the same file alone passes and only crashes at Qt shutdown, as run_all.py's docstring describes) — a flaky Qt-test crash unrelated to documents — cost if wrong: a real crash in the PC login window hidden as test noise.

## 2026-12-11-android-stage7b1-gm-people-economy

- Ruling: work on main in both repos, local commits, push at the end (the parent session's brief; same as 7a) — cost if wrong: commits can be moved by the GM.
- Ruling: plan executed without the GM reading it (delegated, as earlier stages) — cost: rework if the GM wants the GM area different.
- Ruling: stage 7b split into 7b-1 (people/economy/catalogs), 7b-2 (battle GM), 7b-3 (map & campaign) — the GM rules already live in the logic layer, the work is endpoints plus many phone screens — cost: three builds instead of one.
- Ruling: Task 1 implementer skips item_type_form when the logic already exposes kinds/slots — cost: the phone needed its own kinds/slots list until the fix wave added them to the server.
- Ruling: if the phone's user object lacks clearance, the MAIS GM entry uses GET gm (403 means hidden) — cost: one extra request when MAIS opens.
- Ruling: Task 1 accepted with concerns: a non-manager is refused before the dialog (unreachable in practice), item_type_form skipped, one ranks list (identical to the PC's) — cost: none seen.
- Ruling: a manager editing or deactivating an admin keeps the db's own message (gm/users lists every account to managers, nothing is hidden); the uniform "That account is no longer available." is only for a missing id — cost: a manager can see that an admin account exists, as on the PC.
- Ruling: Task 2's RED proof by switching the mount off, the research node existence check in the route (a PostgreSQL quirk), and the socket closing at the next session recheck after a deactivate (as the existing revoke) accepted — cost: the node check is SQL in a route, not in the logic layer; a live socket can outlive a deactivation by one recheck (HTTP is refused at once).
- Ruling: Task 3 dispatched while Task 2 finished its message fix (different repos, route shapes fixed) — cost: none.
- Ruling: Task 2 review fixed an empty create password (500) in round 1 together with its cheap Minors (dead code, PG stub claim, admin check before body validation, agent 403 tests) — cost: none.
- Ruling: Task 3 has no render tests (as 7a, the phone test covers screens); the L4 manager GM entry via GET gm accepted; the password label kept as the PC words it — cost: a screen bug shows only in the phone test.
- Ruling: Task 3 round 1 folded Minors a/b and the body-logging check in with the two Importants — cost: none.
- Ruling: Task 4 dispatched in parallel with Task 2's fix round (route shapes fixed) — cost: none.
- Ruling: the full PC suite runs after the final fix wave (7a lesson: a run that overlaps fix-wave edits is wasted) — cost: a late find would need another run.
- Ruling: item-type editor must not edit the spec as raw JSON — the phone keeps the spec untouched (read-only summary, "edit attack details on the PC", stage-3 precedent) and edits name/kind/slot/description/research cost only; kinds/slots/labels are served by GET gm/item-types — cost: phones can't edit item attacks or bonuses, and can't create a NEW ARMA or CONSUMÍVEL.
- Ruling: tier_limits (no setter route on the PC either) stay unshown — cost: none.
- Ruling (review): GRANT on locked nodes needs no fix, grant_research grants the parent chain — cost: the GM may unlock a chain with one tap, as on the PC.
- Ruling: PUT gm/item-types without `spec` keeps the stored spec, read inside the same save — cost: none (a PC edit made while the phone form is open is never overwritten).
- Parked (left for later, none blocks the test): blank required text answers "must be text" instead of the PC's wording; a refused write on a user closes its edit screen; deactivated accounts stay editable; GM catalog screens don't follow live events; admin phones reload gated on the menu read; a demoted manager keeps the stale USERS list; a power choice isn't checked against the offered ones (older logic); phones list raw timestamps and the missing "(permanent)" wording.
- Full PC suite (final code): every test passed — 1530 in one run of every file before `test_test_windows_10221`, plus that file (20) and the 5 files after it (27) run separately. Ruling: the discover run died with a segmentation fault (exit 139) late in the run, the known flaky Qt worker-thread crash; each part passes on its own — cost if wrong: a real Qt crash hidden as test noise.

## 2026-12-14-android-stage7b2-gm-battle

- Ruling: work on main in both repos, local commits, push at the end (the parent session's brief, as 7a/7b-1) — cost if wrong: commits can be moved by the GM.
- Ruling: plan executed without the GM reading it (delegated, as earlier stages) — cost: rework if the GM wants the GM battle different.
- Ruling: Task 2 dispatched while Task 1 is in review (Task 2 only imports battle_gm; a Task 1 fix that renames something is passed on) — cost: a rename round in Task 2.
- Ruling: Task 4 dispatched while Task 3's scoped re-review runs (re-review is read-only; a finding there would be passed to Task 4's implementer) — cost: a merge of fixes.
- Ruling: local 12-colour terrain swatch list accepted (colour is no game rule; the server sends only a default) — cost: the PC colour picker allows any colour, the phone 12.
- Ruling: 0.9.0 build started while the fix-wave re-review runs (phone code final unless the re-review finds something) — cost: one rebuild (~11 min) if it does.
- Task 1 (battle_gm.py + BattleService.edit_npc_attack/fire_npc_attack, PC rules moved out of qt_app): review found 1 Important (run_menu_action had no admin gate) and a resolve_all that swallowed real errors; fixed in one round. The PC's fire now refuses when the saved attack changed between aiming and clicking (an intended concurrency fix). Note: resolve_all skips on "already answered" / "no longer exists", so the route's uniform request message keeps "already answered".
- Task 2 (routes in app/mobile/gm_battle.py): every route runs the admin check before the body is read; gone-target answers are 400 with uniform texts mapped in the route layer only (battle.py texts untouched, PC tests assert them); the background upload uses the 4.6 MB upload mark after the admin gate; the new `battle_request` event goes to ADMIN/MOON accounts only. Review clean (0 C/I).
- Task 3 (sessions, board, background on the phone and for players): review found 1 Critical (the new store was not in the session fan-out and reset); fixed in one round. TERRAIN and CONDITION TYPES entries moved to Task 4 (no dead links). Player background has no version short-circuit.
- Task 4 (pins, attacks, requests, types): review found 2 Important (attack form's expected name recomputed per render; pin menu read without `selected`, so no two-pin follow/carry); fixed in one round.
- Final review (Opus, PC 01c6bdb..e855bb1, app 5ea213e..97e1d5e): With fixes, 2 Critical, each half passing its own review. C1: phone RENAME/RESIZE and DELETE used `sessions/{sid}`, the server has `{sid}` (a jest test asserted the wrong path). C2: the server's pin_action overwrote args.pin_id with the URL pin, undoing the Task 4 follow/carry fix. Also fix-now: request_rows `int(total)` without a None guard.
- Fix wave (PC 14bc5b3, app b597fb2): C1 fixed (+ jest path); C2 fixed (drop/set_follow/carry keep a pin_id already in the menu args; test for the two-pin case); total None guard; the board answer carries `session_form` (RENAME/RESIZE from a notification); the `battle_request` notification text in Portuguese. Re-review: all 5 addressed, no new Critical or Important. Lesson: per-task reviews missed a bug that sat across two tasks; a route-table check of every phone path would have caught C1.
- Parked (left for later, none blocks the test): door tap with a pin selected moves the pin; one busy flag across paint/fog taps; a silent non-rule failure after the board loaded; double background download and an untested background failure; phone hard-codes the NENHUM/CONTRA picker keys, the field-enable rule and the phase-to-button rule; pin menu and attacks re-fetched on every board version; no render test for a vanished pin and no ACCEPT ALL mixed-row test; REQUESTS tab not opened by a notification tap; attack form replaced when the PC changes the attack; save_pin two reads and separate transactions; fire with index None says ATTACK_CHANGED; a vacuous assertion in test_resolve_all_skips_a_really_answered_request; terrain/condition type PUT reads the stored row in a separate transaction; gone-message mapping keyed to battle.py literal texts; check_aim duplicated; no functional test for pins/{pid}/save; pin_action accepts non-pin keys with unchecked args; an admin phone can name a mover pin from another session in drop/stop-follow; resolve with a picker reads outside the resolve transaction; every session's battle event re-reads the open board when the list is watched.
- Full PC suite (final code): every test passed — 1635 in one discover run of tests/run_all.py (no Qt crash this time). PG: Task 2 runner on the throwaway PG 18 cluster at 54329 (29/29), data deleted.

## 2026-12-14-android-stage7b3-gm-map-campaign

- Ruling: work on main in both repos, local commits, push at the end (the parent session's brief, as 7a/7b-1/7b-2) — cost if wrong: commits can be moved by the GM.
- Ruling: plan executed without the GM reading it (delegated) — cost: rework if the GM wants the map/campaign tools different.
- Ruling: sizing by a read-only inventory agent (Explore, sonnet) instead of reading ~1500 qt_app lines in the controller — cost: a missed rule shows up in Task 1.
- Ruling: the capture announcement and operation briefing Discord posts are made by the phone service when the GM confirms, with the GM's saved webhook as the PC does (webhook settings stay PC-only) — cost: a post fails silently if the service can't read the GM's webhook settings.
- Ruling: polygon drawing on the phone = tap vertices in map space (no drag handles); free colour dialog replaced by palette + #RRGGBB — cost: rough boundaries need the PC for fine edits.
- Ruling: the audit log is a MAIS entry gated by GET audit (403 hidden), since clearance-3 users don't get the GM menu — cost: one request when MAIS opens.
- Ruling: Task 2 dispatched while Task 1 is in review (Task 2 only imports Task 1) — cost: a rename round in Task 2 (none needed).
- Ruling: no undo for neighbour edits and deletes — the PC's undo stack covers name/colour/owner/boundary only — cost: none vs PC.
- Ruling: EDIT BOUNDARY redraws from an empty point list (no vertex dragging on the phone) — cost: the GM redraws a whole boundary to fix one corner.
- Ruling: Task 3 review and Task 4 dispatched in parallel (re-review read-only; a fix touching session.ts/entries() would be told to Task 4) — cost: a merge of fixes (none needed).
- Ruling: Task 4's Important (two delete strings) goes into the final fix wave instead of its own fix round — the reviewer says no re-review is needed beyond it — cost: none if the wave does it.
- Ruling: 0.10.0 build started while the fix-wave re-review runs (as 7b-2) — cost: one rebuild if the re-review finds phone breakage (it did not). Mirror synced, .kt equal, build.gradle 12/0.10.0 no BOM, only version lines changed in package.json/app.json.
- Task 1 (campaign_gm.py, audit.py, OperationService additions; rules moved out of qt_app): review found 1 Important (save_bank_mission duplicated create/update), restore_plot admin-first, start_operation no raise after the start; fixed in one round. Deliberate PC fixes: SQLite mission bank list crash, enemy preselect by name, undo compares the stored owner, audit reads the viewer from the DB, a failed briefing no longer looks like a failed start.
- Task 2 (routes gm_map.py, gm_campaign.py): every route runs the admin check before the body is read; missing targets answer 400 with uniform texts mapped in the route layer; every plot write returns the pre-change snapshot. Review found 2 Important (style stale read feeding the write; a vacuous blocker assert); fixed in one round, PG 22/22. Palette delete is `DELETE gm/map/colors/{id}` (plan said `{color}`), consistent on both sides.
- Task 3 (GM map and operations on the phone): review found 1 Important (the phone computed the capture-announcement rule and needsNpc); fixed with server flags in gm_map.py. Not run on a device; no render tests for DRAW / EDIT BOUNDARY.
- Task 4 (campaign, bank, enemies, audit on the phone): review found 1 Important (delete wording), routed to the wave.
- Final review (Opus, PC 24d6b9f..9dd15cb, app 4b75fa5..274ed95): With fixes, 0 Critical, 2 Important, 9 Minor. I1: a GM conquest from the phone posted to Discord only if a toggle was ticked (the PC always posts). I2: the phone's UNDO took GM action snapshots (BP, mission and Discord stayed), and the GM could not choose an NPC while attending the operation. Call paths, gates, versions and session wiring were right (the 7b-2 route-table lesson held).
- Fix wave (PC 2385e44, app 87021a2): conquest always announces and the toggle is gone; actions are not remembered for UNDO; choose_npc always true for the GM; START leader kept as kind and id, member ticks seeded once; the PC's delete texts for bank and enemies; an empty setting is refused; the extra confirm before VIEW ACTIVE PLACEMENTS removed. Re-review: all 7 addressed, no new Critical or Important. Tests: test_mobile_gm_map_1214 23, test_campaign_gm_1214 39, jest 477 (35 suites), tsc clean.
- Parked (left for later, none blocks the test): save_plot_style reads then writes in two steps; Task 1 tests SQLite only (PG covered by Task 2's runner); PC "MISSION WEBHOOK IS NOT CONFIGURED" after any failed briefing (older text); clearance-3 audit route test does not prove filtering (logic tests do); gm_plot duplicates campaign_gm._gm_plot; delete_enemy two-connection existence check; palette and NPC points have no uniform gone text; write_action ignores announce for non-conquer (as the PC); undo snapshot read in a separate connection; a re-read resets settings fields while typing; after a refused bank EDIT the form stays open on the stale mission; no test for audit 403 on load and audit lines not re-read on resync; no render tests for DRAW / EDIT BOUNDARY and not run on a device; empty audit text "No audit entries." vs the PC's; audit limit up to 500 vs the PC's 100; put_settings allowed keys via a DB read on the event loop; NPC POINTS cannot add an NPC; palette note says "below" on non-LSH plots; COMPLETE MISSION with an empty territory name (the PC keeps the name).
- Full PC suite (final code): every test passed — 1697 in one discover run of tests/run_all.py. PG: Task 2 runner on the throwaway PG 18 cluster at 54329 (22/22 after the fix round), data deleted.


## Stage 7c (2026-12-15)

- Ruling: work on main in both repos (as 7b-1..7b-3) — the GM has used main throughout; a branch would change their routine — cost: a revert of commits if wrong.
- Ruling: executed without the GM reading the plan — GM said "fix bugs and ... finish making everything work"; same as 7b-3 delegation — cost: rework of scope if they wanted less.
- Ruling: preflight scan skipped beyond the sizing Explore (same files as 7b-3, no other session in ProjectConsole) — cost: a conflict found late.
- Ruling: Task 2 dispatched while Task 1's scoped re-review runs — the re-reviewer is read-only and Task 2 only consumes the already-reviewed names — cost: a Task 1 re-fix touching server.py/live.py could collide with Task 2's edits.
- Ruling: Task 3 (android-app repo) dispatched in parallel with Task 2 (ProjectConsole repo) — separate repos, no shared files; Task 3 uses Task 2's names fixed in the plan (campaign frame, ?tab=requests) — cost: a name drift caught at Task 3 review.
- Ruling: COPY on the crash screen via a tiny copyText Function in the existing lsh-link Kotlin module (Android ClipboardManager), not expo-clipboard — no new native dependency or prebuild — cost: an uncompiled Kotlin line until Task 4's build.
- Ruling: Task 4 split into 4a (screens + versions, implementer now) and 4b (build, docs, ship — after the final review, fix wave and full suite, as the SDD final-review order requires) — cost: none beyond one more dispatch.
- Ruling: Task 4a dispatched while Task 2's review runs (separate repo; route shapes read from task-2-report) — cost: a route change from Task 2's fix round means a small phone follow-up.
- Ruling: the fix wave takes the 3 Important findings (phone never sent client_id; PostgreSQL id gap on user_notifications and the phone's loadNewer; webhooks keyed by the PC's selected DB instead of the phone's game) and minors 4-7 (pin menu deps, ficha die shape not cleaned, `_database_down` OSError path dead in PyInstaller, discord store re-read on failure and stale linkHint) — all cheap and table-visible — cost: a larger fix diff to re-review.
- Ruling: a second PG 54329 run for the notification-cursor fix (the plan allows one) — it is the only way to prove the PG id-gap fix — cost: disk (2.3 GB free, guard 1 GB).
- Ruling: full PC suite and the 0.11.0 build started while the fix-wave re-review runs (as 7b-2/7b-3) — the build is the first Kotlin compile — cost: a rebuild if the re-review needs app changes.
- Review outcomes: Task 1 two Important fixed in one round (AttackDialog labels/tips read from targeting; `_database_down` mapped any ConnectionError to offline); Task 3 three Important fixed (routeFor stripped `?tab=requests`; Toast nonce no-op on identical repeat; COPY missing); Task 2 and Task 4a approved with no Critical/Important. Final review (Opus): With fixes, 3 Important; fix wave re-review 7/7 addressed, approved. Task 3 found fix 4 (per-notification PendingIntent) already correct in the code, so nothing changed there. The phone cannot apply `field_needed` (attack-form carries none).
- Fix wave tests: PG run 2 22/22, data deleted; jest 37 suites / 514 tests; tsc clean.

### Deferred minors

- Task 1: PhonesDialog._check_firewall runs netsh (8 s timeout) synchronously in the dialog constructor.
- Task 1: _operation_started reads get_webhook_url on the UI thread; "BRIEFING POST FAILED: unknown error" wording.
- Task 1: OperationErrorTests leaks OperationService.require_mission=False; no-op close_operation line; psycopg faked via __module__.
- Task 1: qt_targeting import line long, some MAX_* imports maybe unused.
- Task 1: choice-field tips blank in attack_form (PC combos had none) — phone loses helper text for choice fields.
- Task 1: server.py import order (pathlib before dataclasses).
- Task 3: paintBusy state never read (dead state).
- Task 3: background read trigger during an in-flight read is dropped, not queued (stale until next refresh).
- Task 3: GmPanels pin menu keyed on pin row only; pinMenu may depend on phase/turn (fixed in the fix wave by menuSignature).
- Task 3: catalog live-refresh test covers economy only; no render tests for CrashGate/bank error/users back.
- Task 3: global feedback sequence re-keys every mounted Toast on any store's error/notice; bump fires before set (one extra key change).
- Task 2: ficha die keep-by-name — a renamed die without ataque loses its shape; normalised-name collision shares a shape (phone 4a told to always send ataque).
- Task 2: chat lock pruning corner (failed send + prune in same instant → theoretical double store).
- Task 2: client_id key omits conversation id (per brief).
- Task 2: campaign-frame test's player assertion vacuous; no socket-level test.
- Task 2: _CAMPAIGN_SQL SELECT * every tick; gm_battle attack_entry lost its annotation.
- Task 4a: LINK DISCORD blur stops the poll but keeps the code shown; return shows a stale code with no poll.
- Task 4a: NPC attack screen shows the ATTACK label twice; form.ataque.single unused.
- Task 4a: AttackShapeForm load() sets state after unmount; attackForm cache is module state outside resetStores (token-keyed).
- Task 4a: attack-form has no field_needed → phone shows fields the PC hides by value (needs a server needed_when).
- Final: notes query reads a 200-id window every poll (bounded); test path string "\p" DeprecationWarning in test_bug_sweep_1215.
- Final: battle-event Discord posts still use the PC's selected DB settings (posted by the GM's PC app); pre-11.0.10 webhook settings apply only to the LIVE_HOST game.

## Stage 7d (2026-12-15): auto-update, last bug batch, first stable release

- version 11.1.0 stable / phone 0.12.0 — first stable with phones; no migration — cost: a renumber if the GM wanted 11.0.21.
- Tasks 1 (android-app) and 2 (ProjectConsole + android-app/tools only) run in parallel — no shared files — cost: none expected.
- firewall-rule-on-uninstall left as known — the installer runs without admin (PrivilegesRequired=lowest), so the uninstaller cannot delete it silently — cost: a stale rule after uninstall.
- after the usage-limit stop, the two Sonnet task reviews are replaced by one Opus review over both tasks (with the fix wave after it) — the GM hit the 5-hour limit; one seat instead of three — cost: a task-level slip is caught only by the broader review.
- the 0.12.0 APK build starts before the review — it is the first compile of the updater Kotlin — cost: a rebuild if the review changes app code.
- no new pg_dump before 11.1.0 — the release has no migration and no schema write (stable MIGRATIONS = live 46; the only CREATE TABLE outside migrations is the phone service's own SQLite), and a dump would need the stable saved credential from Credential Manager — cost: if 11.1.0 somehow damaged data, the newest backup is the GM's own (LSH_Backup_Manager) or the 12-02 dump.
- the stable PC build runs in the shared tree (channel flipped to stable only for the build by a script that restores dev in a finally) instead of a scratchpad copy — 1.2 GB free cannot hold a ~300 MB copy plus the build, and no other session is working in ProjectConsole — cost: if the script were killed mid-build, the tree would stay on stable until restored by hand.
- the 0.12.0 rebuild waits for the stable PC build (disk 2.4 GB: gradle's 1.9 GB plus PyInstaller would not fit together) — cost: ~25 min more wall time.
- rebuild 0.12.0 arm64-only and rewrite the 3 unpushed android-app commits (070fafd, 3b33f30, ba1b9c9) to drop the 116 MB APK blobs (commit-tree with the same messages/authors/dates, backup ref refs/backup/pre-apk-fix) — GitHub rejects any pushed commit holding a >100 MB file; nothing was pushed and no other session works in android-app — cost: commit hashes change from 070fafd on.
- the 4 stable-channel test failures (a version pin, two dev-guard tests that do not skip on stable, a test that read the real netsh) fixed by the controller directly — test-only edits, faster than a dispatch — cost: no review of these 4 test edits (commit a840c0d).
- Not done here: a smoke start of the stable LSH.exe (running a stable build on this PC would sign in to the live game); the stable-channel suite passed instead.

## Review fix release 11.1.1 / 0.12.1 (2026-12-15)

- A bug-hunt review (Opus) found 3 problems; one Sonnet review of the fixes approved them. Fixed: the phone service took 60-120 s to stop with a phone connected (sockets now closed on shutdown, shutdown_timeout 2 s, setup stops an 11.1.0 service first); closed-app notifications stopped after an in-app update (MY_PACKAGE_REPLACED); a 426 halted the phone for good (10-minute retry; release the PC first).
- Ruling: the setup's phone-service stop runs only when the installed DisplayVersion is 11.1.0 or newer — 11.0.20's LSH.exe does not know --mobile-service-stop and would open its window while the setup waited — cost: an 11.0.20 dev install with a running service falls back to the old uninstaller's 20 s wait.
- Ruling: GetTickCount is not in Inno's Pascal Script; the stop loop is 8 rounds (each stop waits up to 20 s itself) — cost: none.
- Ruling: after the stable build's suite passed (1736) and only the installer compile failed, the installer was compiled by hand with the stable channel (build.bat's steps 4-5) instead of re-running the 22-minute suite on unchanged app code — cost: none expected; the .iss compile itself was checked twice.

## Polish 2, "make it pretty" (2026-12-16/17): test build 0.13.0

- GM decisions: look B "clean modern" (over A PC terminal and C full CRT), confirmed on the phone-size mockup as option 1 (over "modern + PC touches"); a theme picker with the PC's 7 palettes, applied when LSH is reopened (not instant); no screen singled out; labels no longer forced to CAPITALS (all-caps labels show in sentence case, the words stay the PC's). Spec `specs/2026-12-16-android-polish-2-design.md`, plan `plans/2026-12-16-android-polish-2.md`.
- Ruling: commits on android-app main (like every earlier stage; the test APK URL is raw/main/teste) — cost: none expected.
- Ruling: the theme is read once at startup with the synchronous SecureStore.getItem; any failure → Classic Green; board/team/terrain/condition colours and VIDA/FV colours stay fixed in every palette — cost: none expected.
- Ruling: "‹ Back", "Tap to dismiss" and "Retry" are the old BACK / TAP TO DISMISS / RETRY re-cased, not new words — cost: none.
- Ruling: a shared PushedScreen wrapper (header + scroll + safe-area top) was added beyond the plan — cost: none.
- Ruling: the battle VIDA meter keeps the low-HP green/yellow/red colour; FV uses the ficha's fixed FV colour — cost: none.
- Ruling: board labels keep 12-unit text with a dark backing; names under tokens cut at 10 characters; the d20 badge is drawn on top — the GM judges the size on the phone (README-DEV polish 2 step 6) — cost: a later size tweak.
- Ruling: mixed-case labels from the PC wording (e.g. "NEW FICHA (ask the GM)") are shown as written, not re-cased — cost: a little casing inconsistency.
- Reviews: one Sonnet review per task (Task 3 had one fix round: safe-area, FV label/colour, accessibility roles, turn-strip clipping, downed-ficha red); final review on Opus (interrupted once by the weekly usage limit, resumed) → one fix wave (button padding in fixed-width spots, selection cues on battle chips and template/enemy cards, d20 draw order, theme save guard, swatch tap area, monospace readouts, GmGive sweep, compact split-pane hints).
- Not checked here: anything on a device (no emulator on this PC) — the README-DEV polish 2 checklist is the visual test.
