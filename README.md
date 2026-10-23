# LSH DATA BANK

## Run from source

```bash
python app/main.py
```

Install `requirements.txt` first. Production uses PostgreSQL as its only storage backend. Existing local SQLite files are left untouched and are not imported.

## Code layout

- `app/main.py` contains the Tkinter forms, application window, and console commands.
- `app/database.py` contains database connections and record operations; SQLite is retained only for isolated unit tests.
- `app/migrations.py` contains the ordered, versioned database schema upgrades.
- `app/operations.py` contains shared map, mission, territory, and operation-point rules.
- `app/map_view.py` contains the interactive plot map and mission/operation screens.
- `app/postgres_connection.py` contains PostgreSQL settings and connectivity checks.
- `app/setup_wizard.py` collects connection details and stores the password in Windows Credential Manager.
- `tests/` groups regression tests by database, form, and connection behavior.

## Database schema updates

The app tracks applied changes in the `schema_migrations` table and applies pending migrations during startup. Pending upgrades and their version records are applied in one transaction; concurrent clients serialize their migration checks. If an upgrade fails, the transaction is rolled back and startup reports which migration failed. An app build also refuses to open a database whose schema version is newer than it supports, rather than attempting a downgrade or silently changing data.

For a future release, add a new migration function and append it to `MIGRATIONS` in `app/migrations.py` with the next integer version and a unique name. Do not edit or renumber migrations already released: existing databases use the recorded versions to decide what to run. Keep migrations safe to run on real customer data, preserve existing records, and test both a fresh database and an older-schema database. Back up the production database before deploying a release that contains a migration; rollback protects against partial migration writes but does not replace a backup or reverse a migration that has already committed.

Run the regression suite from the project root with:

```powershell
python -m unittest discover -s tests
```

## TTRPG operations map

**The operations/map feature is a work in progress; its rules and interface may change between releases.** Use `OPERATION` to open the map, mission reports, operation controls, squads, and messages. `MESSAGES` opens the same direct/group/squad messenger from the main console. `MAP` is shown in `HELP` only to administrators and opens the separate territory-authoring map. `PREFERENCES` configures startup database connection and remembered login. Only administrators can change plots, mission content, settings, and intervention quantity.

The administrator draws plots over `img\example_map.png`; new plots get sequential number names, and successful conquest renames a plot to its mission title when available. Use the mouse wheel for responsive cursor-centered zoom (including zooming well below the initial fit), drag the map with the left, middle, or right mouse button, mold starter/existing boundaries by dragging vertices, and right-click a boundary to add a vertex. The map uses saved RGB/hex palette colors, with selection highlighted pink; saved colors can be deleted from the palette. Automatic neighbors are inferred from boundaries up to seven image pixels apart; **MANUAL NEIGHBORS** in Admin Map can add or remove explicit adjacency links.

Create one-off missions on plots or add reusable entries to **MISSION BANK**. Each operation selects a random bank mission for an available plot adjacent to LSH territory and system-recons it for the attendees. Mission risk starts at **LOW** (green). At the start of later operations, previously reconned missions roll their relocation chance and advance through **MEDIUM** (yellow) and **HIGH** (red); a relocated mission becomes inactive. Auto recon provides basic mission information; manual recon provides detailed findings and reveals Enemy/Government positions immediately for the current operation. A reconned mission can be completed after the GM rules on it; only a completed mission can be conquered, and extraction is available only after LSH conquers the plot. Conquest and extraction each cost **1 BP** by default.

Each operation randomly places the configured number of temporary Government interventions (default **5**) on plots that are neither LSH nor Enemy territory. Their locations are hidden from players until manual recon; the placements remain fixed for that operation and are selected again when the next operation starts. Administrators can inspect current placements and change the intervention count, point costs, and relocation chances in **POINT SETTINGS**. Neighboring rules constrain recon/conquest to plots adjacent to LSH territory and defense to LSH plots adjacent to Enemy or Government plots; explicit manual links can correct map-boundary inference.

