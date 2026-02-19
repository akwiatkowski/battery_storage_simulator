"""Core async cycle orchestration."""

import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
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
    now = datetime.now(timezone.utc)
    now_s = now.timestamp()
    start = time.monotonic()
    state.cycle_count += 1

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

    # Web dashboard
    history = CycleHistory()
    web_server = WebServer(config, history)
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

            # Persist state
            try:
                state.save(state_path)
            except Exception as e:
                log.warning("Failed to save state: %s", e)

            if once:
                log.info("Single cycle complete, exiting")
                break

            await asyncio.sleep(interval)
    finally:
        await web_server.stop()
        await client.close()
