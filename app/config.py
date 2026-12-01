from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class DatabaseConfig:
    host: str = "127.0.0.1"
    port: int = 5432
    dbname: str = "ghostfoliodb"
    user: str = "ghostfoliouser"
    password: str = ""


@dataclass
class FuyaoConfig:
    base_url: str = "https://fuyao.aicubes.cn"
    api_key: str = ""
    timeout_seconds: int = 15


@dataclass
class GhostfolioConfig:
    base_url: str = "http://127.0.0.1:8435"
    access_token: str = ""
    timeout_seconds: int = 15


@dataclass
class ScheduleConfig:
    timezone: str = "Asia/Shanghai"
    daily_time: str = "21:30"
    retry_interval_minutes: int = 30
    max_retries: int = 6
    skip_non_trading_days: bool = True
    qdii_delay_trading_days: int = 2


@dataclass
class StorageConfig:
    sqlite_path: str = "data/state.db"
    metadata_ttl_days: int = 30


@dataclass
class FilterConfig:
    exclude_symbols: list[str] = field(default_factory=list)
    exclude_prefixes: list[str] = field(default_factory=list)


@dataclass
class AppConfig:
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    fuyao: FuyaoConfig = field(default_factory=FuyaoConfig)
    ghostfolio: GhostfolioConfig = field(default_factory=GhostfolioConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    filters: FilterConfig = field(default_factory=FilterConfig)
    debug: bool = False
    log_level: str = "INFO"


def _apply_env_overrides(cfg: AppConfig) -> None:
    env_map: dict[str, tuple[Any, str, type]] = {
        "DB_HOST": (cfg.database, "host", str),
        "DB_PORT": (cfg.database, "port", int),
        "DB_NAME": (cfg.database, "dbname", str),
        "DB_USER": (cfg.database, "user", str),
        "DB_PASSWORD": (cfg.database, "password", str),
        "FUYAO_BASE_URL": (cfg.fuyao, "base_url", str),
        "FUYAO_API_KEY": (cfg.fuyao, "api_key", str),
        "GHOSTFOLIO_BASE_URL": (cfg.ghostfolio, "base_url", str),
        "GHOSTFOLIO_TOKEN": (cfg.ghostfolio, "access_token", str),
        "SCHEDULE_TIMEZONE": (cfg.schedule, "timezone", str),
        "SCHEDULE_DAILY_TIME": (cfg.schedule, "daily_time", str),
        "RETRY_INTERVAL_MINUTES": (cfg.schedule, "retry_interval_minutes", int),
        "MAX_RETRIES": (cfg.schedule, "max_retries", int),
        "QDII_DELAY_TRADING_DAYS": (cfg.schedule, "qdii_delay_trading_days", int),
        "SQLITE_PATH": (cfg.storage, "sqlite_path", str),
        "LOG_LEVEL": (cfg, "log_level", str),
    }
    for env_key, (target_obj, attr, cast_fn) in env_map.items():
        val = os.getenv(env_key)
        if val is not None and val != "":
            setattr(target_obj, attr, cast_fn(val))

    debug_env = os.getenv("DEBUG")
    if debug_env is not None and debug_env != "":
        cfg.debug = debug_env.strip().lower() in {"1", "true", "yes", "on"}
    if cfg.debug:
        cfg.log_level = "DEBUG"


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load configuration from YAML file and apply environment variable overrides."""
    path = Path(config_path or os.getenv("CONFIG_PATH", "config.yaml"))
    raw: dict[str, Any] = {}
    if path.exists():
        with path.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}

    db_raw = raw.get("database", {})
    fuyao_raw = raw.get("fuyao", {})
    gf_raw = raw.get("ghostfolio", {})
    sched_raw = raw.get("schedule", {})
    storage_raw = raw.get("storage", {})
    filter_raw = raw.get("filters", {})

    cfg = AppConfig(
        database=DatabaseConfig(
            host=str(db_raw.get("host", "127.0.0.1")),
            port=int(db_raw.get("port", 5432)),
            dbname=str(db_raw.get("dbname", "ghostfoliodb")),
            user=str(db_raw.get("user", "ghostfoliouser")),
            password=str(db_raw.get("password", "")),
        ),
        fuyao=FuyaoConfig(
            base_url=str(fuyao_raw.get("base_url", "https://fuyao.aicubes.cn")).rstrip("/"),
            api_key=str(fuyao_raw.get("api_key", "")),
            timeout_seconds=int(fuyao_raw.get("timeout_seconds", 15)),
        ),
        ghostfolio=GhostfolioConfig(
            base_url=str(gf_raw.get("base_url", "http://127.0.0.1:8435")).rstrip("/"),
            access_token=str(gf_raw.get("access_token", "")),
            timeout_seconds=int(gf_raw.get("timeout_seconds", 15)),
        ),
        schedule=ScheduleConfig(
            timezone=str(sched_raw.get("timezone", "Asia/Shanghai")),
            daily_time=str(sched_raw.get("daily_time", "21:30")),
            retry_interval_minutes=int(sched_raw.get("retry_interval_minutes", 30)),
            max_retries=int(sched_raw.get("max_retries", 6)),
            skip_non_trading_days=bool(sched_raw.get("skip_non_trading_days", True)),
            qdii_delay_trading_days=int(sched_raw.get("qdii_delay_trading_days", 2)),
        ),
        storage=StorageConfig(
            sqlite_path=str(storage_raw.get("sqlite_path", "data/state.db")),
            metadata_ttl_days=int(storage_raw.get("metadata_ttl_days", 30)),
        ),
        filters=FilterConfig(
            exclude_symbols=[str(s) for s in filter_raw.get("exclude_symbols", [])],
            exclude_prefixes=[str(p) for p in filter_raw.get("exclude_prefixes", [])],
        ),
        debug=bool(raw.get("debug", False)),
        log_level=str(raw.get("log_level", "INFO")).upper(),
    )

    _apply_env_overrides(cfg)
    cfg.fuyao.base_url = cfg.fuyao.base_url.rstrip("/")
    cfg.ghostfolio.base_url = cfg.ghostfolio.base_url.rstrip("/")
    return cfg
