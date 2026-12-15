# Android Stage 7d (phone auto-update, last bug batch, first stable release) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- One more batch of table-visible bugs from `android-app/STATUS.md`.
- The phone app updates itself from the LSH-Android GitHub releases: it downloads inside the app and the system install prompt opens.
- The first stable release of both apps, so every published release reaches the players by itself.

GM ask 2026-12-15: "continue fixing bugs and when u feel like its good enough make a stable commit and push, dont forget the auto updater on both apps, so every stable build commited makes the apps update for the players automatically".

**Versions:**
- PC **11.1.0** stable: the first stable with phones. The live game is on 11.0.20; there is no migration (the live schema 46 equals stable MIGRATIONS; D&D's 47/48 stay in DEV_MIGRATIONS).
- Phone **0.12.0**, versionCode 14, API 11 (the service API is unchanged).
- After the release, the tree goes back to dev as `11.1.0-dev`.

**How the updates reach the players:**
- **PC:** every published LSH already checks `ProjectConsole` releases/latest when it opens and installs a newer version itself, after a Yes/No. A stable release is `gh release create vX.Y.Z --latest` with the setup and the exe (publish-dist.bat + publish-release.bat).
- **Phone (new):** on start and when coming back to the foreground (at most once every 6 h), the app reads `LSH-Android` releases/latest. If there is a newer `LSH-Android-X.Y.Z.apk`, it shows "UPDATE AVAILABLE X.Y.Z" with UPDATE. UPDATE downloads the APK in the app and hands it to Android's installer (PackageInstaller session). Android always asks the player to confirm an install. The first time, it asks to allow "install unknown apps" for LSH, so the app opens that setting.
  - A stable phone release is `gh release create vX.Y.Z --latest` on LSH-Android with `LSH-Android-X.Y.Z.apk`, through a new `android-app/tools/publish-release.bat`, the PC's routine.
  - Test builds stay prereleases (`--prerelease`): no update check sees them.
  - Players install 0.12.0 once by hand, from the README link or the QR; later versions update themselves.

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5, 7, 8 "Releasing stages").

## Global Constraints

- **7c's Global Constraints hold:**
  - NO co-author lines; commits are `add:` / `fix:` (`add: v11.1.0 ...`, `add: v0.12.0 ...`).
  - Tests never touch:
    - the live DB (localhost:5432, cloudhost.tail138cf8.ts.net);
    - `%LOCALAPPDATA%\LSHDataBank(-dev)`;
    - ports 5440/5450/5460/5470 or PG 5432;
    - Credential Manager;
    - real Discord or the real GitHub API (fake fetch).
  - PC tests go through `tests/_sandbox.py`.
  - Never iterate DB rows. PC wording. The phone computes no game rule.
- **The phone updater:**
  - It downloads only a GitHub release asset named `LSH-Android-X.Y.Z.apk` from `https://github.com/GabrielrMarcolan/LSH-Android/releases/download/...` (or the `objects.githubusercontent.com` redirect).
  - It installs only through PackageInstaller; Android refuses a different signing certificate by itself.
  - It never installs silently.
  - Any failure shows a message, and the old app keeps working.
- **No prebuild:** the permission goes in `modules/lsh-link/android/src/main/AndroidManifest.xml` (merged at build).
- **Releases are made by the controller after the final review:**
  - Before the release, a fresh `pg_dump` of the live DB goes to `Desktop\lsh\backups` (read-only; no schema change is expected).
  - The stable PC build is made in a scratchpad copy of the tree, never by flipping the shared tree's channel.

## Review Focus

1. **The update check on a phone with no internet, a GitHub rate limit, or a release with no APK asset:** no prompt, no error toast, the app works.
2. **UPDATE when "install unknown apps" is off:** the app opens that setting for LSH and says why. Coming back and pressing UPDATE again works.
3. **A download that fails halfway, or a cancelled install:** a message, the old app keeps working, and UPDATE can be pressed again.
4. **Older version numbers:** `0.12.0` vs `0.9.0` compares numerically (`isNewer` already); prereleases are never offered (releases/latest).
5. **The stable PC LSH (11.1.0) against the live DB:** it starts with no migration and the phone service works on stable port 5460. Proven by the full suite plus the stable build's smoke start in the scratchpad copy (`--version`).

---

### Task 1: Phone auto-updater and phone bug batch (android-app)

**Files:**
- `modules/lsh-link/android/src/main/AndroidManifest.xml` (`<uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES"/>`);
- `modules/lsh-link/android/src/main/java/expo/modules/lshlink/LshLinkModule.kt` (+ a new `ApkUpdater.kt`);
- `modules/lsh-link/index.ts`, `src/native/link.ts`, the jest mock;
- `src/update/check.ts`, `src/update/UpdatePrompt.tsx` (mounted in the root layout), `src/app/(tabs)/mais.tsx`;
- the bug files below;
- versions: `package.json`, `app.json`, `src/api/client.ts` (APP 0.12.0; API stays 11), versionCode 14.

**Native (Kotlin):**
- `canInstallPackages(): Boolean` (`packageManager.canRequestPackageInstalls()`).
- `openInstallSettings()` (`Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES` with `package:<our package>`, NEW_TASK).
- `AsyncFunction("installApk") { url: String -> ... }`:
  - downloads with HttpURLConnection, following redirects, on a background thread, to `cacheDir/update.apk`;
  - refuses a host other than `github.com` / `objects.githubusercontent.com` / `release-assets.githubusercontent.com`, and a body over 300 MB;
  - opens a `PackageInstaller.Session`, writes the file, and commits with a PendingIntent to a receiver that starts the confirmation intent (`STATUS_PENDING_USER_ACTION` → `EXTRA_INTENT`);
  - resolves `"started"` or rejects with a short reason;
  - emits progress events (`updateProgress` with a 0–100 percent) through the module's existing event mechanism.

