"""Tests for weather forecast parsing and cache."""

from unittest.mock import AsyncMock, patch

import pandas as pd
import pytest

from home_brain.weather.cache import ForecastCache
from home_brain.weather.open_meteo import _parse_hourly_response


class TestParseHourlyResponse:
    def test_parse_basic(self) -> None:
        data = {
            "hourly": {
                "time": ["2026-02-16T00:00", "2026-02-16T01:00"],
                "temperature_2m": [2.5, 1.8],
                "cloud_cover": [80, 90],
                "direct_radiation": [0, 0],
                "diffuse_radiation": [0, 0],
                "sunshine_duration": [0, 0],
                "wind_speed_10m": [5.2, 4.8],
                "precipitation": [0.0, 0.1],
                "relative_humidity_2m": [85, 88],
            }
        }
        df = _parse_hourly_response(data)
        assert len(df) == 2
        assert "temperature_2m" in df.columns
        assert "wind_speed_10m" in df.columns
        assert df["temperature_2m"].iloc[0] == 2.5

    def test_parse_missing_column(self) -> None:
        data = {
            "hourly": {
                "time": ["2026-02-16T00:00"],
                "temperature_2m": [2.5],
            }
        }
        df = _parse_hourly_response(data)
        assert len(df) == 1
        assert df["cloud_cover"].iloc[0] is None


class TestForecastCache:
    def test_initially_stale(self) -> None:
        cache = ForecastCache(ttl_minutes=60)
        assert cache.is_stale is True

    @pytest.mark.asyncio
    async def test_cache_returns_data(self) -> None:
        cache = ForecastCache(ttl_minutes=60)
        mock_df = pd.DataFrame({
            "timestamp": pd.date_range("2026-02-16", periods=2, freq="h", tz="UTC"),
            "temperature_2m": [1.0, 2.0],
        })
        with patch("home_brain.weather.cache.fetch_forecast", new_callable=AsyncMock) as mock:
            mock.return_value = mock_df
            result = await cache.get_forecast(52.4, 16.9)
            assert result is not None
            assert len(result) == 2
            mock.assert_called_once()

    @pytest.mark.asyncio
    async def test_cache_reuses_within_ttl(self) -> None:
        cache = ForecastCache(ttl_minutes=60)
        mock_df = pd.DataFrame({
            "timestamp": pd.date_range("2026-02-16", periods=2, freq="h", tz="UTC"),
            "temperature_2m": [1.0, 2.0],
        })
        with patch("home_brain.weather.cache.fetch_forecast", new_callable=AsyncMock) as mock:
            mock.return_value = mock_df
            await cache.get_forecast(52.4, 16.9)
            await cache.get_forecast(52.4, 16.9)
            assert mock.call_count == 1  # only fetched once

    @pytest.mark.asyncio
    async def test_cache_stale_if_error_with_data(self) -> None:
        cache = ForecastCache(ttl_minutes=0)  # immediately stale
        mock_df = pd.DataFrame({
            "timestamp": pd.date_range("2026-02-16", periods=2, freq="h", tz="UTC"),
            "temperature_2m": [1.0, 2.0],
        })
        # First call succeeds
        with patch("home_brain.weather.cache.fetch_forecast", new_callable=AsyncMock) as mock:
            mock.return_value = mock_df
            await cache.get_forecast(52.4, 16.9)

        # Second call fails, should return cached data
        with patch("home_brain.weather.cache.fetch_forecast", new_callable=AsyncMock) as mock:
            mock.side_effect = Exception("API down")
            result = await cache.get_forecast(52.4, 16.9)
            assert result is not None
            assert len(result) == 2
