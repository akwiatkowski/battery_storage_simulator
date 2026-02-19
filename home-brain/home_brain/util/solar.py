"""Solar elevation calculation. Copied from forecast/src/features.py."""

import math
from datetime import datetime


def solar_elevation(lat: float, lon: float, dt: datetime) -> float:
    """Compute solar elevation angle in degrees.

    Uses simplified astronomical formula (Spencer, 1971) -- accurate to ~1 deg.
    """
    utc_dt = dt.astimezone(tz=None) if dt.tzinfo else dt
    doy = utc_dt.timetuple().tm_yday
    hour_utc = utc_dt.hour + utc_dt.minute / 60.0

    # Solar declination
    gamma = 2 * math.pi * (doy - 1) / 365.0
    decl = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )

    # Equation of time (minutes)
    eqtime = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.04089 * math.sin(2 * gamma)
    )

    # Solar hour angle
    time_offset = eqtime + 4 * lon
    tst = hour_utc * 60 + time_offset
    hour_angle = math.radians((tst / 4.0) - 180.0)

    # Solar elevation
    lat_rad = math.radians(lat)
    sin_elev = (
        math.sin(lat_rad) * math.sin(decl)
        + math.cos(lat_rad) * math.cos(decl) * math.cos(hour_angle)
    )
    return math.degrees(math.asin(max(-1.0, min(1.0, sin_elev))))
