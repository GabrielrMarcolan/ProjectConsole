# LSH DATA BANK — Local-first update (Build 8.4.0)

This update keeps the existing Tkinter terminal interface and adds a local SQLite-backed databank.

## First launch
1. Run `python app/main.py` from the project root, or build the executable with `pyinstaller --clean --noconfirm LSH.spec`.
2. The first launch asks you to create the initial administrator. Use a password of at least 10 characters.
3. The app imports existing `app/lore/*.txt` archives into SQLite without deleting or modifying those original files.
4. Sign in with `LOGIN` from the terminal. The archive header now displays the active operator, rank, division, role, and clearance badge; it returns to a locked state after `LOGOUT`.

## Interface update (Build 8.4.0)
- Every secondary window now applies the same `icon.ico` as the main application, including login, setup, confirmations, notices, and multiline editors.
- Password fields include a **SHOW PASSWORD** checkbox so the user can visually verify the entry before confirming.
- Login, first-run administrator setup, document creation, document editing, user creation, validation messages, and delete confirmation now use themed LSH terminal windows.
- `ADD <TYPE>` opens one consolidated form per record instead of a chain of separate prompts. Type-specific metadata and the full document body are entered and saved together.

## Commands
- `HELP` — command list
- `LOGIN` / `LOGOUT` — open or lock the session
- `WHOAMI` — current account, rank, division and clearance
- `STATUS` — local database status and path
- `LIST [GENERAL|PERSONNEL|EXPERIMENT|MISSION|REPORT]` — list accessible records
- `SEARCH <text>` — search accessible titles and document bodies
- `READ <ID|title|filename>` — display an archive
- `ADD <TYPE>` — create a document (administrator)
- `EDIT <ID>` — edit a document (administrator); prior content is retained in history
- `DELETE <ID>` — soft-delete a document (administrator); asks for confirmation
- `HISTORY <ID>` — show prior document versions (administrator)
- `USERS` — list accounts (administrator)
- `USER ADD` — create an account (administrator)
- `CLEAR` / `EXIT`

Types: `GENERAL`, `PERSONNEL`, `EXPERIMENT`, `MISSION`, `REPORT`.

## Divisions, ranks, clearance and requisition credits
- Divisions: `CONQUISTA`, `PESQUISA`, `RECONHECIMENTO`.
- Rank hierarchy: `RECRUTA`, `AGENTE`, `AGENTE ESPECIAL`, `AGENTE CHEFE`, `ESPECIALISTA`, `SUPERINTENDENTE`.
- Clearance is stored independently from rank: levels 1–5 are `STANDARD`, `RESTRICTED`, `CONFIDENTIAL`, `CLASSIFIED`, `TOP SECRET`.
- Personnel requisition credits and merit score have separate database fields; credits are not automatically inferred from rank.
- The command structure agreed for the organization is 1 Captain (`SUPERINTENDENTE`) per division, 3 Lieutenants (`ESPECIALISTA`) per Captain, and 5 Commanders (`AGENTE CHEFE`) per Lieutenant. The initial interface stores rank and division; command-chain assignment and automatic quota enforcement are not yet exposed as commands.

## Database location
The writable database is stored outside PyInstaller's temporary extraction directory:
- Windows: `%LOCALAPPDATA%\LSHDataBank\lsh_databank.sqlite3`
- Linux/macOS: `$XDG_DATA_HOME/LSHDataBank/lsh_databank.sqlite3`, or `~/.local/share/LSHDataBank/lsh_databank.sqlite3`

## Important limitations
This is a **local-first** version. It is not yet a remote multi-user service. Do not put the live SQLite database in OneDrive/Dropbox/a cloud-synced folder and have multiple computers open it. For friends to connect safely, the next stage should put an authenticated API/server in front of a PostgreSQL database.

Application-level clearance checks are implemented, but a person who can directly access and modify the local database file can bypass them. Protect the Windows account and database file. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes, not plaintext.

## Packaging
The project uses the Python standard library for database/authentication. Existing `requirements.txt` is retained. From the project root:
```bash
pyinstaller --clean --noconfirm LSH.spec
```
