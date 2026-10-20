# LSH DATA BANK v8.90.0

## Run from source

```bash
python app/main.py
```

Python 3.10+ recommended. Install `requirements.txt` if needed.

## Document creation

- `ADD` opens a selector with built-in document forms and custom templates.

## Custom templates

- `TEMPLATE LIST`
- `TEMPLATE CREATE`
- `TEMPLATE EDIT <name>`
- `TEMPLATE DELETE <name>`

## Listing Documents

- `LIST < /all`> list acessible or all documents in bank.

## Reading Documents

- `OPEN <id/title>` Open document for reading.
- `READ <id/title>` Open document for reading.


The template builder is not restricted to the built-in document categories. Template names are checked only against other saved templates; built-in types like `PERSONNEL` are not treated as template-name conflicts. When creating a new template, no existing template is assumed. Existing templates are stored in the existing SQLite database and are preserved.

Field specification: one field per line:

`key | Label | text | required`

Supported types: `text`, `multiline`, `number`, `choice:Option A,Option B`. Add `default=value` in the final section to set a default. Use `{key}` placeholders in the document body pattern.

## Notes

- This version removes the native Windows thick-frame resize border and uses the custom LSH resize grip instead, as a different approach to the persistent bright line. The custom grip is at the bottom-right corner.
- Form action buttons are given reserved space away from the resize grip.
- Python syntax and archive integrity were checked, but the Windows GUI could not be tested in this environment.
- The SQLite database is stored in the user's application data directory and is not intentionally reset by this update.
