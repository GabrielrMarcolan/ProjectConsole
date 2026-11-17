import unittest
from unittest.mock import patch

from urllib.error import HTTPError

from app.discord_webhooks import (
    _safe_post_batch,
    build_developer_payload,
    build_payload,
    build_payloads,
    send_webhook,
)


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

    def test_long_briefings_stay_under_discords_6000_characters_per_message(self):
        briefing = "Um grupo armado ocupou o galpão das docas e mantém reféns. " * 10
        missions = [{"title": f"Resgate {i}", "description": briefing, "danger": "HIGH",
                     "threats": "Homens armados\nVeículos", "plot_name": "Docas",
                     "completed_at": "2026-10-26" if i % 3 == 0 else None, "intel": "x" * 900,
                     "inferential_report": "y" * 900} for i in range(9)]
        payloads = build_payloads("operation_briefing", {"missions": missions})

        def size(embed):
            return (len(embed.get("title", "")) + len(embed.get("description", ""))
                    + len(embed.get("footer", {}).get("text", "")))

        self.assertGreater(len(payloads), 1)
        self.assertTrue(all(sum(size(e) for e in p["embeds"]) <= 6000 for p in payloads))
        missions_posted = [e["title"] for p in payloads for e in p["embeds"] if "Frequência" not in e["title"]]
        self.assertEqual(len(missions_posted), 9)           # nothing dropped
        for payload in payloads:                            # a mission and its status stay together
            titles = [e["title"] for e in payload["embeds"]]
            self.assertFalse(titles[0].startswith("Frequência"))
        huge = build_payloads("mission_resolved", {"title": "T", "description": "z" * 4000,
                                                   "intel": "i" * 900, "inferential_report": "r" * 900})
        self.assertLessEqual(sum(size(e) for e in huge[0]["embeds"]), 6000)
        self.assertTrue(huge[0]["embeds"][0]["description"].endswith("…"))

    def test_operation_briefing_chunks_all_missions_into_discord_valid_messages(self):
        missions = [{"title": f"Mission {i}", "description": "Briefing", "danger": "LOW",
                     "plot_name": f"Plot {i}", "briefing_type": "MISSION"} for i in range(23)]
        payloads = build_payloads("operation_briefing", {"missions": missions})
        published_titles = [embed["title"] for payload in payloads for embed in payload["embeds"]]
        self.assertEqual(len(published_titles), 23)
        self.assertTrue(all(len(payload["embeds"]) <= 10 for payload in payloads))

    def test_auto_and_manual_recon_embeds_use_red_and_blue_colors(self):
        auto = build_payload("operation_briefing", {"missions": [{
            "title": "Auto report", "description": "Briefing", "danger": "LOW", "briefing_type": "AUTO"
        }]})["embeds"][0]
        manual = build_payload("operation_briefing", {"missions": [{
            "title": "Manual report", "description": "Briefing", "danger": "LOW", "briefing_type": "MANUAL"
        }]})["embeds"][0]
        self.assertEqual(auto["color"], 0xED4245)
        self.assertEqual(manual["color"], 0x3498DB)

    def test_recon_embed_uses_selected_registry_quantities_only(self):
        payload = build_payload("mission_available", {"title": "Recon", "description": "Observe",
            "enemy_entries_json": '[{"name":"Armored van","category":"VEHICLE","quantity":3}]'})
        description = payload["embeds"][0]["description"]
        self.assertIn("3 × **Armored van**", description)
        self.assertNotIn("Homens armados", description)

    def test_recommended_label_and_each_threat_line_are_formatted_individually(self):
        payload = build_payload("mission_available", {
            "title": "Formatting", "description": "Briefing", "danger": "HIGH",
            "threats": "Armed personnel\nUnidentified vehicle", "recommended_team": "2-3 agents",
        })
        description = payload["embeds"][0]["description"]
        self.assertIn("+ Armed personnel\n+ Unidentified vehicle", description)
        self.assertIn("= Recomendado 2-3 agents.", description)
        self.assertNotIn("Recomendado Esquadrão", description)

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

    def test_batch_delivery_reports_discord_http_errors_without_revealing_url(self):
        error = HTTPError(
            "https://discord.com/api/webhooks/private-token",
            401, "Unauthorized", {}, None,
        )
        reported = []
        with patch("app.discord_webhooks._post", side_effect=error):
            _safe_post_batch(
                "https://discord.com/api/webhooks/private-token",
                [{"content": "test"}],
                reported.append,
            )
        error.close()
        self.assertEqual(reported, ["HTTP 401"])
        self.assertNotIn("private-token", repr(reported))


if __name__ == "__main__":
    unittest.main()
