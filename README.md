# LSH DATA BANK v9.50.0

## Run from source

```bash
python app/main.py
```

Python 3.10+ recommended. Install `requirements.txt` if needed.

## Code layout

- `app/main.py` contains the Tkinter forms, application window, and console commands.
- `app/database.py` contains local SQLite schema and record operations.
- `app/postgres_connection.py` contains PostgreSQL environment configuration and connectivity checks.
- `tests/` groups regression tests by database, form, and connection behavior.

## PostgreSQL connection preparation

Set `LSH_DATABASE_URL` in the process environment to the cloud provider's PostgreSQL connection URL. `LSH_DATABASE_SSLMODE` defaults to `verify-full`; if the provider gives you a CA bundle, set `LSH_DATABASE_SSLROOTCERT` to its local path. `require` and `verify-ca` are supported when the provider's setup requires them; unencrypted modes are rejected.

On PowerShell, set the variables for the current process before starting the app:

```powershell
$env:LSH_DATABASE_URL = "postgresql://USER:PASSWORD@HOST:5432/DATABASE"
$env:LSH_DATABASE_SSLMODE = "verify-full"
python app/main.py
```

If the provider gives you a CA bundle, set `$env:LSH_DATABASE_SSLROOTCERT` to its path before starting the app.

Then run `DATABASE STATUS` or `DATABASE CONNECT`. The connection check does not print the URL, store credentials, or fall back to another server. This is connection groundwork only: application records still use local SQLite, and no cloud schema or data migration is performed until the shared backend is implemented and tested.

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

### Configure and test the app

Install dependencies once from the project directory:

```powershell
python -m pip install -r requirements.txt
```

Set the variables in the same PowerShell window that will launch the app. Use the VM DNS name in the URL so it matches the TLS certificate, and URL-encode any special characters in the username or password:

```powershell
$env:LSH_DATABASE_URL = "postgresql://lsh_app:URL_ENCODED_PASSWORD@postgres-vm.example.local:5432/lsh_data_bank"
$env:LSH_DATABASE_SSLMODE = "verify-full"
# Only if the server certificate uses a private CA:
$env:LSH_DATABASE_SSLROOTCERT = "C:\certs\postgres-ca.crt"
python app/main.py
```

Omit the `SSLROOTCERT` line if the certificate chains to a CA trusted by Windows. In the app, run `DATABASE STATUS`, then `DATABASE CONNECT`; success reports the database, role, and PostgreSQL version. The URL and password are not displayed. These environment variables last only for that PowerShell window. Do not commit real credentials to the repository.

**Important:** this only tests connectivity. Application records, logins, and documents still use local SQLite; the app does not yet create a PostgreSQL schema or migrate existing data. A successful connection check is not yet a shared-database deployment.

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
