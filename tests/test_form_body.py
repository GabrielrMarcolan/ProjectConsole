import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from main import (
    all_fields_test_template, audit_display_identity, find_duplicate_field_key,
    format_document_body, render_body_pattern,
)


class BodyPatternTests(unittest.TestCase):
    def test_replaces_known_fields_and_leaves_missing_fields_blank(self):
        rendered = render_body_pattern(
            "Title: {title}\nDivision: {division}\n{unknown}",
            {"title": "Field Notes", "division": "PESQUISA"},
        )

        self.assertEqual(rendered, "Title: Field Notes\nDivision: PESQUISA\n")

    def test_field_indentation_is_applied_to_each_nonblank_line(self):
        rendered = render_body_pattern(
            "Review:\n{review}",
            {"review": "Line one\n\nLine two"},
            [{"key": "review", "indent": 4}],
        )

        self.assertEqual(rendered, "Review:\n    Line one\n\n    Line two")

    def test_each_field_keeps_its_own_indentation_when_opened(self):
        rendered = render_body_pattern(
            "{first}\n{second}",
            {"first": "Alpha\nBeta", "second": "Gamma\nDelta"},
            [{"key": "first", "indent": 2}, {"key": "second", "indent": 8}],
        )
        opened = format_document_body(rendered, width=88)

        self.assertEqual(opened, "  Alpha\n  Beta\n        Gamma\n        Delta")

    def test_document_body_wraps_long_lines_without_collapsing_paragraphs(self):
        body = "A " + "word " * 20 + "\n\nSecond paragraph."
        rendered = format_document_body(body, width=24)

        self.assertEqual(rendered.count("\n\n"), 1)
        self.assertTrue(all(len(line) <= 24 for line in rendered.splitlines() if line))

    def test_wrapping_preserves_existing_indentation(self):
        rendered = format_document_body("  " + "word " * 10 + "\n        nested", width=24)

        self.assertTrue(rendered.startswith("  word"))
        self.assertIn("\n        nested", rendered)
        self.assertTrue(all(len(line) <= 24 for line in rendered.splitlines() if line))

    def test_all_fields_test_template_covers_custom_field_types_and_choice_default(self):
        template = all_fields_test_template()
        fields = template["fields"]
        self.assertTrue({"text", "multiline", "number", "document_number", "choice"}.issubset(
            {field["type"] for field in fields}
        ))
        indented_fields = [field for field in fields if field.get("indent")]
        self.assertEqual({field["indent"] for field in indented_fields}, {2, 4, 8})
        self.assertEqual(
            next(field for field in fields if field["key"] == "classification")["default"],
            "RESTRICTED",
        )
        self.assertEqual(
            next(field for field in fields if field["key"] == "optional_choice")["default"],
            "",
        )
        options = next(field for field in fields if field["key"] == "classification")["options"]
        self.assertEqual(options, ["STANDARD", "RESTRICTED", "CONFIDENTIAL", "CLASSIFIED", "TOP SECRET"])

    def test_all_fields_test_preview_exercises_indentation_values(self):
        template = all_fields_test_template()
        context = {
            field["key"]: field.get("default", "")
            for field in template["fields"]
        }
        body = render_body_pattern(template["body_pattern"], context, template["fields"])

        for spaces, key in ((2, "Text (2)"), (4, "Text (4)"), (8, "Text (8)")):
            self.assertIn(f"{key}: {' ' * spaces}", body)
            self.assertIn(f"{' ' * spaces}Single line", body)
        self.assertIn("Choice: RESTRICTED", body)

    def test_editing_field_does_not_conflict_with_its_own_key(self):
        fields = [{"key": "review", "label": "Review"}]

        self.assertIsNone(find_duplicate_field_key(fields, "Review", editing_index=0))
        self.assertEqual(find_duplicate_field_key(fields, "REVIEW"), 0)

    def test_moon_identity_and_role_are_hidden_from_other_audit_viewers(self):
        actor, details = audit_display_identity(
            "moon-operator", "MOON", "username=moon-operator; role=MOON", "ADMIN"
        )

        self.assertEqual(actor, "CLASSIFIED")
        self.assertNotIn("MOON", details)

    def test_moon_can_see_its_own_audit_identity(self):
        actor, details = audit_display_identity(
            "moon-operator", "MOON", "role=MOON", "MOON"
        )

        self.assertEqual(actor, "moon-operator")
        self.assertEqual(details, "role=MOON")


if __name__ == "__main__":
    unittest.main()
