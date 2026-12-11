"""12.x phones stage 7a: the DOCUMENTS rules live in app/documents.py (no Qt), so the
PC screen and the phone endpoints share them. These pin what the PC did before."""
import _sandbox  # noqa: F401  (temp LOCALAPPDATA + memory keyring)
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

from database import LSHDatabase  # noqa: E402
import documents  # noqa: E402


class DocumentRulesTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.db = LSHDatabase(Path(self.folder.name) / "x.sqlite3")
        self.gm = self._user("gm", "GM", role="ADMIN", clearance=5)
        self.low_admin = self._user("moon", "Moon", role="MOON", clearance=2)
        self.ana = self._user("ana", "Ana", clearance=3, division="PESQUISA")
        self.bia = self._user("bia", "Bia", clearance=2, division="CONQUISTA")
        self.nod = self._user("nod", "Nod", clearance=4)          # no division
        self.boss = self._user("boss", "Boss", clearance=4, division="PESQUISA")

    def tearDown(self):
        self.folder.cleanup()

    def _user(self, username, name, role="AGENT", clearance=1, division=None):
        uid = self.db.create_user(username, name, "secure-password-000", rank="AGENTE",
                                  role=role, clearance=clearance, division=division)
        return dict(self.db.get_user(uid))

    def _doc(self, title, division="GENERAL", clearance=1, doc_type="GENERAL"):
        return self.db.create_document(title, doc_type, division, clearance, "body",
                                       int(self.gm["id"]))

    # --- template helpers moved from qt_app -------------------------------
    def test_template_render_and_unknown_fields(self):
        self.assertIn("timestamp", documents.TEMPLATE_CONTEXT_FIELDS)
        body = documents.render_template_body(
            "{title} | {Status: OK} | {{x}} | {title.x} | {n}", {"title": "T", "n": 3})
        self.assertEqual(body, "T | {Status: OK} | {x} | {title.x} | 3")
        with self.assertRaises(KeyError):
            documents.render_template_body("{missing}", {"title": "x"})
        self.assertEqual(
            documents.unknown_template_fields([{"key": "report_no"}],
                                              "{title}\n{report_no}\n{subject}\n{details}"),
            ["details", "subject"],
        )

    def test_qt_app_reexports_the_logic(self):
        try:
            import qt_app
        except Exception as exc:  # pragma: no cover - Qt not available
            self.skipTest(f"Qt unavailable: {exc}")
        self.assertIs(qt_app.render_template_body, documents.render_template_body)
        self.assertIs(qt_app.TEMPLATE_CONTEXT_FIELDS, documents.TEMPLATE_CONTEXT_FIELDS)

    # --- access ------------------------------------------------------------
    def test_access_matrix(self):
        general = self._doc("General", "GENERAL", 1)
        pesq3 = self._doc("Pesq3", "PESQUISA", 3)
        pesq4 = self._doc("Pesq4", "PESQUISA", 4)
        conq1 = self._doc("Conq1", "CONQUISTA", 1)
        gone = self._doc("Gone", "GENERAL", 1)
        self.db.delete_document(gone, int(self.gm["id"]))
        expect = {
            "gm": {general, pesq3, pesq4, conq1},
            "low_admin": {general, pesq3, pesq4, conq1},   # admins see all, any clearance
            "ana": {general, pesq3},                       # own division up to L3
            "bia": {general, conq1},
            "nod": {general},                              # no division: GENERAL only
        }
        for who, allowed in expect.items():
            user = getattr(self, who)
            for doc_id in (general, pesq3, pesq4, conq1, gone, 9999):
                if doc_id in allowed:
                    doc = documents.get_accessible_document(self.db, user, doc_id)
                    self.assertEqual(int(doc["id"]), doc_id)
                else:
                    with self.assertRaises(PermissionError) as caught:
                        documents.get_accessible_document(self.db, user, doc_id)
                    self.assertEqual(str(caught.exception), "Document not found or access denied.")

    def test_resolve_reference_by_id_template_title_and_legacy_name(self):
        doc_id = self._doc("Field Notes", "PESQUISA", 2)
        with self.db.connect() as con:
            con.execute("UPDATE documents SET legacy_name=? WHERE id=?", ("field-notes.txt", doc_id))
        self.db.save_template("CASE", "GENERAL", [{"key": "n", "label": "N", "type": "document_number"}],
                              "{title} {n}", int(self.gm["id"]))
        numbered = documents.create_from_template(
            self.db, self.gm, "CASE", "Numbered", "GENERAL", 1, "", {"n": 17})
        ana = self.ana
        for ref, expected in ((str(doc_id), doc_id), ("Field Notes", doc_id),
                              ("field notes", doc_id), ("'Field Notes'", doc_id),
                              ("field-notes.txt", doc_id), ("field-notes", doc_id),
                              ("case:17", numbered), ("CASE:17", numbered)):
            self.assertEqual(int(documents.resolve_document_reference(self.db, ana, ref)["id"]),
                             expected, ref)
        for ref in ("Nothing here", "CASE:99", "9999"):
            with self.assertRaises(PermissionError):
                documents.resolve_document_reference(self.db, ana, ref)
        with self.assertRaises(PermissionError):       # other division
            documents.resolve_document_reference(self.db, self.bia, str(doc_id))

    # --- typed documents -----------------------------------------------------
    def test_document_form(self):
        form = documents.document_form(self.ana)
        self.assertEqual(form["doc_types"], ["GENERAL", "PERSONNEL", "EXPERIMENT", "MISSION", "REPORT"])
        self.assertEqual(form["divisions"], ["GENERAL", "CONQUISTA", "PESQUISA", "RECONHECIMENTO"])
        self.assertEqual((form["clearance_max"], form["default_clearance"]), (3, 3))
        self.assertEqual(form["ranks"][0], "RECRUTA")
        self.assertEqual(documents.document_form(self.bia)["default_clearance"], 2)
        self.assertEqual(documents.document_form(self.low_admin)["clearance_max"], 5)
        report = {f["key"]: f for f in form["typed_fields"]["REPORT"]}
        self.assertEqual(report["report_status"]["default"], "DRAFT")
        self.assertEqual(report["operator_name"]["default"], "Ana")
        mission = {f["key"]: f for f in form["typed_fields"]["MISSION"]}
        self.assertEqual(mission["mission_status"]["default"], "PLANNED")
        self.assertEqual(mission["allocation"]["default"], 0)
        self.assertEqual(form["typed_fields"]["GENERAL"], [])
        self.assertEqual(set(documents.TYPED_FIELDS),
                         {"PERSONNEL", "EXPERIMENT", "MISSION", "REPORT"})

    def test_create_typed_document_per_type(self):
        actor = self.ana
        general = documents.create_typed_document(self.db, actor, "Gen", "GENERAL", "GENERAL", 2,
                                                  "text", {})
        self.assertEqual(self.db.get_document(general)["clearance"], 2)
        person = documents.create_typed_document(
            self.db, actor, "Pers", "PERSONNEL", "PESQUISA", 3, "text",
            {"personnel_code": "P-1", "full_name": "Zed", "personnel_rank": "AGENTE",
             "ability": "x", "credits": 7})
        exp = documents.create_typed_document(
            self.db, actor, "Exp", "EXPERIMENT", "PESQUISA", 1, "text",
            {"project_name": "Proj", "report_number": "R1", "subject": "S"})
        mis = documents.create_typed_document(
            self.db, actor, "Mis", "MISSION", "GENERAL", 1, "text",
            {"mission_code": "M-1", "allocation": "12"})
        rep = documents.create_typed_document(
            self.db, actor, "Rep", "REPORT", "GENERAL", 1, "text", {"subject": "S"})
        with self.db.connect() as con:
            p = con.execute("SELECT * FROM personnel WHERE document_id=?", (person,)).fetchone()
            self.assertEqual((p["personnel_code"], p["rank"], int(p["requisition_credits"])),
                             ("P-1", "AGENTE", 7))
            e = con.execute("SELECT * FROM experiments WHERE document_id=?", (exp,)).fetchone()
            self.assertEqual((e["project_name"], e["status"]), ("Proj", "PLANNED"))
            m = con.execute("SELECT * FROM missions WHERE document_id=?", (mis,)).fetchone()
            self.assertEqual((m["mission_code"], m["status"], int(m["requisition_allocation"])),
                             ("M-1", "PLANNED", 12))
            r = con.execute("SELECT * FROM reports WHERE document_id=?", (rep,)).fetchone()
            self.assertEqual((r["operator_name"], r["status"]), ("Ana", "DRAFT"))

    def test_create_typed_document_refusals_roll_back(self):
        with self.assertRaises(PermissionError):           # above own clearance
            documents.create_typed_document(self.db, self.bia, "X", "GENERAL", "GENERAL", 3, "t", {})
        with self.assertRaises(ValueError):                # personnel needs a real division
            documents.create_typed_document(self.db, self.gm, "P", "PERSONNEL", "GENERAL", 1, "t", {})
        with self.assertRaises(ValueError):
            documents.create_typed_document(self.db, self.gm, "M", "MISSION", "GENERAL", 1, "t",
                                            {"allocation": "lots"})
        titles = [row["title"] for row in self.db.list_documents(self.gm)]
        self.assertNotIn("P", titles)
        self.assertNotIn("M", titles)

    # --- templates ------------------------------------------------------------
    def _template(self, name="CASE", doc_type="REPORT", fields=None, body=None):
        fields = fields if fields is not None else [
            {"key": "num", "label": "Number", "type": "document_number", "required": True},
            {"key": "notes", "label": "Notes", "type": "multiline", "indent": 2},
            {"key": "sev", "label": "Severity", "type": "choice", "options": ["LOW", "HIGH"],
             "default": "HIGH"},
            {"key": "subject", "label": "Subject", "type": "text", "required": True},
            {"key": "count", "label": "Count", "type": "number", "default": "5"},
        ]
        body = body or "{title}|{num}|{notes}|{sev}|{subject}|{count}|{created_by}|{clearance_name}"
        self.db.save_template(name, doc_type, fields, body, int(self.gm["id"]))
        return self.db.get_template(name)

    def test_template_form(self):
        template = self._template()
        form = documents.template_form(self.ana, template)
        self.assertEqual(form["doc_type"], "REPORT")
        self.assertEqual(form["divisions"], ["GENERAL", "PESQUISA"])
        self.assertEqual(form["default_division"], "PESQUISA")
        self.assertEqual((form["clearance_max"], form["default_clearance"]), (3, 3))
        self.assertTrue(form["timestamp"])
        fields = {f["key"]: f for f in form["fields"]}
        self.assertEqual(list(fields), ["num", "notes", "sev", "subject", "count"])
        self.assertEqual((fields["num"]["min"], fields["num"]["default"]), (1, 1))
        self.assertEqual(fields["sev"]["default"], "HIGH")
        self.assertEqual(fields["sev"]["options"], ["LOW", "HIGH"])
        self.assertEqual(fields["count"]["default"], 5)
        self.assertTrue(fields["subject"]["required"])
        self.assertEqual(documents.template_form(self.nod, template)["divisions"], ["GENERAL"])
        self.assertEqual(documents.template_form(self.low_admin, template)["clearance_max"], 2)
        self.assertEqual(len(documents.template_form(self.gm, template)["divisions"]), 4)
        personnel = self._template("PERS", "PERSONNEL", [{"key": "a", "label": "A"}], "{a}")
        self.assertEqual(documents.template_form(self.ana, personnel)["divisions"], ["PESQUISA"])
        with self.assertRaises(PermissionError) as caught:
            documents.template_form(self.nod, personnel)
        self.assertEqual(str(caught.exception),
                         "Assign this account to a division before creating personnel records.")
        custom = self._template("CUST", "CUSTOM", [{"key": "a", "label": "A"}], "{a}")
        self.assertEqual(documents.template_form(self.ana, custom)["doc_type"], "GENERAL")

    def test_create_from_template(self):
        self._template()
        doc_id = documents.create_from_template(
            self.db, self.ana, "CASE", "Case one", "PESQUISA", 2, "2026-01-02T03:04:05+00:00",
            {"num": 4, "notes": "a\n\nb", "subject": "Subj"})
        doc = self.db.get_document(doc_id)
        self.assertEqual(doc["body"], "Case one|4|  a\n\n  b|HIGH|Subj|5|Ana|RESTRICTED")
        self.assertEqual((doc["template_name"], int(doc["template_number"])), ("CASE", 4))
        self.assertEqual(doc["doc_type"], "REPORT")
        with self.db.connect() as con:
            r = con.execute("SELECT * FROM reports WHERE document_id=?", (doc_id,)).fetchone()
        self.assertEqual((r["subject"], r["operator_name"], r["status"]), ("Subj", "Ana", "DRAFT"))
        with self.assertRaises(ValueError) as caught:      # duplicate number
            documents.create_from_template(self.db, self.ana, "CASE", "Again", "GENERAL", 1, "",
                                           {"num": 4, "subject": "S"})
        self.assertIn("already used", str(caught.exception))
        with self.assertRaises(ValueError) as caught:      # required
            documents.create_from_template(self.db, self.ana, "CASE", "Again", "GENERAL", 1, "",
                                           {"num": 5, "subject": "  "})
        self.assertEqual(str(caught.exception), "Subject is required.")
        with self.assertRaises(PermissionError):          # division not allowed
            documents.create_from_template(self.db, self.ana, "CASE", "X", "CONQUISTA", 1, "",
                                           {"num": 6, "subject": "S"})
        with self.assertRaises(PermissionError):          # above own clearance
            documents.create_from_template(self.db, self.ana, "CASE", "X", "GENERAL", 4, "",
                                           {"num": 6, "subject": "S"})

    def test_create_from_template_unknown_key_and_case_insensitive_name(self):
        # A body saved before the unknown-field check existed.
        with self.db.connect() as con:
            con.execute("""INSERT INTO document_templates(name,doc_type,fields_json,body_pattern,
                           created_by,updated_at) VALUES('OLD','GENERAL',
                           '[{"key":"a","label":"A"}]','{a} {ghost}',?, '2026-01-01')""",
                        (int(self.gm["id"]),))
        with self.assertRaises(ValueError) as caught:
            documents.create_from_template(self.db, self.ana, "old", "T", "GENERAL", 1, "", {"a": "x"})
        self.assertEqual(str(caught.exception),
                         "The template uses a field it doesn't have: 'ghost'. Ask its author to fix it.")
        with self.assertRaises(ValueError):
            documents.create_from_template(self.db, self.ana, "NOPE", "T", "GENERAL", 1, "", {})

    def test_save_template_checks_unknown_fields_and_clearance(self):
        with self.assertRaises(ValueError) as caught:
            documents.save_template(self.db, int(self.gm["id"]), "T1", "GENERAL",
                                    [{"key": "a", "label": "A"}], "{a} {zz} {yy}")
        self.assertEqual(str(caught.exception),
                         "These fields are not available in this template: yy, zz. "
                         "Use FIELD to insert an existing field.")
        tid = documents.save_template(self.db, int(self.gm["id"]), "T1", "GENERAL",
                                      [{"key": "a", "label": "A"}], "{a} {title}")
        self.assertIsInstance(tid, int)
        with self.assertRaises(PermissionError):
            documents.save_template(self.db, int(self.ana["id"]), "T2", "GENERAL",
                                    [{"key": "a", "label": "A"}], "{a}")
        for name, fields, body in (("1bad", [{"key": "a", "label": "A"}], "{a}"),
                                   ("T3", [], "{title}"),
                                   ("T3", [{"key": "a", "label": "A"}], "  "),
                                   ("T3", [{"key": "a", "label": "A", "type": "document_number"},
                                           {"key": "b", "label": "B", "type": "document_number"}],
                                    "{a}")):
            with self.assertRaises(ValueError):
                documents.save_template(self.db, int(self.gm["id"]), name, "GENERAL", fields, body)

    def test_template_options_must_be_a_list(self):
        gm = int(self.gm["id"])
        for options in ("a,b", {"a": 1}, [["x"]], [None], 5):
            with self.assertRaises(ValueError) as caught:
                documents.save_template(self.db, gm, "T9", "GENERAL",
                                        [{"key": "a", "label": "A", "options": options}], "{a}")
            self.assertEqual(str(caught.exception), "Field a options must be a list.")
        documents.save_template(self.db, gm, "T9", "GENERAL",
                                [{"key": "a", "label": "A", "options": ["x", 2]}, {"key": "b", "label": "B"}],
                                "{a}{b}")

    def test_edit_delete_restore_wrappers_hide_the_reason(self):
        gm = int(self.gm["id"])
        other = self._doc("Elsewhere", division="CONQUISTA")
        high = self._doc("High", clearance=5)
        ok = self._doc("Mine")
        for target in (other, high, 99999):
            for call in (lambda t=target: documents.delete_document(self.db, self.ana, t),
                         lambda t=target: documents.edit_document(self.db, self.ana, t, "x", "y", 1)):
                with self.assertRaises(PermissionError) as caught:
                    call()
                self.assertEqual(str(caught.exception), documents.NOT_FOUND)
        self.assertIsNone(documents.edit_document(self.db, self.ana, ok, "Mine", "v2", 1))
        documents.delete_document(self.db, self.ana, ok)
        with self.assertRaises(PermissionError) as caught:
            documents.restore_document(self.db, self.ana, 99999)
        self.assertEqual(str(caught.exception), documents.ADMIN_REQUIRED)
        self.assertTrue(documents.restore_document(self.db, self.gm, ok))

    def test_resolve_huge_numbers_is_not_found(self):
        for ref in ("9" * 40, "T:" + "9" * 40):
            with self.assertRaises(PermissionError) as caught:
                documents.resolve_document_reference(self.db, self.gm, ref)
            self.assertEqual(str(caught.exception), documents.NOT_FOUND)

    def test_can_manage_templates(self):
        self.assertTrue(documents.can_manage_templates(self.gm))
        self.assertTrue(documents.can_manage_templates(self.low_admin))
        self.assertTrue(documents.can_manage_templates(self.nod))
        self.assertFalse(documents.can_manage_templates(self.ana))

    # --- admin-only views -------------------------------------------------------
    def test_history_and_trash_are_admin_only(self):
        doc_id = self._doc("Hist")
        self.db.edit_document(doc_id, "Hist 2", "new body", 1, int(self.gm["id"]))
        rows = documents.document_history(self.db, self.gm, doc_id)
        self.assertGreaterEqual(len(rows), 2)
        self.db.delete_document(doc_id, int(self.gm["id"]))
        trash = documents.trash(self.db, self.low_admin)
        self.assertEqual([int(row["id"]) for row in trash], [doc_id])
        for call in (lambda: documents.document_history(self.db, self.boss, doc_id),
                     lambda: documents.trash(self.db, self.boss)):
            with self.assertRaises(PermissionError) as caught:
                call()
            self.assertEqual(str(caught.exception), "Administrator privileges are required.")


if __name__ == "__main__":
    unittest.main()
