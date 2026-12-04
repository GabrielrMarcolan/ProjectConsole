# Android Stage 2 (Chat & Notifications) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Phone players chat with everyone (PC and phone) like in a messaging app: conversations, direct messages, groups, squads, messages with attachments and reactions, typing and online indicators, unread badges, a notifications list, and Android notifications with the app closed that open the right chat.

**Architecture:** The PC's chat rules already live in `OperationService` (`app/operations.py`) and take the acting user. The phone service exposes them as thin HTTP endpoints (`app/mobile/chat.py`) and a per-game watcher (`app/mobile/live.py`) polls the database once a second for every connected phone, publishing small "X changed" events on the stage-1 `EventBus`. The phone fetches what changed. Notification rows (`user_notifications`) are the single source for Android notifications, the same rows the PC's bell and toasts use.

**Tech Stack:** Python 3.14 + aiohttp 3.14 (service), Expo SDK 58 / React Native 0.88 / TypeScript / expo-router / zustand / jest (phone), Kotlin Expo module `lsh-link` (background connection).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (sections 5.1, 5.5, 6 "Messages…", 7 stage 2). Stage 1 plan for context: `docs/superpowers/plans/2026-12-03-android-stage1-foundation.md`.

## Global Constraints

- Commits: local only, `git commit` in the repo the task touches, message style `add: v11.0.20-dev phones <what>` (ProjectConsole) / `add: v0.2.0 <what>` (android-app). **No co-author lines, no push.** Never commit `.superpowers/`.
- Dev only. `app/channel.py` stays `CHANNEL = "dev"`. Never connect to the live database (`localhost:5432` / `cloudhost.tail138cf8.ts.net`). Python tests use SQLite `LSHDatabase(path)`; every test file starts with `import _sandbox`; run as `python -X utf8 tests/<file>.py`.
- No game rule written in TypeScript, and no chat rule duplicated in `app/mobile/`: every endpoint calls an `OperationService` method with the signed-in user's id, exactly as the PC screen does (`qt_app.py`), and the logic layer enforces permission.
- Python modules use the dual import pattern (`try: from .. import x / except ImportError: import x`).
- API level: `API_LEVEL = 2`, `MIN_API = 1` (a stage-1 phone keeps working; a stage-1 service tells a 0.2 phone "The GM must update LSH"). The phone sends `X-LSH-API: 2`.
- Phone app version `0.2.0`, `versionCode 3`.
- UI wording matches the PC app: English, upper-case button labels, PC palette (`src/theme.ts`), monospace headings.
- Logic errors map to JSON: `PermissionError` → 403 `{"error":"forbidden","message":str(exc)}`; `ValueError` → 400 `{"error":"invalid","message":str(exc)}` (their texts are already player-facing English).
- Limits come from `operations.py`: `MAX_ATTACHMENTS = 4`, `MAX_ATTACHMENT_BYTES = 8 MB`, messages 1–4000 characters, `REACTIONS` tuple, group name ≤ 60. The phone reads them from `GET chat/meta`, never hard-codes them.
- Android build: README-DEV "Building the APK on Windows" (mirror `C:\nb\lsh-android`, robocopy with absolute `/XD`, `prebuild --clean` only when native deps or app.json plugins change, `cmd /c` for gradlew).

## Review Focus

1. **A phone that was away** (Tailscale off for a minute, app killed, PC restarted): on reconnect it gets `resync` or a backlog; the open chat must show every message once (dedupe by id) and the conversation list must refresh. Test: chat store test "resync refetches, no duplicates" (Task 3).
2. **The service was down for days**: when it starts, it must not replay old notification rows as a burst of Android notifications. Test: watcher starts its cursors at the current maximum ids (Task 2).
3. **Large bodies**: a 4 × 8 MB message upload is accepted on the send route only; every other route still refuses bodies over 64 KB with JSON 413. Test: Task 1 `test_body_limits`.
4. **Removed from a chat while viewing it** (kicked from a squad, group deleted): the next call answers 403/400; the phone leaves the conversation screen with the server's message instead of spinning. Test: Task 3 store test + Task 1 endpoint test.
5. **Notification tap on a cold start**: tapping an Android notification while the app was closed opens LSH and, once the session restores, that conversation. Test: Task 6 deep-link parse test; device checklist step.