Administrators start an operation by selecting individual players and squads, marking absent squad members, and optionally choosing an operation leader. Non-administrator attendees receive one base point each operation; administrators do not receive player points. The GM can select an NPC in the operations view to spend that NPC's separately managed balance on recon, mission completion, conquest, defense, or extraction. Unused balances carry forward. NPC balances start at zero and are managed in Admin Map. Players can list operation history, request to join, or leave; administrators review join requests. Users with clearance 4+ can create squads; squad creators choose their operations leader. Admin-created squads cannot include the administrator who created them. Direct messages, user-created groups, and squad chats are available from **MESSAGES / SQUADS** or the console's **MESSAGES** command. The messenger uses an MSN-inspired contact sidebar, searchable conversation groups, a contact header, and left/right chat bubbles while retaining the LSH color scheme. Messages are incrementally refreshed and retained for 30 days.

Default costs are 1 point for auto recon, 2 for manual recon, 1 for defense, 1 for conquest, and 1 for extraction. Mission completion is logged without a BP charge. Default relocation chances are 10% at LOW, 35% at MEDIUM, and 75% at HIGH. The GM records action success; successful conquest changes the plot owner to LSH. Only one operation can be active at a time; close it before starting the next. Messages are retained for 30 days. This is not yet a final ruleset; verify game outcomes with the GM.

## Windows builds

