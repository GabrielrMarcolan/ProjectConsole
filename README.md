# LSH DATA BANK — Local-first update (Build 8.16.0)

This update preserves the existing LSH terminal interface and local SQLite databank.

## Fix in Build 8.9.0 — Modal login/input freeze
- Modal dialogs now explicitly release their Tk grab before closing.
- Closing a modal with its custom title-bar X uses the same safe cleanup path as the Cancel button.
- After the login form closes, the main window and command input regain focus whether login succeeds, is cancelled, or credentials are invalid.
- The main command input is restored to the normal state if a stale modal left it disabled while no typewriter playback is running.
- Validation popups restore the parent form's grab and focus when dismissed.

## Run
1. Extract the ZIP into a new folder.
2. Run `python app/main.py`, or rebuild the executable with `pyinstaller --clean --noconfirm LSH.spec`.
3. The database remains in `%LOCALAPPDATA%\LSHDataBank\lsh_databank.sqlite3` on Windows, so using a new source folder should preserve your account and records.

## Existing features
- Local SQLite storage and import of existing `app/lore/*.txt` files without deleting originals.
- Login, clearance checks, operator identity panel, themed forms, custom title bars and custom scrollbars.
- Commands include `HELP`, `LOGIN`, `LOGOUT`, `WHOAMI`, `STATUS`, `LIST`, `SEARCH`, `READ`, `ADD`, `EDIT`, `DELETE`, `HISTORY`, `USERS`, `USER ADD`, `CLEAR`, and `EXIT`.
- Divisions: `CONQUISTA`, `PESQUISA`, `RECONHECIMENTO`.
- Clearance levels are independent from rank.

## Limitation
This is still a local-first application. For multiple remote users, put an authenticated API/server in front of a shared database rather than sharing the SQLite file directly.


## v8.10 window management fixes

- The main application now remains a normally managed Windows top-level window; only its native caption is removed, while the LSH title bar remains custom. This avoids relying on `overrideredirect` for the main window's taskbar/Alt+Tab presence.
- Native Windows thick-frame resizing is enabled for the main window instead of the custom bottom-right drag calculation. This prevents the height from jumping to content-requested dimensions and allows normal edge/corner resizing.
- Resizable auxiliary dialogs keep the custom resize grip, but use the configured minimum size rather than the changing requested content size as their drag limits.

Extract this version to a new folder before testing. Your user database remains in the separate per-user application-data directory. Rebuild the executable with `pyinstaller --clean --noconfirm LSH.spec` if using the packaged EXE.

## v8.11 window movement and post-login focus fixes

- On Windows, dragging the main custom title bar now delegates the move to the native window manager instead of updating Tk geometry on every mouse-move event. This should prevent the repaint trails/flicker seen while moving the window.
- After the login modal closes, the app now releases any stale child-window grab, reactivates the main window, and focuses the command entry. A couple of short delayed retries allow Windows to finish the modal focus transition, preventing the command bar from seeming unclickable until Alt+Tab.
- Custom geometry-based dragging remains for auxiliary dialogs; only the main Windows window uses native drag handling.

Test on Windows by dragging the main title bar continuously, then log in and immediately click/type into the command bar without Alt+Tab. If using the EXE, rebuild with `pyinstaller --clean --noconfirm LSH.spec`.


## v8.12 Windows window ownership and dragging fixes

- Windows windows remain genuine native top-level windows; custom LSH chrome no longer uses `overrideredirect` on Windows.
- The custom title bar sends drag messages to the actual root HWND, avoiding moving the client content instead of the window.
- Dialogs use captionless native frames with owner/tool-window styles, so they stay above the parent and do not create extra taskbar entries.
- Modal dialogs are raised, focused, and grabbed only after their widgets are constructed and the window is ready.
- Resizable dialogs use native Windows resizing; non-Windows behavior retains the custom dialog frame.


## v8.13 updates

- Removed the bright Windows DWM border color on captionless windows by matching it to the LSH background where supported.
- User accounts now separate **Command rank** (AGENT, SPECIAL AGENT, COMMANDER, SPECIALIST, LIEUTENANT, CAPTAIN) from **Credit score / grade** (RECRUTA through SUPERINTENDENTE). Existing user databases are migrated in place; no user data is deleted.
- Regular authenticated users can create documents. The create form fixes the document clearance to the user's own clearance, and the database rejects attempts to create a document at any different level.
- Non-admin document creation is scoped to the user's division (or GENERAL); personnel records require an assigned division.


## v8.14 updates

- More aggressively removes the native caption, border, and dialog-frame styles so the leftover white Windows title strip does not remain above the custom LSH title bar. Native thick-frame resizing is retained.
- Command-rank names are now Portuguese: AGENTE, AGENTE ESPECIAL, COMANDANTE, ESPECIALISTA, TENENTE, CAPITÃO. Existing accounts are migrated from previous English rank labels in place. Credit grade remains a separate field using RECRUTA through SUPERINTENDENTE.
- Document creation now allows clearance levels from L1 up to the authenticated user's own level. The form only offers those levels, and the database rejects attempts to exceed the creator's clearance.

Run `python app/main.py` to test, or rebuild the executable with `pyinstaller --clean --noconfirm LSH.spec`. Existing user data remains in `%LOCALAPPDATA%\LSHDataBank\lsh_databank.sqlite3`.


## v8.16 native caption/edge fix

- Resolves the actual Win32 top-level HWND with `FindWindowW` using the Tk window title before applying style changes, instead of relying primarily on Tk's client HWND.
- Removes the native window-edge extended styles that can leave a bright strip around the custom LSH title bar.
- Retains the normal taskbar/Alt+Tab lifecycle and native resizing styles.

Test by running `python app/main.py` from this source folder. The native frame is Windows-specific, so visually confirm on the target Windows machine.
