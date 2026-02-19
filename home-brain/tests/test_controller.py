"""Tests for offset decision engine."""

from datetime import datetime, timezone, timedelta

import pytest

from home_brain.config import Config, OffsetBounds, ThermalParams, LocationConfig, RoomConfig
from home_brain.controller.offset import compute_offset
from home_brain.rooms.state import RoomState
from home_brain.thermal.impact_factors import ImpactFactor
from home_brain.thermal.model import ThermalChargeState


@pytest.fixture
def thermal_charge() -> ThermalChargeState:
    return ThermalChargeState(
        charge_pct=70.0,
        inlet_temp_c=30.0,
        inlet_trend_c_per_h=0.0,
        avg_room_temp_c=20.5,
        hours_to_16c=24.0,
        hours_to_comfort=0.5,
    )


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 2, 16, 10, 0, tzinfo=timezone.utc)


class TestOffsetBounds:
    def test_clamp_to_max(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        # Large positive factors that would push offset above max
        factors = [
            ImpactFactor("test", "big boost", 5.0, 1.0, 0.9, 10.0),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert decision.applied_offset <= config.offset_bounds.max

    def test_clamp_to_min(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = [
            ImpactFactor("test", "big reduction", -5.0, 1.0, 0.9, -10.0),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert decision.applied_offset >= config.offset_bounds.min


class TestRateLimiting:
    def test_rate_limit_applied(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = [
            ImpactFactor("test", "boost", 3.0, 1.0, 0.9, 3.0),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert abs(decision.applied_offset - 0.0) <= config.offset_bounds.max_change_per_cycle


class TestHysteresis:
    def test_small_change_ignored(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = [
            ImpactFactor("test", "tiny", 0.1, 1.0, 0.9, 0.1),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert decision.action == "hold"
        assert decision.applied_offset == 0.0


class TestHoldTime:
    def test_hold_when_recent_change(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        recent = now - timedelta(minutes=10)  # 10 min ago, hold is 30 min
        factors = [
            ImpactFactor("test", "boost", 2.0, 1.0, 0.9, 2.0),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=recent, now=now,
        )
        assert decision.action == "hold"

    def test_adjust_after_hold_elapsed(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        old = now - timedelta(minutes=60)  # 60 min ago
        factors = [
            ImpactFactor("test", "boost", 2.0, 1.0, 0.9, 2.0),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=old, now=now,
        )
        assert decision.action == "adjust"


class TestSolarReducesOffset:
    def test_solar_gain_reduces(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = [
            ImpactFactor("solar_gain", "Direct 600 W/m2", 1.5, 2.0, 0.7, -0.8),
        ]
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=1.0, spot_price=None,
            last_change_time=None, now=now,
        )
        # Offset should decrease
        assert decision.target_offset < 1.0


class TestSpotPrice:
    def test_cheap_price_boosts(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = []
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=0.10,
            last_change_time=None, now=now,
        )
        assert decision.target_offset > 0.0
        assert any("Cheap" in r for r in decision.reasons)

    def test_expensive_price_reduces(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        factors = []
        decision = compute_offset(
            config, factors, [], thermal_charge,
            current_offset=0.0, spot_price=0.90,
            last_change_time=None, now=now,
        )
        assert decision.target_offset < 0.0
        assert any("Expensive" in r for r in decision.reasons)


class TestPreHeat:
    def test_pre_heat_when_comfort_approaching(self, config: Config, thermal_charge: ThermalChargeState, now: datetime) -> None:
        room = RoomState(
            config=RoomConfig(
                id="office1", name="Office", floor="ground",
                temp_entity="sensor.office", comfort_temp=21.0, setback_temp=18.0,
            ),
            current_temp=19.0,
            target_temp=21.0,
            in_comfort_period=False,
            comfort_starts_in_h=1.5,
        )
        decision = compute_offset(
            config, [], [room], thermal_charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert decision.target_offset > 0.0
        assert any("Pre-heat" in r for r in decision.reasons)


class TestThermalDepletion:
    def test_inlet_falling_boosts(self, config: Config, now: datetime) -> None:
        charge = ThermalChargeState(
            charge_pct=50.0, inlet_temp_c=28.0,
            inlet_trend_c_per_h=-2.0,
            avg_room_temp_c=20.0, hours_to_16c=20.0, hours_to_comfort=1.0,
        )
        decision = compute_offset(
            config, [], [], charge,
            current_offset=0.0, spot_price=None,
            last_change_time=None, now=now,
        )
        assert decision.target_offset > 0.0
        assert any("depleting" in r.lower() for r in decision.reasons)
