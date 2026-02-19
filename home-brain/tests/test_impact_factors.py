"""Tests for impact factors."""

from datetime import datetime, timezone

import pandas as pd
import pytest

from home_brain.config import Config, ThermalParams, LocationConfig
from home_brain.rooms.state import RoomState
from home_brain.config import RoomConfig
from home_brain.thermal.impact_factors import (
    compute_solar_gain,
    compute_wind_cooling,
    compute_thermal_decay,
    compute_occupancy_heat,
    compute_pressure_front,
)
from home_brain.thermal.model import BuildingThermalModel


@pytest.fixture
def model() -> BuildingThermalModel:
    return BuildingThermalModel(heat_loss_w_per_c=150.0, thermal_mass_kwh_per_c=2.0)


class TestSolarGain:
    def test_no_sun(self, config: Config) -> None:
        # January night -> sun below horizon
        dt = datetime(2026, 1, 15, 22, 0, tzinfo=timezone.utc)
        f = compute_solar_gain(config, None, dt)
        assert f.delta_c == 0.0
        assert f.offset_contribution == 0.0

    def test_strong_radiation(self, config: Config) -> None:
        # Midday with strong direct radiation
        dt = datetime(2026, 6, 21, 11, 0, tzinfo=timezone.utc)
        forecast = pd.DataFrame({
            "timestamp": pd.date_range(dt, periods=4, freq="h", tz="UTC"),
            "direct_radiation": [500.0, 600.0, 550.0, 400.0],
        })
        f = compute_solar_gain(config, forecast, dt)
        assert f.delta_c > 0.5
        assert f.offset_contribution < 0  # should reduce heating

    def test_no_forecast(self, config: Config) -> None:
        dt = datetime(2026, 6, 21, 11, 0, tzinfo=timezone.utc)
        f = compute_solar_gain(config, None, dt)
        # Sun is up but no forecast data -> delta based on 0 radiation
        assert f.delta_c == 0.0


class TestWindCooling:
    def test_calm_wind(self, config: Config) -> None:
        f = compute_wind_cooling(config, 2.0, 5.0, 21.0)
        assert abs(f.delta_c) < 0.1
        assert f.offset_contribution == 0.0

    def test_strong_cold_wind(self, config: Config) -> None:
        f = compute_wind_cooling(config, 10.0, 0.0, 21.0)
        assert f.delta_c < -0.1
        assert f.offset_contribution > 0  # should boost heating

    def test_no_wind_data(self, config: Config) -> None:
        f = compute_wind_cooling(config, None, 5.0, 21.0)
        assert f.delta_c == 0.0
        assert f.confidence == 0.0


class TestThermalDecay:
    def test_large_delta_t(self, model: BuildingThermalModel) -> None:
        f = compute_thermal_decay(model, 21.0, -5.0)
        assert f.delta_c < 0
        assert f.confidence == 0.9
        assert f.offset_contribution > 0  # should boost

    def test_no_delta_t(self, model: BuildingThermalModel) -> None:
        f = compute_thermal_decay(model, 21.0, 21.0)
        assert f.delta_c == 0.0

    def test_no_outdoor_data(self, model: BuildingThermalModel) -> None:
        f = compute_thermal_decay(model, 21.0, None)
        assert f.confidence == 0.0


class TestOccupancyHeat:
    def test_occupied_offices(self, config: Config, model: BuildingThermalModel) -> None:
        rooms = [
            RoomState(
                config=RoomConfig(
                    id="office1", name="Office", floor="ground",
                    temp_entity="sensor.office", comfort_temp=21.0, setback_temp=18.0,
                ),
                current_temp=20.5,
                in_comfort_period=True,
            ),
        ]
        f = compute_occupancy_heat(config, model, rooms)
        assert f.delta_c > 0  # positive heat gain
        assert "160W" in f.description

    def test_no_occupied_rooms(self, config: Config, model: BuildingThermalModel) -> None:
        rooms = [
            RoomState(
                config=RoomConfig(
                    id="office1", name="Office", floor="ground",
                    temp_entity="sensor.office", comfort_temp=21.0, setback_temp=18.0,
                ),
                current_temp=20.5,
                in_comfort_period=False,
            ),
        ]
        f = compute_occupancy_heat(config, model, rooms)
        assert f.delta_c == 0.0


class TestPressureFront:
    def test_falling_pressure(self) -> None:
        f = compute_pressure_front(1010.0, 1015.0)
        assert f.delta_c < 0  # cold front = temp drop
        assert f.offset_contribution > 0  # should boost

    def test_rising_pressure(self) -> None:
        f = compute_pressure_front(1020.0, 1015.0)
        assert f.delta_c >= 0

    def test_stable_pressure(self) -> None:
        f = compute_pressure_front(1015.0, 1015.5)
        assert f.offset_contribution == 0.0

    def test_no_data(self) -> None:
        f = compute_pressure_front(None, None)
        assert f.confidence == 0.0

    def test_sharp_drop(self) -> None:
        f = compute_pressure_front(1005.0, 1015.0)
        assert f.offset_contribution > 0.3  # strong boost
        assert f.confidence > 0.3
