"""REST API endpoints for the dashboard."""

from __future__ import annotations

import asyncio
import json
import logging
import math
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
from aiohttp import web

if TYPE_CHECKING:
    from ..config import Config
    from ..rooms.state import RoomState
    from ..thermal.model import BuildingThermalModel
    from ..weather.cache import ForecastCache
    from .history import CycleHistory

log = logging.getLogger(__name__)


def build_routes(
    config: Config,
    history: CycleHistory,
    ws_hub: set,
    cycle_trigger: asyncio.Event | None = None,
    thermal_model: BuildingThermalModel | None = None,
    room_states: list[RoomState] | None = None,
    weather_cache: ForecastCache | None = None,
) -> list[web.RouteDef]:
    """Return list of route definitions for the dashboard API."""

    async def get_state(request: web.Request) -> web.Response:
        snap = history.latest()
        if snap is None:
            return web.json_response({"status": "waiting", "message": "No cycle data yet"})
        return web.json_response(snap)

    async def get_history(request: web.Request) -> web.Response:
        return web.json_response(history.to_list())

    async def post_config(request: web.Request) -> web.Response:
        try:
            patch = await request.json()
        except json.JSONDecodeError:
            return web.json_response({"error": "Invalid JSON"}, status=400)

        # Load current config file
        config_path = _config_path()
        try:
            current = json.loads(config_path.read_text())
        except Exception:
            current = {}

        # Deep merge patch into current
        _deep_merge(current, patch)
        config_path.write_text(json.dumps(current, indent=2) + "\n")

        # Apply runtime changes to config object
        _apply_patch(config, patch)

        # Broadcast config change to WS clients
        msg = json.dumps({"type": "config_changed"})
        for ws in list(ws_hub):
            try:
                await ws.send_str(msg)
            except Exception:
                pass

        log.info("Config updated via web: %s", list(patch.keys()))
        return web.json_response({"status": "ok"})

    async def get_config(request: web.Request) -> web.Response:
        """Return current runtime config as JSON."""
        config_path = _config_path()
        try:
            data = json.loads(config_path.read_text())
        except Exception:
            data = {}
        return web.json_response(data)

    async def get_rooms(request: web.Request) -> web.Response:
        """Return room configs with sensor entity IDs, comfort slots, floor."""
        rooms = []
        for rc in config.rooms:
            slots = [
                {"start_hour": s.start_hour, "end_hour": s.end_hour, "days": s.days}
                for s in rc.comfort_slots
            ]
            rooms.append({
                "id": rc.id,
                "name": rc.name,
                "floor": rc.floor,
                "temp_entity": rc.temp_entity,
                "humidity_entity": rc.humidity_entity,
                "co2_entity": rc.co2_entity,
                "comfort_temp": rc.comfort_temp,
                "setback_temp": rc.setback_temp,
                "comfort_slots": slots,
            })
        return web.json_response(rooms)

    async def trigger_cycle(request: web.Request) -> web.Response:
        if config.dry_run:
            return web.json_response({"error": "Cannot trigger cycle in dry run mode"}, status=400)
        if cycle_trigger is None:
            return web.json_response({"error": "Trigger not available"}, status=500)
        cycle_trigger.set()
        log.info("Manual cycle triggered via web")
        return web.json_response({"status": "triggered"})

    async def get_thermal(request: web.Request) -> web.Response:
        """Compute per-room cooling simulation (power outage scenario)."""
        if thermal_model is None or room_states is None:
            return web.json_response({"error": "Thermal model not available"}, status=503)

        # Get outdoor temp forecast
        outdoor_temps_hourly: list[float] = []
        if weather_cache is not None:
            try:
                forecast = await weather_cache.get_forecast(
                    config.location.latitude, config.location.longitude
                )
                if forecast is not None and not forecast.empty:
                    now_ts = pd.Timestamp.now(tz="UTC")
                    future = forecast[forecast["timestamp"] >= now_ts].sort_values("timestamp")
                    outdoor_temps_hourly = future["temperature_2m"].tolist()[:48]
            except Exception as e:
                log.warning("Failed to get forecast for thermal API: %s", e)

        # Compute per-room cooling curves
        rooms = []
        for rs in room_states:
            if rs.current_temp is None or rs.is_stale:
                continue

            curve = thermal_model.power_outage_simulation(
                rs.current_temp, outdoor_temps_hourly, hours=48
            )

            # Hours to setback temp
            hours_to_setback = next(
                (i for i, t in enumerate(curve) if t <= rs.config.setback_temp),
                len(curve),
            )

            rooms.append({
                "id": rs.config.id,
                "name": rs.config.name,
                "floor": rs.config.floor,
                "current_temp": round(rs.current_temp, 1),
                "comfort_temp": rs.config.comfort_temp,
                "setback_temp": rs.config.setback_temp,
                "hours_to_setback": hours_to_setback,
                "cooling_curve": [round(t, 2) for t in curve],
            })

        # Building-level summary
        valid_temps = [rs.current_temp for rs in room_states if rs.current_temp is not None and not rs.is_stale]
        avg_temp = sum(valid_temps) / len(valid_temps) if valid_temps else None

        building_curve = []
        hours_to_16 = 0
        if avg_temp is not None:
            building_curve = thermal_model.power_outage_simulation(
                avg_temp, outdoor_temps_hourly, hours=48
            )
            hours_to_16 = next(
                (i for i, t in enumerate(building_curve) if t <= 16.0),
                len(building_curve),
            )

        tau_h = thermal_model.thermal_mass_j / (thermal_model.heat_loss_w_per_c * 3600)

        return web.json_response({
            "rooms": rooms,
            "building": {
                "avg_temp": round(avg_temp, 1) if avg_temp else None,
                "cooling_curve": [round(t, 2) for t in building_curve],
                "hours_to_16c": hours_to_16,
                "tau_h": round(tau_h, 1),
                "heat_loss_w_per_c": thermal_model.heat_loss_w_per_c,
                "thermal_mass_kwh_per_c": round(thermal_model.thermal_mass_j / 3.6e6, 2),
            },
            "outdoor_forecast": [round(t, 1) for t in outdoor_temps_hourly[:48]],
        })

    return [
        web.get("/api/state", get_state),
        web.get("/api/history", get_history),
        web.get("/api/config", get_config),
        web.get("/api/rooms", get_rooms),
        web.get("/api/thermal", get_thermal),
        web.post("/api/config", post_config),
        web.post("/api/trigger-cycle", trigger_cycle),
    ]


