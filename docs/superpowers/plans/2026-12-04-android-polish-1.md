# Android polish 1 (GM feedback 2026-12-04) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The GM's three requests after testing 0.4.0: (1) a chat left open doesn't count as read when nobody is looking, so the message still notifies; (2) saved accounts per game, Google-style: tap a person to sign in, several accounts per game; (3) icons in the arsenal style instead of text-only tabs, and the arsenal item icons on the phone.

**Architecture:** (1) `OperationService.message_poll` gets a `mark_read` switch; the PC messenger passes "is the window active" and marks the open chat read when the window becomes active again; the phone service's `GET chat/c/{cid}/messages` takes `?mark=0`; the phone fetches with it while the app isn't active and marks read when it comes back. (2) The phone keeps a list of signed-in accounts per game (each with its own session token, never a password) in secure storage, and the login screen becomes an account picker. (3) A pure `app/arsenal_icons.py` holds the icon-choice rule (moved from `qt_icons.py`); a render script draws the PC's arsenal icons and five new tab glyphs in the same style to PNGs that the phone ships; the arsenal offer carries each item's `icon` key.

**Tech Stack:** as stage 4. No new native dependencies (PNG assets + `Image` tint).

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.2 sessions, 5.4 "same icons where they exist in qt_icons.py", 5.5 notifications).

## Global Constraints

- Everything in the stage 2–4 plans' Global Constraints holds (local commits, no co-author, no push of ProjectConsole; dev only; SQLite tests with `import _sandbox`; PG cluster on port 54329 for watcher/SQL changes; dual imports; PC wording; phone computes no game rule).
- Commits: `add: v11.0.20-dev <what>` / `fix: …` (ProjectConsole), `add: v0.4.1 <what>` (android-app). App version `0.4.1`, `versionCode 6`. API level stays 4 (new params/fields are optional; older phones and services keep working).
- No password is ever stored on the phone: saved accounts keep session tokens only (spec 5.2: the token lives in secure storage).
- PC behaviour only changes in the one place asked: the messenger doesn't mark the open chat read while the LSH window isn't the active window.

## Review Focus

1. A chat open on a locked/backgrounded phone, or in an unfocused PC window: a new message stays unread, notifies (Android notification / PC toast + taskbar flash), and becomes read when the person comes back to that chat. Tests: Task 1, P2.
2. Two accounts on one phone in one game: switching never mixes their chats, sheets or background notifications; a revoked token removes only that account from the picker. Tests: Task 3.
3. A token the server no longer accepts (revoked from PHONES...): tapping that account shows the sign-in form for that username, not an endless spinner. Test: Task 3.
4. Icons render for every item (unknown icon key → the PC's fallback "kit"), and the tab icons follow the active/inactive colours. Tests: Task 4.

---

### Task 1: Read only when seen (PC)

**Files:** `app/operations.py` (`message_poll(..., mark_read=True)`), `app/qt_app.py` (`_poll_messages` passes `mark_read=self.isActiveWindow()`; on window activation (`changeEvent` ActivationChange, or the existing focus hook) with the messenger page and a conversation open, call `mark_conversation_read` and refresh the badge), `app/mobile/chat.py` (`GET chat/c/{cid}/messages?mark=0` skips `mark_conversation_read`), tests (`tests/test_mobile_chat_1200.py` + a logic test for `message_poll(mark_read=False)` leaving the read state; a Qt test if the messenger has offscreen tests — grep tests for `_poll_messages`).
- [ ] Commit `fix: v11.0.20-dev messages read only when seen`.

### Task 2: Read only when seen (phone)

**Files:** `src/api/chat.ts` (`messages(cid, after, {mark})`), `src/store/chat.ts` (while `AppState` isn't `active`, fetch with `mark: false` and skip `markRead`/`cancelNotification`; when it becomes active with a chat open: `loadNewer` + `markRead` + `cancelNotification`), `src/app/chat/[id].tsx` (only call markRead when active), tests.
- [ ] Commit `fix: v0.4.1 chat read only when seen`.

### Task 3: Saved accounts (phone)

**Files:** `src/store/accounts.ts` (new: per game a list of `{userId, username, displayName, token, lastUsed}` in SecureStore under one key per game; migrate the stage-1 single `token_<game>` key into it), `src/store/session.ts` (signIn adds/updates the account; `restore(game, userId?)` uses that account's token; SWITCH ACCOUNT ends the current session without deleting its token; FORGET deletes the token and tells the server; a 401 on restore removes that account only and returns "needs password" with its username), `src/app/login.tsx` (account picker: avatar initials + display name + username, tap to continue; ADD ANOTHER ACCOUNT shows the password form; long-press → FORGET with confirm), `src/app/index.tsx` (a game with one saved account restores it as today; with several, opens the picker), `src/app/(tabs)/mais.tsx` (SWITCH ACCOUNT and SIGN OUT (forget this account) rows), background notifications follow the active account (`link.setBackgroundEnabled` with the new token, as `activate` does), tests (store: add/update/remove/migrate; Review Focus 2 and 3).
- [ ] Commit `add: v0.4.1 saved accounts`.

### Task 4: Icons

**Files (PC):** `app/arsenal_icons.py` (new, pure: `ICON_CHOICES`, `ICON_KEYS`, `auto_icon`, `icon_for` moved from `qt_icons.py`, which re-exports them), `OperationService._arsenal_offer_for` adds `icon` = `icon_for(item)` to each offer item and cart row, `LSH.spec` hiddenimport, tests (icon_for unchanged for the starter catalog names; offer items carry `icon`).
**Files (phone):** `tools/render_icons.py` (run with the PC's Python: imports `qt_icons` from `../ProjectConsole/app`, renders each arsenal icon as a white line drawing on transparent at 96×96 into `assets/icons/arsenal/<key>.png`, and five tab glyphs drawn in the same line style (chat bubble, ficha card, map pin on a grid, battle crosshair/crossed blades, mais dots) into `assets/icons/tabs/<name>.png`, white on transparent so the phone tints them), the generated PNGs, `src/ui/ItemIcon.tsx` (tinted rounded tile like `arsenal_icon`: category colour from the PC's `ARSENAL_CATEGORY_COLORS` copied as constants, `inactive` grey, white glyph), used in the arsenal list and cart, the INVENTÁRIO rows (icon from the row's arsenal item when present, else "kit") and STORAGE; `src/app/(tabs)/_layout.tsx` tab icons (`tabBarIcon` with `tintColor` green active / muted inactive, labels stay), tests (icon key → asset map, fallback kit).
- [ ] Commit PC `add: v11.0.20-dev arsenal icon keys for phones`; phone `add: v0.4.1 icons`.

### Task 5: Build 0.4.1 and docs

Mirror build (no new native deps → no prebuild; patch versionCode 6 / versionName 0.4.1 with sed), verify cert `fac61745…033b9c` and badging; `teste/LSH-Android-0.4.1.apk` (`git rm` 0.4.0); README-DEV checklist "Polish 1" (lock the phone with a chat open → notification; switch accounts; icons); STATUS (polish 1 row, the fixed read bug). Commit `add: v0.4.1 build`.
