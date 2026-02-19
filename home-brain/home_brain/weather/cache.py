"""Forecast cache with TTL. Adapted from forecast/src/controller.py."""

import json
import logging
from pathlib import Path

import pandas as pd

from .open_meteo import fetch_forecast

log = logging.getLogger(__name__)


class ForecastCache:
    """Cache weather forecast with TTL, stale-if-error fallback."""

    def __init__(self, ttl_minutes: int = 60, persist_dir: Path | None = None):
        self.ttl = ttl_minutes
        self._forecast: pd.DataFrame | None = None
        self._fetched_at: pd.Timestamp | None = None
        self._persist_dir = persist_dir

    @property
    def is_stale(self) -> bool:
        if self._fetched_at is None:
            return True
        now = pd.Timestamp.now(tz="UTC")
        return (now - self._fetched_at).total_seconds() >= self.ttl * 60

    async def get_forecast(
        self, lat: float, lon: float, hours: int = 48
    ) -> pd.DataFrame | None:
        """Return cached forecast, re-fetch if stale."""
        if not self.is_stale and self._forecast is not None:
            return self._forecast

        try:
            self._forecast = await fetch_forecast(lat, lon, hours)
            self._fetched_at = pd.Timestamp.now(tz="UTC")
            log.info("Weather forecast refreshed (%d hours)", hours)
            self._persist()
        except Exception as e:
            if self._forecast is not None:
                log.warning("Forecast fetch failed (%s), reusing cached data", e)
                self._fetched_at = pd.Timestamp.now(tz="UTC")  # extend TTL
            else:
                log.error("Forecast fetch failed with no cached data: %s", e)
                return None

        return self._forecast

    def _persist(self) -> None:
        """Save latest forecast to disk for debugging."""
        if self._persist_dir is None or self._forecast is None:
            return
        try:
            self._persist_dir.mkdir(parents=True, exist_ok=True)
            path = self._persist_dir / "latest_forecast.csv"
            self._forecast.to_csv(path, index=False)
        except Exception as e:
            log.debug("Failed to persist forecast: %s", e)
