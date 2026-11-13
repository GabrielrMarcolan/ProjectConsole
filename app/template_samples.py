"""Built-in sample document templates (no UI imports, safe for any front end)."""
from __future__ import annotations

ALL_FIELDS_TEST_NAME = "ALLFIELDSTEST"


def all_fields_test_template():
    """Return a representative template for exercising every custom field type."""
    return {
        "name": ALL_FIELDS_TEST_NAME,
        "fields": [
            {"key": "text_unindented", "label": "Text (0 spaces)", "type": "text",
             "default": "Single line, no indentation"},
            {"key": "text_indent_2", "label": "Text (2 spaces)", "type": "text",
             "default": "Single line, two spaces", "indent": 2},
            {"key": "text_indent_4", "label": "Text (4 spaces)", "type": "text",
             "default": "Single line, four spaces", "indent": 4},
            {"key": "text_indent_8", "label": "Text (8 spaces)", "type": "text",
             "default": "Single line, eight spaces", "indent": 8},
            {"key": "large_text_unindented", "label": "Large text (0 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5},
            {"key": "large_text_indent_2", "label": "Large text (2 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 2},
            {"key": "large_text_indent_4", "label": "Large text (4 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 4},
            {"key": "large_text_indent_8", "label": "Large text (8 spaces)",
             "type": "multiline", "default": "First line\nSecond line", "height": 5, "indent": 8},
            {"key": "quantity", "label": "Whole number", "type": "number", "default": "42"},
            {"key": "record_number", "label": "Document number",
             "type": "document_number", "required": True},
            {"key": "classification", "label": "Choice",
             "type": "choice", "options": ["STANDARD", "RESTRICTED", "CONFIDENTIAL",
                                            "CLASSIFIED", "TOP SECRET"],
             "default": "RESTRICTED"},
            {"key": "optional_choice", "label": "Choice (empty default)",
             "type": "choice", "options": ["Option A", "Option B", "Option C"],
             "default": ""},
        ],
        "body_pattern": (
            "ALL FIELD TYPES TEST\n"
            "Text (0): {text_unindented}\n"
            "Text (2): {text_indent_2}\n"
            "Text (4): {text_indent_4}\n"
            "Text (8): {text_indent_8}\n"
            "Large text (0): {large_text_unindented}\n"
            "Large text (2): {large_text_indent_2}\n"
            "Large text (4): {large_text_indent_4}\n"
            "Large text (8): {large_text_indent_8}\n"
            "Number: {quantity}\n"
            "Document number: {record_number}\n"
            "Choice: {classification}\n"
            "Choice (empty default): {optional_choice}\n"
            "Timestamp: {timestamp}\n"
        ),
    }
