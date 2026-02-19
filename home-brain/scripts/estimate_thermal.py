#!/usr/bin/env python3
"""Estimate building thermal parameters from existing sensor CSV data.

Uses multiple strategies for cross-validation:

  Strategy 1 — Cooling decay (HP-off periods):
    Find periods where HP is off (< 100W), fit exponential decay of indoor temp.
    T(t) = T_outdoor + (T_start - T_outdoor) * exp(-t/tau)
    Gives: tau (time constant in hours)

  Strategy 2 — Steady-state power balance (nighttime):
    Find nighttime hours with stable indoor temp (delta < 0.5°C).
    At steady state: heat_loss = HP_thermal_output / (T_indoor - T_outdoor)
    Gives: heat_loss_w_per_c directly (no thermal_mass assumption needed)

  Strategy 3 — Dynamic energy balance regression:
    For each hour: Q_in = HP_production, Q_stored = C * dT_indoor
    Q_loss = heat_loss * (T_in - T_out) = Q_in - Q_stored
    Linear regression of Q_in vs (T_in - T_out) at dT≈0 gives heat_loss slope.

Final estimate: weighted combination of strategies, then derive thermal_mass = heat_loss * tau.

Data sources (all in input/):
  stats/*.csv                 — hourly sensor statistics (sensor_id, start_time, avg, ...)
  weather/poznan-*.csv        — hourly outdoor weather (wind, etc.)

Room temperature sensors (from stats CSVs):
  sensor.termometr_olek_z2m_temperature
  sensor.termometr_beata_z2m_temperature
  sensor.temperatura_w_kuchni_temperature
  sensor.temperatura_pokoj_zosi_temperature
  sensor.unknown_70_ee_50_a9_6a_b8_sypialnia_temperature
  sensor.unknown_70_ee_50_a9_6a_b8_temperature

HP sensors:
  sensor.panasonic_heat_pump_production               — thermal output (W)
  sensor.panasonic_heat_pump_main_heat_power_consumption — electrical heating (W)
  sensor.panasonic_heat_pump_main_outside_temp         — outdoor temp (°C)

Usage:
    python scripts/estimate_thermal.py                  # estimate + update config
    python scripts/estimate_thermal.py --dry-run        # estimate only, don't update
    python scripts/estimate_thermal.py --days 60        # use last 60 days only
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).parent
PROJECT_DIR = SCRIPT_DIR.parent
INPUT_DIR = PROJECT_DIR.parent / "input"
CONFIG_PATH = PROJECT_DIR / "home_brain" / "default_config.json"

# Room temperature sensors to average for indoor temp
ROOM_TEMP_SENSORS = [
    "sensor.termometr_olek_z2m_temperature",
    "sensor.termometr_beata_z2m_temperature",
    "sensor.temperatura_w_kuchni_temperature",
    "sensor.temperatura_pokoj_zosi_temperature",
    "sensor.unknown_70_ee_50_a9_6a_b8_sypialnia_temperature",
    "sensor.unknown_70_ee_50_a9_6a_b8_temperature",
]

HP_PRODUCTION_SENSOR = "sensor.panasonic_heat_pump_production"
HP_HEAT_POWER_SENSOR = "sensor.panasonic_heat_pump_main_heat_power_consumption"
OUTDOOR_TEMP_SENSOR = "sensor.panasonic_heat_pump_main_outside_temp"
WATER_TEMP_SENSOR = "sensor.panasonic_heat_pump_main_z1_temp"

# When water temp < this, HP is not heating (off or cooling mode) — exclude these periods
MIN_WATER_TEMP_HEATING = 20.0

# Heating season months — HP doesn't do space heating in summer (production = DHW only)
HEATING_MONTHS = {10, 11, 12, 1, 2, 3, 4}


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def load_stats(stats_dir: Path) -> pd.DataFrame:
    """Load all stats CSVs into a single DataFrame.

    Stats format: sensor_id, start_time (unix), avg, min_val, max_val
    Returns DataFrame with columns: sensor_id, timestamp, avg
    """
    frames = []
    for f in sorted(stats_dir.glob("*.csv")):
        try:
            df = pd.read_csv(f)
            if "sensor_id" in df.columns and "start_time" in df.columns:
                frames.append(df)
        except Exception:
            continue
    if not frames:
        return pd.DataFrame()
    stats = pd.concat(frames, ignore_index=True)
    stats["timestamp"] = pd.to_datetime(stats["start_time"], unit="s", utc=True)
    stats["avg"] = pd.to_numeric(stats["avg"], errors="coerce")
    stats = stats.dropna(subset=["avg"])
    stats = stats.drop_duplicates(subset=["sensor_id", "timestamp"])
    return stats


def extract_sensor(stats: pd.DataFrame, sensor_id: str) -> pd.Series:
    """Extract a single sensor as a time-indexed Series of hourly averages."""
    mask = stats["sensor_id"] == sensor_id
    sub = stats.loc[mask, ["timestamp", "avg"]].set_index("timestamp").sort_index()
    return sub["avg"]


def extract_room_avg(stats: pd.DataFrame, sensor_ids: list[str]) -> pd.Series:
    """Average multiple room temperature sensors into a single indoor temp series."""
    room_dfs = []
    for sid in sensor_ids:
        s = extract_sensor(stats, sid)
        if len(s) > 100:
            # Filter out obviously bad values (< 10°C or > 40°C for room temp)
            s = s[(s > 10) & (s < 40)]
            room_dfs.append(s.rename(sid))
    if not room_dfs:
        return pd.Series(dtype=float)
    combined = pd.concat(room_dfs, axis=1)
    avg = combined.mean(axis=1).dropna()
    return avg


def load_weather(weather_dir: Path) -> pd.DataFrame:
    """Load all monthly weather CSVs into a single DataFrame."""
    frames = []
    for f in sorted(weather_dir.glob("poznan-*.csv")):
        try:
            df = pd.read_csv(f, parse_dates=["timestamp"])
            frames.append(df)
        except Exception:
            continue
    if not frames:
        return pd.DataFrame()
    weather = pd.concat(frames, ignore_index=True)
    weather = weather.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
    weather = weather.set_index("timestamp")
    if weather.index.tz is None:
        weather.index = weather.index.tz_localize("UTC")
    return weather


# ---------------------------------------------------------------------------
# Strategy 1: Cooling decay (HP-off periods)
# ---------------------------------------------------------------------------

def strategy_cooling_decay(
    hp_power: pd.Series,
    indoor_temp: pd.Series,
    outdoor_temp: pd.Series,
    water_temp: pd.Series | None = None,
    min_duration_h: float = 3.0,
    max_hp_w: float = 100.0,
) -> dict:
    """Find HP-off cooling periods and fit exponential decay for tau."""
    print("\n--- Strategy 1: Cooling Decay (HP-off periods) ---")

    common = hp_power.index.intersection(indoor_temp.index).intersection(outdoor_temp.index)
    if water_temp is not None:
        common = common.intersection(water_temp.index)
    hp_h = hp_power.reindex(common)
    indoor_h = indoor_temp.reindex(common)
    outdoor_h = outdoor_temp.reindex(common)

    print(f"  Aligned {len(common)} hourly points")

    # Exclude cooling mode: water temp < 20°C means HP is not heating
    if water_temp is not None:
        water_h = water_temp.reindex(common)
        heating_mode = water_h >= MIN_WATER_TEMP_HEATING
        n_excluded = (~heating_mode).sum()
        print(f"  Excluded {n_excluded} hours with water temp < {MIN_WATER_TEMP_HEATING}\u00b0C (cooling/off)")
    else:
        heating_mode = pd.Series(True, index=common)

    # Find HP-off periods: consumption < threshold, outdoor cold enough for signal, not in cooling mode
    is_off = (hp_h < max_hp_w) & (outdoor_h < 12) & ((indoor_h - outdoor_h) > 5) & heating_mode

    # Find contiguous runs
    periods = []
    run_start = None
    for i in range(len(is_off)):
        if is_off.iloc[i]:
            if run_start is None:
                run_start = i
        else:
            if run_start is not None:
                duration = i - run_start
                if duration >= min_duration_h:
                    periods.append((run_start, i))
                run_start = None
    if run_start is not None and len(is_off) - run_start >= min_duration_h:
        periods.append((run_start, len(is_off)))

    print(f"  Found {len(periods)} cooling periods (>= {min_duration_h}h, HP < {max_hp_w}W)")

    if not periods:
        return {"tau_hours": None, "n_periods": 0}

    # Fit tau for each period
    taus = []
    for start_i, end_i in periods:
        idx = common[start_i:end_i]
        t_indoor = indoor_h.loc[idx].values
        t_outdoor = outdoor_h.loc[idx].values
        t_hours = np.arange(len(idx), dtype=float)

        # Mean outdoor (doesn't change much over a few hours)
        t_out_mean = np.mean(t_outdoor)
        delta_t = t_indoor - t_out_mean

        # Need positive delta and actual cooling trend
        if delta_t[0] <= 1.0 or delta_t[-1] >= delta_t[0]:
            continue

        # Filter valid points
        valid = delta_t > 0.5
        if np.sum(valid) < 3:
            continue

        log_delta = np.log(delta_t[valid])
        t_valid = t_hours[valid]

        # Linear fit: log(delta) = a - t/tau
        try:
            coeffs = np.polyfit(t_valid, log_delta, 1)
        except (np.linalg.LinAlgError, ValueError):
            continue

        slope = coeffs[0]
        if slope >= -0.005:  # not actually cooling
            continue

        tau = -1.0 / slope

        # R² for quality check
        predicted = coeffs[0] * t_valid + coeffs[1]
        ss_res = np.sum((log_delta - predicted) ** 2)
        ss_tot = np.sum((log_delta - np.mean(log_delta)) ** 2)
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

        if 3 < tau < 200 and r2 > 0.7:
            duration = len(idx)
            temp_drop = t_indoor[0] - t_indoor[-1]
            taus.append(tau)
            print(
                f"    Period {idx[0].strftime('%Y-%m-%d %H:%M')} "
                f"({duration}h): tau={tau:.1f}h, "
                f"drop={temp_drop:.1f}°C, R²={r2:.2f}"
            )

    if not taus:
        print("  No valid fits")
        return {"tau_hours": None, "n_periods": len(periods), "n_fits": 0}

    tau_median = float(np.median(taus))
    tau_iqr = float(np.percentile(taus, 75) - np.percentile(taus, 25)) if len(taus) > 2 else 0

    print(f"\n  Result: tau = {tau_median:.1f}h (IQR={tau_iqr:.1f}, n={len(taus)})")

    return {
        "tau_hours": round(tau_median, 1),
        "tau_iqr": round(tau_iqr, 1),
        "n_periods": len(periods),
        "n_fits": len(taus),
        "all_taus": [round(t, 1) for t in taus],
    }


# ---------------------------------------------------------------------------
# Strategy 2: Steady-state power balance (night)
# ---------------------------------------------------------------------------

def strategy_steady_state(
    hp_production: pd.Series,
    indoor_temp: pd.Series,
    outdoor_temp: pd.Series,
    water_temp: pd.Series | None = None,
    night_hours: tuple[int, int] = (23, 5),
    max_temp_drift: float = 0.5,
) -> dict:
    """Estimate heat_loss from nighttime steady-state: Q_loss = Q_in when dT≈0."""
    print("\n--- Strategy 2: Steady-State Power Balance (nighttime) ---")

    common = hp_production.index.intersection(indoor_temp.index).intersection(outdoor_temp.index)
    if water_temp is not None:
        common = common.intersection(water_temp.index)
    prod_h = hp_production.reindex(common)
    indoor_h = indoor_temp.reindex(common)
    outdoor_h = outdoor_temp.reindex(common)

    # Exclude cooling mode
    if water_temp is not None:
        water_h = water_temp.reindex(common)
        cooling_mask = water_h < MIN_WATER_TEMP_HEATING
        n_excluded = cooling_mask.sum()
        prod_h = prod_h[~cooling_mask]
        indoor_h = indoor_h[~cooling_mask]
        outdoor_h = outdoor_h[~cooling_mask]
        common = prod_h.index
        print(f"  Excluded {n_excluded} hours with water temp < {MIN_WATER_TEMP_HEATING}\u00b0C (cooling/off)")

    print(f"  Aligned {len(common)} hourly points")

    # Filter to nighttime (less solar gain, more stable conditions)
    hour = common.hour
    start_h, end_h = night_hours
    if start_h > end_h:
        is_night = (hour >= start_h) | (hour < end_h)
    else:
        is_night = (hour >= start_h) & (hour < end_h)

    night_idx = common[is_night]
    print(f"  Night hours ({start_h}:00-{end_h}:00): {len(night_idx)} points")

    # Group by date to find stable nights
    indoor_night = indoor_h.loc[night_idx]
    outdoor_night = outdoor_h.loc[night_idx]
    prod_night = prod_h.loc[night_idx]

    heat_loss_estimates = []
    dates = indoor_night.index.date
    unique_dates = sorted(set(dates))

    for date in unique_dates:
        mask = dates == date
        t_in = indoor_night[mask]
        t_out = outdoor_night[mask]
        q_in = prod_night[mask]

        if len(t_in) < 3:
            continue

        # Check temperature stability (max drift)
        temp_range = t_in.max() - t_in.min()
        if temp_range > max_temp_drift:
            continue

        # Must have meaningful heating (HP running) and cold outside
        avg_q = q_in.mean()
        if avg_q < 200:  # HP barely running
            continue

        avg_in = t_in.mean()
        avg_out = t_out.mean()
        delta = avg_in - avg_out

        if delta < 5:  # need decent temperature difference
            continue

        # At steady state: heat_loss_w_per_c = Q_thermal / delta_T
        hl = avg_q / delta
        if 30 < hl < 500:  # sanity check
            heat_loss_estimates.append(hl)
            print(
                f"    {date}: Q={avg_q:.0f}W, "
                f"T_in={avg_in:.1f}\u00b0C, T_out={avg_out:.1f}\u00b0C, "
                f"\u0394T={delta:.1f}\u00b0C \u2192 HL={hl:.1f} W/\u00b0C"
            )

    if not heat_loss_estimates:
        print("  No stable nights found")
        return {"heat_loss_w_per_c": None, "n_nights": 0}

    hl_median = float(np.median(heat_loss_estimates))
    hl_iqr = float(np.percentile(heat_loss_estimates, 75) - np.percentile(heat_loss_estimates, 25)) if len(heat_loss_estimates) > 2 else 0

    print(f"\n  Result: heat_loss = {hl_median:.1f} W/\u00b0C (IQR={hl_iqr:.1f}, n={len(heat_loss_estimates)})")

    return {
        "heat_loss_w_per_c": round(hl_median, 1),
        "heat_loss_iqr": round(hl_iqr, 1),
        "n_nights": len(heat_loss_estimates),
        "all_estimates": [round(x, 1) for x in sorted(heat_loss_estimates)],
    }


# ---------------------------------------------------------------------------
# Strategy 3: Dynamic energy balance regression
# ---------------------------------------------------------------------------

def strategy_regression(
    hp_production: pd.Series,
    indoor_temp: pd.Series,
    outdoor_temp: pd.Series,
    water_temp: pd.Series | None = None,
    wind_speed: pd.Series | None = None,
) -> dict:
    """Linear regression: Q_in ~ heat_loss * (T_in - T_out) when dT_indoor ~ 0.

    Filter for hours where indoor temp is nearly constant (|dT| < 0.2 deg/h),
    then regress HP production on delta-T.
    """
    print("\n--- Strategy 3: Dynamic Energy Balance Regression ---")

    common = hp_production.index.intersection(indoor_temp.index).intersection(outdoor_temp.index)
    if water_temp is not None:
        common = common.intersection(water_temp.index)
    prod_h = hp_production.reindex(common)
    indoor_h = indoor_temp.reindex(common)
    outdoor_h = outdoor_temp.reindex(common)

    # Exclude cooling mode
    if water_temp is not None:
        water_h = water_temp.reindex(common)
        cooling_mask = water_h < MIN_WATER_TEMP_HEATING
        n_excluded = cooling_mask.sum()
        prod_h = prod_h[~cooling_mask]
        indoor_h = indoor_h[~cooling_mask]
        outdoor_h = outdoor_h[~cooling_mask]
        common = prod_h.index
        print(f"  Excluded {n_excluded} hours with water temp < {MIN_WATER_TEMP_HEATING}\u00b0C (cooling/off)")

    # Indoor temp change rate (deg/h)
    dt_indoor = indoor_h.diff()

    # Filter: quasi-steady-state (small indoor temp change), heating season, meaningful delta-T
    delta_t = indoor_h - outdoor_h
    mask = (
        (dt_indoor.abs() < 0.2) &
        (delta_t > 5) &
        (outdoor_h < 12) &
        (prod_h > 200) &
        dt_indoor.notna()
    )

    x = delta_t[mask].values
    y = prod_h[mask].values

    print(f"  Quasi-steady-state points: {len(x)} (out of {len(common)})")

    if len(x) < 20:
        print("  Insufficient data")
        return {"heat_loss_w_per_c": None, "n_points": len(x)}

    # Robust regression: use median of y/x ratios (more robust than OLS)
    ratios = y / x
    # Filter outliers (IQR method)
    q1, q3 = np.percentile(ratios, [25, 75])
    iqr = q3 - q1
    valid = (ratios > q1 - 1.5 * iqr) & (ratios < q3 + 1.5 * iqr)
    ratios_clean = ratios[valid]

    if len(ratios_clean) < 10:
        print("  Too few points after outlier removal")
        return {"heat_loss_w_per_c": None, "n_points": len(x)}

    hl_median = float(np.median(ratios_clean))

    # Also do OLS for comparison
    coeffs = np.polyfit(x[valid], y[valid], 1)
    hl_ols = float(coeffs[0])

    # R2 of OLS fit
    predicted = coeffs[0] * x[valid] + coeffs[1]
    ss_res = np.sum((y[valid] - predicted) ** 2)
    ss_tot = np.sum((y[valid] - np.mean(y[valid])) ** 2)
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0

    print(f"  OLS slope:    {hl_ols:.1f} W/\u00b0C  (R\u00b2={r2:.2f}, intercept={coeffs[1]:.0f}W)")
    print(f"  Median ratio: {hl_median:.1f} W/\u00b0C")

    # Wind correction if available
    wind_correction = None
    if wind_speed is not None:
        w = wind_speed.reindex(common)
        # Get wind values for the quasi-steady-state points only
        w_filtered = w[mask].values
        w_notna = ~np.isnan(w_filtered)
        if np.sum(w_notna) > 20:
            x_w = x[w_notna]
            y_w = y[w_notna]
            w_vals = w_filtered[w_notna]
            low_wind = w_vals < 3
            high_wind = w_vals >= 6
            if np.sum(low_wind) > 5 and np.sum(high_wind) > 5:
                hl_low = float(np.median(y_w[low_wind] / x_w[low_wind]))
                hl_high = float(np.median(y_w[high_wind] / x_w[high_wind]))
                wind_correction = hl_high - hl_low
                print(f"  Wind effect: low(<3 m/s)={hl_low:.1f}, high(>6 m/s)={hl_high:.1f} W/\u00b0C (delta={wind_correction:.1f})")

    return {
        "heat_loss_w_per_c": round(hl_median, 1),
        "heat_loss_ols": round(hl_ols, 1),
        "r2": round(r2, 3),
        "intercept_w": round(float(coeffs[1]), 0),
        "n_points": len(ratios_clean),
        "wind_correction_w_per_c": round(wind_correction, 1) if wind_correction else None,
    }


# ---------------------------------------------------------------------------
# Combine strategies
# ---------------------------------------------------------------------------

def combine_estimates(s1: dict, s2: dict, s3: dict) -> dict:
    """Combine estimates from all strategies into final building parameters."""
    print(f"\n{'=' * 60}")
    print("Final Estimate")
    print(f"{'=' * 60}")

    # Collect heat_loss estimates (strategies 2 and 3)
    hl_values = []
    hl_weights = []
    if s2.get("heat_loss_w_per_c"):
        hl_values.append(s2["heat_loss_w_per_c"])
        hl_weights.append(2.0)  # steady-state is most reliable
        print(f"  S2 (steady-state): {s2['heat_loss_w_per_c']:.1f} W/\u00b0C  (weight=2)")
    if s3.get("heat_loss_w_per_c"):
        hl_values.append(s3["heat_loss_w_per_c"])
        w = 1.5 if s3.get("r2", 0) > 0.5 else 0.5
        hl_weights.append(w)
        print(f"  S3 (regression):   {s3['heat_loss_w_per_c']:.1f} W/\u00b0C  (weight={w})")

    if not hl_values:
        print("  WARNING: No heat_loss estimates available, using default 150 W/\u00b0C")
        heat_loss = 150.0
    else:
        heat_loss = float(np.average(hl_values, weights=hl_weights))
        print(f"\n  Weighted heat_loss: {heat_loss:.1f} W/\u00b0C")

    # Tau from strategy 1
    tau = s1.get("tau_hours")
    if tau:
        print(f"  Tau from cooling decay: {tau:.1f} h")
    else:
        print("  WARNING: No tau estimate, deriving from heat_loss with assumed mass")
        # Assume medium thermal mass ~2.5 kWh/deg
        tau = 2.5 * 1000 / heat_loss
        print(f"  Derived tau: {tau:.1f} h (assuming 2.5 kWh/\u00b0C mass)")

    # Derive thermal_mass = heat_loss * tau (in kWh/deg)
    thermal_mass = heat_loss * tau / 1000
    print(f"\n  thermal_mass = heat_loss x tau / 1000")
    print(f"               = {heat_loss:.1f} x {tau:.1f} / 1000")
    print(f"               = {thermal_mass:.2f} kWh/\u00b0C")

    # Sanity checks
    if thermal_mass < 0.5:
        print(f"  WARNING: thermal_mass {thermal_mass:.2f} seems too low, clamping to 1.0")
        thermal_mass = 1.0
    elif thermal_mass > 10:
        print(f"  WARNING: thermal_mass {thermal_mass:.2f} seems too high, clamping to 5.0")
        thermal_mass = 5.0

    if heat_loss < 50:
        print(f"  WARNING: heat_loss {heat_loss:.1f} seems too low, clamping to 80")
        heat_loss = 80.0
    elif heat_loss > 400:
        print(f"  WARNING: heat_loss {heat_loss:.1f} seems too high, clamping to 300")
        heat_loss = 300.0

    result = {
        "heat_loss_w_per_c": round(heat_loss, 1),
        "thermal_mass_kwh_per_c": round(thermal_mass, 2),
        "tau_hours": round(tau, 1),
    }

    print(f"\n  FINAL: heat_loss={result['heat_loss_w_per_c']} W/\u00b0C, "
          f"thermal_mass={result['thermal_mass_kwh_per_c']} kWh/\u00b0C, "
          f"tau={result['tau_hours']}h")

    return result


# ---------------------------------------------------------------------------
# Config update
# ---------------------------------------------------------------------------

def update_config(config_path: Path, params: dict) -> None:
    """Update thermal_params in config file."""
    config = json.loads(config_path.read_text())
    tp = config.setdefault("thermal_params", {})
    tp["heat_loss_w_per_c"] = params["heat_loss_w_per_c"]
    tp["thermal_mass_kwh_per_c"] = params["thermal_mass_kwh_per_c"]
    config_path.write_text(json.dumps(config, indent=2) + "\n")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Estimate building thermal parameters")
    parser.add_argument("--days", type=int, default=0, help="Use last N days only (0 = all data)")
    parser.add_argument("--dry-run", action="store_true", help="Don't update config")
    parser.add_argument("--config", type=str, default=None, help="Config file to update")
    parser.add_argument("--input-dir", type=str, default=None, help="Input data directory")
    args = parser.parse_args()

    input_dir = Path(args.input_dir) if args.input_dir else INPUT_DIR
    config_path = Path(args.config) if args.config else CONFIG_PATH

    if not input_dir.is_dir():
        print(f"Input directory not found: {input_dir}", file=sys.stderr)
        sys.exit(1)

    stats_dir = input_dir / "stats"
    if not stats_dir.is_dir():
        print(f"Stats directory not found: {stats_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"Loading stats data from {stats_dir}...")
    stats = load_stats(stats_dir)
    if stats.empty:
        print("Error: No stats data loaded", file=sys.stderr)
        sys.exit(1)
    print(f"  Total: {len(stats)} rows, {stats['sensor_id'].nunique()} sensors")
    print(f"  Range: {stats['timestamp'].min().date()} to {stats['timestamp'].max().date()}")

    # Extract room average temperature
    indoor_temp = extract_room_avg(stats, ROOM_TEMP_SENSORS)
    found_rooms = []
    for sid in ROOM_TEMP_SENSORS:
        s = extract_sensor(stats, sid)
        if len(s) > 100:
            found_rooms.append(sid.split(".")[-1].replace("_temperature", ""))
    print(f"  Indoor temp: {len(indoor_temp)} hourly points from {len(found_rooms)} rooms")
    print(f"    Rooms: {', '.join(found_rooms)}")
    if len(indoor_temp) > 0:
        print(f"    Mean: {indoor_temp.mean():.1f}\u00b0C, range: [{indoor_temp.min():.1f}, {indoor_temp.max():.1f}]")

    # Extract HP sensors
    hp_production = extract_sensor(stats, HP_PRODUCTION_SENSOR)
    hp_heat_power = extract_sensor(stats, HP_HEAT_POWER_SENSOR)
    outdoor_temp = extract_sensor(stats, OUTDOOR_TEMP_SENSOR)
    water_temp = extract_sensor(stats, WATER_TEMP_SENSOR)

    print(f"  HP production:  {len(hp_production)} points, mean {hp_production.mean():.0f}W")
    print(f"  HP heat power:  {len(hp_heat_power)} points, mean {hp_heat_power.mean():.0f}W")
    print(f"  Outdoor temp:   {len(outdoor_temp)} points, mean {outdoor_temp.mean():.1f}\u00b0C")
    print(f"  Water temp:     {len(water_temp)} points, mean {water_temp.mean():.1f}\u00b0C")

    # Load weather data for wind
    weather = load_weather(input_dir / "weather")
    wind_speed = None
    if not weather.empty:
        print(f"  Weather: {len(weather)} hours")
        if "wind_speed_10m" in weather.columns:
            wind_speed = weather["wind_speed_10m"]

    # Trim to --days if specified
    if args.days > 0:
        cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=args.days)
        indoor_temp = indoor_temp[indoor_temp.index >= cutoff]
        hp_production = hp_production[hp_production.index >= cutoff]
        hp_heat_power = hp_heat_power[hp_heat_power.index >= cutoff]
        outdoor_temp = outdoor_temp[outdoor_temp.index >= cutoff]
        water_temp = water_temp[water_temp.index >= cutoff]
        if wind_speed is not None:
            wind_speed = wind_speed[wind_speed.index >= cutoff]
        print(f"\n  Filtered to last {args.days} days")

    # Filter to heating season only (HP doesn't do space heating in summer)
    def keep_heating(s: pd.Series) -> pd.Series:
        return s[s.index.month.isin(HEATING_MONTHS)]

    months_str = ", ".join(str(m) for m in sorted(HEATING_MONTHS))
    n_before = len(indoor_temp)
    indoor_temp = keep_heating(indoor_temp)
    hp_production = keep_heating(hp_production)
    hp_heat_power = keep_heating(hp_heat_power)
    outdoor_temp = keep_heating(outdoor_temp)
    water_temp = keep_heating(water_temp)
    if wind_speed is not None:
        wind_speed = keep_heating(wind_speed)
    print(f"\n  Heating season filter (months {months_str}): {n_before} -> {len(indoor_temp)} indoor points")

    # Validate minimum data
    if len(indoor_temp) < 100:
        print(f"\nError: Insufficient indoor temp data ({len(indoor_temp)} points)", file=sys.stderr)
        sys.exit(1)
    if len(outdoor_temp) < 100:
        print(f"\nError: Insufficient outdoor temp data ({len(outdoor_temp)} points)", file=sys.stderr)
        sys.exit(1)

    # Run strategies
    print(f"\n{'=' * 60}")
    print("Running thermal estimation strategies...")
    print(f"{'=' * 60}")

    # Strategy 1: uses HP electrical consumption to detect HP-off periods
    s1 = strategy_cooling_decay(
        hp_power=hp_heat_power,
        indoor_temp=indoor_temp,
        outdoor_temp=outdoor_temp,
        water_temp=water_temp,
    )

    # Strategy 2: uses HP thermal production for energy balance
    s2 = {"heat_loss_w_per_c": None, "n_nights": 0}
    if len(hp_production) > 100:
        s2 = strategy_steady_state(
            hp_production=hp_production,
            indoor_temp=indoor_temp,
            outdoor_temp=outdoor_temp,
            water_temp=water_temp,
        )
    else:
        print("\n--- Strategy 2: SKIPPED (no hp_production data) ---")

    # Strategy 3: regression using HP thermal production
    s3 = {"heat_loss_w_per_c": None}
    if len(hp_production) > 100:
        s3 = strategy_regression(
            hp_production=hp_production,
            indoor_temp=indoor_temp,
            outdoor_temp=outdoor_temp,
            water_temp=water_temp,
            wind_speed=wind_speed,
        )
    else:
        print("\n--- Strategy 3: SKIPPED (no hp_production data) ---")

    # Combine
    result = combine_estimates(s1, s2, s3)

    # Show current config vs new
    if config_path.exists():
        current = json.loads(config_path.read_text()).get("thermal_params", {})
        cur_hl = current.get("heat_loss_w_per_c", "?")
        cur_tm = current.get("thermal_mass_kwh_per_c", "?")
        print(f"\n  Previous: heat_loss={cur_hl} W/\u00b0C, thermal_mass={cur_tm} kWh/\u00b0C")

    # Save detailed results
    output = {
        "final": result,
        "strategy_1_cooling_decay": s1,
        "strategy_2_steady_state": s2,
        "strategy_3_regression": s3,
    }
    results_path = SCRIPT_DIR / "thermal_estimate.json"
    results_path.write_text(json.dumps(output, indent=2) + "\n")
    print(f"\n  Detailed results: {results_path}")

    if args.dry_run:
        print(f"\n  --dry-run: config NOT updated")
    else:
        if config_path.exists():
            update_config(config_path, result)
            print(f"\n  Updated: {config_path}")
            print(f"  Run 'make deploy' to apply")
        else:
            print(f"\n  Config not found: {config_path}", file=sys.stderr)


if __name__ == "__main__":
    main()
