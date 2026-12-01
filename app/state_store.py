from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class FundMetadata:
    symbol: str
    thscode: str
    fund_name: str
    is_qdii: bool
    updated_at: str


@dataclass(frozen=True)
class SyncState:
    symbol: str
    last_nav_date: str | None
    last_synced_at: str


class StateStore:
    """SQLite-backed local store for fund metadata (QDII flag) and sync state."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS fund_metadata (
                    symbol TEXT PRIMARY KEY,
                    thscode TEXT NOT NULL,
                    fund_name TEXT NOT NULL DEFAULT '',
                    is_qdii INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sync_state (
                    symbol TEXT PRIMARY KEY,
                    last_nav_date TEXT,
                    last_synced_at TEXT NOT NULL
                );
                """
            )

    def get_fund_metadata(self, symbol: str) -> FundMetadata | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT symbol, thscode, fund_name, is_qdii, updated_at FROM fund_metadata WHERE symbol = ?",
                (symbol,),
            ).fetchone()
        if not row:
            return None
        return FundMetadata(
            symbol=row["symbol"],
            thscode=row["thscode"],
            fund_name=row["fund_name"],
            is_qdii=bool(row["is_qdii"]),
            updated_at=row["updated_at"],
        )

    def upsert_fund_metadata(
        self,
        symbol: str,
        thscode: str,
        fund_name: str,
        is_qdii: bool,
    ) -> FundMetadata:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO fund_metadata (symbol, thscode, fund_name, is_qdii, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    thscode = excluded.thscode,
                    fund_name = excluded.fund_name,
                    is_qdii = excluded.is_qdii,
                    updated_at = excluded.updated_at
                """,
                (symbol, thscode, fund_name, int(is_qdii), now_iso),
            )
        logger.debug(
            "[SQLite] Saved metadata for %s (%s): name=%s, is_qdii=%s",
            symbol,
            thscode,
            fund_name,
            is_qdii,
        )
        return FundMetadata(
            symbol=symbol,
            thscode=thscode,
            fund_name=fund_name,
            is_qdii=is_qdii,
            updated_at=now_iso,
        )

    def get_sync_state(self, symbol: str) -> SyncState | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT symbol, last_nav_date, last_synced_at FROM sync_state WHERE symbol = ?",
                (symbol,),
            ).fetchone()
        if not row:
            return None
        return SyncState(
            symbol=row["symbol"],
            last_nav_date=row["last_nav_date"],
            last_synced_at=row["last_synced_at"],
        )

    def update_sync_state(self, symbol: str, last_nav_date: str | None) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_state (symbol, last_nav_date, last_synced_at)
                VALUES (?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    last_nav_date = CASE
                        WHEN excluded.last_nav_date IS NULL THEN sync_state.last_nav_date
                        WHEN sync_state.last_nav_date IS NULL THEN excluded.last_nav_date
                        WHEN excluded.last_nav_date > sync_state.last_nav_date THEN excluded.last_nav_date
                        ELSE sync_state.last_nav_date
                    END,
                    last_synced_at = excluded.last_synced_at
                """,
                (symbol, last_nav_date, now_iso),
            )
        logger.debug("[SQLite] Updated sync_state for %s: last_nav_date=%s", symbol, last_nav_date)
