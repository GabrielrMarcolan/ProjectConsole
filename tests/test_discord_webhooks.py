import unittest
from unittest.mock import patch

from app.discord_webhooks import build_developer_payload, build_payload, send_webhook


class DiscordWebhookTests(unittest.TestCase):
    def test_payload_includes_mission_details_and_outcome(self):
        payload = build_payload("mission_resolved", {
            "title": "Lost Archive", "description": "Recover files",
            "plot": "12", "danger": "HIGH", "outcome": "SUCCESS",
            "rewards": "DATA=4",
        })
        embed = payload["embeds"][0]
        self.assertIn("Concluída", payload["embeds"][1]["title"])
        self.assertIn("Recover files", embed["description"])
        self.assertIn("RISCO ALTO", embed["description"])
        self.assertEqual(payload["content"].splitlines()[0], "@everyone")

    def test_operation_briefing_uses_cctv_template_and_separate_completion_embed(self):
        payload = build_payload("operation_briefing", {
            "data": 7, "resources": 12,
            "missions": [{"title": "Resgate: Elfo Negro", "description": "Warehouse report",
                           "danger": "EXTREME", "relocation_risk": "LOW", "briefing_type": "AUTO",
                           "recon_vehicle_count": 1, "recon_armed_count": 2,
                           "completed_at": "2026-10-26", "plot_owner": "LSH", "extracted_at": None,
                           "intel": "Observed activity", "inferential_report": "Possible anomaly"}]
        })
        self.assertIn("__Dados:__** 7", payload["content"])
        self.assertIn("__Recursos:__** 12", payload["content"])
        self.assertEqual(len(payload["embeds"]), 2)
        self.assertTrue(payload["embeds"][0]["title"].startswith("[AUTO]"))
        self.assertIn("Frequência de dados", payload["embeds"][1]["title"])

    def test_developer_webhook_uses_a_distinct_status_summary(self):
        payload = build_developer_payload("operation_briefing", {
            "operation_title": "Night shift",
            "missions": [{"title": "Rescue", "briefing_type": "AUTO", "plot_name": "12"}],
        })
        self.assertIn("DEV UPDATE", payload["embeds"][0]["title"])
        self.assertIn("Night shift", payload["embeds"][0]["description"])
        self.assertIn("AUTO", payload["embeds"][0]["description"])

    def test_webhook_is_noop_when_not_configured(self):
        with patch("app.discord_webhooks.get_webhook_url", return_value=""):
            self.assertFalse(send_webhook("mission_created", {"title": "Example"}))


if __name__ == "__main__":
    unittest.main()
