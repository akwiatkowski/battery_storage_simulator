"""Load addon configuration from /data/options.json or local config file."""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ComfortSlot:
    start_hour: int
    end_hour: int
    days: list[int]


@dataclass
class RoomConfig:
    id: str
    name: str
    floor: str
    temp_entity: str
    humidity_entity: str | None = None
    co2_entity: str | None = None
    comfort_temp: float = 21.0
    setback_temp: float = 18.0
    comfort_slots: list[ComfortSlot] = field(default_factory=list)


@dataclass
class HeatPumpConfig:
    offset_read_entity: str = "sensor.aquaarea_temperature_offset_value"
    offset_write_entity: str = "climate.aquarea"
    inlet_temp_entity: str = "sensor.panasonic_heat_pump_main_main_inlet_temp"
    outlet_temp_entity: str = "sensor.panasonic_heat_pump_main_main_outlet_temp"
    outdoor_temp_entity: str = "sensor.panasonic_heat_pump_main_outside_temp"
    cop_entity: str = "sensor.panasonic_heat_pump_cop"
    consumption_entity: str = "sensor.panasonic_heat_pump_main_heat_power_consumption"
    z1_target_entity: str = "sensor.panasonic_heat_pump_main_z1_water_target_temp"
    max_power_w: float = 2000


@dataclass
class OffsetBounds:
    min: float = -4.0
    max: float = 4.0
    max_change_per_cycle: float = 1.0
    min_hold_minutes: float = 30


@dataclass
class ThermalParams:
    heat_loss_w_per_c: float = 150.0
    thermal_mass_kwh_per_c: float = 2.0
    pre_heat_buffer_c: float = 2.0
    solar_gain_coefficient: float = 1.0
    wind_cooling_factor: float = 0.15


@dataclass
class LocationConfig:
    latitude: float = 52.4064
    longitude: float = 16.9252
    timezone: str = "Europe/Warsaw"


@dataclass
class WeatherSensors:
    pressure_entity: str = ""
    wind_speed_entity: str = ""
    outdoor_temp_entity: str = ""
    rain_entity: str = ""


@dataclass
class VacationConfig:
    enabled: bool = False
    min_temp: float = 16.0
    return_date: str = ""


@dataclass
class Config:
    cycle_interval_minutes: int = 10
    dry_run: bool = True
    log_level: str = "info"
    location: LocationConfig = field(default_factory=LocationConfig)
    comfort_temp: float = 21.0
    setback_temp: float = 18.0
    heat_pump: HeatPumpConfig = field(default_factory=HeatPumpConfig)
    spot_price_entity: str = "sensor.spotprice_now"
    offset_bounds: OffsetBounds = field(default_factory=OffsetBounds)
    thermal_params: ThermalParams = field(default_factory=ThermalParams)
    rooms: list[RoomConfig] = field(default_factory=list)
    weather_sensors: WeatherSensors = field(default_factory=WeatherSensors)
    vacation: VacationConfig = field(default_factory=VacationConfig)
    web_port: int = 8099


def _parse_room(raw: dict) -> RoomConfig:
    slots = [
        ComfortSlot(
            start_hour=s["start_hour"],
            end_hour=s["end_hour"],
            days=s.get("days", list(range(7))),
        )
        for s in raw.get("comfort_slots", [])
    ]
    return RoomConfig(
        id=raw["id"],
        name=raw["name"],
        floor=raw.get("floor", "ground"),
        temp_entity=raw["temp_entity"],
        humidity_entity=raw.get("humidity_entity"),
        co2_entity=raw.get("co2_entity"),
        comfort_temp=raw.get("comfort_temp", 21.0),
        setback_temp=raw.get("setback_temp", 18.0),
        comfort_slots=slots,
    )


