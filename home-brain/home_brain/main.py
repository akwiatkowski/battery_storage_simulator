"""Core async cycle orchestration."""

import asyncio
import json
import logging
import math
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from .config import Config
from .controller.offset import OffsetDecision, compute_offset
from .controller.safety import check_safety
from .diagnostics.logger import log_cycle_summary
from .diagnostics.publisher import publish_diagnostics
from .ha.client import HAClient
from .rooms.state import RoomState, parse_sensor_value, update_room_state
from .thermal.impact_factors import compute_all_factors
from .thermal.model import BuildingThermalModel
from .weather.cache import ForecastCache
from .web.history import CycleHistory, CycleSnapshot
from .web.server import WebServer

log = logging.getLogger(__name__)


def generate_suggestions(
    room_states: list[RoomState],
    forecast: pd.DataFrame | None,
    now: datetime,
) -> list[str]:
    """Generate seasonal / environmental suggestions."""
    suggestions: list[str] = []

    # High CO2
    for rs in room_states:
        if rs.current_co2 is not None and rs.current_co2 > 1200:
            suggestions.append(
                f"CO2 at {rs.current_co2:.0f} ppm in {rs.config.name} "
                "-- ventilate before sleep"
            )

    # High humidity in bathroom
    for rs in room_states:
        if (
            rs.current_humidity is not None
            and rs.current_humidity > 75
            and "bathroom" in rs.config.id
        ):
            suggestions.append(
                f"Bathroom humidity {rs.current_humidity:.0f}% -- run ventilation"
            )

    # Summer bedroom overheat warning
    if forecast is not None and not forecast.empty and now.month in (6, 7, 8):
        tonight = forecast[
            (forecast["timestamp"].dt.hour >= 20)
            | (forecast["timestamp"].dt.hour <= 6)
        ]
        if not tonight.empty:
            min_outdoor = tonight["temperature_2m"].min()
            for rs in room_states:
                if (
                    rs.config.floor == "first"
                    and rs.current_temp is not None
                    and rs.current_temp > 24
                ):
                    suggestions.append(
                        f"{rs.config.name} above 24 C -- ventilate between "
                        f"03:00-08:00 when outdoor drops to {min_outdoor:.0f} C"
                    )

    return suggestions