**TS:**
- `useUpdate` keeps `available`, `checkedAt`, `downloading`, `progress`, `error`.
- `checkForUpdate(force=false)` runs on start and on the AppState `active` change, unless checked in the last 6 h (MAIS CHECK FOR UPDATES forces it).
- `UpdatePrompt` shows "UPDATE AVAILABLE X.Y.Z" with UPDATE / LATER. LATER hides it until the next start.
  - UPDATE when installs are not allowed: "Allow LSH to install updates, then press UPDATE again." and `openInstallSettings()`.
  - Otherwise it shows the progress, then the system prompt opens.
  - A failure shows "The update could not be downloaded. Try again later." and UPDATE stays.
- MAIS's CHECK FOR UPDATES uses the same flow instead of opening the browser.

**Bug batch:**
1. A ficha newly linked to the player shows up in the storage and donate pickers on a `sheets` frame (no reopen).
2. Documents: "Created at" shown as local date and time (the existing formatter).
3. The audit log's empty text is the PC's "No audit records found.".
4. The suggested price line carries the PC's "(permanent)" wording where the PC shows it.
5. LINK DISCORD: coming back to the tab while a code is shown restarts the check (until linked or the code's 10 minutes are over).
6. The NPC attack screen shows the ATTACK label once; remove the unused paint flag and the unused `single` label.
7. A background read asked for during another read is queued, at most one, and runs after it when the version differs.

- [ ] Tests (jest):
  - the check skips within 6 h and runs on force;
  - releases/latest with no APK asset → nothing;
  - a fetch failure → nothing;
  - UPDATE when not allowed opens the settings and sets the text;
  - a failed install sets the error and keeps `available`;
  - LATER hides the prompt;
  - each of the 7 bug fixes.
  - Plus `npx tsc --noEmit`.
  - Kotlin compiles in the controller's release build.
- [ ] Commit `add: v0.12.0 auto-update and bug fixes`.

### Task 2: PC bug batch, phone release script, version 11.1.0 (ProjectConsole + android-app/tools)

**Files:**
- `app/qt_phones.py`: the firewall check runs on the dialog's worker, never in the constructor, and the note appears when the answer comes;
- `app/qt_app.py`: `_operation_started` uses `webhook_status()` from the worker result; "BRIEFING POST FAILED: <reason>" never says "unknown error" (with no reason it says "BRIEFING POST FAILED");
- the test tidy-ups:
  - restore `OperationService.require_mission` in `OperationErrorTests`;
  - use a raw string for the `"\p"` path;
  - split the long `qt_targeting` import and drop the unused `MAX_*` names;
  - fix the `server.py` import order;
- the version: `build.bat` `BUILD_VERSION=11.1.0`, `LSH-Installer.iss` `AppVersion "11.1.0"`, `app/qt_main.py` `BUILD = "11.1.0"`, `check_version.py` if it pins it (the channel stays dev in the shared tree);
- new `android-app/tools/publish-release.bat`:
  - the PC script's shape, for `GabrielrMarcolan/LSH-Android`;
  - it reads the version from `app.json`;
  - the asset is `teste/LSH-Android-X.Y.Z.apk` uploaded as `LSH-Android-X.Y.Z.apk`;
  - it uses `release-notes.txt` if present;
  - `--latest`, plus an `LSH_RELEASE_DRY_RUN` mode;
  - it refuses when the APK is missing or the tag exists.
- `android-app/README-DEV.md`: a "Releasing" section (stable = `tools\publish-release.bat`, test = `--prerelease`).

- [ ] Tests:
  - the PC tests touched pass;
  - `check_version.py` passes;
  - `LSH_RELEASE_DRY_RUN=1 tools\publish-release.bat` prints the planned `gh` command for 0.12.0 and creates nothing.
- [ ] Commit `fix: v11.1.0 phones dialog and briefing text` (ProjectConsole) and `add: v0.12.0 release script` (android-app).

### Task 3 (controller): final review, release

- Final review (Opus) over both tasks, plus one fix wave.
- **Phone:**
  - Full PC suite once. jest and tsc.
  - The APK 0.12.0 build: mirror, gradle, check the cert and the version. It goes in `teste/LSH-Android-0.12.0.apk` and 0.11.0 is removed with `git rm`.
- **PC stable build:**
  - Make a scratchpad copy of ProjectConsole and discord-bot, then flip its 3 channel lines to stable with a byte-level replace.
  - Run `build.bat`, which runs the suite and the installer.
  - Then `publish-dist.bat` from the real tree with the built files copied into `dist-dev`. The `dist-dev` / `dist-published` steps follow [[dist-folders]].
- **Live DB backup:** a `pg_dump` of the live DB to `Desktop\lsh\backups\lsh-before-11.1.0-<date>.dump` (read-only).
- **Docs:** STATUS, README (PT: how to install the first time, then automatic updates) and the rulings.
- **Commit and push both repos.**
- **Releases (players read the text: short Portuguese, no dev info):**
  - `gh release create v11.1.0 --latest` on ProjectConsole;
  - `gh release create v0.12.0 --latest` on LSH-Android.
- **Back to dev:** `BUILD_VERSION=11.1.0-dev` (or the project's dev suffix convention). Restart the dev phone service.
