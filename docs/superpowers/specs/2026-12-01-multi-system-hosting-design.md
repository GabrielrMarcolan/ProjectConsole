# LSH: self-hosting, database picker and multiple game systems (Motus Ultimatum + D&D 5e)

Status: design, awaiting approval · 2026-12-01 · dev build only

## 1. Intent

LSH today is built for one table: the GM's PC hosts a PostgreSQL database
over Tailscale, and every rule in the app is the GM's own TTRPG system.
The goal is to turn LSH into **software any group can download and host
themselves**. There is no central server. Each GM creates a database on
their own PC and chooses how players reach it: this PC only, LAN / same
Wi-Fi, or a VPN of their choice (Tailscale, Radmin, ZeroTier, anything
that gives an IP).

Each database runs one **game system**. The GM's existing system is named
**Motus Ultimatum** and keeps working exactly as it does now. **D&D 5e
(2014 rules)** is the second system, adapted to what LSH does rather than
copied page by page. More systems come later, so a system must plug in
cleanly.

At login the user picks a database: saved ones, ones found on the LAN, or
**CREATE DATABASE** if there are none. Once they're in, they see that
database's system and the data saved in it.

## 2. Goals, non-goals, anti-goals

**Goals**
- Login database picker with saved entries, LAN discovery, JOIN WITH INVITE CODE,
  CREATE DATABASE and the existing manual PostgreSQL settings (ADVANCED).
- CREATE DATABASE hosts a database on this PC with no PostgreSQL
  install by hand, in three reach modes (this PC / LAN / VPN).
- One system per database, chosen at creation and fixed after that.
- Motus Ultimatum: every current feature, unchanged in behaviour.
- D&D 5e: sheets, rolls, spells, inventory, bestiary and battle rules
  running on the shared battle board, in Portuguese terms.
- A code structure where a third system is a new module, not a fork.

**Non-goals (this project)**
- No central or relay server, no NAT traversal. Reaching a PC over the
  internet is the user's VPN's job.
- No changing a database's system after creation.
- No D&D in the Discord bot (it stays Motus-only).
- No D&D 2024 rules (SRD 5.2), only 2014 (SRD 5.1), matching the GM's books.
- No release to players. Everything ships in the dev build only.
- No English UI translation of D&D terms (labels kept in one table so it can be added later).

**Anti-goals (a failure even if it "works")**
- The dev build reads or writes settings, saved passwords or the database
  of the players' live install, or upgrades the live database's schema.
- Any change in how a Motus Ultimatum rule plays out.
- Any loss of existing data (sheets, perks, research, map, missions, documents…).
- Text copied from the Livro do Jogador / Manual dos Monstros / Basic
  Rules PDFs into the app.

## 3. Constraints and facts the design rests on

