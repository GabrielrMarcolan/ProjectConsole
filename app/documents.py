"""The DOCUMENTS rules (no Qt): who may open, create, template, see history/trash.

The PC DOCUMENTS screen (qt_app) and the phone endpoints (app/mobile) both call these,
so a rule changes in one place. Storage rules stay in LSHDatabase; this module holds
what the PC dialogs used to decide on their own (field specs, defaults, ranges,
allowed divisions, template rendering, the create transactions)."""
from __future__ import annotations

import re
import textwrap
from datetime import datetime

try:
    from .database import CLEARANCES, DIVISIONS, DOC_TYPES, RANKS, is_admin_role
except ImportError:
    from database import CLEARANCES, DIVISIONS, DOC_TYPES, RANKS, is_admin_role


class DocumentRuleError(ValueError):
    """A refused value; ``title`` is the heading the PC shows it under."""

    def __init__(self, message, title="Document"):
        super().__init__(message)
        self.title = title


ADMIN_REQUIRED = "Administrator privileges are required."
NOT_FOUND = "Document not found or access denied."
NO_DIVISION_FOR_PERSONNEL = "Assign this account to a division before creating personnel records."

# --- template bodies ---------------------------------------------------------------

TEMPLATE_CONTEXT_FIELDS = frozenset({
    "title", "division", "clearance", "clearance_name", "created_by",
    "timestamp", "template_name",
})
_TEMPLATE_TOKEN = re.compile(r"\{\{|\}\}|\{([A-Za-z][A-Za-z0-9_]*)\}")
_PLACEHOLDER = re.compile(r"\{([A-Za-z][A-Za-z0-9_]*)\}")
_TEMPLATE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
# Keys a template field can't take over (the form already asks for these).
_RESERVED_FIELD_KEYS = frozenset({"title", "division", "clearance", "body", "created_by", "timestamp"})
DOCUMENT_NUMBER_MAX = 2147483647
TEMPLATE_NUMBER_MAX = 1000000000


def render_template_body(pattern, values):
    """Fill the {key} placeholders of a template body. Any other brace text
    stays as written ('{{' / '}}' still mean one brace). str.format used to
    refuse '{Status: OK}' and crash on '{title.x}' (closing the form and
    losing what the player typed). An unknown {key} raises KeyError."""
    def replace(match):
        token = match.group(0)
        if token in ("{{", "}}"):
            return token[0]
        key = match.group(1)
        if key not in values:
            raise KeyError(key)
        return str(values[key])

    return _TEMPLATE_TOKEN.sub(replace, str(pattern))


def unknown_template_fields(fields, pattern):
    """The {keys} a body uses that neither the template nor the form provides."""
    available = TEMPLATE_CONTEXT_FIELDS | {str(field.get("key", "")) for field in fields}
    referenced = set(_PLACEHOLDER.findall(pattern))
    return sorted(referenced - available)


# --- users ---------------------------------------------------------------------------

