from __future__ import annotations

import logging
from typing import Iterable

import requests

from app.config import GhostfolioConfig
from app.fuyao_client import NavRecord

logger = logging.getLogger(__name__)


class GhostfolioClient:
    """Client for Ghostfolio authentication and MANUAL market-data updates."""

    def __init__(self, config: GhostfolioConfig, session: requests.Session | None = None) -> None:
        self._config = config
        self._session = session or requests.Session()
        self._auth_token: str | None = None

    def authenticate(self) -> str:
        """Exchange long-lived accessToken for a temporary JWT authToken."""
        url = f"{self._config.base_url}/api/v1/auth/anonymous"
        logger.debug("[Ghostfolio Auth Request] POST %s", url)
        resp = self._session.post(
            url,
            json={"accessToken": self._config.access_token},
            headers={"Content-Type": "application/json"},
            timeout=self._config.timeout_seconds,
        )
        logger.debug("[Ghostfolio Auth Response] status=%s", resp.status_code)
        resp.raise_for_status()
        data = resp.json()
        token = data.get("authToken")
        if not token:
            raise RuntimeError("Ghostfolio auth response did not contain 'authToken'")
        self._auth_token = str(token)
        logger.debug("Obtained temporary Ghostfolio JWT (len=%d)", len(self._auth_token))
        return self._auth_token

    def _ensure_token(self) -> str:
        if not self._auth_token:
            return self.authenticate()
        return self._auth_token

    def upsert_market_data(self, symbol: str, records: Iterable[NavRecord]) -> int:
        """Push NAV records to Ghostfolio MANUAL market-data endpoint.

        Returns the number of records submitted.
        """
        market_data = [
            {
                "date": f"{rec.date}T00:00:00.000Z",
                "marketPrice": rec.unit_nav,
            }
            for rec in records
        ]
        if not market_data:
            return 0

        url = f"{self._config.base_url}/api/v1/market-data/MANUAL/{symbol}"
        payload = {"marketData": market_data}

        token = self._ensure_token()
        resp = self._post_market_data(url, payload, token)

        # Refresh JWT once if expired
        if resp.status_code == 401:
            logger.info("Ghostfolio JWT expired, refreshing token...")
            token = self.authenticate()
            resp = self._post_market_data(url, payload, token)

        resp.raise_for_status()
        return len(market_data)

    def _post_market_data(self, url: str, payload: dict, token: str) -> requests.Response:
        market_data = payload.get("marketData", [])
        logger.debug(
            "[Ghostfolio Write Request] POST %s count=%d sample=%s",
            url,
            len(market_data),
            market_data[:2],
        )
        resp = self._session.post(
            url,
            json=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=self._config.timeout_seconds,
        )
        logger.debug(
            "[Ghostfolio Write Response] status=%s body=%s",
            resp.status_code,
            resp.text[:1000],
        )
        return resp