- Windows only. PySide6 UI, PyInstaller one-file `LSH.exe`, Inno Setup
  installer (`LSH-Installer.iss`), build into `dist-dev\` only.
- Storage is PostgreSQL (psycopg 3 + pool). SQLite exists only for tests
  and the 🧪 TEST COPY. `LSHDatabase` already runs on both.
- Schema changes are ordered migrations (`app/migrations.py`). Since 10.22
  a new build never upgrades the shared database on connect; the GM
  signing in does. A build refuses a database newer than it knows.
- Settings live in `%LOCALAPPDATA%\LSHDataBank\` (`postgresql.json`,
  `preferences.json`, `test-copy\`). Passwords live in Windows Credential
  Manager under `LSH DATA BANK PostgreSQL` / `LSH DATA BANK remembered
  operator`. **Today the dev and published builds share all of these.**
- `DEFAULT_CONNECTION_SETTINGS` points at the GM's Tailscale host.
- The auto-updater (`app/updater.py`) reads its publish settings from the database.
- One shared PostgreSQL role (`lsh_app`) is used by every client. LSH
  accounts and roles (AGENT/ADMIN/MOON) sit on top of it.
- Rules are hard-wired: `battle.py` (330 KB) imports `fichas`, `perks`,
  `reactions`, `targeting`, `inventory` directly. A battle needs an open
  Operation. `qt_app.py` references `operations` ~150 times.
- The GM's PC already runs a PostgreSQL service on port 5432, so hosted databases use another port.
- D&D content licence: SRD 5.1 is CC BY 4.0 (attribution required). The
  GM's PDFs are reference only.

## 4. Approaches considered

**Systems**
1. **One rules module per system (chosen).** Motus code stays where it is
   behind a `motus` module; `dnd5e` is a new module; shared engines (battle
   board, pages) call the database's module through a small interface.
   *Trade-off:* untangling the direct `fichas`/`perks` calls in `battle.py`
   and `qt_app.py`, guarded by the existing tests.
2. **A copy of fichas/battle per system.** Fastest start, but a 330 KB
   battle engine copied per system, and fixes don't travel between copies.
3. **Rules from data files.** Flexible, but can't express Motus or D&D
   automation; the GM would lose what they built.

**Hosting**
1. **Bundle PostgreSQL in the installer; LSH creates and runs the server (chosen).**
   Same storage engine as today, so nothing else changes.
2. **Guided install of PostgreSQL by the user.** Less bundled size, much worse for a non-technical GM.
3. **LSH as its own app server (HTTP/websocket) in front of the DB.** Better
   security model but rewrites every data call. Out of proportion.

## 5. Design

### Phase 0: keep the dev build away from the live database (first, before anything else)

- `app/qt_main.py` gets `CHANNEL = "dev"` (published builds `"stable"`).
  `check_version.py` prints it; `publish-dist.bat` refuses to promote a dev build.
- Dev channel uses `%LOCALAPPDATA%\LSHDataBank-dev\` for every settings
  file, and Credential Manager names ending in ` (dev)`. It has **no**
  default host (empty connection settings).
- Dev installer: separate AppId, name `LSH DATA BANK (DEV)` and install
  folder, so it installs next to the players' version instead of replacing it.
- The dev build never publishes updates (UPDATES page hidden) and never auto-updates.
- **Upgrade guard:** a new table `lsh_instance` (one row: `id` uuid, `name`,
  `system`, `created_by_channel`, `created_at`). The dev build applies
  migrations only to (a) an empty database it is creating, (b) a database
  whose `lsh_instance.created_by_channel = 'dev'`, or (c) the local SQLite
  TEST COPY. On any other database the dev build never signs in, never
  initializes (no migrations, no trash purge) and never writes. It only
  allows making a 🧪 TEST COPY of it (an existing read-only snapshot),
  with the message "this database belongs to the published LSH; dev can only copy it".
- **COPY INTO DEV:** reads any database the user can log in to (no writes) and
  copies it into a new database on the dev host (Phase 1), then upgrades the copy.
  Built on `test_copy.make_test_copy`, extended to a PostgreSQL target.
  The copy is written at the source's schema version, gets its
  `lsh_instance` row (`created_by_channel = 'dev'`, system `motus` when the
  source has none) and only then is upgraded.
  This is how "nothing is lost" gets verified with real data. It needs the
  dev host from Phase 1, so COPY INTO DEV ships with Phase 1; Phase 0 ships
  only the isolation and the guard.

### Phase 1: hosting and the database picker

**Bundled server.** The installer ships PostgreSQL Windows binaries (EDB
zip, PostgreSQL License), `bin`, `lib` and `share` only, in `{app}\pgsql`.
The portable `LSH.exe` can host only when a `pgsql` folder sits next to it
or an installed copy exists, and says so otherwise.

**One host server per PC**, data in `<settings>\host\pgdata`, default port
**5440** (changeable), created with `initdb` on first CREATE DATABASE.
Each LSH database is a PostgreSQL database in it with its own login role
and a random password. Host options:
- *Start with Windows* (default on): a per-user logon scheduled task runs
  `LSH.exe --host`, a headless mode that starts the server and the LAN
  responder. No admin rights needed.
- Opening LSH on the host also starts the server if it's down.
- Host page (GM only, in Preferences → HOSTING): status, port, reach mode,
  addresses players use, invite codes, start/stop, backup now (`pg_dump`).

**Reach modes** (set at creation, changeable on the Host page):
| Mode | listen_addresses | pg_hba / firewall scope |
|---|---|---|
| This PC only | localhost | 127.0.0.1/32 |
| LAN / same Wi-Fi | * | the PC's local subnets |
| VPN | * | the subnet of the adapter the GM picks (e.g. Tailscale 100.64.0.0/10) |

`pg_hba.conf`: `hostssl <db> <role> <cidr> scram-sha-256` only. Firewall:
one inbound TCP rule for the port and scope via `netsh advfirewall`,
which asks Windows for admin once (UAC). If refused, LSH shows the exact command.

**TLS.** At `initdb` LSH generates a self-signed server certificate
(new dependency: `cryptography`). Clients connect with `verify-ca`, using
that certificate as their root. A client gets the certificate on first
contact (PostgreSQL SSLRequest + TLS handshake, Python `ssl`) and
compares its SHA-256 fingerprint with the one in the invite code. A
manual join shows the fingerprint for the user to confirm with the GM.
Existing connections (the Tailscale `verify-full` setup) keep working unchanged.

**Invite code.** A text code from the Host page: host addresses, port,
database name, role, password, certificate fingerprint, display name
and system. It is a secret (it carries the database password); the UI says so. The GM
sends it to players however they like.

**LAN discovery.** The host answers UDP broadcast queries on port 47321
with name, system, port and fingerprint only (no secrets). The login
picker broadcasts on open and every few seconds while visible.

**Login picker** (replaces the first screen; the current login form follows it):
```
┌ CHOOSE DATABASE ─────────────────────────────────────┐
│ SAVED                                                │
│  ▸ Mesa do Fulano      Motus Ultimatum  last: today  │
│  ▸ Campanha Phandalin  D&D 5e           last: 3 days │
│ FOUND ON THIS NETWORK                                │
│  ▸ Mesa da Ana (192.168.0.12)  D&D 5e   [JOIN]       │
│                                                      │
│ [CREATE DATABASE] [JOIN WITH INVITE CODE] [ADVANCED] │
└──────────────────────────────────────────────────────┘
```
- Nothing saved and nothing found: CREATE DATABASE is the highlighted
  action, JOIN WITH INVITE CODE next to it.
- JOIN on a found host asks for the invite code (the beacon has no password).
- ADVANCED is today's DATABASE CONNECTION SETTINGS dialog (any host, own TLS).
- Saved entries: `<settings>\databases.json` (no secrets), passwords in
  Credential Manager per entry. The last used entry auto-connects as today.
  "Remember login" is per entry.
- Published channel (later): the existing `postgresql.json` becomes one
  saved entry on first run, so the live table appears as
  "LSH (Tailscale)", Motus Ultimatum. Dev starts empty.

**CREATE DATABASE wizard:** name → system (Motus Ultimatum / D&D 5e) →
reach mode → GM account (today's initial-administrator form) → done
screen with the invite code and the addresses.

### Phase 2: the system layer and the Motus Ultimatum name

- Migration inserts `lsh_instance` with `system = 'motus'` into any
  existing database, so every current database is Motus Ultimatum.
- `app/systems/__init__.py`: registry and `system_of(db)`.
  `app/systems/motus/`: a thin adapter over today's `fichas`, `perks`,
  `research`, `inventory`, `reactions`, `operations` (no moves in this phase).
  `app/systems/dnd5e/`: the D&D module (Phase 3).
- The interface a system provides (final shape is the builder's):
  - identity: key, display name, short description;
  - **features**: which pages/console commands exist (Motus: all of today's;
    D&D: no operations map, BP, missions/recon, research, Resources/Data/Arsenal, Discord links);
  - **sheet**: new/normalize/validate a sheet's JSON, the sheet page widget, summary for lists;
  - **dice**: check/save/attack/damage rolls and how a result is shown;
  - **battle hooks**: HP and other pools of a pin, movement budget,
    turn-start/turn-end effects, attack resolution against a target,
    reactions offered, conditions catalogue, whether a battle needs an operation;
  - **content**: built-in catalogues (items, enemies/monsters, abilities) and their editor.
- `battle.py` and `qt_app.py` call the hooks instead of `fichas`/`perks`
  directly. The motus hook bodies are the current code, moved verbatim.
  Done one hook at a time with the full test suite and fuzzers green after each.
- Navigation and console HELP hide what the system's features don't include.
- **A new Motus Ultimatum database starts with rules only** (GM's decision):
  perks, research tree, conditions, dice and battle rules (they live in the
  code). The campaign starts empty: no map image or plots, Arsenal items,
  Enemy Register, mission bank, templates or lore documents. The new GM
  builds their own. The GM's own campaign is never packaged into the app.
  The map page must therefore work with no map image until the GM uploads one.
  Today the map image is `img/example_map.png`, built into the exe
  (`qt_map.py:63`). It becomes a per-database image the GM uploads (stored
  in the database). The migration stores the current `example_map.png` into
  existing Motus databases, so the GM's table looks the same. New databases
  start without one.
- The name "Motus Ultimatum" appears in the picker, title bar and about box.
  "LSH DATA BANK" stays the app's name.

### Phase 3: D&D 5e (2014), adapted to LSH

Portuguese terms as in the GM's Livro do Jogador. All labels are in one table.

- **Ficha:** FOR/DES/CON/INT/SAB/CAR scores and modifiers, raça, classe
  (multiclass allowed), antecedente, nível, XP, bônus de proficiência,
  CA, PV máximo/atual/temporário, dados de vida, deslocamento, 18 perícias
  (proficiência/especialização), testes de resistência, percepção passiva,
  inspiração, testes contra a morte, idiomas e proficiências, características
  e talentos (text + uses per descanso), personalidade, notes, pin image.
  A D&D ficha belongs to an LSH account (not a Discord id); a player sees
  and edits their own, the GM all of them. Changes go straight in (no
  "request to the GM" step as in Motus); the GM can lock a sheet.
  Everything clickable rolls. Character creation: pick raça/classe/antecedente,
  scores by standard array, point buy or rolled (4d6 drop lowest).
  Level up: PV (average or rolled), new features listed, slots updated.
- **Rolls:** d20 + modifier (+ proficiency), vantagem/desvantagem, natural
  20 crit (doubles damage dice), natural 1 misses. Dice expressions reuse LSH's dice parser.
- **Magias e características** (replaces perks for D&D): spell list per
  character, prepared/known, espaços de magia por nível (class tables,
  multiclass rule), CD and ataque de magia, concentração (one at a time,
  CON save on damage, DC max(10, half damage)), rituals, cantrips scaling,
  upcasting. Descanso curto (spend hit dice, recharge short-rest features,
  Warlock slots) and longo.
- **Inventory:** reuses the inventory structure. Coins pc/pp/pe/po/pl,
  weight and carrying capacity (FOR × 15), sintonização (max 3), armour and
  shield set CA, weapon properties (acuidade, distância, duas mãos, leve,
  versátil, alcance, munição, arremesso, pesada, recarga).
- **Bestiário** (replaces the Enemy Register for D&D): stat blocks (CA, PV,
  deslocamento, scores, saves, skills, damage resistances/vulnerabilities/
  immunities, condition immunities, senses, ND/XP, traits, actions, reactions,
  legendary actions). A monster drops onto the board as a pin with its
  attacks ready; PV rolled or average.
- **Battle on the shared board:** initiative d20 + DES; per turn an action,
  a bonus action, a reaction and movement in squares (1 square = 1.5 m;
  9 m = 6 squares; diagonal rule as today). Attack roll vs CA, damage
  types with resistance/vulnerability/immunity, spell save DCs, areas
  through the existing targeting engine (cone, line, sphere, cube, cylinder),
  ataque de oportunidade as a reaction, cover (+2/+5), the 14 conditions plus
  exaustão (6 levels) with their effects automated where the engine can
  (advantage/disadvantage, speed 0, incapacitated), 0 PV → inconsciente and
  testes contra a morte, massive damage kill. Battles don't need an
  Operation: the GM starts one any time; players see a battle when they
  have a pin on it or the GM shares it.
- **Content:** SRD 5.1 data (9 raças, 12 classes with one subclass each, the Acolyte background,
  ~300 magias, ~300 monstros, equipment, magic items), sourced from the
  open `5e-bits/5e-database` JSON, translated to Portuguese, stored in
  `app/systems/dnd5e/data/`. Attribution line in the about box and README:
  *"This work includes material taken from the System Reference Document
  5.1 by Wizards of the Coast LLC, available under CC BY 4.0."*
- **Custom content editor (GM):** add/edit raças, classes, subclasses,
  antecedentes, talentos, magias, itens, monstros in the database (table
  `system_content`: system, kind, key, data_json, source `srd`/`custom`).
  This is how a GM adds what is in their own books.
- **Left out for D&D:** operations map, BP, missions/recon, government
  interventions, research, Resources/Data/Arsenal, Discord bot.
- **Shared, unchanged:** messages/squads, notifications, documents
  (handouts/lore), soundboard, console, preferences, accounts and roles,
  TEST COPY.

## 6. Order and size

A project in four phases, each a dev build the GM can try:
0. Dev isolation + upgrade guard (small; must land first).
1. Hosting + picker + invite + discovery (medium).
2. System layer, Motus behind it, name (medium-large; risk is regressions).
3. D&D 5e (large, likely split into sheet+rolls → spells+inventory →
   bestiary+battle → content translation + editor).

Dev version: **11.0.0** (`BUILD` and `AppVersion` move together).

## 7. Testing

- The existing suite (`python -m unittest discover -s tests`) and the
  fuzzers stay green after every step, on SQLite and on the throwaway
  PostgreSQL cluster (port 54329).
- Phase 0: tests that dev never touches the stable settings folder/keyring
  names and refuses to migrate a non-dev database.
- Phase 1: tests for invite encode/decode, fingerprint check, pg_hba/firewall
  generation per mode, discovery packets. Manual: two PCs on one Wi-Fi, and a VPN join.
- Phase 2: a COPY INTO DEV of the live database opens with every Motus
  feature and the same numbers as before (sheets, BP, research, inventory).
- Phase 3: rules tests per mechanic (crit, advantage, concentration,
  death saves, slots by level, resistance).

## 8. Calls I made (the GM can overrule any)

- Port 5440 for hosted databases; UDP 47321 for discovery.
- Start with Windows on by default.
- Invite code carries the database password; LAN discovery never does.
- A database's system is fixed at creation.
- D&D terms in Portuguese; English later via the label table.
- Separate dev install (AppId/name), so dev and published live side by side.
- D&D battles need no operation; shared via pins or the GM.
- `cryptography` added as a dependency for certificates.
- D&D sheets: players edit their own directly; the GM can lock a sheet.
- The operations map image moves from the exe into the database.

## 9. Left to the builder

Exact system interface signatures, widget layouts beyond the sketch,
PostgreSQL version to bundle (match the GM's 18 unless it causes trouble),
how much D&D condition automation the targeting engine supports in one
pass, and the split of Phase 3 into builds.
