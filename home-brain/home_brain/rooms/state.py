"""Per-room current state tracking."""

from dataclasses import dataclass
from datetime import datetime

from ..config import RoomConfig


@dataclass
class RoomState:
    config: RoomConfig
    current_temp: float | None = None
    current_humidity: float | None = None
    current_co2: float | None = None
    target_temp: float = 21.0
    in_comfort_period: bool = False
    comfort_starts_in_h: float | None = None
    cooling_rate_c_per_h: float | None = None
    last_updated: datetime | None = None

    @property
    def temp_deficit(self) -> float | None:
        """How far below target. Positive = too cold."""
        if self.current_temp is None:
            return None
        return self.target_temp - self.current_temp

    @property
    def temp_surplus(self) -> float | None:
        """How far above target. Positive = too warm."""
        if self.current_temp is None:
            return None
        return self.current_temp - self.target_temp

    @property
    def is_stale(self) -> bool:
        """True if last reading is older than 30 minutes."""
        if self.last_updated is None:
            return True
        from datetime import timezone
        now = datetime.now(timezone.utc)
        return (now - self.last_updated).total_seconds() > 30 * 60


def parse_sensor_value(state_dict: dict | None) -> float | None:
    """Extract float value from HA state dict, return None if unavailable."""
    if state_dict is None:
        return None
    state = state_dict.get("state", "")
    if state in ("unknown", "unavailable", ""):
        return None
    try:
        return float(state)
    except (ValueError, TypeError):
        return None


def update_room_state(
    room_state: RoomState,
    all_states: dict[str, dict],
    now: datetime,
) -> None:
    """Update a room's state from HA sensor data."""
    from .schedule import is_in_comfort_period, hours_until_next_comfort, resolve_target_temp

    cfg = room_state.config

    temp = parse_sensor_value(all_states.get(cfg.temp_entity))
    if temp is not None:
        room_state.current_temp = temp
        room_state.last_updated = now

    if cfg.humidity_entity:
        room_state.current_humidity = parse_sensor_value(
            all_states.get(cfg.humidity_entity)
        )

    if cfg.co2_entity:
        room_state.current_co2 = parse_sensor_value(
            all_states.get(cfg.co2_entity)
        )

    room_state.in_comfort_period = is_in_comfort_period(cfg, now)
    room_state.target_temp = resolve_target_temp(cfg, now)
    room_state.comfort_starts_in_h = hours_until_next_comfort(cfg, now)
