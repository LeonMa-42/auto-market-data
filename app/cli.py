from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger

from app.config import AppConfig, load_config
from app.fuyao_client import VALID_RANGES
from app.sync_service import SyncService

logger = logging.getLogger(__name__)

RANGE_ALIASES: dict[str, str] = {
    "1w": "week",
    "1m": "month",
    "3m": "tmonth",
    "6m": "hyear",
    "1y": "year",
    "2y": "twoyear",
    "3y": "tyear",
    "5y": "fyear",
}


def normalize_range(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().lower()
    mapped = RANGE_ALIASES.get(cleaned, cleaned)
    if mapped not in VALID_RANGES:
        supported = ", ".join(sorted(VALID_RANGES))
        aliases = ", ".join(sorted(RANGE_ALIASES.keys()))
        raise ValueError(
            f"Unsupported range '{value}'. Use one of [{supported}] or aliases [{aliases}]."
        )
    return mapped


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def parse_symbols_arg(raw_symbols: list[str] | None) -> list[str] | None:
    if not raw_symbols:
        return None
    items: list[str] = []
    for entry in raw_symbols:
        for part in entry.split(","):
            part = part.strip()
            if part:
                items.append(part)
    return items or None


def run_daemon(config: AppConfig) -> None:
    tz = ZoneInfo(config.schedule.timezone)
    scheduler = BlockingScheduler(timezone=tz)
    service = SyncService(config)

    try:
        hour_str, minute_str = config.schedule.daily_time.split(":")
        hour, minute = int(hour_str), int(minute_str)
    except ValueError as exc:
        raise ValueError(
            f"Invalid schedule.daily_time '{config.schedule.daily_time}', expected HH:MM"
        ) from exc

    retry_job_id = "daily_nav_retry"

    def execute_with_retry(
        pending_symbols: list[str] | None = None,
        retry_attempt: int = 0,
    ) -> None:
        result = service.sync(symbols=pending_symbols, date_range=None, force=False)
        if result.skipped_non_trading_day:
            return

        candidates = result.retry_candidates
        max_retries = config.schedule.max_retries
        interval_min = config.schedule.retry_interval_minutes

        if not candidates:
            logger.info("All target funds have up-to-date NAV for %s.", result.target_date)
            return

        if retry_attempt >= max_retries:
            logger.warning(
                "Reached max_retries=%d for %s. Remaining symbols without today's NAV: %s",
                max_retries,
                result.target_date,
                ", ".join(candidates),
            )
            return

        next_attempt = retry_attempt + 1
        run_at = datetime.now(tz) + timedelta(minutes=interval_min)
        logger.info(
            "Scheduling retry %d/%d at %s for %d symbol(s): %s",
            next_attempt,
            max_retries,
            run_at.strftime("%Y-%m-%d %H:%M:%S"),
            len(candidates),
            ", ".join(candidates),
        )
        scheduler.add_job(
            execute_with_retry,
            trigger=DateTrigger(run_date=run_at, timezone=tz),
            id=retry_job_id,
            replace_existing=True,
            kwargs={"pending_symbols": candidates, "retry_attempt": next_attempt},
        )

    scheduler.add_job(
        execute_with_retry,
        trigger=CronTrigger(hour=hour, minute=minute, timezone=tz),
        id="daily_nav_sync",
        replace_existing=True,
    )

    def _shutdown(signum: int, _frame: object) -> None:
        logger.info("Received signal %s, shutting down scheduler...", signum)
        scheduler.shutdown(wait=False)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    logger.info(
        "Daemon started. Daily sync at %02d:%02d (%s), retry every %d min (max %d retries).",
        hour,
        minute,
        config.schedule.timezone,
        config.schedule.retry_interval_minutes,
        config.schedule.max_retries,
    )
    scheduler.start()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="auto-market-data",
        description="Sync Chinese off-exchange fund NAVs from Fuyao API to Ghostfolio.",
    )
    parser.add_argument(
        "-c",
        "--config",
        default=None,
        help="Path to YAML config file (default: CONFIG_PATH env or ./config.yaml)",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode with detailed request/response logs.",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    sync_parser = subparsers.add_parser(
        "sync",
        help="Manually trigger a NAV sync for all or specified funds.",
    )
    sync_parser.add_argument(
        "-s",
        "--symbols",
        nargs="+",
        default=None,
        help="Fund symbol(s), e.g. GF_000001 GF_000002 or GF_000001,000002.OF",
    )
    sync_parser.add_argument(
        "-r",
        "--range",
        default=None,
        help="Historical range: week/1w, month/1m, tmonth/3m, hyear/6m, year/1y, twoyear/2y, tyear/3y, fyear/5y",
    )
    sync_parser.add_argument(
        "-f",
        "--force",
        action="store_true",
        help="Force sync even on non-trading days when fetching latest NAV.",
    )

    subparsers.add_parser(
        "daemon",
        help="Run daily scheduled sync with automatic retry for missing NAVs.",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    config = load_config(args.config)
    if args.debug:
        config.debug = True
        config.log_level = "DEBUG"
    setup_logging(config.log_level)

    if args.command == "sync":
        date_range = normalize_range(args.range)
        symbols = parse_symbols_arg(args.symbols)
        service = SyncService(config)
        result = service.sync(symbols=symbols, date_range=date_range, force=args.force)
        return 1 if result.failed_symbols else 0

    if args.command == "daemon":
        run_daemon(config)
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
