import unittest

from app.config import FuyaoConfig
from app.fuyao_client import FuyaoClient


class TestFuyaoClient(unittest.TestCase):
    def test_parse_list_data(self) -> None:
        payload = {
            "code": 0,
            "data": [
                {"nav_date": "2026-11-28", "unit_nav": "1.2345"},
                {"nav_date": "2026-11-27", "unit_nav": 1.21},
            ],
        }
        records = FuyaoClient._parse_nav_response(payload, "000001.OF")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].date, "2026-11-27")
        self.assertAlmostEqual(records[0].unit_nav, 1.21)
        self.assertEqual(records[1].date, "2026-11-28")
        self.assertAlmostEqual(records[1].unit_nav, 1.2345)

    def test_parse_nested_items(self) -> None:
        payload = {
            "code": 200,
            "data": {
                "items": [{"date": "2026-11-30T00:00:00", "unitNav": "2.05"}],
            },
        }
        records = FuyaoClient._parse_nav_response(payload, "000001.OF")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].date, "2026-11-30")
        self.assertAlmostEqual(records[0].unit_nav, 2.05)

    def test_parse_fuyao_item_with_ms_timestamp(self) -> None:
        payload = {
            "code": 0,
            "message": "success",
            "data": {
                "timestamp": 1795708800000,
                "item": [
                    {"nav_date": 1764086400000, "unit_nav": 1.7874},
                    {"nav_date": 1795708800000, "unit_nav": 1.7726},
                ],
            },
        }
        records = FuyaoClient._parse_nav_response(payload, "016701.OF")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].date, "2025-11-26")
        self.assertAlmostEqual(records[0].unit_nav, 1.7874)
        self.assertEqual(records[1].date, "2026-11-27")
        self.assertAlmostEqual(records[1].unit_nav, 1.7726)

    def test_invalid_range_raises(self) -> None:
        client = FuyaoClient(FuyaoConfig(api_key="test"))
        with self.assertRaises(ValueError):
            client.fetch_unit_nav("000001.OF", date_range="invalid")


if __name__ == "__main__":
    unittest.main()