def _deep_merge(base: dict, override: dict) -> dict:
    """Deep merge override into base. Lists are replaced, not merged."""
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> Config:
    """Load configuration from HA addon options or local file.

    On HA: loads bundled default_config.json, then deep-merges /data/options.json
    overrides on top (HA only puts schema-defined fields in options.json).
    Locally: loads config.local.json directly.
    """
    default_path = Path(__file__).parent / "default_config.json"
    ha_path = Path("/data/options.json")
    local_path = Path(__file__).parent.parent / "config.local.json"

    if ha_path.exists():
        # HA addon: start with bundled defaults, overlay HA options
        base = json.loads(default_path.read_text()) if default_path.exists() else {}
        ha_overrides = json.loads(ha_path.read_text())
        raw = _deep_merge(base, ha_overrides)
    elif local_path.exists():
        raw = json.loads(local_path.read_text())
    else:
        raw = json.loads(default_path.read_text()) if default_path.exists() else {}

    loc = raw.get("location", {})
    hp = raw.get("heat_pump", {})
    ob = raw.get("offset_bounds", {})
    tp = raw.get("thermal_params", {})
    ws = raw.get("weather_sensors", {})
    vac = raw.get("vacation", {})

    rooms = [_parse_room(r) for r in raw.get("rooms", [])]

    return Config(
        cycle_interval_minutes=raw.get("cycle_interval_minutes", 10),
        dry_run=raw.get("dry_run", True),
        log_level=raw.get("log_level", "info"),
        location=LocationConfig(
            latitude=loc.get("latitude", 52.4064),
            longitude=loc.get("longitude", 16.9252),
            timezone=loc.get("timezone", "Europe/Warsaw"),
        ),
        comfort_temp=raw.get("comfort_temp", 21.0),
        setback_temp=raw.get("setback_temp", 18.0),
        heat_pump=HeatPumpConfig(
            offset_read_entity=hp.get("offset_read_entity", HeatPumpConfig.offset_read_entity),
            offset_write_entity=hp.get("offset_write_entity", HeatPumpConfig.offset_write_entity),
            inlet_temp_entity=hp.get("inlet_temp_entity", HeatPumpConfig.inlet_temp_entity),
            outlet_temp_entity=hp.get("outlet_temp_entity", HeatPumpConfig.outlet_temp_entity),
            outdoor_temp_entity=hp.get("outdoor_temp_entity", HeatPumpConfig.outdoor_temp_entity),
            cop_entity=hp.get("cop_entity", HeatPumpConfig.cop_entity),
            consumption_entity=hp.get("consumption_entity", HeatPumpConfig.consumption_entity),
            z1_target_entity=hp.get("z1_target_entity", HeatPumpConfig.z1_target_entity),
            max_power_w=hp.get("max_power_w", 2000),
        ),
        spot_price_entity=raw.get("spot_price_entity", "sensor.spotprice_now"),
        offset_bounds=OffsetBounds(
            min=ob.get("min", -4.0),
            max=ob.get("max", 4.0),
            max_change_per_cycle=ob.get("max_change_per_cycle", 1.0),
            min_hold_minutes=ob.get("min_hold_minutes", 30),
        ),
        thermal_params=ThermalParams(
            heat_loss_w_per_c=tp.get("heat_loss_w_per_c", 150.0),
            thermal_mass_kwh_per_c=tp.get("thermal_mass_kwh_per_c", 2.0),
            pre_heat_buffer_c=tp.get("pre_heat_buffer_c", 2.0),
            solar_gain_coefficient=tp.get("solar_gain_coefficient", 1.0),
            wind_cooling_factor=tp.get("wind_cooling_factor", 0.15),
        ),
        rooms=rooms,
        weather_sensors=WeatherSensors(
            pressure_entity=ws.get("pressure_entity", ""),
            wind_speed_entity=ws.get("wind_speed_entity", ""),
            outdoor_temp_entity=ws.get("outdoor_temp_entity", ""),
            rain_entity=ws.get("rain_entity", ""),
        ),
        vacation=VacationConfig(
            enabled=vac.get("enabled", False),
            min_temp=vac.get("min_temp", 16.0),
            return_date=vac.get("return_date", ""),
        ),
        web_port=raw.get("web_port", 8099),
    )
