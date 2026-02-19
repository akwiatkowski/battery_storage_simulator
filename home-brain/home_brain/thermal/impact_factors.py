"""5 named temperature impact factors computed every cycle."""

import logging
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from ..config import Config
from ..rooms.state import RoomState
from ..thermal.model import BuildingThermalModel
from ..util.solar import solar_elevation

log = logging.getLogger(__name__)


@dataclass
class ImpactFactor:
    name: str
    description: str
    delta_c: float
    time_horizon_h: float
    confidence: float
    offset_contribution: float


def compute_solar_gain(
    config: Config,
    forecast: pd.DataFrame | None,
    now: datetime,
) -> ImpactFactor:
    """Solar gain: direct radiation causes overshoot on cold days.

    From R analysis 38_solar_gain.R: direct_radiation > 300 W/m2 at hours 10-15
    on cold days causes median overshoot.
    delta_c = direct_radiation / 500 * solar_gain_coefficient
    """
    lat = config.location.latitude
    lon = config.location.longitude
    coeff = config.thermal_params.solar_gain_coefficient

    elev = solar_elevation(lat, lon, now)
    if elev <= 0:
        return ImpactFactor(
            name="solar_gain",
            description="Sun below horizon",
            delta_c=0.0,
            time_horizon_h=2.0,
            confidence=0.9,
            offset_contribution=0.0,
        )

    # Get current + 2h ahead direct radiation from forecast
    direct_rad = 0.0
    if forecast is not None and not forecast.empty:
        now_ts = pd.Timestamp(now).tz_localize("UTC") if pd.Timestamp(now).tz is None else pd.Timestamp(now)
        # Average direct radiation for next 2 hours
        mask = (forecast["timestamp"] >= now_ts) & (
            forecast["timestamp"] < now_ts + pd.Timedelta(hours=2)
        )
        window = forecast.loc[mask, "direct_radiation"]
        if not window.empty:
            direct_rad = window.mean()

    delta_c = direct_rad / 500.0 * coeff
    offset_contrib = -0.5 * delta_c if delta_c > 0.5 else 0.0

    desc = f"Direct radiation {direct_rad:.0f} W/m2, elev {elev:.0f} deg"
    if delta_c > 0.5:
        desc += f" -> +{delta_c:.1f} C in 2h"

    return ImpactFactor(
        name="solar_gain",
        description=desc,
        delta_c=delta_c,
        time_horizon_h=2.0,
        confidence=0.7 if direct_rad > 300 else 0.4,
        offset_contribution=offset_contrib,
    )


def compute_wind_cooling(
    config: Config,
    wind_speed_ms: float | None,
    outdoor_temp_c: float | None,
    indoor_temp_c: float,
) -> ImpactFactor:
    """Wind cooling: extra convective heat loss when wind > 6 m/s.

    delta_c = -wind_factor * wind_speed * heating_degree / 100
    """
    wind_factor = config.thermal_params.wind_cooling_factor
    if wind_speed_ms is None or outdoor_temp_c is None:
        return ImpactFactor(
            name="wind_cooling",
            description="No wind data",
            delta_c=0.0,
            time_horizon_h=1.0,
            confidence=0.0,
            offset_contribution=0.0,
        )

    heating_degree = max(0.0, indoor_temp_c - outdoor_temp_c)
    delta_c = -wind_factor * wind_speed_ms * heating_degree / 100.0
    offset_contrib = 0.0

    if wind_speed_ms > 6.0 and outdoor_temp_c < 5.0:
        offset_contrib = 0.3 * (wind_speed_ms - 4.0) / 5.0

    desc = f"Wind {wind_speed_ms:.1f} m/s, outdoor {outdoor_temp_c:.1f} C"
    if abs(delta_c) > 0.1:
        desc += f" -> {delta_c:+.1f} C/h"

    return ImpactFactor(
        name="wind_cooling",
        description=desc,
        delta_c=delta_c,
        time_horizon_h=1.0,
        confidence=0.7 if wind_speed_ms > 4 else 0.3,
        offset_contribution=offset_contrib,
    )


def compute_thermal_decay(
    thermal_model: BuildingThermalModel,
    indoor_c: float,
    outdoor_c: float | None,
) -> ImpactFactor:
    """Thermal mass decay: pure physics from thermal model.

    Always present, always reliable (confidence 0.9).
    """
    if outdoor_c is None:
        return ImpactFactor(
            name="thermal_decay",
            description="No outdoor temp data",
            delta_c=0.0,
            time_horizon_h=1.0,
            confidence=0.0,
            offset_contribution=0.0,
        )

    rate = thermal_model.cooling_rate_c_per_h(indoor_c, outdoor_c)
    delta_c = -rate  # cooling is negative
    offset_contrib = 0.3 * rate if rate > 0.3 else 0.0

    return ImpactFactor(
        name="thermal_decay",
        description=f"Cooling rate {rate:.2f} C/h (delta-T {indoor_c - outdoor_c:.0f} C)",
        delta_c=delta_c,
        time_horizon_h=1.0,
        confidence=0.9,
        offset_contribution=offset_contrib,
    )