---

### Task 1: Chat HTTP endpoints on the service (PC)

**Files:**
- Create: `app/mobile/chat.py`
- Modify: `app/mobile/__init__.py` (API_LEVEL 2), `app/mobile/server.py` (body-size middleware, `make_app` mounts chat routes, per-binding `OperationService`)
- Test: `tests/test_mobile_chat_1200.py`

**Interfaces:**
- Consumes: `server.GameBinding`, the `auth` middleware (`request[USER_KEY]["id"]`), `operations.OperationService(db)` and its methods: `conversations`, `conversation_unread_summaries`, `dm_conversation`, `create_group_chat`, `messages(cid, uid, limit=100)`, `messages_after`, `mark_conversation_read`, `send_message`, `set_typing`, `conversation_members`, `leave_conversation`, `delete_conversation`, `toggle_reaction`, `attachment_data`, `notifications`, `unread_notification_count`, `mark_notifications_read`, `heartbeat`, `list_users`, `profile_pictures`.
- Produces: `chat.add_chat_routes(app, games) -> None`; `chat.operations_for(binding) -> OperationService` (one cached instance per binding: `binding.ops`, a new optional `GameBinding` field defaulting to `None`); `chat.MAX_UPLOAD` bytes; the routes below (all under `/api/g/{game}/`, bearer session required, JSON).

