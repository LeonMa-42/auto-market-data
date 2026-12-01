from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from app.config import AppConfig
from app.db import fetch_manual_symbols, filter_symbols, to_fuyao_code, to_ghostfolio_symbol
from app.fuyao_client import FuyaoClient
from app.ghostfolio_client import GhostfolioClient
from app.state_store import FundMetadata, StateStore
from app.trading_day import is_trading_day, previous_trading_day, today_in_timezone

logger = logging.getLogger(__name__)


@dataclass
class SyncResult:
    target_date: date
    processed_symbols: list[str] = field(default_factory=list)
    updated_symbols: list[str] = field(default_factory=list)
    skipped_already_synced: list[str] = field(default_factory=list)
    missing_today_symbols: list[str] = field(default_factory=list)
    failed_symbols: dict[str, str] = field(default_factory=dict)
    records_pushed: int = 0
    skipped_non_trading_day: bool = False

    @property
    def retry_candidates(self) -> list[str]:
        """Symbols that either failed or do not yet have their expected NAV."""
        seen: set[str] = set()
        candidates: list[str] = []
        for sym in [*self.missing_today_symbols, *self.failed_symbols.keys()]:
            if sym not in seen:
                seen.add(sym)
                candidates.append(sym)
        return candidates


class SyncService:
    """Coordinates reading symbols, caching metadata/state in SQLite, fetching NAV, and pushing to Ghostfolio."""

    def __init__(
        self,
        config: AppConfig,
        fuyao_client: FuyaoClient | None = None,
        ghostfolio_client: GhostfolioClient | None = None,
        state_store: StateStore | None = None,
    ) -> None:
        self._config = config
        self._fuyao = fuyao_client or FuyaoClient(config.fuyao)
        self._ghostfolio = ghostfolio_client or GhostfolioClient(config.ghostfolio)
        self._state = state_store or StateStore(config.storage.sqlite_path)
        self._qdii_quota_cache: set[str] | None = None

    def resolve_symbols(self, explicit_symbols: list[str] | None = None) -> list[str]:
        """Resolve target Ghostfolio symbols either from CLI args or PostgreSQL."""
        if explicit_symbols:
            normalized = [to_ghostfolio_symbol(s) for s in explicit_symbols if s.strip()]
            return filter_symbols(normalized, self._config.filters)
        return fetch_manual_symbols(self._config.database, self._config.filters)

    def _is_metadata_fresh(self, meta: FundMetadata) -> bool:
        ttl_days = self._config.storage.metadata_ttl_days
        if ttl_days <= 0:
            return False
        try:
            updated = datetime.fromisoformat(meta.updated_at)
            if updated.tzinfo is None:
                updated = updated.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - updated) < timedelta(days=ttl_days)
        except ValueError:
            return False

    def _get_qdii_quota_set(self) -> set[str]:
        if self._qdii_quota_cache is None:
            try:
                self._qdii_quota_cache = self._fuyao.fetch_qdii_thscodes()
            except Exception as exc:
                logger.warning("Failed to fetch Fuyao QDII quota list (fallback to profile name): %s", exc)
                self._qdii_quota_cache = set()
        return self._qdii_quota_cache

    def _get_or_refresh_metadata(self, gf_symbol: str, fuyao_code: str) -> FundMetadata:
        cached = self._state.get_fund_metadata(gf_symbol)
        if cached and self._is_metadata_fresh(cached):
            return cached

        fund_name = ""
        is_qdii = False
        try:
            fund_name, is_qdii = self._fuyao.fetch_fund_profile(fuyao_code)
        except Exception as exc:
            logger.warning("Failed to fetch profile for %s (%s): %s", gf_symbol, fuyao_code, exc)

        if not is_qdii and fuyao_code in self._get_qdii_quota_set():
            is_qdii = True

        return self._state.upsert_fund_metadata(
            symbol=gf_symbol,
            thscode=fuyao_code,
            fund_name=fund_name,
            is_qdii=is_qdii,
        )

    def _expected_nav_date(self, current_date: date, is_qdii: bool) -> str:
        if is_qdii:
            delay = self._config.schedule.qdii_delay_trading_days
            return previous_trading_day(current_date, steps=delay).isoformat()
        return current_date.isoformat()

    def sync(
        self,
        symbols: list[str] | None = None,
        date_range: str | None = None,
        force: bool = False,
        target_date: date | None = None,
    ) -> SyncResult:
        """Sync NAV data for target symbols.

        In daily latest mode (date_range is None and not force):
        - Skips symbols whose cached last_nav_date already satisfies the expected date.
        - Uses T - qdii_delay_trading_days as expected date for QDII funds.
        """
        current_date = target_date or today_in_timezone(self._config.schedule.timezone)
        result = SyncResult(target_date=current_date)

        if (
            date_range is None
            and not force
            and self._config.schedule.skip_non_trading_days
            and not is_trading_day(current_date)
        ):
            logger.info("%s is not a trading day; skipping sync.", current_date.isoformat())
            result.skipped_non_trading_day = True
            return result

        target_symbols = self.resolve_symbols(symbols)
        if not target_symbols:
            logger.warning("No target symbols found to sync.")
            return result

        logger.info(
            "Starting sync for %d symbol(s) (range=%s, target_date=%s, force=%s)",
            len(target_symbols),
            date_range or "latest",
            current_date.isoformat(),
            force,
        )

        for gf_symbol in target_symbols:
            result.processed_symbols.append(gf_symbol)
            fuyao_code = to_fuyao_code(gf_symbol)

            try:
                meta = self._get_or_refresh_metadata(gf_symbol, fuyao_code)
                expected_date = self._expected_nav_date(current_date, meta.is_qdii)
                sync_state = self._state.get_sync_state(gf_symbol)

                if (
                    date_range is None
                    and not force
                    and sync_state
                    and sync_state.last_nav_date
                    and sync_state.last_nav_date >= expected_date
                ):
                    logger.info(
                        "Skipping %s (%s): already synced up to %s (expected >= %s, qdii=%s)",
                        gf_symbol,
                        fuyao_code,
                        sync_state.last_nav_date,
                        expected_date,
                        meta.is_qdii,
                    )
                    result.skipped_already_synced.append(gf_symbol)
                    continue

                records = self._fuyao.fetch_unit_nav(fuyao_code, date_range=date_range)
                if not records:
                    logger.warning("No NAV records returned for %s (%s)", gf_symbol, fuyao_code)
                    if date_range is None:
                        result.missing_today_symbols.append(gf_symbol)
                    continue

                latest_date = records[-1].date
                if (
                    date_range is None
                    and not force
                    and sync_state
                    and sync_state.last_nav_date
                    and latest_date <= sync_state.last_nav_date
                ):
                    logger.info(
                        "No newer NAV for %s (%s): upstream latest=%s, cached=%s",
                        gf_symbol,
                        fuyao_code,
                        latest_date,
                        sync_state.last_nav_date,
                    )
                else:
                    pushed = self._ghostfolio.upsert_market_data(gf_symbol, records)
                    result.records_pushed += pushed
                    result.updated_symbols.append(gf_symbol)
                    self._state.update_sync_state(gf_symbol, latest_date)
                    logger.info(
                        "Synced %s (%s, qdii=%s): pushed %d record(s), latest=%s (unit_nav=%s)",
                        gf_symbol,
                        fuyao_code,
                        meta.is_qdii,
                        pushed,
                        latest_date,
                        records[-1].unit_nav,
                    )

                if date_range is None and latest_date < expected_date:
                    logger.info(
                        "%s latest NAV date is %s (< expected %s, qdii=%s); queued for retry.",
                        gf_symbol,
                        latest_date,
                        expected_date,
                        meta.is_qdii,
                    )
                    result.missing_today_symbols.append(gf_symbol)

            except Exception as exc:
                logger.exception("Failed to sync %s (%s): %s", gf_symbol, fuyao_code, exc)
                result.failed_symbols[gf_symbol] = str(exc)

        logger.info(
            "Sync finished: processed=%d, skipped_cached=%d, updated=%d, pushed=%d, missing=%d, failed=%d",
            len(result.processed_symbols),
            len(result.skipped_already_synced),
            len(result.updated_symbols),
            result.records_pushed,
            len(result.missing_today_symbols),
            len(result.failed_symbols),
        )
        return result
