import tempfile
import unittest
import json
from pathlib import Path

from study.rail_qualification import collect, plan, verify_trip_fixture


class RailQualificationTests(unittest.TestCase):
    def test_historical_context_schedules_are_exact_80_20(self):
        first = plan("g822-115-29s")
        second = plan("d94-1012-60s")
        self.assertEqual((first["offered"], first["offered_reads"], first["offered_writes"],
                          first["offered_rate_exact"]), (575, 460, 115, "575/29"))
        self.assertEqual((second["offered"], second["offered_reads"], second["offered_writes"],
                          second["offered_rate_exact"]), (5060, 4048, 1012, "253/3"))
        self.assertEqual(first["interpretation"], "scenario target; not an observed Train Ticket arrival rate")

    def test_inventory_preflight_requires_exact_route_train_date_and_stock(self):
        class Fixtures:
            def item(self, op, tag, when):
                return {"path": "/search", "body": {"departureTime": when}}

            def ticket(self, method, path, body):
                self.assertions = (method, path, body)
                return [{"tripId": {"type": "G", "number": "1234"}, "trainTypeName": "GaoTieOne",
                         "startStation": "suzhou", "terminalStation": "shanghai", "economyClass": 1200}]

        class Load:
            fixtures = Fixtures()

        result = verify_trip_fixture(Load(), "2026-12-01", 1012)
        self.assertEqual(result["remaining_before"], 1200)
        self.assertEqual(result["seat_class"], "economy (seatType 3)")
        with self.assertRaisesRegex(ValueError, "required"):
            class LowInventory(Load):
                fixtures = Fixtures()

            LowInventory.fixtures.ticket = lambda *args: [{"tripId": "G1234", "trainTypeName": "GaoTieOne",
                "startStation": "suzhou", "terminalStation": "shanghai", "economyClass": 1011}]
            verify_trip_fixture(LowInventory(), "2026-12-01", 1012)

    def test_report_keeps_both_cells_when_deployment_artifacts_are_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "inputs"
            output = Path(temp) / "report"
            root.mkdir()
            collect(root, output, 123, 1, "sha")
            content = (output / "README.md").read_text(encoding="utf-8")
            self.assertIn("G822: 115 short seats sold", content)
            self.assertIn("D94/91: 1,012 reported seats", content)
            report = json.loads((output / "rail.json").read_text(encoding="utf-8"))
            self.assertEqual([cell["case"] for cell in report["cells"]], ["g822-115-29s", "d94-1012-60s"])
            self.assertTrue(all(cell["status"] == "unresolved" for cell in report["cells"]))


if __name__ == "__main__":
    unittest.main()