The distributable files are generated in `dist\`:

- `LSH.exe` is the portable application.
- `LSH-Setup.exe` installs the application and creates Start Menu and optional desktop shortcuts.
- Setup retains the stable LSH installer identity and previous install directory, so upgrades uninstall/replace the existing installation instead of registering a second app.

Install the Python dependencies and Inno Setup 6, then double-click `build.bat` (or run it from a terminal). It runs the tests, builds `LSH.exe` with PyInstaller, then compiles `LSH-Installer.iss` with Inno Setup 6. The installer bundles the just-built `dist\LSH.exe`; it does not include database passwords or Tailscale. The script checks for Inno Setup in its standard per-user install location or on `PATH`.

To install Python dependencies first:

```powershell
python -m pip install -r requirements.txt
```

## PostgreSQL connection

On first launch, run `DATABASE CONNECT` to open the setup dialog. The host, port, database, username, and TLS mode are prefilled with the shared server defaults. The supplied `root.crt` is bundled with the app and copied into per-user app data; PostgreSQL uses the CA bundled with the running app to avoid stale or inaccessible saved paths. If this Windows account already has the database password in Credential Manager, the wizard retrieves it locally; otherwise enter it once and choose **CONNECT & SAVE**. The wizard tests TCP reachability, TLS/database access, and schema creation permission before saving. Non-secret settings are stored in app data and the password in Windows Credential Manager. `PREFERENCES` can enable automatic database connection at startup and remembered operator login; remembered passwords are stored in Windows Credential Manager, never in the preferences file or either executable.

On PowerShell, set the variables for the current process before starting the app:

```powershell
$env:LSH_DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DATABASE"
$env:LSH_DATABASE_SSLMODE = "verify-full"
python app/main.py
```

If the provider gives you a CA bundle, set `$env:LSH_DATABASE_SSLROOTCERT` to its path before starting the app.

Alternatively, set `LSH_DATABASE_URL` before launch. Optional TLS overrides are `LSH_DATABASE_SSLMODE` (default `verify-full`) and `LSH_DATABASE_SSLROOTCERT` (CA bundle path).

While PostgreSQL is unreachable, the console still opens and displays `NO CONTACT`. Only `DATABASE STATUS`, `DATABASE CONNECT`, and `EXIT` are available; the app does not fall back to SQLite. `DATABASE CONNECT` retries saved settings or opens setup if none are configured. Its network checks distinguish DNS/Tailscale, port/firewall, TLS, login, and PostgreSQL schema-permission failures. Once connected, the app initializes the shared schema as needed and reports database size in the `STORAGE` card. Its percentage is relative to a 1 GiB reference, not a PostgreSQL quota.

The installer includes the Python runtime, PostgreSQL driver, Windows Credential Manager integration, and places a copy of `root.crt` in the current Windows user's LSH data folder. PostgreSQL TLS verification uses the bundled CA from the running app. The installer does not add a certificate authority to the Windows-wide trust store, install/enroll Tailscale, or change Windows Firewall/PostgreSQL server settings. Each client must have Tailscale installed, signed into the authorized tailnet, and approved. The database host administrator must keep PostgreSQL running, permit the client in `pg_hba.conf`/its firewall on TCP 5432, and grant the app role permission to create objects in the target schema. With `verify-full`, connect using the certificate DNS name `cloudhost.tail138cf8.ts.net`, not its `100.x` Tailscale IP.

### Set up a PostgreSQL VM

These steps target a Windows VM and a Windows computer running the app. A Linux VM can also host PostgreSQL, but its firewall and service configuration steps differ.

1. Give the VM a stable private IP address or DNS name, then install a currently supported PostgreSQL release using the official Windows installer. Select **PostgreSQL Server**, **Command Line Tools**, and **pgAdmin 4** if you want its graphical administration tool. Keep port `5432` unless it conflicts with another service. Set a strong, unique password for the `postgres` administrator and store it in a password manager.
2. **Stack Builder is optional**; it installs add-ons and is not needed to run PostgreSQL or connect this app. Skip it for a basic installation. Install PostGIS only for geospatial features, or ODBC/JDBC drivers only when other software specifically requires them. This Python app does not need a Stack Builder driver.
3. In pgAdmin, connect as `postgres`, open Query Tool, and create an app login and database. Replace the sample password with a unique one:

   ```sql
   CREATE ROLE lsh_app LOGIN PASSWORD 'replace-with-a-unique-password';
   CREATE DATABASE lsh_data_bank OWNER lsh_app;
   ```

   Do not use the `postgres` administrator login in the app; `lsh_app` should not be a PostgreSQL superuser.
4. Configure PostgreSQL to listen only on localhost and the VM's private network interface. In `pg_hba.conf`, allow only the app computer's fixed private IP (a `/32` address) to connect to `lsh_data_bank` as `lsh_app`, using `hostssl` and `scram-sha-256`. Enable TLS on the server with a certificate whose DNS name matches the host name the app will use. Restart the PostgreSQL service after changing server configuration.
5. In the VM firewall and any cloud/network firewall, allow inbound TCP `5432` **only from the app computer's fixed IP**. Do not expose PostgreSQL to the whole internet (`0.0.0.0/0`). Make sure the app computer trusts the certificate's issuing CA; obtain any private CA certificate through a trusted channel.

### Configure the app

Install dependencies once from the project directory:

```powershell
python -m pip install -r requirements.txt
```

For environment-based configuration, set the variables in the same PowerShell window that launches the app. Use the VM DNS name in the URL so it matches the TLS certificate, and URL-encode special characters in the username or password:

```powershell
$env:LSH_DATABASE_URL = "postgresql://lsh_app:URL_ENCODED_PASSWORD@postgres-vm.example.local:5432/lsh_data_bank"
$env:LSH_DATABASE_SSLMODE = "verify-full"
# Only if the server certificate uses a private CA:
$env:LSH_DATABASE_SSLROOTCERT = "C:\certs\postgres-ca.crt"
python app/main.py
```

Omit the `SSLROOTCERT` line if the certificate chains to a CA trusted by Windows. In the app, run `DATABASE STATUS`, then `DATABASE CONNECT`; success reports the database, role, and PostgreSQL version. The URL and password are not displayed. These environment variables last only for that PowerShell window. Do not commit real credentials to the repository.

Existing `lsh_databank.sqlite3` files are intentionally preserved and not migrated. A new PostgreSQL database prompts for the initial administrator. Tailscale must be installed and authorized separately on clients when the server is private behind a tailnet.

## Document creation

- `ADD` opens a selector with built-in document forms and custom templates.
- Built-in forms prefill the editable body from entered fields; `REFRESH BODY` rebuilds it from the current values.
- Custom templates use the same editable, refreshable body behavior with their `{key}` placeholders. `{timestamp}` inserts the current date and time.
- Built-in and custom-template add forms include an editable timestamp. `EDIT <id>` can also change a document's timestamp. Timestamps accept `DD/MM/YYYY HH:MM AM/PM` and are stored in ISO format; the current time is prefilled.

## Custom templates

- `TEMPLATE LIST`
- `TEMPLATE CREATE` or `TEMPLATE ADD`
- `TEMPLATE EDIT <name>`
- `TEMPLATE DELETE <name>`
- `TEMPLATE ALLFIELDSTEST` prepares a template covering every custom field type, every supported indentation width, and both selected/empty choice defaults; run `ADD TEMPLATE ALLFIELDSTEST` to exercise it.
- `TEMPLATE ADD` without a name opens the same builder as `TEMPLATE CREATE`.

## Document trash

- `DELETE <id>` moves an administrator-deleted document to trash.
- `TRASH` lists recoverable documents and `RESTORE <id>` restores one.
- Deleted documents and their related records are permanently removed after 15 days.

## Operator roles

- `AGENT` is the standard role. `ADMIN` and `MOON` have administrator permissions.
- All roles are stored on user accounts and included in user-creation and activity audit records.
- Administrators can create any account; users with clearance level 4 or higher can create `AGENT` accounts up to their own clearance.
- `USERS` (or `USER LIST`) lists accounts; `USERS ADD`, `USERS EDIT <id>`, and `USERS DELETE <id>` create, edit, or disable accounts. `USER` is an alias for `USERS`.
- Account management is available to administrators and users with clearance level 4 or higher, limited to non-administrator accounts at or below the actor's clearance. Disabling an account blocks future logins and retains its documents and audit history.

## Listing Documents

- `LIST < /all`> list acessible or all documents in bank.

## Reading Documents

- `OPEN <id/title>` Open document for reading.
- `READ <id/title>` Open document for reading.


The template builder is not restricted to the built-in document categories. Template names are checked only against other saved templates; built-in types like `PERSONNEL` are not treated as template-name conflicts. When creating a new template, no existing template is assumed. Existing templates are stored in the existing SQLite database and are preserved.

Field specification: one field per line:

`key | Label | text | required`

Supported types: `text` (single-line), `multiline` (large text editor), `number`, `document_number`, `choice:Option A,Option B`. Text and large-text fields can opt into 2-, 4-, or 8-space indentation in generated bodies. Choice defaults can be selected from the configured options or left empty. Add `default=value` in the final section to set a default. Use `{key}` placeholders in the document body pattern; `body` itself is reserved for the full body pattern and is not a template field.

Use the Up and Down arrow keys in the command field to browse recent commands. `LOGIN` commands are excluded from history.

`document_number` is a positive number scoped to its template. It must be unique within that template, appears after the template name in document lists, and opens with `OPEN <template name>:<number>` (for example, `OPEN Case File:42`). `LIST <template name>` filters accessible documents for that template.

Long document lines wrap when opened to keep prose and comments within the console reading width.

The `MOON` role remains stored and fully audited. In audit-log output for other roles, MOON actor identities are classified and role labels in details are redacted.

## Notes

- This version removes the native Windows thick-frame resize border and uses the custom LSH resize grip instead, as a different approach to the persistent bright line. The custom grip is at the bottom-right corner.
- Form action buttons are given reserved space away from the resize grip.
- Python syntax and archive integrity were checked, but the Windows GUI could not be tested in this environment.
- The SQLite database is stored in the user's application data directory and is not intentionally reset by this update.