def _get(row, key, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _is_admin(user):
    return is_admin_role(_get(user, "role", ""))


def _own_division(user):
    division = _get(user, "division")
    return division if division in DIVISIONS else None


def _require_admin(user):
    if not _is_admin(user):
        raise PermissionError(ADMIN_REQUIRED)


def can_manage_templates(user):
    """Template management: L4+ or an administrator."""
    return _is_admin(user) or int(_get(user, "clearance", 0)) >= 4


# --- reading -------------------------------------------------------------------------

def get_accessible_document(db, user, doc_id):
    document = db.get_document(doc_id)
    if document is None or not db.can_access_document(user, document):
        # One message for both, like READ: "access denied" for an id that
        # doesn't exist was wrong, and telling them apart would let a
        # player probe which hidden document ids exist.
        raise PermissionError(NOT_FOUND)
    return document


def edit_document(db, user, doc_id, title, body, clearance, created_at=None, expected_updated_at=None):
    """Save an edit. A hidden, other-division or missing document all answer NOT_FOUND."""
    get_accessible_document(db, user, doc_id)
    return db.edit_document(doc_id, title, body, clearance, int(_get(user, "id", 0)),
                            created_at, expected_updated_at)


def delete_document(db, user, doc_id):
    """Move to the trash. A hidden, other-division or missing document all answer NOT_FOUND."""
    get_accessible_document(db, user, doc_id)
    return db.delete_document(doc_id, int(_get(user, "id", 0)))


def restore_document(db, user, doc_id):
    """Administrators only; checked before the id is looked at."""
    _require_admin(user)
    return db.restore_document(doc_id, int(_get(user, "id", 0)))


def _reference_number(text):
    """An int from digits, or None when absurdly long (not a document anyway)."""
    if not (text.isascii() and text.isdigit()) or len(text) > 18:
        return None
    return int(text)


def resolve_document_reference(db, user, reference):
    """An id, ``template:number``, a title or a legacy file name (case ignored)."""
    reference = str(reference).strip().strip("\"'")
    document = None
    if reference.isdigit():
        number = _reference_number(reference)
        document = db.get_document(number) if number is not None else None
        if number is None:
            raise PermissionError(NOT_FOUND)
    elif ":" in reference:
        template_name, separator, number = reference.rpartition(":")
        if separator and template_name.strip() and number.strip().isdigit():
            found = _reference_number(number.strip())
            if found is None:
                raise PermissionError(NOT_FOUND)
            document = db.get_template_document(template_name.strip(), found)
    if document is None:
        candidates = db.list_documents(user, query=reference, limit=200)
        filename = reference if reference.lower().endswith(".txt") else f"{reference}.txt"
        exact = next(
            (
                row for row in candidates
                if row["title"].casefold() == reference.casefold()
                or (
                    row["legacy_name"]
                    and row["legacy_name"].casefold() in (reference.casefold(), filename.casefold())
                )
            ),
            None,
        )
        if exact:
            document = db.get_document(int(exact["id"]))
    if not db.can_access_document(user, document):
        raise PermissionError(NOT_FOUND)
    return document


def document_history(db, user, doc_id):
    _require_admin(user)
    return db.history(doc_id)


def trash(db, user):
    """The trash (purging documents past their 15 days first)."""
    _require_admin(user)
    db.purge_expired_deleted_documents()
    return db.list_deleted_documents()


# --- typed documents (NEW DOCUMENT) -----------------------------------------------

TYPED_FIELDS = {
    "PERSONNEL": (
        ("personnel_code", "Personnel code", "text"),
        ("full_name", "Full name", "text"),
        ("personnel_rank", "Rank", "rank"),
        ("ability", "Ability / notes", "text"),
        ("credits", "Requisition credits", "number"),
    ),
    "EXPERIMENT": (
        ("project_name", "Project", "text"),
        ("report_number", "Report number", "text"),
        ("subject", "Subject", "text"),
        ("ability_classification", "Ability classification", "text"),
        ("experiment_status", "Status", "text"),
    ),
    "MISSION": (
        ("mission_code", "Mission code", "text"),
        ("mission_status", "Status", "text"),
        ("allocation", "Requisition allocation", "number"),
    ),
    "REPORT": (
        ("report_number", "Report number", "text"),
        ("operator_name", "Operator", "text"),
        ("subject", "Subject", "text"),
        ("report_status", "Status", "text"),
    ),
}
TYPED_NUMBER_MAX = 1000000


def typed_field_default(doc_type, key, kind, user):
    if kind == "number":
        return 0
    if kind == "rank":
        return RANKS[0]
    if key.endswith("_status"):
        return "DRAFT" if doc_type == "REPORT" else "PLANNED"
    if key == "operator_name":
        return str(_get(user, "display_name", ""))
    return ""


def document_form(user):
    """What the NEW DOCUMENT form offers this user."""
    own = int(_get(user, "clearance", 1))
    return {
        "doc_types": list(DOC_TYPES),
        "divisions": ["GENERAL", *DIVISIONS],
        "clearance_max": max(CLEARANCES) if _is_admin(user) else own,
        "default_clearance": min(3, own),
        "typed_fields": {
            doc_type: [
                {"key": key, "label": label, "kind": kind,
                 "default": typed_field_default(doc_type, key, kind, user)}
                for key, label, kind in TYPED_FIELDS.get(doc_type, ())
            ]
            for doc_type in DOC_TYPES
        },
        "ranks": list(RANKS),
    }


def _typed_values(doc_type, user, extra):
    extra = dict(extra or {})
    values = {}
    for key, label, kind in TYPED_FIELDS.get(doc_type, ()):
        value = extra.get(key)
        if value is None:
            value = typed_field_default(doc_type, key, kind, user)
        if kind == "number":
            try:
                value = int(str(value).strip())
            except ValueError:
                raise DocumentRuleError(f"{label} must be a whole number.") from None
            if not 0 <= value <= TYPED_NUMBER_MAX:
                raise DocumentRuleError(f"{label} must be between 0 and {TYPED_NUMBER_MAX}.")
        elif kind == "rank":
            value = str(value)
            if value not in RANKS:
                raise DocumentRuleError("Invalid rank.")
        else:
            value = str(value).strip()
        values[key] = value
    return values


def create_typed_document(db, user, title, doc_type, division, clearance, body, extra):
    """NEW DOCUMENT: the document plus its typed row, in one transaction."""
    doc_type = str(doc_type).upper()
    values = _typed_values(doc_type, user, extra)
    title = str(title).strip()
    actor_id = int(user["id"])
    with db.connect() as con:
        doc_id = db.create_document(title, doc_type, division, clearance, body, actor_id,
                                    connection=con)
        if doc_type == "PERSONNEL":
            db.add_personnel(
                doc_id, values["personnel_code"], values["full_name"], division,
                values["personnel_rank"], values["ability"], actor_id, clearance,
                values["credits"], connection=con,
            )
        elif doc_type == "EXPERIMENT":
            db.add_experiment(
                doc_id, values["project_name"], values["report_number"], values["subject"],
                values["ability_classification"], values["experiment_status"], actor_id,
                connection=con,
            )
        elif doc_type == "MISSION":
            db.add_mission(doc_id, values["mission_code"], values["mission_status"],
                           values["allocation"], actor_id, connection=con)
        elif doc_type == "REPORT":
            db.add_report(doc_id, values["report_number"], values["operator_name"],
                          values["subject"], values["report_status"], actor_id, connection=con)
    return doc_id


# --- templates ------------------------------------------------------------------------

def _int_or(value, fallback):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def template_field_specs(template):
    """The fields a NEW FROM TEMPLATE form asks for, with defaults and ranges."""
    specs = []
    for field in template.get("fields", []) or []:
        key = str(field.get("key", "")).strip()
        if not key or key in _RESERVED_FIELD_KEYS:
            continue
        field_type = field.get("type", "text")
        required = bool(field.get("required"))
        options = []
        minimum = maximum = None
        if field_type == "document_number":
            minimum, maximum = (1 if required else 0), DOCUMENT_NUMBER_MAX
            default = _int_or(field.get("default", minimum), minimum)
            default = min(maximum, max(minimum, default))
        elif field_type == "choice":
            options = [str(item) for item in field.get("options", []) or []]
            wanted = str(field["default"]) if field.get("default") else None
            default = wanted if wanted in options else (options[0] if options else "")
        elif field_type == "number":
            minimum, maximum = 0, TEMPLATE_NUMBER_MAX
            default = min(maximum, max(minimum, _int_or(field.get("default", 0), 0)))
        else:
            default = str(field.get("default", ""))
        specs.append({
            "key": key,
            "label": str(field.get("label") or key),
            "type": field_type,
            "options": options,
            "default": default,
            "required": required,
            "min": minimum,
            "max": maximum,
            "indent": _int_or(field.get("indent", 0) or 0, 0),
        })
    return specs


def template_divisions(user, doc_type):
    own = _own_division(user)
    if doc_type == "PERSONNEL":
        allowed = list(DIVISIONS) if _is_admin(user) else ([own] if own else [])
        if not allowed:
            raise PermissionError(NO_DIVISION_FOR_PERSONNEL)
        return allowed
    if _is_admin(user):
        return ["GENERAL", *DIVISIONS]
    return ["GENERAL", *([own] if own else [])]


def template_form(user, template):
    """What the NEW FROM TEMPLATE form offers this user for ``template``."""
    doc_type = template["doc_type"] if template["doc_type"] in DOC_TYPES else "GENERAL"
    divisions = template_divisions(user, doc_type)
    own_division = _get(user, "division")
    own = int(_get(user, "clearance", 1))
    return {
        "doc_type": doc_type,
        "divisions": divisions,
        "default_division": own_division if own_division in divisions else divisions[0],
        # (the template form never went past the user's own clearance, admins included)
        "clearance_max": own,
        "default_clearance": min(3, own),
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "fields": template_field_specs(template),
    }


def _find_template(db, template):
    if isinstance(template, dict):
        return template
    name = str(template).strip()
    found = db.get_template(name)
    if found is None:
        found = next((row for row in db.list_templates()
                      if str(row["name"]).casefold() == name.casefold()), None)
    if found is None:
        raise ValueError("Template not found.")
    return found


def _template_value(spec, raw):
    label = spec["label"]
    if spec["type"] in ("number", "document_number"):
        try:
            value = int(str(raw).strip())
        except ValueError:
            raise DocumentRuleError(f"{label} must be a whole number.", "Required field") from None
        if not spec["min"] <= value <= spec["max"]:
            raise DocumentRuleError(f"{label} must be between {spec['min']} and {spec['max']}.",
                                    "Required field")
        return value
    value = str(raw)
    if spec["type"] == "choice" and spec["options"] and value not in spec["options"]:
        raise DocumentRuleError(f"{label} must be one of: {', '.join(spec['options'])}.",
                                "Required field")
    return value


def prepare_from_template(user, template, title, division, clearance, timestamp, values):
    """Check and render a NEW FROM TEMPLATE form. Returns what ``create_prepared``
    stores; raises PermissionError / DocumentRuleError (``.title`` = PC heading)."""
    form = template_form(user, template)
    if division not in form["divisions"]:
        raise PermissionError("You cannot create documents in that division from this template.")
    try:
        clearance = int(clearance)
    except (TypeError, ValueError):
        raise DocumentRuleError("Clearance must be 1–5.") from None
    if not 1 <= clearance <= form["clearance_max"]:
        raise PermissionError(f"You can create documents up to your own clearance (L{form['clearance_max']}).")
    values = dict(values or {})
    context = {
        "title": str(title).strip(),
        "division": division,
        "clearance": clearance,
        "clearance_name": CLEARANCES[clearance],
        "created_by": user["display_name"],
        "timestamp": str(timestamp or "").strip(),
        "template_name": template["name"],
    }
    for spec in form["fields"]:
        key = spec["key"]
        value = _template_value(spec, values[key] if key in values and values[key] is not None
                                else spec["default"])
        if spec["required"] and not str(value).strip():
            raise DocumentRuleError(f"{spec['label']} is required.", "Required field")
        context[key] = value
        if spec["indent"] and str(value):
            context[key] = textwrap.indent(str(value), " " * spec["indent"],
                                           lambda line: bool(line.strip()))
    try:
        body = render_template_body(template["body_pattern"], context)
    except KeyError as exc:
        raise DocumentRuleError(
            f"The template uses a field it doesn't have: {exc}. Ask its author to fix it.",
            "Template body error",
        ) from None
    number_field = next(
        (field for field in template.get("fields", []) or [] if field.get("type") == "document_number"),
        None,
    )
    number = context.get(number_field["key"]) if number_field else None
    return {"template": template, "doc_type": form["doc_type"], "values": context,
            "body": body, "number": number}


def create_prepared(db, user, prepared):
    """Store a prepared template document and its typed row, in one transaction."""
    template = prepared["template"]
    doc_type = prepared["doc_type"]
    values = prepared["values"]
    actor_id = int(user["id"])
    with db.connect() as con:
        document_id = db.create_document(
            values["title"], doc_type, values["division"], values["clearance"],
            prepared["body"], actor_id,
            template_name=template["name"],
            template_number=prepared["number"] or None,
            created_at=values["timestamp"],
            connection=con,
        )
        if doc_type == "EXPERIMENT":
            db.add_experiment(
                document_id,
                values.get("project_name", values.get("project", template["name"])),
                values.get("report_number", values.get("report_no", "")),
                values.get("subject", ""),
                values.get("ability_classification", values.get("ability", "")),
                str(values.get("experiment_status", values.get("status", "PLANNED"))).upper(),
                actor_id, connection=con,
            )
        elif doc_type == "MISSION":
            db.add_mission(
                document_id,
                values.get("mission_code", template["name"]),
                str(values.get("mission_status", values.get("status", "PLANNED"))).upper(),
                int(values.get("allocation", 0) or 0),
                actor_id, connection=con,
            )
        elif doc_type == "REPORT":
            db.add_report(
                document_id,
                values.get("report_number", values.get("report_no", "")),
                values.get("operator_name", values.get("operator", user["display_name"])),
                values.get("subject", ""),
                str(values.get("report_status", values.get("status", "DRAFT"))).upper(),
                actor_id, connection=con,
            )
    return document_id


def create_from_template(db, user, template_name, title, division, clearance, timestamp, values):
    """NEW FROM TEMPLATE. ``template_name`` may also be the template row itself."""
    template = _find_template(db, template_name)
    prepared = prepare_from_template(user, template, title, division, clearance, timestamp, values)
    return create_prepared(db, user, prepared)


def validate_template(name, fields, body_pattern):
    """The TEMPLATE editor's checks (DocumentRuleError, ``.title`` = PC heading)."""
    if not _TEMPLATE_NAME.fullmatch(str(name).strip()):
        raise DocumentRuleError(
            "Use a name beginning with a letter and containing only letters, numbers, or underscores.",
            "Invalid template name",
        )
    if not fields:
        raise DocumentRuleError("Add at least one template field.", "Template fields")
    if not str(body_pattern).strip():
        raise DocumentRuleError("The document body cannot be empty.", "Document body")
    unknown = unknown_template_fields(fields, str(body_pattern))
    if unknown:
        raise DocumentRuleError(
            "These fields are not available in this template: "
            f"{', '.join(unknown)}. Use FIELD to insert an existing field.",
            "Unknown fields",
        )
    for field in fields:
        options = field.get("options", [])
        if options is None:
            options = []
        if (not isinstance(options, list) or not all(
                isinstance(o, (str, int, float)) and not isinstance(o, bool) for o in options)):
            raise DocumentRuleError(f"Field {field.get('key', '')} options must be a list.",
                                    "Template fields")
    if sum(field.get("type") == "document_number" for field in fields) > 1:
        raise DocumentRuleError("A template can contain only one document-number field.",
                                "Document number")


def save_template(db, actor_id, name, doc_type, fields, body_pattern):
    validate_template(name, fields, body_pattern)
    return db.save_template(name, doc_type, fields, body_pattern, actor_id)
