from __future__ import annotations

import logging
from typing import Iterable

import psycopg

from app.config import DatabaseConfig, FilterConfig

logger = logging.getLogger(__name__)

MANUAL_SYMBOLS_SQL = 'SELECT "symbol" FROM "SymbolProfile" WHERE "dataSource" = \'MANUAL\''


def to_ghostfolio_symbol(code: str) -> str:
    """Normalize a fund code into Ghostfolio MANUAL symbol format (GF_<code_without_.OF>)."""
    cleaned = code.strip()
    if cleaned.upper().endswith(".OF"):
        cleaned = cleaned[:-3]
    if not cleaned.startswith("GF_"):
        cleaned = f"GF_{cleaned}"
    return cleaned


def to_fuyao_code(symbol: str) -> str:
    """Convert Ghostfolio symbol (GF_000001) to Fuyao thscode (000001.OF)."""
    cleaned = symbol.strip()
    if cleaned.startswith("GF_"):
        cleaned = cleaned[3:]
    if not cleaned.upper().endswith(".OF"):
        cleaned = f"{cleaned}.OF"
    return cleaned


def filter_symbols(symbols: Iterable[str], filters: FilterConfig) -> list[str]:
    """Filter out excluded symbols and prefixes while preserving order and uniqueness."""
    excluded_exact = set(filters.exclude_symbols)
    excluded_prefixes = tuple(filters.exclude_prefixes)
    result: list[str] = []
    seen: set[str] = set()

    for sym in symbols:
        if sym in seen:
            continue
        if sym in excluded_exact:
            logger.debug("Excluding symbol %s (exact match)", sym)
            continue
        if excluded_prefixes and sym.startswith(excluded_prefixes):
            logger.debug("Excluding symbol %s (prefix match)", sym)
            continue
        seen.add(sym)
        result.append(sym)
    return result


def fetch_manual_symbols(db_cfg: DatabaseConfig, filters: FilterConfig | None = None) -> list[str]:
    """Query Ghostfolio PostgreSQL SymbolProfile table for MANUAL symbols."""
    conninfo = (
        f"host={db_cfg.host} port={db_cfg.port} dbname={db_cfg.dbname} "
        f"user={db_cfg.user} password={db_cfg.password}"
    )
    logger.debug("Connecting to PostgreSQL %s:%s/%s", db_cfg.host, db_cfg.port, db_cfg.dbname)
    with psycopg.connect(conninfo, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.execute(MANUAL_SYMBOLS_SQL)
            rows = cur.fetchall()

    raw_symbols = [str(row[0]).strip() for row in rows if row and row[0]]
    logger.debug("[DB Query] SQL=%s -> raw_symbols=%s", MANUAL_SYMBOLS_SQL, raw_symbols)
    if filters:
        filtered = filter_symbols(raw_symbols, filters)
        logger.debug("[DB Filter] filtered_symbols=%s", filtered)
        return filtered
    return list(dict.fromkeys(raw_symbols))
