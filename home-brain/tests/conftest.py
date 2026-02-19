"""Shared test fixtures."""

from datetime import datetime, timezone

import pytest

from home_brain.config import ComfortSlot, Config, RoomConfig, ThermalParams, LocationConfig


@pytest.fixture
def config() -> Config:
    return Config(
        thermal_params=ThermalParams(
            heat_loss_w_per_c=150.0,
            thermal_mass_kwh_per_c=2.0,
            solar_gain_coefficient=1.0,
            wind_cooling_factor=0.15,
        ),
        location=LocationConfig(
            latitude=52.4064,
            longitude=16.9252,
            timezone="Europe/Warsaw",
        ),
    )


@pytest.fixture
def office_room() -> RoomConfig:
    return RoomConfig(
        id="office1",
        name="Office Olek",
        floor="ground",
        temp_entity="sensor.office_temp",
        comfort_temp=21.0,
        setback_temp=18.0,
        comfort_slots=[
            ComfortSlot(start_hour=8, end_hour=18, days=[0, 1, 2, 3, 4]),
        ],
    )


@pytest.fixture
def bedroom_room() -> RoomConfig:
    return RoomConfig(
        id="bedroom1",
        name="Bedroom",
        floor="first",
        temp_entity="sensor.bedroom_temp",
        comfort_temp=19.5,
        setback_temp=18.0,
        comfort_slots=[
            ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6]),
        ],
    )


@pytest.fixture
def bathroom_room() -> RoomConfig:
    return RoomConfig(
        id="bathroom",
        name="Bathroom",
        floor="first",
        temp_entity="sensor.bathroom_temp",
        comfort_temp=22.0,
        setback_temp=18.0,
        comfort_slots=[
            ComfortSlot(start_hour=6, end_hour=8, days=list(range(7))),
            ComfortSlot(start_hour=18, end_hour=22, days=list(range(7))),
        ],
    )


@pytest.fixture
def monday_10am() -> datetime:
    """Monday 10:00 UTC."""
    return datetime(2026, 2, 16, 10, 0, tzinfo=timezone.utc)


@pytest.fixture
def monday_3am() -> datetime:
    """Monday 03:00 UTC."""
    return datetime(2026, 2, 16, 3, 0, tzinfo=timezone.utc)


@pytest.fixture
def saturday_11am() -> datetime:
    """Saturday 11:00 UTC."""
    return datetime(2026, 2, 21, 11, 0, tzinfo=timezone.utc)
