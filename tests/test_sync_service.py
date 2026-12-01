import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

from app.config import AppConfig, ScheduleConfig, StorageConfig
from app.fuyao_client import NavRecord
from app.state_store import StateStore
from app.sync_service import SyncService


class TestSyncService(unittest.TestCase):
    def _make_service(
        self, tmp_dir: str, fuyao: MagicMock, ghostfolio: MagicMock
    ) -> tuple[SyncService, StateStore]:
        db_path = Path(tmp_dir) / "state.db"
        cfg = AppConfig(
            schedule=ScheduleConfig(skip_non_trading_days=False, qdii_delay_trading_days=2),
            storage=StorageConfig(sqlite_path=str(db_path), metadata_ttl_days=30),
        )
        store = StateStore(db_path)
        return SyncService(cfg, fuyao_client=fuyao, ghostfolio_client=ghostfolio, state_store=store), store

    def test_retry_candidates_when_nav_is_stale_and_skip_when_synced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fuyao = MagicMock()
            ghostfolio = MagicMock()

            fuyao.fetch_fund_profile.side_effect = lambda code: (
                ("国内基金A", False) if code == "000001.OF" else ("国内基金B", False)
            )
            fuyao.fetch_qdii_thscodes.return_value = set()

            def fake_fetch(thscode: str, date_range: str | None = None):
                if thscode == "000001.OF":
                    return [NavRecord(date="2026-12-01", unit_nav=1.5)]
                return [NavRecord(date="2026-11-30", unit_nav=2.0)]

            fuyao.fetch_unit_nav.side_effect = fake_fetch
            ghostfolio.upsert_market_data.return_value = 1

            service, _ = self._make_service(tmp, fuyao, ghostfolio)
            result = service.sync(
                symbols=["GF_000001", "GF_000002"],
                date_range=None,
                force=False,
                target_date=date(2026, 12, 1),
            )

            self.assertEqual(result.records_pushed, 2)
            self.assertEqual(result.updated_symbols, ["GF_000001", "GF_000002"])
            self.assertEqual(result.missing_today_symbols, ["GF_000002"])
            self.assertEqual(result.retry_candidates, ["GF_000002"])

            # Second run on the same day: GF_000001 should be skipped from SQLite cache
            fuyao.fetch_unit_nav.reset_mock()
            ghostfolio.upsert_market_data.reset_mock()

            result2 = service.sync(
                symbols=["GF_000001", "GF_000002"],
                date_range=None,
                force=False,
                target_date=date(2026, 12, 1),
            )
            self.assertEqual(result2.skipped_already_synced, ["GF_000001"])
            # GF_000002 was fetched again, but since upstream latest == cached 2026-11-30, no duplicate push
            self.assertEqual(fuyao.fetch_unit_nav.call_count, 1)
            self.assertEqual(ghostfolio.upsert_market_data.call_count, 0)
            self.assertEqual(result2.retry_candidates, ["GF_000002"])

    def test_qdii_fund_uses_t_minus_2_trading_days_and_no_retry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fuyao = MagicMock()
            ghostfolio = MagicMock()

            fuyao.fetch_fund_profile.return_value = ("纳斯达克100(QDII)A", True)
            fuyao.fetch_qdii_thscodes.return_value = set()
            # 2026-12-01 is Tuesday; 2 trading days prior is Friday 2026-11-27
            fuyao.fetch_unit_nav.return_value = [NavRecord(date="2026-11-27", unit_nav=1.88)]
            ghostfolio.upsert_market_data.return_value = 1

            service, store = self._make_service(tmp, fuyao, ghostfolio)
            result = service.sync(
                symbols=["GF_018966"],
                date_range=None,
                force=False,
                target_date=date(2026, 12, 1),
            )

            self.assertEqual(result.updated_symbols, ["GF_018966"])
            self.assertEqual(result.missing_today_symbols, [])
            self.assertEqual(result.retry_candidates, [])

            meta = store.get_fund_metadata("GF_018966")
            self.assertIsNotNone(meta)
            self.assertTrue(meta.is_qdii)

            # Subsequent run on the same day should skip QDII fund completely
            fuyao.fetch_unit_nav.reset_mock()
            result2 = service.sync(
                symbols=["GF_018966"],
                date_range=None,
                force=False,
                target_date=date(2026, 12, 1),
            )
            self.assertEqual(result2.skipped_already_synced, ["GF_018966"])
            self.assertEqual(fuyao.fetch_unit_nav.call_count, 0)


if __name__ == "__main__":
    unittest.main()
