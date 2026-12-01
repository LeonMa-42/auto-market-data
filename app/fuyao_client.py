from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import requests

from app.config import FuyaoConfig

logger = logging.getLogger(__name__)

VALID_RANGES = {
    "week",
    "month",
    "tmonth",
    "hyear",
    "year",
    "twoyear",
    "tyear",
    "fyear",
}


@dataclass(frozen=True)
class NavRecord:
    date: str  # YYYY-MM-DD
    unit_nav: float


def _mask_secret(secret: str) -> str:
    if not secret:
        return "<empty>"
    if len(secret) <= 8:
        return "***"
    return f"{secret[:6]}...{secret[-4:]}"


def _normalize_nav_date(raw_date: Any, tz_name: str = "Asia/Shanghai") -> str | None:
    """Normalize Fuyao nav_date (ms/s Unix timestamp or date string) to YYYY-MM-DD."""
    if raw_date is None:
        return None

    if isinstance(raw_date, (int, float)):
        ts = float(raw_date)
        if ts >= 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, ZoneInfo(tz_name)).strftime("%Y-%m-%d")

    text = str(raw_date).strip()
    if not text:
        return None
    if text.isdigit():
        if len(text) == 8:
            return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
        ts = float(text)
        if ts >= 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, ZoneInfo(tz_name)).strftime("%Y-%m-%d")

    return text[:10]


class FuyaoClient:
    """Client for Fuyao (THS) fund performance NAV API."""

    def __init__(self, config: FuyaoConfig, session: requests.Session | None = None) -> None:
        self._config = config
        self._session = session or requests.Session()

    def fetch_unit_nav(self, thscode: str, date_range: str | None = None) -> list[NavRecord]:
        """Fetch unit NAV records for a given thscode (e.g. '000001.OF').

        If date_range is None, returns only the latest available NAV record.
        """
        if date_range is not None and date_range not in VALID_RANGES:
            raise ValueError(
                f"Invalid range '{date_range}'. Supported values: {', '.join(sorted(VALID_RANGES))}"
            )

        url = f"{self._config.base_url}/api/fund/performance/nav"
        params: dict[str, str] = {
            "thscode": thscode,
            "nav_type": "unit",
        }
        if date_range:
            params["range"] = date_range

        headers = {"X-api-key": self._config.api_key}

        logger.debug(
            "[Fuyao Request] GET %s params=%s headers={'X-api-key': '%s'}",
            url,
            params,
            _mask_secret(self._config.api_key),
        )
        resp = self._session.get(
            url,
            params=params,
            headers=headers,
            timeout=self._config.timeout_seconds,
        )
        logger.debug(
            "[Fuyao Response] status=%s body=%s",
            resp.status_code,
            resp.text[:1500],
        )
        resp.raise_for_status()
        payload = resp.json()
        records = self._parse_nav_response(payload, thscode)
        logger.debug(
            "[Fuyao Parsed] %s -> %d record(s)%s",
            thscode,
            len(records),
            f" ({records[0].date} ~ {records[-1].date})" if records else "",
        )
        return records

    def fetch_fund_profile(self, thscode: str) -> tuple[str, bool]:
        """Fetch fund basic profile and return (fund_name, is_qdii)."""
        url = f"{self._config.base_url}/api/fund/profile/detail"
        params = {"thscode": thscode}
        headers = {"X-api-key": self._config.api_key}

        logger.debug("[Fuyao Profile Request] GET %s params=%s", url, params)
        resp = self._session.get(
            url,
            params=params,
            headers=headers,
            timeout=self._config.timeout_seconds,
        )
        logger.debug(
            "[Fuyao Profile Response] status=%s body=%s",
            resp.status_code,
            resp.text[:1000],
        )
        resp.raise_for_status()
        payload = resp.json()

        data = payload.get("data") if isinstance(payload, dict) else None
        items = data.get("item", []) if isinstance(data, dict) else []
        if not items or not isinstance(items[0], dict):
            return ("", False)

        fund_name = str(items[0].get("fund_name") or "").strip()
        is_qdii = "QDII" in fund_name.upper()
        return (fund_name, is_qdii)

    def fetch_qdii_thscodes(self) -> set[str]:
        """Fetch known QDII fund thscodes from Fuyao QDII quota list endpoint."""
        url = f"{self._config.base_url}/api/fund/quota/list"
        params = {"tab": json.dumps(["remen", "meiguo", "yatai", "ouzhou"])}
        headers = {"X-api-key": self._config.api_key}

        logger.debug("[Fuyao QDII List Request] GET %s params=%s", url, params)
        resp = self._session.get(
            url,
            params=params,
            headers=headers,
            timeout=self._config.timeout_seconds,
        )
        logger.debug(
            "[Fuyao QDII List Response] status=%s len=%d",
            resp.status_code,
            len(resp.text),
        )
        resp.raise_for_status()
        payload = resp.json()

        qdii_codes: set[str] = set()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            return qdii_codes

        for tab_entry in data:
            if not isinstance(tab_entry, dict):
                continue
            for sub in tab_entry.get("sub_tab") or []:
                if not isinstance(sub, dict):
                    continue
                for fund in sub.get("fund_list") or []:
                    if isinstance(fund, dict) and fund.get("thscode"):
                        qdii_codes.add(str(fund["thscode"]).strip())
        return qdii_codes

    @staticmethod
    def _parse_nav_response(payload: Any, thscode: str) -> list[NavRecord]:
        """Parse Fuyao NAV response defensively across list or dict wrapper shapes."""
        if isinstance(payload, dict):
            code = payload.get("code")
            if code not in (None, 0, 200, "0", "200"):
                msg = payload.get("message") or payload.get("msg") or str(payload)
                raise RuntimeError(f"Fuyao API error for {thscode}: code={code}, message={msg}")

            data = payload.get("data")
            if data is None:
                return []
            if isinstance(data, dict):
                items = (
                    data.get("item")
                    or data.get("items")
                    or data.get("list")
                    or data.get("nav_list")
                    or data.get("records")
                    or ([data] if ("nav_date" in data or "date" in data) else [])
                )
            elif isinstance(data, list):
                items = data
            else:
                items = []
        elif isinstance(payload, list):
            items = payload
        else:
            return []

        records: list[NavRecord] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_date = item.get("nav_date") or item.get("date")
            raw_nav = item.get("unit_nav")
            if raw_nav is None:
                raw_nav = item.get("unitNav") or item.get("nav")
            if raw_date is None or raw_nav is None:
                continue

            norm_date = _normalize_nav_date(raw_date)
            if not norm_date:
                continue

            try:
                nav_val = float(raw_nav)
            except (TypeError, ValueError):
                logger.warning("Skipping invalid unit_nav=%r for %s on %s", raw_nav, thscode, norm_date)
                continue

            records.append(NavRecord(date=norm_date, unit_nav=nav_val))

        records.sort(key=lambda r: r.date)
        return records