class CycleState:
    """Mutable state preserved across cycles."""

    def __init__(self) -> None:
        self.current_offset: float = 0.0
        self.last_change_time: datetime | None = None
        self.ha_failures: int = 0
        self.cycle_count: int = 0
        self.pressure_history: list[tuple[float, float]] = []  # (timestamp_s, hPa)

    def record_pressure(self, timestamp_s: float, hpa: float) -> None:
        self.pressure_history.append((timestamp_s, hpa))
        cutoff = timestamp_s - 8 * 3600  # keep 8 hours
        self.pressure_history = [
            (t, v) for t, v in self.pressure_history if t >= cutoff
        ]

    def pressure_6h_ago(self, now_s: float) -> float | None:
        target = now_s - 6 * 3600
        # Find closest reading to 6h ago
        candidates = [
            (t, v)
            for t, v in self.pressure_history
            if abs(t - target) < 1800  # within 30 min
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda x: abs(x[0] - target))[1]

    def save(self, path: Path) -> None:
        data = {
            "current_offset": self.current_offset,
            "last_change_time": (
                self.last_change_time.isoformat() if self.last_change_time else None
            ),
            "cycle_count": self.cycle_count,
            "pressure_history": self.pressure_history[-100:],
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    def load(self, path: Path) -> None:
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            self.current_offset = data.get("current_offset", 0.0)
            if data.get("last_change_time"):
                self.last_change_time = datetime.fromisoformat(data["last_change_time"])
            self.cycle_count = data.get("cycle_count", 0)
            self.pressure_history = data.get("pressure_history", [])
        except Exception as e:
            log.warning("Failed to load state: %s", e)


_cycles_since_startup = 0


async def run_cycle(
    config: Config,
    client: HAClient,
    weather_cache: ForecastCache,
    thermal_model: BuildingThermalModel,
    room_states: list[RoomState],
    state: CycleState,
    history: CycleHistory | None = None,
) -> OffsetDecision | None:
    """Execute one control cycle."""
    global _cycles_since_startup
    now = datetime.now(timezone.utc)
    now_s = now.timestamp()
    start = time.monotonic()
    state.cycle_count += 1
    _cycles_since_startup += 1

    # 1. Read all sensor states from HA
    all_states = await client.get_all_states()
    if not all_states:
        state.ha_failures += 1
        log.warning("Failed to get HA states (failure %d)", state.ha_failures)
        if state.ha_failures >= 3:
            # Safety: reset to 0
            override = check_safety(config, _empty_decision(state), room_states, state.ha_failures)
            if override.triggered and override.override_offset is not None and not config.dry_run:
                await client.set_offset(
                    config.heat_pump.offset_write_entity,
                    override.override_offset,
                )
                state.current_offset = override.override_offset
        return None

    state.ha_failures = 0

    # 2. Refresh weather forecast if stale
    forecast = await weather_cache.get_forecast(
        config.location.latitude,
        config.location.longitude,
    )

    # 2b. Log forecast quality on first cycle after startup
    if _cycles_since_startup == 1:
        if forecast is not None and not forecast.empty:
            hrs = len(forecast)
            t_min = forecast["temperature_2m"].min()
            t_max = forecast["temperature_2m"].max()
            log.info("Weather forecast: %d hours, %.0f–%.0f°C", hrs, t_min, t_max)
        else:
            log.warning("No weather forecast available")

    # 3. Update room states
    for rs in room_states:
        update_room_state(rs, all_states, now)

    # 4. Read HP sensors
    outdoor_temp = parse_sensor_value(
        all_states.get(config.heat_pump.outdoor_temp_entity)
    )
    inlet_temp = parse_sensor_value(
        all_states.get(config.heat_pump.inlet_temp_entity)
    )
    cop = parse_sensor_value(all_states.get(config.heat_pump.cop_entity))
    spot_price = parse_sensor_value(all_states.get(config.spot_price_entity))

    # Read current offset from HA
    offset_state = all_states.get(config.heat_pump.offset_read_entity)
    if offset_state:
        read_offset = parse_sensor_value(offset_state)
        if read_offset is not None:
            state.current_offset = read_offset

    # Weather sensors
    wind_speed = parse_sensor_value(
        all_states.get(config.weather_sensors.wind_speed_entity)
    )
    pressure = parse_sensor_value(
        all_states.get(config.weather_sensors.pressure_entity)
    )
    if pressure is not None:
        state.record_pressure(now_s, pressure)

    # Outdoor temp from weather sensor (fallback to HP sensor)
    outdoor_sensor_temp = parse_sensor_value(
        all_states.get(config.weather_sensors.outdoor_temp_entity)
    )
    outdoor_c = outdoor_sensor_temp if outdoor_sensor_temp is not None else outdoor_temp

    # 4a. Log missing sensor data (first cycle after startup, then every 10 cycles)
    if _cycles_since_startup == 1 or _cycles_since_startup % 10 == 0:
        missing = []
        if outdoor_temp is None and outdoor_sensor_temp is None:
            missing.append("outdoor_temp (HP + weather sensor)")
        if inlet_temp is None:
            missing.append(f"inlet_temp ({config.heat_pump.inlet_temp_entity})")
        if spot_price is None:
            missing.append(f"spot_price ({config.spot_price_entity})")
        if pressure is None and config.weather_sensors.pressure_entity:
            missing.append(f"pressure ({config.weather_sensors.pressure_entity})")
        if wind_speed is None and config.weather_sensors.wind_speed_entity:
            missing.append(f"wind_speed ({config.weather_sensors.wind_speed_entity})")
        stale_rooms = [rs.config.name for rs in room_states if rs.current_temp is None]
        no_humidity = [rs.config.name for rs in room_states if rs.config.humidity_entity and rs.current_humidity is None]
        if stale_rooms:
            missing.append(f"room_temp: {', '.join(stale_rooms)}")
        if no_humidity:
            missing.append(f"humidity: {', '.join(no_humidity)}")
        if missing:
            log.warning("Missing sensors: %s", "; ".join(missing))
        else:
            log.info("All sensors OK (%d rooms, outdoor=%.1f°C, inlet=%s, price=%s)",
                     len(room_states),
                     outdoor_c if outdoor_c is not None else 0,
                     f"{inlet_temp:.1f}°C" if inlet_temp is not None else "N/A",
                     f"{spot_price:.3f}" if spot_price is not None else "N/A")

    # 4b. Update thermal model
    if inlet_temp is not None:
        thermal_model.record_inlet_temp(now_s, inlet_temp)

    # 5. Power outage simulation
    outdoor_temps_hourly: list[float] = []
    if forecast is not None and not forecast.empty:
        now_ts = pd.Timestamp(now)
        future = forecast[forecast["timestamp"] >= now_ts].sort_values("timestamp")
        outdoor_temps_hourly = future["temperature_2m"].tolist()[:48]
    elif outdoor_c is not None:
        outdoor_temps_hourly = [outdoor_c] * 48

    thermal_charge = thermal_model.compute_charge_state(
        room_states,
        outdoor_temps_hourly,
        inlet_temp,
        config.heat_pump.max_power_w,
        cop if cop and cop > 0 else 3.0,
    )

    # 6. Compute impact factors
    pressure_6h = state.pressure_6h_ago(now_s)
    factors = compute_all_factors(
        config=config,
        thermal_model=thermal_model,
        room_states=room_states,
        forecast=forecast,
        now=now,
        outdoor_temp_c=outdoor_c,
        wind_speed_ms=wind_speed,
        current_pressure_hpa=pressure,
        pressure_6h_ago_hpa=pressure_6h,
    )

    # 7. Compute offset decision
    decision = compute_offset(
        config=config,
        factors=factors,
        room_states=room_states,
        thermal_charge=thermal_charge,
        current_offset=state.current_offset,
        spot_price=spot_price,
        last_change_time=state.last_change_time,
        now=now,
    )

    # 8. Safety checks
    override = check_safety(config, decision, room_states, state.ha_failures)
    if override.triggered and override.override_offset is not None:
        log.warning("Safety override: %s", override.reason)
        decision.applied_offset = override.override_offset
        decision.action = "adjust"
        decision.reasons.append(f"SAFETY: {override.reason}")

    # 9. Write offset to HA
    if decision.action == "adjust" and abs(decision.applied_offset - state.current_offset) > 0.01:
        if config.dry_run:
            log.info(
                "DRY RUN: would set offset %+.1f -> %+.1f",
                state.current_offset,
                decision.applied_offset,
            )
        else:
            success = await client.set_offset(
                config.heat_pump.offset_write_entity,
                decision.applied_offset,
            )
            if success:
                log.info(
                    "Offset changed: %+.1f -> %+.1f",
                    state.current_offset,
                    decision.applied_offset,
                )
                state.current_offset = decision.applied_offset
                state.last_change_time = now
            else:
                log.error("Failed to set offset")
                decision.action = "error"

    # 10. Generate suggestions
    suggestions = generate_suggestions(room_states, forecast, now)

    # 11. Publish diagnostics
    try:
        await publish_diagnostics(client, decision, room_states, suggestions)
    except Exception as e:
        log.warning("Failed to publish diagnostics: %s", e)

    # 12. Log cycle summary
    elapsed = time.monotonic() - start
    log_cycle_summary(decision, room_states, state.cycle_count, elapsed)

    # 13. Record snapshot for web dashboard
    if history is not None:
        snapshot = CycleSnapshot(
            timestamp=now_s,
            offset=decision.applied_offset,
            target_offset=decision.target_offset,
            action=decision.action,
            thermal_charge_pct=decision.thermal_charge.charge_pct,
            hours_to_16c=decision.thermal_charge.hours_to_16c,
            inlet_temp_c=decision.thermal_charge.inlet_temp_c,
            inlet_trend_c_per_h=decision.thermal_charge.inlet_trend_c_per_h,
            room_temps={
                rs.config.id: rs.current_temp
                for rs in room_states
                if rs.current_temp is not None
            },
            room_humidities={
                rs.config.id: rs.current_humidity
                for rs in room_states
                if rs.current_humidity is not None
            },
            room_info={
                rs.config.id: {
                    "name": rs.config.name,
                    "floor": rs.config.floor,
                    "comfort_temp": rs.config.comfort_temp,
                    "setback_temp": rs.config.setback_temp,
                    "in_comfort": rs.in_comfort_period,
                }
                for rs in room_states
            },
            pressure_hpa=pressure,
            outdoor_temp_c=outdoor_c,
            spot_price=spot_price,
            factors=[
                {
                    "name": f.name,
                    "description": f.description,
                    "delta_c": f.delta_c,
                    "offset_contribution": f.offset_contribution,
                    "confidence": f.confidence,
                }
                for f in decision.factors
            ],
            reasons=decision.reasons,
            suggestions=suggestions,
            elapsed_s=round(elapsed, 2),
            cycle_count=state.cycle_count,
        )
        history.append(snapshot)

    return decision


def _empty_decision(state: CycleState) -> OffsetDecision:
    """Create an empty decision for safety checks when HA is unreachable."""
    from .thermal.model import ThermalChargeState

    return OffsetDecision(
        target_offset=0.0,
        applied_offset=state.current_offset,
        factors=[],
        reasons=["HA unreachable"],
        action="hold",
        thermal_charge=ThermalChargeState(
            charge_pct=50.0,
            inlet_temp_c=None,
            inlet_trend_c_per_h=None,
            avg_room_temp_c=21.0,
            hours_to_16c=24.0,
            hours_to_comfort=0.0,
        ),
        power_outage_hours_to_16c=24.0,
    )


async def backfill_history(
    config: Config,
    client: HAClient,
    history: CycleHistory,
    room_states: list[RoomState],
) -> None:
    """Fetch 24h of HA sensor history and backfill CycleHistory with 10-min snapshots.

    Only backfills timestamps older than the oldest existing entry in history.
    Creates lightweight snapshots (no computed factors/thermal data).
    """
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=24)

    # Determine cutoff: don't backfill timestamps we already have
    existing = history.to_list()
    if existing:
        oldest_ts = existing[0]["timestamp"]
        # Only backfill before the oldest existing entry
        if start.timestamp() >= oldest_ts:
            log.info("History already covers requested period, skipping backfill")
            return

    # Collect all entity IDs we want history for
    entity_ids = []
    room_temp_entities = {}  # entity_id -> room_id
    room_hum_entities = {}
    for rc in config.rooms:
        entity_ids.append(rc.temp_entity)
        room_temp_entities[rc.temp_entity] = rc.id
        if rc.humidity_entity:
            entity_ids.append(rc.humidity_entity)
            room_hum_entities[rc.humidity_entity] = rc.id

    entity_ids.append(config.heat_pump.offset_read_entity)
    entity_ids.append(config.heat_pump.outdoor_temp_entity)
    entity_ids.append(config.heat_pump.inlet_temp_entity)
    if config.spot_price_entity:
        entity_ids.append(config.spot_price_entity)
    if config.weather_sensors.outdoor_temp_entity:
        entity_ids.append(config.weather_sensors.outdoor_temp_entity)
    if config.weather_sensors.pressure_entity:
        entity_ids.append(config.weather_sensors.pressure_entity)

    # Remove duplicates
    entity_ids = list(dict.fromkeys(entity_ids))

    log.info("Backfilling history: fetching 24h for %d entities...", len(entity_ids))
    raw = await client.get_history(entity_ids, start, now)
    if not raw:
        log.warning("No history data returned from HA")
        return

    total_points = sum(len(v) for v in raw.values())
    log.info("Got %d data points across %d entities", total_points, len(raw))

    # Build room_info lookup (static, same for all snapshots)
    room_info = {}
    room_configs = {}
    for rs in room_states:
        room_info[rs.config.id] = {
            "name": rs.config.name,
            "floor": rs.config.floor,
            "comfort_temp": rs.config.comfort_temp,
            "setback_temp": rs.config.setback_temp,
            "in_comfort": False,  # approximate
        }
        room_configs[rs.config.id] = rs.config

    # Helper: interpolate value at a given timestamp from sorted (ts, val) points
    def interp_at(points: list[tuple[float, float]], ts: float) -> float | None:
        if not points:
            return None
        if ts <= points[0][0]:
            return points[0][1]
        if ts >= points[-1][0]:
            return points[-1][1]
        # Binary search for bracketing points
        lo, hi = 0, len(points) - 1
        while lo < hi - 1:
            mid = (lo + hi) // 2
            if points[mid][0] <= ts:
                lo = mid
            else:
                hi = mid
        # Use nearest (no interpolation for simplicity, sensor data is already stepped)
        if abs(points[lo][0] - ts) <= abs(points[hi][0] - ts):
            return points[lo][1]
        return points[hi][1]

    # Generate 10-min interval timestamps
    interval_s = config.cycle_interval_minutes * 60
    slot_start = math.ceil(start.timestamp() / interval_s) * interval_s
    cutoff_ts = existing[0]["timestamp"] if existing else now.timestamp()

    count = 0
    snapshots = []
    ts = slot_start
    while ts < cutoff_ts:
        room_temps = {}
        room_humidities = {}
        for entity, room_id in room_temp_entities.items():
            if entity in raw:
                val = interp_at(raw[entity], ts)
                if val is not None:
                    room_temps[room_id] = round(val, 1)
        for entity, room_id in room_hum_entities.items():
            if entity in raw:
                val = interp_at(raw[entity], ts)
                if val is not None:
                    room_humidities[room_id] = round(val, 1)

        offset_entity = config.heat_pump.offset_read_entity
        offset = interp_at(raw.get(offset_entity, []), ts)

        outdoor_entity = config.weather_sensors.outdoor_temp_entity or config.heat_pump.outdoor_temp_entity
        outdoor = interp_at(raw.get(outdoor_entity, []), ts)

        inlet = interp_at(raw.get(config.heat_pump.inlet_temp_entity, []), ts)
        price = interp_at(raw.get(config.spot_price_entity, []), ts) if config.spot_price_entity else None
        pressure = interp_at(raw.get(config.weather_sensors.pressure_entity, []), ts) if config.weather_sensors.pressure_entity else None

        # Only create snapshot if we have at least some room data
        if room_temps:
            snap = CycleSnapshot(
                timestamp=ts,
                offset=offset if offset is not None else 0.0,
                target_offset=offset if offset is not None else 0.0,
                action="hold",
                thermal_charge_pct=0.0,
                hours_to_16c=0.0,
                inlet_temp_c=round(inlet, 1) if inlet is not None else None,
                inlet_trend_c_per_h=None,
                room_temps=room_temps,
                room_humidities=room_humidities,
                room_info=room_info,
                pressure_hpa=round(pressure, 1) if pressure is not None else None,
                outdoor_temp_c=round(outdoor, 1) if outdoor is not None else None,
                spot_price=round(price, 4) if price is not None else None,
                factors=[],
                reasons=[],
                suggestions=[],
                elapsed_s=0.0,
                cycle_count=0,
            )
            snapshots.append(snap)
            count += 1

        ts += interval_s

    if snapshots:
        # Prepend backfilled snapshots before existing entries
        history.prepend(snapshots)
        log.info("Backfilled %d history entries from HA (24h)", count)
    else:
        log.warning("No valid snapshots created from HA history")


