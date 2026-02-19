"""Room schedule resolution with overnight wrapping."""

from datetime import datetime

from ..config import ComfortSlot, RoomConfig


def is_in_comfort_slot(slot: ComfortSlot, dt: datetime) -> bool:
    """Check if datetime falls within a comfort slot, handling overnight wrapping.

    Overnight: start_hour > end_hour means e.g. 19:00 -> 08:00 next day.
    """
    weekday = dt.weekday()  # 0=Mon..6=Sun
    hour = dt.hour

    if weekday not in slot.days:
        # For overnight slots, also check if we're in the morning part
        # from the previous day's slot
        if slot.start_hour > slot.end_hour:
            prev_day = (weekday - 1) % 7
            if prev_day in slot.days and hour < slot.end_hour:
                return True
        return False

    if slot.start_hour < slot.end_hour:
        # Normal: e.g. 08:00-18:00
        return slot.start_hour <= hour < slot.end_hour
    elif slot.start_hour > slot.end_hour:
        # Overnight: e.g. 19:00-08:00
        return hour >= slot.start_hour or hour < slot.end_hour
    else:
        # start == end: 24h comfort
        return True


def is_in_comfort_period(room: RoomConfig, dt: datetime) -> bool:
    """Check if any comfort slot is active for this room."""
    return any(is_in_comfort_slot(s, dt) for s in room.comfort_slots)


def hours_until_next_comfort(room: RoomConfig, dt: datetime) -> float | None:
    """Hours until the next comfort slot starts. None if already in comfort or no slots."""
    if not room.comfort_slots or is_in_comfort_period(room, dt):
        return None

    # Check each hour for the next 48h
    from datetime import timedelta

    for minutes_ahead in range(1, 48 * 60 + 1):
        future = dt + timedelta(minutes=minutes_ahead)
        if is_in_comfort_period(room, future):
            return minutes_ahead / 60.0

    return None


def resolve_target_temp(room: RoomConfig, dt: datetime) -> float:
    """Get the target temperature based on current schedule."""
    if is_in_comfort_period(room, dt):
        return room.comfort_temp
    return room.setback_temp
