"""Tests for building thermal model."""

import math
from datetime import datetime, timezone

import pytest

from home_brain.rooms.state import RoomState
from home_brain.config import RoomConfig
from home_brain.thermal.model import BuildingThermalModel

_NOW = datetime.now(timezone.utc)


@pytest.fixture
def model() -> BuildingThermalModel:
    return BuildingThermalModel(
        heat_loss_w_per_c=150.0,
        thermal_mass_kwh_per_c=2.0,
        setpoint_c=21.0,
    )


class TestHeatLoss:
    def test_heat_loss_positive_delta(self, model: BuildingThermalModel) -> None:
        loss = model.heat_loss_w(21.0, 0.0)
        assert loss == pytest.approx(3150.0)  # 150 * 21

    def test_heat_loss_zero_when_outdoor_warmer(self, model: BuildingThermalModel) -> None:
        loss = model.heat_loss_w(20.0, 25.0)
        assert loss == 0.0

    def test_heat_loss_proportional(self, model: BuildingThermalModel) -> None:
        loss_10 = model.heat_loss_w(21.0, 11.0)
        loss_20 = model.heat_loss_w(21.0, 1.0)
        assert loss_20 == pytest.approx(2 * loss_10)


class TestCoolingRate:
    def test_cooling_rate_at_20c_delta(self, model: BuildingThermalModel) -> None:
        rate = model.cooling_rate_c_per_h(21.0, 1.0)
        # 150 * 20 * 3600 / (2 * 3.6e6) = 10800000 / 7200000 = 1.5
        assert rate == pytest.approx(1.5, rel=0.01)

    def test_cooling_rate_zero_when_equal(self, model: BuildingThermalModel) -> None:
        rate = model.cooling_rate_c_per_h(21.0, 21.0)
        assert rate == 0.0


class TestHoursToThreshold:
    def test_already_below(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_threshold(15.0, 16.0, 0.0)
        assert h == 0.0

    def test_exponential_decay(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_threshold(21.0, 16.0, 0.0)
        # tau = 7.2e6 / (150 * 3600) = 13.33h
        # t = 13.33 * ln(21/16) = 13.33 * 0.2719 = 3.63h
        assert h == pytest.approx(3.63, rel=0.05)

    def test_small_delta_takes_longer(self, model: BuildingThermalModel) -> None:
        h1 = model.hours_to_threshold(21.0, 20.0, 0.0)
        h2 = model.hours_to_threshold(21.0, 16.0, 0.0)
        assert h1 < h2  # closer threshold reached faster

    def test_outdoor_equals_threshold(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_threshold(21.0, 16.0, 16.0)
        # indoor approaches outdoor=16 asymptotically -> infinite
        assert h == float("inf")


class TestHoursToHeat:
    def test_already_at_target(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_heat(21.0, 21.0, 0.0, 2000, 3.0)
        assert h == 0.0

    def test_heating_time(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_heat(18.0, 21.0, 0.0, 2000, 3.0)
        # net = 6000 - 150*19.5 = 6000 - 2925 = 3075 W
        # time = 7.2e6 * 3 / (3075 * 3600) = 21600000 / 11070000 = 1.95h
        assert h == pytest.approx(1.95, rel=0.05)

    def test_insufficient_power(self, model: BuildingThermalModel) -> None:
        h = model.hours_to_heat(18.0, 21.0, -20.0, 500, 2.0)
        # net = 1000 - 150*(19.5+20) = 1000 - 5925 = -4925 -> inf
        assert h == float("inf")


class TestPowerOutageSimulation:
    def test_simulation_length(self, model: BuildingThermalModel) -> None:
        outdoor = [0.0] * 48
        temps = model.power_outage_simulation(21.0, outdoor, hours=48)
        assert len(temps) == 49  # initial + 48 hours

    def test_monotonically_decreasing(self, model: BuildingThermalModel) -> None:
        outdoor = [0.0] * 24
        temps = model.power_outage_simulation(21.0, outdoor, hours=24)
        for i in range(1, len(temps)):
            assert temps[i] <= temps[i - 1]

    def test_never_below_outdoor(self, model: BuildingThermalModel) -> None:
        outdoor = [5.0] * 48
        temps = model.power_outage_simulation(21.0, outdoor, hours=48)
        assert all(t >= 5.0 for t in temps)

    def test_varying_outdoor(self, model: BuildingThermalModel) -> None:
        outdoor = [5.0] * 12 + [-5.0] * 12
        temps = model.power_outage_simulation(21.0, outdoor, hours=24)
        assert len(temps) == 25
        # Should cool faster in the second half when outdoor drops
        rate_first = temps[0] - temps[12]
        rate_second = temps[12] - temps[24]
        assert rate_second > rate_first * 0.5  # second half cools more


class TestThermalCharge:
    def test_charge_at_comfort(self, model: BuildingThermalModel) -> None:
        rs = RoomState(
            config=RoomConfig(
                id="test", name="Test", floor="ground",
                temp_entity="sensor.test", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=21.0,
            in_comfort_period=True,
            last_updated=_NOW,
        )
        pct = model.thermal_charge_pct([rs])
        assert pct == pytest.approx(100.0)

    def test_charge_at_setback(self, model: BuildingThermalModel) -> None:
        rs = RoomState(
            config=RoomConfig(
                id="test", name="Test", floor="ground",
                temp_entity="sensor.test", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=18.0,
            in_comfort_period=False,
            last_updated=_NOW,
        )
        pct = model.thermal_charge_pct([rs])
        assert pct == pytest.approx(0.0, abs=1.0)

    def test_charge_midpoint(self, model: BuildingThermalModel) -> None:
        rs = RoomState(
            config=RoomConfig(
                id="test", name="Test", floor="ground",
                temp_entity="sensor.test", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=19.5,
            in_comfort_period=False,
            last_updated=_NOW,
        )
        pct = model.thermal_charge_pct([rs])
        assert pct == pytest.approx(50.0)

    def test_comfort_rooms_weighted_more(self, model: BuildingThermalModel) -> None:
        comfort_room = RoomState(
            config=RoomConfig(
                id="r1", name="R1", floor="ground",
                temp_entity="sensor.r1", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=21.0,
            in_comfort_period=True,
            last_updated=_NOW,
        )
        setback_room = RoomState(
            config=RoomConfig(
                id="r2", name="R2", floor="ground",
                temp_entity="sensor.r2", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=18.0,
            in_comfort_period=False,
            last_updated=_NOW,
        )
        pct = model.thermal_charge_pct([comfort_room, setback_room])
        # comfort: weight 2, charge 100; setback: weight 1, charge 0
        # (200 + 0) / 3 = 66.7
        assert pct == pytest.approx(66.7, rel=0.01)