def _config_path() -> Path:
    """Return the writable config path (HA addon or local dev)."""
    import os

    ha_path = Path("/data/options.json")
    if ha_path.exists() and os.environ.get("SUPERVISOR_TOKEN"):
        return ha_path
    return Path(__file__).parent.parent.parent / "config.local.json"


def _deep_merge(base: dict, patch: dict) -> None:
    """Recursively merge patch into base dict (mutates base)."""
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value


def _apply_patch(config: Config, patch: dict) -> None:
    """Apply a subset of config changes to the runtime Config object."""
    if "dry_run" in patch:
        config.dry_run = bool(patch["dry_run"])
    if "offset_bounds" in patch:
        ob = patch["offset_bounds"]
        if "min" in ob:
            config.offset_bounds.min = float(ob["min"])
        if "max" in ob:
            config.offset_bounds.max = float(ob["max"])
        if "max_change_per_cycle" in ob:
            config.offset_bounds.max_change_per_cycle = float(ob["max_change_per_cycle"])
        if "min_hold_minutes" in ob:
            config.offset_bounds.min_hold_minutes = float(ob["min_hold_minutes"])
    if "thermal_params" in patch:
        tp = patch["thermal_params"]
        if "heat_loss_w_per_c" in tp:
            config.thermal_params.heat_loss_w_per_c = float(tp["heat_loss_w_per_c"])
        if "thermal_mass_kwh_per_c" in tp:
            config.thermal_params.thermal_mass_kwh_per_c = float(tp["thermal_mass_kwh_per_c"])
