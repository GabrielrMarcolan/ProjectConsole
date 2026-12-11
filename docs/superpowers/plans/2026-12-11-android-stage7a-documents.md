# Android Stage 7a (Documents) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A phone player uses the DOCUMENTS archive like on the PC: list/search the documents they may see, read one, create one (typed GENERAL/PERSONNEL/EXPERIMENT/MISSION/REPORT form), create one from a template, edit (with the "someone else saved meanwhile" notice), move to trash; L4+/admins manage templates (list, edit, delete); admins see version history and the trash (restore).

**Split (sizing):** stage 7 is split. **7a = documents (this plan).** **7b = GM area** (users, sessions, settings, battle GM tools, item/research/economy editors, sheet approvals, map GM tools): ~65 functions in `qt_app.py` hold admin/clearance checks (151 check lines) plus the GM side of `qt_session.py`; 7b needs its own plan(s), written in a fresh session after 7a ships.

**Architecture:** Document storage rules already live in `database.LSHDatabase` (`create_document`, `edit_document`, `_document_actor`, `can_access_document`, `save_template`, ...). The PC screen still holds: the typed-document transaction, the template form (allowed divisions, field widgets, required/indent/render/number), the unknown-field check, `_get_accessible_document`, `_resolve_document_reference`, admin-only history and trash. Those move into a new `app/documents.py` (spec 5.1), `qt_app.py` calls it, then thin endpoints in `app/mobile/documents.py`, then phone screens under MAIS → DOCUMENTOS.

**Tech Stack:** as stage 6.

**Spec:** `docs/superpowers/specs/2026-12-03-android-app-design.md` (5.1, 6 row "Documents, templates, versions, clearance levels", 7 stage 7).

## Global Constraints

- Everything in the earlier stages' Global Constraints holds (no co-author lines; dev only, `channel.CHANNEL = "dev"`, never the live DB; tests through `tests/_sandbox.py`; never iterate DB rows; PC wording; the phone computes no rule; every route needs a session; `routes.jsonable`).
- Cost policy: Sonnet implementers at medium effort, Opus for Task 1 and the final review; one Sonnet review per task; re-review only after Critical/Important; one final review + one fix wave; full PC suite once (ProjectConsole root, PYTHONPATH set).
- `API_LEVEL = 7`, `MIN_API = 1`; app `0.7.0`, `versionCode 9` (TS `src/api/client.ts` + Kotlin `LinkConnection.kt`). Commits `add: v11.0.20-dev phones <what>` / `add: v0.7.0 <what>`.
- PC-only in 7a: IMPORT LEGACY (folder picker), the console commands themselves.
- Behaviour kept exactly as the PC: plain create offers every division; create-from-template limits divisions (PERSONNEL: own division only, admins all; others GENERAL + own); clearance up to the user's own (admins 5).

## Review Focus

1. **A document the player may not see** (other division, higher clearance, deleted, nonexistent id): one answer "Document not found or access denied." for all; never listed. Test: Task 1 + Task 2.
2. **Two editors at once** (PC and phone): the save happens and the phone shows the PC's "also saved this document while you had it open" text. Test: Task 2.
3. **Template with a required/number field or a body naming an unknown field**: refused with the PC's message, nothing created; a duplicate template number refused. Test: Task 1.
4. **Non-admin hits history/trash/restore, L1–L3 hits template save/delete**: 403 with the logic's message. Test: Task 2.
5. **Document deleted or moved out of reach while open on the phone**: the screen goes back to the list with the server's message, no crash. Test: Task 3 store test.

---

### Task 1: Document rules into the logic layer (PC, Opus)

**Files:** Create `app/documents.py` (no Qt); modify `app/qt_app.py` (callers below import from it); test `tests/test_documents_logic_1200.py`.