async def run(config: Config, once: bool = False) -> None:
    """Main entry point: initialize and run the control loop."""
    client = HAClient()

    # Use /data/ in HA addon, local .data/ for dev
    if Path("/data").exists() and os.environ.get("SUPERVISOR_TOKEN"):
        data_dir = Path("/data")
    else:
        data_dir = Path(__file__).parent.parent / ".data"
        data_dir.mkdir(exist_ok=True)

    weather_cache = ForecastCache(ttl_minutes=60, persist_dir=data_dir / "weather")
    thermal_model = BuildingThermalModel(
        heat_loss_w_per_c=config.thermal_params.heat_loss_w_per_c,
        thermal_mass_kwh_per_c=config.thermal_params.thermal_mass_kwh_per_c,
        setpoint_c=config.comfort_temp,
    )

    # Initialize room states
    room_states = [RoomState(config=rc) for rc in config.rooms]

    # Load persisted state
    state = CycleState()
    state_path = data_dir / "state.json"
    state.load(state_path)

    # Web dashboard (with persistent history)
    history_path = data_dir / "history.json"
    history = CycleHistory(persist_path=history_path)
    history.load()
    if len(history) > 0:
        log.info("Restored %d history entries from %s", len(history), history_path)

    # Backfill history from HA sensor data (fills gaps before persisted entries)
    try:
        await backfill_history(config, client, history, room_states)
        history.save()
    except Exception as e:
        log.warning("History backfill failed: %s", e)

    web_server = WebServer(
        config, history,
        thermal_model=thermal_model,
        room_states=room_states,
        weather_cache=weather_cache,
    )
    await web_server.start()

    interval = config.cycle_interval_minutes * 60
    log.info(
        "Starting control loop: %d rooms, %d min interval, dry_run=%s",
        len(room_states),
        config.cycle_interval_minutes,
        config.dry_run,
    )

    try:
        while True:
            try:
                await run_cycle(
                    config, client, weather_cache, thermal_model, room_states, state,
                    history=history,
                )
            except Exception as e:
                log.exception("Cycle failed: %s", e)

            # Broadcast latest snapshot to WebSocket clients
            snap = history.latest()
            if snap is not None:
                await web_server.broadcast({"type": "cycle", **snap})

            # Persist state + history
            try:
                state.save(state_path)
                history.save()
            except Exception as e:
                log.warning("Failed to save state: %s", e)

            if once:
                log.info("Single cycle complete, exiting")
                break

            # Wait for interval or manual trigger (whichever comes first)
            web_server.cycle_trigger.clear()
            try:
                await asyncio.wait_for(web_server.cycle_trigger.wait(), timeout=interval)
                log.info("Cycle triggered manually, running now")
            except asyncio.TimeoutError:
                pass  # Normal interval elapsed
    finally:
        await web_server.stop()
        await client.close()
