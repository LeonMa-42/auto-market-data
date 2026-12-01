import unittest

from app.config import FilterConfig
from app.db import filter_symbols, to_fuyao_code, to_ghostfolio_symbol


class TestSymbolUtils(unittest.TestCase):
    def test_to_fuyao_code(self) -> None:
        self.assertEqual(to_fuyao_code("GF_000001"), "000001.OF")
        self.assertEqual(to_fuyao_code("000001"), "000001.OF")
        self.assertEqual(to_fuyao_code("GF_025480.OF"), "025480.OF")

    def test_to_ghostfolio_symbol(self) -> None:
        self.assertEqual(to_ghostfolio_symbol("000001.OF"), "GF_000001")
        self.assertEqual(to_ghostfolio_symbol("GF_000001"), "GF_000001")
        self.assertEqual(to_ghostfolio_symbol("000001"), "GF_000001")

    def test_filter_symbols(self) -> None:
        filters = FilterConfig(
            exclude_symbols=["GF_CASH"],
            exclude_prefixes=["CUSTOM_"],
        )
        raw = ["GF_000001", "GF_CASH", "CUSTOM_HOUSE", "GF_000001", "GF_000002"]
        self.assertEqual(filter_symbols(raw, filters), ["GF_000001", "GF_000002"])


if __name__ == "__main__":
    unittest.main()