**Produces (exact names):**
- `TEMPLATE_CONTEXT_FIELDS`, `render_template_body(pattern, values)`, `unknown_template_fields(fields, pattern) -> list[str]` (moved from qt_app; qt_app re-imports them).
- `TYPED_FIELDS: dict[str, tuple]` — the `specs` dict of `_document_dialog` (key, label, kind) with defaults (status DRAFT for REPORT, PLANNED otherwise; operator = user's display name).
- `document_form(user) -> dict` `{doc_types, divisions, clearance_max, default_clearance, typed_fields, ranks}`.
- `create_typed_document(db, user, title, doc_type, division, clearance, body, extra) -> int` — the `_document_dialog.create` transaction.
- `template_form(user, template) -> dict` `{doc_type, divisions, default_division, clearance_max, default_clearance, timestamp, fields:[{key,label,type,options,default,required,min}]}`; PermissionError "Assign this account to a division before creating personnel records." when no division is allowed.
- `create_from_template(db, user, template_name, title, division, clearance, timestamp, values) -> int` — required check ("<label> is required."), indent, render (KeyError → ValueError "The template uses a field it doesn't have: …"), number field, typed sub-rows; division checked against `template_form` (PermissionError otherwise).
- `save_template(db, actor_id, name, doc_type, fields, body_pattern) -> int` — unknown-field check with the PC text, then `db.save_template`.
- `can_manage_templates(user) -> bool`; `get_accessible_document(db, user, doc_id)`; `resolve_document_reference(db, user, reference)`; `document_history(db, user, doc_id)` and `trash(db, user)` (purge then list) — admin only, PermissionError "Administrator privileges are required.".

- [ ] Step 1: tests pinning today's results (access matrix by role/division/clearance/deleted, typed create per type, template create incl. required/indent/number/duplicate/unknown key, reference by id / `template:n` / title / legacy name, history/trash refusals). Run `python tests/test_documents_logic_1200.py` → FAIL (no module).
- [ ] Step 2: implement `app/documents.py`; point `qt_app.py` (`_document_dialog`, `_template_document_dialog`, `_edit_template_dialog`, `_get_accessible_document`, `_resolve_document_reference`, `show_document_history`, `open_document_trash`) at it. PC behaviour unchanged.
- [ ] Step 3: tests pass + existing document tests (`grep -l document tests/`) pass.
- [ ] Step 4: commit `add: v11.0.20-dev document rules in the logic layer`.

### Task 2: Document endpoints and event (PC)

**Files:** `app/mobile/documents.py` (`add_document_routes(app, games)`), mount in `server.py`, API 7 in `app/mobile/__init__.py`, `LSH.spec` hiddenimport, watcher token in `live.py`; test `tests/test_mobile_documents_1200.py`.

Routes (bearer, under `/api/g/{game}/`): `GET docs?q=&type=&template=` (`list_documents(user, …, limit=200)` + `{can_manage_templates, is_admin}`), `GET docs/form`, `GET docs/resolve?ref=`, `GET docs/{id}`, `POST docs`, `PUT docs/{id} {title,body,clearance,created_at,expected_updated_at}` → `{overwritten}`, `DELETE docs/{id}`, `GET docs/{id}/history`, `GET docs/trash`, `POST docs/trash/{id}/restore` → `{restored}`, `GET templates`, `GET templates/{name}/form`, `POST templates/{name}/documents`, `PUT templates/{name}`, `DELETE templates/{name}`.
Watcher: token `(MAX(documents.id), COUNT(documents), COUNT deleted, MAX(document_versions.id), document_templates hashed whole)` in one statement read by index → event `documents {}` to everyone, no notify.
- [ ] Tests: Review Focus 1, 2, 4; every route needs a session; API 7 in hello; event fires on PC create/edit/delete/restore/template save (SQLite + one PG 54329 cluster run behind the disk guard).
- [ ] Commit `add: v11.0.20-dev phones document endpoints`.

### Task 3: DOCUMENTOS screens (phone)

`src/api/documents.ts`, `src/store/documents.ts` (stage-5 patterns, refetch on `documents` event, revoked-on-403/400 like fichas), `src/app/documents/index.tsx` (search + type filter, NEW / FROM TEMPLATE / TEMPLATES / TRASH by server caps), `documents/[id].tsx` (read; EDIT; DELETE with "Move '<title>' to trash?"; VERSION HISTORY for admins), `documents/new.tsx` (form from `GET docs/form`), `documents/trash.tsx`; MAIS entry DOCUMENTOS; Toast results; Review Focus 5 test. API 7 (TS + Kotlin), 0.7.0 / versionCode 9.
- [ ] jest + typecheck pass. Commit `add: v0.7.0 documents`.

### Task 4: Templates on the phone

`documents/from-template.tsx` (pick template → form from `templates/{name}/form` → create), `documents/templates.tsx` (list, delete), `documents/template-edit.tsx` (name, category, fields list: key/label/type/required/default/options/indent, body pattern; server validates and its message is shown).
- [ ] jest + typecheck pass. Commit `add: v0.7.0 document templates`.

### Task 5: Build 0.7.0, docs, final review

Final whole-stage review (Opus) + one fix wave; patch versionCode/versionName in the mirror (no native dep change → no prebuild); assembleRelease; verify cert `fac61745…033b9c`; `teste/LSH-Android-0.7.0.apk` (git rm 0.6.0); README (PT), README-DEV (Stage 7a checklist), STATUS; rulings appended; push both repos; QR in `dist/`; restart the dev phone service and check `/api/hello` with `X-LSH-API: 7`.