| Method + path | Body / query | Answer |
|---|---|---|
| GET `chat/meta` | – | `{"reactions":[…], "max_attachments":4, "max_attachment_bytes":8388608, "max_text":4000}` |
| GET `users` | – | `{"users":[{id,username,display_name,rank,division,role}]}` active users only |
| GET `chat/conversations` | – | `{"conversations":[{id,type,name,dm_name,dm_user_id,squad_id,created_by,last_message_at,unread_count,latest_unread_at}]}` (unread from `conversation_unread_summaries`, 0 when absent; `type` = `conversation_type`) |
| POST `chat/dm` | `{"user_id":n}` | `{"id":cid}` |
| POST `chat/groups` | `{"name":s,"member_ids":[n…]}` | `{"id":cid}` |
| GET `chat/c/{cid}/messages` | `?after=n` optional | `{"messages":[…]}`: without `after`, `messages(cid, uid)` then `mark_conversation_read` (as the PC's `_load_conversation_messages`); with `after`, `messages_after` then `mark_conversation_read` |
| POST `chat/c/{cid}/messages` | `{"text":s,"attachments":[{file_name,mime_type,data_b64,thumb_b64?}]}` | `{"id":mid}` |
| POST `chat/c/{cid}/read` | – | `{"last_read_message_id":n}` |
| POST `chat/c/{cid}/typing` | `{"typing":bool}` | 204 |
| GET `chat/c/{cid}/members` | – | `{"members":[{id,username,display_name,division,rank}]}` |
| POST `chat/c/{cid}/leave` | – | 204 |
| POST `chat/c/{cid}/delete` | – | 204 |
| POST `chat/messages/{mid}/reactions` | `{"emoji":s}` | `{"reactions":[…]}` |
| GET `chat/attachments/{aid}` | – | `{"file_name","mime_type","data_b64"}` |
| GET `notifications` | `?unread=1` optional | `{"notifications":[…], "unread":n}` (limit 50) |
| POST `notifications/read` | `{"ids":[n…]}` or `{}` (all) | 204 |
| POST `presence` | – | `{"online":[ids]}` (`heartbeat(uid, stale_after=15)`) |
| GET `avatars` | `?ids=1,2&known=1:3,2:0` | `{"pictures":{"1":{"version":v,"image_b64":s}}}` |

Rows from the database are converted to plain dicts (`dict(row)`); ids are ints. Path ids that are not positive ints → 400 `invalid`.

- [ ] **Step 1: Write the failing tests** in `tests/test_mobile_chat_1200.py` (aiohttp `TestClient`/`TestServer` like `tests/test_mobile_service_1200.py::ServiceTests`; a SQLite `LSHDatabase` with three active users ana/bia/caio created via `db.create_user` (check its signature) and one inactive; sign in through `POST login` to get tokens):
  - `test_dm_send_and_read`: ana opens a DM with bia, sends "oi"; bia's `chat/conversations` shows `unread_count == 1`; bia `GET messages` returns `[{"message_text":"oi", "sender_id":ana_id, …}]` and afterwards `unread_count == 0`; a message row carries `attachments == []` and `reactions == []`.
  - `test_group_members_leave_delete`: ana creates group "Mesa" with bia+caio; `members` lists 3; caio `leave` → caio's `messages` is 403 `forbidden`; bia `delete` → 403 (only the creator); ana `delete` → 204.
  - `test_attachment_round_trip`: ana sends text "" with one attachment (`data_b64` of 10 bytes, `thumb_b64` "abc"); bia sees `attachments[0]` with `file_name`, `thumb_b64` and no `data_b64`; `GET chat/attachments/{aid}` returns the 10 bytes; caio (not a member) gets 403.
  - `test_validation_errors`: empty text and no attachments → 400 `invalid` with the logic's message; 5 attachments → 400; non-int `cid` → 400; reaction "🙂" (not in REACTIONS) → 400; reaction "👍" → `reactions == [{"emoji":"👍","count":1,"mine":true,"names":["Ana"]}]`.
  - `test_body_limits`: `POST chat/c/{cid}/messages` with a 3 MB attachment → 200; `POST chat/dm` with a 100 KB body → 413 `too_large` JSON; `POST chat/c/{cid}/messages` over `MAX_UPLOAD` → 413.
  - `test_notifications_presence_users`: after ana messages bia, bia's `GET notifications?unread=1` has one `category == "MESSAGE"` row and `unread == 1`; `POST notifications/read {}` → unread 0; `POST presence` returns ids including bia; `GET users` excludes the inactive user.
  - `test_api_level_two`: `X-LSH-API: 2` and `1` both accepted on `/api/hello`, `3` → 426 `service_too_old`; `/api/hello` answers `api == 2, min_api == 1`.
  - `test_requires_session`: every route in the table without a token → 401.
- [ ] **Step 2: Run** `python -X utf8 tests/test_mobile_chat_1200.py` → fails (no routes).
- [ ] **Step 3: Implement** `app/mobile/chat.py` with `add_chat_routes(app, games)` and a decorator/helper `_logic(request, fn, *args)` that runs `fn` in `asyncio.to_thread` and maps `PermissionError`/`ValueError` as in Global Constraints. In `server.py`: raise `client_max_size` to `chat.MAX_UPLOAD = 40 * 1024 * 1024`; add a middleware (after `peer_filter`) that answers 413 `too_large` when a request with a body (`request.body_exists`) has `content_length` missing or over `MAX_BODY`, unless its handler is flagged `_lsh_upload=True` (only `POST chat/c/{cid}/messages`). Call `chat.add_chat_routes(app, games)` at the end of `make_app`. Set `API_LEVEL = 2` in `app/mobile/__init__.py` and update the stage-1 tests that assert `api == 1` to use the constant.
- [ ] **Step 4: Run** `python -X utf8 tests/test_mobile_chat_1200.py`, `tests/test_mobile_service_1200.py`, `tests/test_mobile_units_1200.py` → all OK.
- [ ] **Step 5: Commit** (ProjectConsole) `add: v11.0.20-dev phones chat endpoints`.

### Task 2: Live chat events (PC)

**Files:**
- Create: `app/mobile/live.py`
- Modify: `app/mobile/runner.py` (start one watcher task per ready game; stop on reload/shutdown), `app/mobile/server.py` (only if a hook is needed)
- Test: `tests/test_mobile_live_1200.py`

**Interfaces:**
- Consumes: `EventBus.publish(game_id, type, data, users=list[int] | None, notify=dict | None) -> int`, `GameBinding.db`.
- Produces: `live.GameWatcher(game_id: str, db, bus, interval: float = POLL_S)` with `async run()` (loops until cancelled), `poll_once() -> None` (sync; one database pass; used by tests), `prime() -> None` (sets cursors to the current maxima; `run()` calls it first). `POLL_S = 1.0`, `TYPING_WINDOW_S = 8`.
- Events (type, data, recipients, notify):
  - `message` `{"conversation_id":c, "message_id":m, "sender_id":s}` → every member of `c`, sender included (the sender's other devices need it too), no notify. One event per conversation per pass (the highest new id).
  - `chats` `{}` → each user whose `(COUNT, MAX(conversation_id))` over `conversation_members` changed, no notify.
  - `typing` `{"conversation_id":c, "names":[display names typing, sorted lower-case]}` → members of `c`, when the set of users with `typing_presence.updated_at >= now - 8 s` changed for `c`. Names exclude nobody (the phone drops its own name).
  - `reactions` `{"conversation_id":c}` → members of `c`, when that conversation's `(COUNT, MAX(created_at))` over its reactions changed.
  - `notification` `{"id","category","title","body","actor_id","conversation_id"}` → `[user_id]` of the row, notify `{"title", "body", "tag", "open"}`:
    - category `MESSAGE` or `SQUAD`: title = the actor's `display_name` (fallback the row title), body = the row body; `conversation_id` = the conversation of the newest message seen in the same pass (or earlier, newest first) whose sender is `actor_id` and where the user is a member, else `None`; `tag = "chat:<cid>"` and `open = "lsh://chat/<cid>"` when found, else `tag = "chat"`, `open = "lsh://chat"`.
    - anything else: title/body from the row, `tag = "note:<id>"`, `open = "lsh://notifications"`.
- [ ] **Step 1: Write the failing tests** (`unittest`, SQLite `LSHDatabase`, a real `EventBus`, call `watcher.poll_once()` directly; use `OperationService` to make changes "as the PC would"):
  - `test_prime_skips_history`: rows existing before `prime()` produce no events on the first `poll_once()`.
  - `test_message_event_and_notification`: ana sends bia a DM → one `message` event for both members and one `notification` event for bia only with `notify == {"title":"Ana","body":"oi","tag":f"chat:{cid}","open":f"lsh://chat/{cid}"}` and `data["conversation_id"] == cid`.
  - `test_other_notifications`: `create_notification(bia, "Research complete", "x", "RESEARCH")` → notify tag `note:<id>`, open `lsh://notifications`.
  - `test_chats_typing_reactions`: creating a group emits `chats` for each member; `set_typing(cid, ana)` emits `typing` with `names == ["Ana"]` to members, a second pass emits nothing, `set_typing(..., False)` emits `names == []`; `toggle_reaction` emits `reactions`.
  - `test_run_survives_database_errors`: `poll_once` raising `OSError` once is logged and the loop keeps running (patch `POLL_S` small, run 3 ticks with `asyncio.wait_for`).
- [ ] **Step 2: Run** `python -X utf8 tests/test_mobile_live_1200.py` → fails.
- [ ] **Step 3: Implement** `GameWatcher` (all database work in `poll_once`, run via `asyncio.to_thread` from `run`; publish on the loop thread: `poll_once` returns a list of `(type, data, users, notify)` that `run` publishes, and the tests publish the same list through a helper `publish_all(bus, game_id, events)`). Wire it in `runner.py`: when a binding becomes `ready`, start `asyncio.create_task(GameWatcher(...).run())`; cancel it when the game is dropped, goes offline, or the service stops.
- [ ] **Step 4: Run** the three mobile test files → OK.
- [ ] **Step 5: Commit** `add: v11.0.20-dev phones live chat events`.

### Task 3: Phone chat API and store

**Files:**
- Create: `android-app/src/api/chat.ts`, `android-app/src/store/chat.ts`, `android-app/__tests__/chat.test.ts`
- Modify: `android-app/src/api/client.ts` (export a generic `authed(game, token, method, path, body?, timeoutMs?)`, header `X-LSH-API: 2`), `android-app/src/store/session.ts` (route `event` frames to the chat store; reset the store on sign-out/switch), `android-app/src/api/messages.ts` (`forbidden`, `invalid` fall back to the server's message; `tooLarge: "That file is too large to send."`), `package.json`/`app.json` version 0.2.0 / versionCode 3
- Test: `__tests__/chat.test.ts`

**Interfaces:**
- Consumes: Task 1 routes; Task 2 event shapes; `link.request`, `useSession.current`.
- Produces (TypeScript):
  - `chat.ts`: types `Conversation`, `Message` (`id, sender_id, message_text, created_at, display_name, attachments: Attachment[], reactions: Reaction[]`), `Attachment` (`id, file_name, mime_type, size_bytes, thumb_b64`), `Reaction` (`emoji, count, mine, names`), `ChatMeta`, `Notification`; functions `meta()`, `users()`, `conversations()`, `openDm(userId)`, `createGroup(name, memberIds)`, `messages(cid, after?)`, `send(cid, text, attachments)` (timeout 120 s), `markRead(cid)`, `setTyping(cid, on)`, `members(cid)`, `leave(cid)`, `remove(cid)`, `react(mid, emoji)`, `attachment(aid)` (timeout 60 s), `notifications(unreadOnly?)`, `readNotifications(ids?)`, `presence()`, `avatars(ids, known)`. Each uses `useSession.getState().current` and throws `LshError`.
  - `store/chat.ts` (zustand `useChat`): state `conversations`, `meta`, `openId: number | null`, `messages: Record<number, Message[]>` (sorted by id, deduped), `typing: Record<number, string[]>`, `online: Set<number>` (as `number[]`), `unreadNotifications: number`, `error: string | null`; actions `refresh()`, `open(cid)`, `close()`, `loadNewer(cid)`, `send(cid, text, attachments)`, `react(mid, emoji)`, `onEvent(frame)`, `reset()`; selector `totalUnread(state)`.
  - `onEvent`: `resync` → `refresh()` and `loadNewer(openId)`; `message` → `refresh()` (debounced 300 ms) and `loadNewer(c)` when `c === openId`; `chats` → `refresh()`; `typing` → `typing[c] = names minus the signed-in user's display_name`; `reactions` → reload the open chat's messages; `notification` → `unreadNotifications += 1`.
  - A 403/400 from `messages`/`send` while a chat is open sets `error` to the server's message and `openId = null` (the screen navigates back when `openId` goes null).
- [ ] **Step 1: Write the failing tests** (`jest`, mock `../native/link` as stage 1 does): conversations mapping; `onEvent(message)` for the open chat appends only new ids (a second identical event adds nothing); `resync` refetches conversations and the open chat with no duplicates; `typing` drops the own name; 403 on `loadNewer` clears `openId` and sets `error`; `totalUnread` sums `unread_count`; requests carry `X-LSH-API: 2` and the bearer token.
- [ ] **Step 2: Run** `npm test -- chat` → fails.
- [ ] **Step 3: Implement** the files above.
- [ ] **Step 4: Run** `npm test` and `npm run typecheck` → all pass.
- [ ] **Step 5: Commit** (android-app) `add: v0.2.0 chat api and store`.

### Task 4: Phone chat screens

**Files:**
- Create: `android-app/src/app/chat/[id].tsx` (conversation), `android-app/src/app/chat/new.tsx` (new DM / new group), `android-app/src/ui/Avatar.tsx` (picture or initials), `android-app/src/ui/MessageBubble.tsx`
- Modify: `android-app/src/app/(tabs)/chat.tsx` (conversation list), `android-app/src/app/(tabs)/_layout.tsx` (CHAT tab badge = `totalUnread`; presence heartbeat every 5 s while the app is active and signed in, storing `online`), `android-app/src/app/_layout.tsx` (register the `chat/*` stack routes)
- Test: `__tests__/chatScreens.test.tsx` (render with `@testing-library/react-native` if jest-expo already has it; otherwise test the pure helpers: `conversationTitle(c)`, `formatTime(iso)`, `typingLine(names)`)

**Interfaces:**
- Consumes: Task 3 `useChat`, `chat.ts`.
- Produces: routes `/chat/[id]` and `/chat/new`; `conversationTitle(c: Conversation): string` (GROUP/SQUAD → `name`, DM → `dm_name`, fallback `"CHAT"`), `typingLine(names: string[]): string` (`""`, `"Ana is typing…"`, `"Ana and Bia are typing…"`, `"3 people are typing…"`), `formatTime(iso): string` (`HH:MM` today, else `DD/MM HH:MM`, local time).
- Screen behaviour (PC parity, `qt_app.py` messenger):
  - List: sorted by `last_message_at` desc then id desc; each row shows avatar, title, type tag (DM/GROUP/SQUAD), unread count badge, online dot for DMs; header buttons NEW MESSAGE and NEW GROUP; pull to refresh; a search field filters by title (like `_filter_conversations`).
  - Conversation: inverted FlatList of `MessageBubble`s (own messages right, green border; others left with sender name in groups), typing line, composer (multiline, 4000 max, SEND disabled when empty and no attachments), `setTyping(true)` at most every 3 s while text is non-empty and `false` on send/clear/leave, `markRead` on open and on new messages while open; header with title and a MEMBERS button opening a list with LEAVE (GROUP/SQUAD) and DELETE (creator/leader/admin, the server decides; show its error).
  - New: NEW MESSAGE lists active users except me → `openDm` → navigate to the chat; NEW GROUP: name field + checkable users → `createGroup`.
- [ ] **Step 1: Write the failing helper tests.**
- [ ] **Step 2: Run** → fail. **Step 3: Implement** the screens. **Step 4: Run** `npm test`, `npm run typecheck` → pass.
- [ ] **Step 5: Commit** `add: v0.2.0 chat screens`.

### Task 5: Attachments and reactions on the phone

**Files:**
- Modify: `android-app/package.json` (add with `npx expo install`: `expo-image-picker`, `expo-document-picker`, `expo-file-system`, `expo-sharing`, `expo-image-manipulator`), `android-app/app.json` (image picker plugin with `"photosPermission": "LSH uses your photos to send pictures in chat."`, `"cameraPermission"` unchanged, `"microphonePermission": false`), `android-app/src/app/chat/[id].tsx`, `android-app/src/ui/MessageBubble.tsx`
- Create: `android-app/src/chat/attachments.ts`
- Test: `__tests__/attachments.test.ts`

**Interfaces:**
- Produces: `pickPhoto(): Promise<Outgoing | null>`, `pickFile(): Promise<Outgoing | null>` where `Outgoing = {file_name, mime_type, data_b64, thumb_b64, size_bytes}` (thumb: images only, resized to fit 280×280, JPEG quality 0.8, base64, like the PC's `_add_pending_attachment`); `checkOutgoing(list: Outgoing[], meta: ChatMeta): string | null` (error text for > `max_attachments` files: "At most 4 files per message." or a file over `max_attachment_bytes`: "Each file must be under 8 MB."); `openAttachment(a: Attachment): Promise<void>` (downloads via `chat.attachment`, writes to the cache directory under its file name, opens the share/open sheet).
- Bubbles show image thumbnails (`data:image/jpeg;base64,…`) or a file chip (name + size); tapping opens it. Long-press a bubble opens a reaction picker with `meta.reactions`; reactions show under the bubble as `emoji count`, own ones highlighted; tapping a reaction toggles it.
- [ ] **Step 1: Write the failing tests** for `checkOutgoing` (limits from meta) and a size formatter `formatSize(bytes)` (`"512 B"`, `"1.5 KB"`, `"8.0 MB"`).
- [ ] **Step 2–4:** fail, implement, `npm test` + `npm run typecheck` pass.
- [ ] **Step 5: Commit** `add: v0.2.0 attachments and reactions`.

### Task 6: Notifications that open the right place

**Files:**
- Modify: `android-app/modules/lsh-link/android/src/main/java/expo/modules/lshlink/LinkConnection.kt` and `LinkService.kt` (`LinkNotifications.message(context, title, body, tag, open)`: notification tag = `tag` (same tag replaces the previous one, so one conversation keeps one notification, id fixed per tag via `tag.hashCode()`), content intent `ACTION_VIEW` with `Uri.parse(open)` and the app's package when `open` starts with `lsh://`, else the launch intent), `LshLinkModule.kt` (new `Function("cancelNotification") { tag: String -> … }`), `android-app/modules/lsh-link/index.ts` + `src/native/link.ts` (`cancelNotification(tag)`), `android-app/src/ui/Banner.tsx` (skip a `notify` whose `tag` is `chat:<openId>`; tapping the banner navigates to `open`'s route), `android-app/src/app/(tabs)/mais.tsx` (NOTIFICATIONS row with unread count)
- Create: `android-app/src/app/notifications.tsx`, `android-app/src/notify/route.ts`
- Test: `__tests__/notifyRoute.test.ts`

**Interfaces:**
- Produces: `routeFor(open: string): string | null` (`"lsh://chat/12"` → `"/chat/12"`, `"lsh://chat"` → `"/chat"`, `"lsh://notifications"` → `"/notifications"`, anything else → `null`). Opening a conversation calls `link.cancelNotification("chat:<id>")`.
- Cold start: `src/app/chat/[id].tsx` without a current session redirects to `/` and remembers the wanted route; `index.tsx` restores the last game as in stage 1 and then goes to the remembered route.
- Notifications screen: list (title, body, time, actor), unread ones marked, MARK ALL READ button, tapping a row marks it read; a MESSAGE or SQUAD row then opens the CHAT tab (the row itself carries no conversation id).
- [ ] **Step 1: Write the failing tests** for `routeFor` and for the Banner skip rule as a pure function `shouldBanner(notify, openId)`.
- [ ] **Step 2–4:** fail, implement, `npm test` + `npm run typecheck` pass; Kotlin compiles in the mirror build (Task 7).
- [ ] **Step 5: Commit** `add: v0.2.0 notifications open chats`.

### Task 7: Build, docs, device checklist

**Files:**
- Modify: `android-app/README.md` (Etapas: 2 → "em teste"; "Versão de teste" link → 0.2.0), `android-app/README-DEV.md` (Stage 2 checklist below; APK name), `android-app/STATUS.md`
- Create: `android-app/teste/LSH-Android-0.2.0.apk` (and `git rm` the 0.1.1 one)

- [ ] **Step 1:** Mirror build per README-DEV with `prebuild --clean` (new native deps), signed with the mirror's existing `debug.keystore` copied back after prebuild so 0.2.0 installs over 0.1.x (verify with `apksigner verify --print-certs` that the SHA-256 matches 0.1.1's `fac61745…033b9c`).
- [ ] **Step 2:** Stage 2 checklist in README-DEV (Result column empty): DM from PC → phone banner in app; same with the app closed → Android notification → tap opens that DM; phone → PC message appears within 2 s; group create from phone, PC sees it; photo from phone shows a thumbnail on the PC and opens; PC file opens on the phone; reactions both ways; typing shown both ways; leave a group on the phone; PC user online dot on the phone and phone user online on the PC; notifications list + MARK ALL READ; Tailscale off then on → the chat catches up with no duplicates.
- [ ] **Step 3:** Commit both repos (`add: v0.2.0 build` / ProjectConsole docs if touched).
