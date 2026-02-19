"""Tests for room schedule resolution."""

from datetime import datetime, timezone

import pytest

from home_brain.config import ComfortSlot, RoomConfig
from home_brain.rooms.schedule import (
    is_in_comfort_slot,
    is_in_comfort_period,
    hours_until_next_comfort,
    resolve_target_temp,
)


class TestComfortSlot:
    def test_normal_slot_inside(self) -> None:
        slot = ComfortSlot(start_hour=8, end_hour=18, days=[0, 1, 2, 3, 4])
        # Monday 10am
        dt = datetime(2026, 2, 16, 10, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is True

    def test_normal_slot_outside(self) -> None:
        slot = ComfortSlot(start_hour=8, end_hour=18, days=[0, 1, 2, 3, 4])
        # Monday 7am
        dt = datetime(2026, 2, 16, 7, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is False

    def test_normal_slot_wrong_day(self) -> None:
        slot = ComfortSlot(start_hour=8, end_hour=18, days=[0, 1, 2, 3, 4])
        # Saturday 10am
        dt = datetime(2026, 2, 21, 10, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is False

    def test_overnight_slot_evening(self) -> None:
        slot = ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6])
        # Monday 21:00
        dt = datetime(2026, 2, 16, 21, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is True

    def test_overnight_slot_morning(self) -> None:
        slot = ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6])
        # Tuesday 3am (started on Monday)
        dt = datetime(2026, 2, 17, 3, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is True

    def test_overnight_slot_midday_outside(self) -> None:
        slot = ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6])
        # Monday 12:00
        dt = datetime(2026, 2, 16, 12, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is False

    def test_overnight_at_boundary_start(self) -> None:
        slot = ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6])
        dt = datetime(2026, 2, 16, 19, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is True

    def test_overnight_at_boundary_end(self) -> None:
        slot = ComfortSlot(start_hour=19, end_hour=8, days=[0, 1, 2, 3, 4, 5, 6])
        dt = datetime(2026, 2, 16, 8, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is False  # end hour is exclusive

    def test_overnight_weekday_only(self) -> None:
        # Slot for weekdays only, 21:00-07:00
        slot = ComfortSlot(start_hour=21, end_hour=7, days=[0, 1, 2, 3, 4])
        # Saturday 3am -- started Friday (4=Friday, in days)
        dt = datetime(2026, 2, 21, 3, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is True

    def test_overnight_weekend_morning_not_in_weekday_slot(self) -> None:
        slot = ComfortSlot(start_hour=21, end_hour=7, days=[0, 1, 2, 3, 4])
        # Sunday 3am -- started Saturday (5=Saturday, NOT in days)
        dt = datetime(2026, 2, 22, 3, 0, tzinfo=timezone.utc)
        assert is_in_comfort_slot(slot, dt) is False


class TestMultipleSlots:
    def test_bathroom_morning(self, bathroom_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 7, 0, tzinfo=timezone.utc)  # Monday 7am
        assert is_in_comfort_period(bathroom_room, dt) is True

    def test_bathroom_evening(self, bathroom_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 19, 0, tzinfo=timezone.utc)  # Monday 7pm
        assert is_in_comfort_period(bathroom_room, dt) is True

    def test_bathroom_midday_off(self, bathroom_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 12, 0, tzinfo=timezone.utc)
        assert is_in_comfort_period(bathroom_room, dt) is False


class TestTargetTemp:
    def test_comfort_temp_during_comfort(self, office_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 10, 0, tzinfo=timezone.utc)
        assert resolve_target_temp(office_room, dt) == 21.0

    def test_setback_temp_outside_comfort(self, office_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 3, 0, tzinfo=timezone.utc)
        assert resolve_target_temp(office_room, dt) == 18.0

    def test_bedroom_lower_comfort(self, bedroom_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 22, 0, tzinfo=timezone.utc)
        assert resolve_target_temp(bedroom_room, dt) == 19.5


class TestHoursUntilComfort:
    def test_already_in_comfort(self, office_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 10, 0, tzinfo=timezone.utc)
        assert hours_until_next_comfort(office_room, dt) is None

    def test_before_comfort_start(self, office_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 16, 6, 0, tzinfo=timezone.utc)  # Monday 6am
        h = hours_until_next_comfort(office_room, dt)
        assert h is not None
        assert h == pytest.approx(2.0, abs=0.02)  # 6am -> 8am

    def test_weekend_waits_till_monday(self, office_room: RoomConfig) -> None:
        dt = datetime(2026, 2, 21, 10, 0, tzinfo=timezone.utc)  # Saturday
        h = hours_until_next_comfort(office_room, dt)
        assert h is not None
        assert h > 40  # Saturday 10am -> Monday 8am = 46h
