#!/usr/bin/env python3
"""Estimate building thermal parameters from sensor history.

Port of R analysis 21_room_thermal_response.R methodology:
1. Load hourly stats CSVs (sensor_id, start_time, avg, min_val, max_val)
2. Extract room temps + outdoor temp + HP consumption
3. Find HP-off cooling periods (consumption <200W, outdoor <12°C, consecutive hours)
4. Per-room cooling rates, normalized by delta-T
5. Estimate tau (time constant) and derive heat_loss_w_per_c + thermal_mass_kwh_per_c
6. Output JSON with per-room breakdown

Usage:
    python scripts/estimate_thermal.py --config config.local.json --data-dir ../input/stats
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd


def load_stats(data_dir: Path) -> pd.DataFrame:
    """Load all stats CSVs into a single DataFrame."""
    frames = []
    for f in sorted(data_dir.glob("*.csv")):
        try:
            df = pd.read_csv(f)
            if {"sensor_id", "start_time", "avg"}.issubset(df.columns):
                frames.append(df)
        except Exception as e:
            print(f"  Warning: skipping {f.name}: {e}", file=sys.stderr)
    if not frames:
        print("No valid stats CSVs found.", file=sys.stderr)
        sys.exit(1)
    combined = pd.concat(frames, ignore_index=True)
    combined = combined.drop_duplicates(subset=["sensor_id", "start_time"])
    combined["timestamp"] = pd.to_datetime(combined["start_time"], unit="s", utc=True)
    return combined


def pivot_sensor(stats: pd.DataFrame, sensor_id: str) -> pd.Series:
    """Extract a single sensor as a time-indexed Series."""
    df = stats[stats["sensor_id"] == sensor_id].copy()
    df = df.drop_duplicates(subset=["timestamp"]).set_index("timestamp").sort_index()
    return df["avg"]


def estimate_room(
    room_temp: pd.Series,
    outdoor_temp: pd.Series,
    hp_power: pd.Series | None,
) -> dict | None:
    """Estimate thermal parameters for a single room.

    Returns dict with cooling_rate_median, tau_hours, normalized_rate,
    or None if insufficient data.
    """
    # Align to common hourly index
    common = room_temp.index.intersection(outdoor_temp.index)
    if hp_power is not None:
        common = common.intersection(hp_power.index)
    if len(common) < 100:
        return None

    rt = room_temp.reindex(common)
    ot = outdoor_temp.reindex(common)
    hp = hp_power.reindex(common) if hp_power is not None else None

    # Compute hour-to-hour temperature change
    temp_change = rt.diff()
    delta_t = rt - ot

    # Find cooling periods: temp dropping, HP off (<200W), heating season (outdoor <12)
    mask = (temp_change < 0) & (ot < 12) & (delta_t > 2)
    if hp is not None:
        mask = mask & (hp < 200)

    # Consecutive hours only (gap = 1h)
    time_gap = rt.index.to_series().diff().dt.total_seconds() / 3600
    mask = mask & (time_gap == 1.0)

    cooling = pd.DataFrame({
        "cooling_rate": -temp_change[mask],
        "delta_t": delta_t[mask],
    }).dropna()

    # Sanity filter
    cooling = cooling[(cooling["cooling_rate"] > 0) & (cooling["cooling_rate"] < 3)]
    if len(cooling) < 10:
        return None

    # Normalized rate: cooling per °C of indoor-outdoor difference
    cooling["normalized"] = cooling["cooling_rate"] / cooling["delta_t"]
    cooling = cooling[cooling["normalized"] < 0.5]

    median_rate = float(cooling["cooling_rate"].median())
    median_norm = float(cooling["normalized"].median())
    hours_per_degree = 1.0 / median_rate if median_rate > 0 else float("inf")

    # Tau = time constant in hours (≈ hours_per_degree / median_delta_t ratio)
    # From Newton's law of cooling: dT/dt = -(1/tau) * (T_indoor - T_outdoor)
    # normalized_rate ≈ 1/tau → tau ≈ 1/normalized_rate
    tau_h = 1.0 / median_norm if median_norm > 0 else float("inf")

    return {
        "cooling_rate_c_per_h": round(median_rate, 4),
        "normalized_rate_per_c": round(median_norm, 4),
        "hours_per_degree": round(hours_per_degree, 1),
        "tau_hours": round(tau_h, 1),
        "n_samples": len(cooling),
    }


def derive_building_params(room_results: dict, avg_indoor: float = 21.0) -> dict:
    """Derive whole-building heat_loss_w_per_c and thermal_mass_kwh_per_c.

    Uses area-weighted average of room parameters.
    heat_loss = thermal_mass / tau  (in W/°C when thermal_mass is in Wh/°C)
    """
    taus = [r["tau_hours"] for r in room_results.values() if r and r["tau_hours"] < 1000]
    if not taus:
        return {"heat_loss_w_per_c": 150.0, "thermal_mass_kwh_per_c": 2.0}

    # Building-level tau = median of room taus (they share the same water circuit)
    tau_h = float(np.median(taus))

    # Typical residential thermal mass: 1.5-3 kWh/°C for a well-insulated house
    # Use 2.0 as starting point, then derive heat loss from tau
    thermal_mass_kwh_per_c = 2.0
    # heat_loss = thermal_mass / tau → W/°C
    heat_loss_w_per_c = thermal_mass_kwh_per_c * 1000 / tau_h

    return {
        "heat_loss_w_per_c": round(heat_loss_w_per_c, 1),
        "thermal_mass_kwh_per_c": thermal_mass_kwh_per_c,
        "tau_hours": round(tau_h, 1),
    }


def main():
    parser = argparse.ArgumentParser(description="Estimate building thermal parameters")
    parser.add_argument("--config", default="config.local.json", help="Config file path")
    parser.add_argument("--data-dir", default="../input/stats", help="Stats CSV directory")
    parser.add_argument("--output", default=None, help="Output JSON file (default: stdout)")
    args = parser.parse_args()

    config_path = Path(args.config)
    data_dir = Path(args.data_dir)

    if not config_path.exists():
        print(f"Config not found: {config_path}", file=sys.stderr)
        sys.exit(1)
    if not data_dir.is_dir():
        print(f"Data directory not found: {data_dir}", file=sys.stderr)
        sys.exit(1)

    config = json.loads(config_path.read_text())
    hp = config.get("heat_pump", {})
    outdoor_entity = hp.get("outdoor_temp_entity", "")
    consumption_entity = hp.get("consumption_entity", "")
    rooms = config.get("rooms", [])

    print(f"Loading stats from {data_dir}...")
    stats = load_stats(data_dir)
    sensors = stats["sensor_id"].unique()
    print(f"  {len(stats)} rows, {len(sensors)} sensors")

    # Load outdoor temp and HP consumption
    outdoor = pivot_sensor(stats, outdoor_entity) if outdoor_entity in sensors else None
    hp_power = pivot_sensor(stats, consumption_entity) if consumption_entity in sensors else None

    if outdoor is None:
        print("Outdoor temperature sensor not found in data.", file=sys.stderr)
        sys.exit(1)

    print(f"\nOutdoor temp: {len(outdoor)} hours")
    if hp_power is not None:
        print(f"HP consumption: {len(hp_power)} hours")
    else:
        print("HP consumption: not found (will estimate without)")

    # Per-room analysis
    print("\n--- Per-Room Cooling Analysis ---")
    room_results = {}
    for room in rooms:
        sensor = room["temp_entity"]
        name = room["name"]
        if sensor not in sensors:
            print(f"  {name}: sensor not in data, skipping")
            continue

        room_temp = pivot_sensor(stats, sensor)
        result = estimate_room(room_temp, outdoor, hp_power)
        room_results[room["id"]] = result

        if result:
            print(
                f"  {name:20s}  rate={result['cooling_rate_c_per_h']:.3f} °C/h  "
                f"tau={result['tau_hours']:.0f}h  "
                f"samples={result['n_samples']}"
            )
        else:
            print(f"  {name:20s}  insufficient data")

    # Building-level parameters
    building = derive_building_params(room_results)
    print(f"\n--- Building Estimate ---")
    print(f"  heat_loss_w_per_c:     {building['heat_loss_w_per_c']} W/°C")
    print(f"  thermal_mass_kwh_per_c: {building['thermal_mass_kwh_per_c']} kWh/°C")
    print(f"  tau (time constant):    {building['tau_hours']} h")

    output = {
        "building": building,
        "rooms": room_results,
    }

    if args.output:
        Path(args.output).write_text(json.dumps(output, indent=2) + "\n")
        print(f"\nOutput written to {args.output}")
    else:
        print(f"\n{json.dumps(output, indent=2)}")


if __name__ == "__main__":
    main()
