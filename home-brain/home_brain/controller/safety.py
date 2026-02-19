"""Safety checks: bounds, emergency overrides, watchdog."""

import logging
from dataclasses import dataclass

from ..config import Config
from ..controller.offset import OffsetDecision
from ..rooms.state import RoomState

log = logging.getLogger(__name__)


@dataclass
class SafetyOverride:
    triggered: bool
    reason: str
    override_offset: float | None = None


def check_safety(
    config: Config,
    decision: OffsetDecision,
    room_states: list[RoomState],
    ha_failures: int,
) -> SafetyOverride:
    """Apply safety overrides to an offset decision.

    Returns SafetyOverride with override_offset if a safety check triggers.
    """
    # Emergency: any room > 25 C -> reduce
    for rs in room_states:
        if rs.current_temp is not None and rs.current_temp > 25.0 and rs.in_comfort_period:
            log.warning(
                "Safety: %s at %.1f C (>25) -> emergency reduce",
                rs.config.name,
                rs.current_temp,
            )
            return SafetyOverride(
                triggered=True,
                reason=f"{rs.config.name} at {rs.current_temp:.1f} C (>25 C) -> emergency reduce",
                override_offset=config.offset_bounds.min,
            )

    # Emergency: any scheduled room < 16 C -> boost
    for rs in room_states:
        if (
            rs.current_temp is not None
            and rs.current_temp < 16.0
            and rs.in_comfort_period
            and not rs.is_stale
        ):
            log.warning(
                "Safety: %s at %.1f C (<16) during comfort -> emergency boost",
                rs.config.name,
                rs.current_temp,
            )
            return SafetyOverride(
                triggered=True,
                reason=f"{rs.config.name} at {rs.current_temp:.1f} C (<16 C) -> emergency boost",
                override_offset=config.offset_bounds.max,
            )

    # HA API unreachable 3 cycles -> reset to 0
    if ha_failures >= 3:
        log.warning("Safety: HA API unreachable %d cycles -> reset to 0", ha_failures)
        return SafetyOverride(
            triggered=True,
            reason=f"HA API unreachable {ha_failures} cycles -> reset to offset 0",
            override_offset=0.0,
        )

    # Warn about stale sensors
    for rs in room_states:
        if rs.is_stale and rs.in_comfort_period:
            log.warning(
                "Stale sensor: %s (%s) -> excluding from decisions",
                rs.config.name,
                rs.config.temp_entity,
            )

    return SafetyOverride(triggered=False, reason="")
