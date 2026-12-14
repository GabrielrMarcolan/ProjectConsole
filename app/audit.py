"""The system audit log as a viewer may read it (no Qt).

Who may open it (the GM, or clearance 3 and up), the rows (newest first, 100), which
document rows stay hidden (a document the viewer could not READ shows as "document #—",
"details classified"), and the MOON operator's masking (a non-MOON viewer sees
CLASSIFIED for the MOON actor and for "role=MOON" in the details). The PC dialog
(qt_app.open_audit_log) and the phone endpoint both read it here."""
from __future__ import annotations

try:
    from .database import is_admin_role
except ImportError:
    from database import is_admin_role

ACCESS_DENIED = "Audit log access requires clearance level 3."
MIN_CLEARANCE = 3
LIMIT = 100
NO_RECORDS = "No audit records found."
HIDDEN_REF = " // document #—"
HIDDEN_DETAILS = "details classified (above your clearance or division)"


def _field(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def can_view(user):
    """The GM, or clearance 3 and up."""
    if not user:
        return False
    if is_admin_role(_field(user, "role")):
        return True
    try:
        return int(_field(user, "clearance", 0)) >= MIN_CLEARANCE
    except (TypeError, ValueError):
        return False


def document_visible(db, viewer, row):
    """May ``viewer`` see this document row's title? (as READ would let them)"""
    if is_admin_role(_field(viewer, "role")):
        return True
    if _field(row, "doc_clearance") is None:
        return False          # no longer exists (purged): can't tell, keep it hidden
    return db.can_access_document(viewer, {
        "clearance": row["doc_clearance"], "division": _field(row, "doc_division"), "deleted_at": None})


def mask_row(row, viewer, visible):
    """One audit row as ``viewer`` reads it: {created_at, actor, action, object_type,
    object_id, object_ref, details}. visible(row) -> may the viewer see the document."""
    viewer_role = str(_field(viewer, "role", "")).upper()
    role = str(_field(row, "role", "")).upper()
    details = str(_field(row, "details", ""))
    if role == "MOON" and viewer_role != "MOON":
        actor = "CLASSIFIED"
        details = details.replace("role=MOON", "role=CLASSIFIED")
    else:
        if viewer_role != "MOON":
            details = details.replace("role=MOON", "role=CLASSIFIED")
        actor = _field(row, "username") or ("SYSTEM" if _field(row, "role") is None else "Unknown")
    object_type, object_id = _field(row, "object_type"), _field(row, "object_id")
    object_ref = f" // {object_type} #{object_id}" if object_type is not None else ""
    if object_type == "document" and not visible(row):
        # Its title and clearance were readable here by anyone with clearance 3,
        # though READ won't even confirm such a document exists.
        object_ref, details, object_id = HIDDEN_REF, HIDDEN_DETAILS, None
    return {"created_at": _field(row, "created_at", ""), "actor": actor, "action": _field(row, "action", ""),
            "object_type": object_type, "object_id": object_id, "object_ref": object_ref, "details": details}


def read_log(db, viewer_id, limit=LIMIT):
    """The newest ``limit`` audit rows as ``viewer_id`` may read them (mask_row).
    PermissionError unless the viewer is an active GM or has clearance 3+."""
    with db.connect() as con:
        viewer = con.execute(
            "SELECT id, role, clearance, division, active FROM users WHERE id=?", (int(viewer_id),)
        ).fetchone()
        viewer = dict(viewer) if viewer else None
        if not viewer or not viewer["active"] or not can_view(viewer):
            raise PermissionError(ACCESS_DENIED)
        rows = con.execute(
            """SELECT u.username, u.role, audit_log.actor_id, audit_log.action,
                      audit_log.object_type, audit_log.object_id, audit_log.details,
                      audit_log.created_at, d.clearance AS doc_clearance, d.division AS doc_division
               FROM audit_log
               LEFT JOIN users u ON u.id = audit_log.actor_id
               LEFT JOIN documents d ON audit_log.object_type = 'document' AND d.id = audit_log.object_id
               ORDER BY audit_log.id DESC
               LIMIT ?""",   # newest first: times from PCs in other zones sorted wrong as text
            (max(1, int(limit)),),
        ).fetchall()
    return [mask_row(row, viewer, lambda entry: document_visible(db, viewer, entry)) for row in rows]


def format_line(row):
    """"[when] actor: ACTION // type #id // details" (a mask_row row)."""
    details = row.get("details") or ""
    return (f"[{row.get('created_at')}] {row.get('actor')}: {row.get('action')}{row.get('object_ref') or ''}"
            + (f" // {details}" if details else ""))


def format_log(rows):
    """The PC dialog's text: one line per row, or "No audit records found."."""
    return "\n".join(format_line(row) for row in rows) if rows else NO_RECORDS
