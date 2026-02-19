"""Open-Meteo forecast fetch (async). Adapted from forecast/src/weather.py."""

import logging

import aiohttp
import pandas as pd

log = logging.getLogger(__name__)

HOURLY_PARAMS = (
    "temperature_2m,cloud_cover,direct_radiation,diffuse_radiation,"
    "sunshine_duration,wind_speed_10m,precipitation,relative_humidity_2m"
)

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


async def fetch_forecast(
    lat: float, lon: float, hours: int = 48
) -> pd.DataFrame:
    """Fetch weather forecast from Open-Meteo (async, not cached)."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": HOURLY_PARAMS,
        "forecast_hours": hours,
        "timezone": "UTC",
    }
    async with aiohttp.ClientSession() as session:
        async with session.get(FORECAST_URL, params=params, timeout=aiohttp.ClientTimeout(total=30)) as resp:
            resp.raise_for_status()
            data = await resp.json()

    return _parse_hourly_response(data)


def _parse_hourly_response(data: dict) -> pd.DataFrame:
    """Parse Open-Meteo hourly JSON response into a DataFrame."""
    hourly = data["hourly"]
    return pd.DataFrame(
        {
            "timestamp": pd.to_datetime(hourly["time"], utc=True),
            "temperature_2m": hourly.get("temperature_2m"),
            "cloud_cover": hourly.get("cloud_cover"),
            "direct_radiation": hourly.get("direct_radiation"),
            "diffuse_radiation": hourly.get("diffuse_radiation"),
            "sunshine_duration": hourly.get("sunshine_duration"),
            "wind_speed_10m": hourly.get("wind_speed_10m"),
            "precipitation": hourly.get("precipitation"),
            "relative_humidity_2m": hourly.get("relative_humidity_2m"),
        }
    )