def compute_occupancy_heat(
    config: Config,
    thermal_model: BuildingThermalModel,
    room_states: list[RoomState],
) -> ImpactFactor:
    """Occupancy heat: occupied rooms add internal heat gains.

    Office: ~160W (equipment + person), Living room: ~200W.
    Convert watts to C/h via thermal mass.
    """
    total_w = 0.0
    occupied_rooms = []
    for rs in room_states:
        if rs.in_comfort_period and rs.current_temp is not None:
            floor = rs.config.floor
            # Rough internal heat gain estimates
            if "office" in rs.config.id:
                total_w += 160.0
            elif rs.config.id in ("living", "kitchen"):
                total_w += 200.0
            else:
                total_w += 80.0
            occupied_rooms.append(rs.config.name)

    if total_w == 0:
        return ImpactFactor(
            name="occupancy_heat",
            description="No rooms in comfort period",
            delta_c=0.0,
            time_horizon_h=1.0,
            confidence=0.5,
            offset_contribution=0.0,
        )

    delta_c_per_h = total_w * 3600 / thermal_model.thermal_mass_j
    offset_contrib = -0.3 if delta_c_per_h > 0.1 else 0.0

    return ImpactFactor(
        name="occupancy_heat",
        description=f"{total_w:.0f}W from {len(occupied_rooms)} rooms: {', '.join(occupied_rooms)}",
        delta_c=delta_c_per_h,
        time_horizon_h=1.0,
        confidence=0.5,
        offset_contribution=offset_contrib,
    )


def compute_pressure_front(
    current_pressure_hpa: float | None,
    pressure_6h_ago_hpa: float | None,
) -> ImpactFactor:
    """Pressure front: falling pressure signals cold front approach.

    Falling > 2 hPa/6h -> cold front warning.
    """
    if current_pressure_hpa is None or pressure_6h_ago_hpa is None:
        return ImpactFactor(
            name="pressure_front",
            description="No pressure data",
            delta_c=0.0,
            time_horizon_h=6.0,
            confidence=0.0,
            offset_contribution=0.0,
        )

    delta_hpa = current_pressure_hpa - pressure_6h_ago_hpa

    if delta_hpa < -2.0:
        # Falling pressure -> cold front
        severity = min(abs(delta_hpa) / 4.0, 1.0)
        delta_c = -severity * 3.0
        offset_contrib = 0.5 * severity
        desc = f"Pressure falling {delta_hpa:+.1f} hPa/6h -> cold front"
    elif delta_hpa > 2.0:
        delta_c = 0.5
        offset_contrib = 0.0
        desc = f"Pressure rising {delta_hpa:+.1f} hPa/6h -> stable/warming"
    else:
        delta_c = 0.0
        offset_contrib = 0.0
        desc = f"Pressure stable ({delta_hpa:+.1f} hPa/6h)"

    return ImpactFactor(
        name="pressure_front",
        description=desc,
        delta_c=delta_c,
        time_horizon_h=6.0,
        confidence=0.4 if abs(delta_hpa) > 2 else 0.2,
        offset_contribution=offset_contrib,
    )


def compute_all_factors(
    config: Config,
    thermal_model: BuildingThermalModel,
    room_states: list[RoomState],
    forecast: pd.DataFrame | None,
    now: datetime,
    outdoor_temp_c: float | None,
    wind_speed_ms: float | None,
    current_pressure_hpa: float | None,
    pressure_6h_ago_hpa: float | None,
) -> list[ImpactFactor]:
    """Compute all 5 impact factors."""
    valid_temps = [
        rs.current_temp for rs in room_states
        if rs.current_temp is not None and not rs.is_stale
    ]
    avg_indoor = sum(valid_temps) / len(valid_temps) if valid_temps else 21.0

    return [
        compute_solar_gain(config, forecast, now),
        compute_wind_cooling(config, wind_speed_ms, outdoor_temp_c, avg_indoor),
        compute_thermal_decay(thermal_model, avg_indoor, outdoor_temp_c),
        compute_occupancy_heat(config, thermal_model, room_states),
        compute_pressure_front(current_pressure_hpa, pressure_6h_ago_hpa),
    ]
