"""Offset decision engine (rule-based, additive)."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from ..config import Config
from ..rooms.state import RoomState
from ..thermal.impact_factors import ImpactFactor
from ..thermal.model import ThermalChargeState

log = logging.getLogger(__name__)


@dataclass
class OffsetDecision:
    target_offset: float
    applied_offset: float
    factors: list[ImpactFactor]
    reasons: list[str]
    action: str  # "adjust" | "hold" | "reset"
    thermal_charge: ThermalChargeState
    power_outage_hours_to_16c: float


def compute_offset(
    config: Config,
    factors: list[ImpactFactor],
    room_states: list[RoomState],
    thermal_charge: ThermalChargeState,
    current_offset: float,
    spot_price: float | None,
    last_change_time: datetime | None,
    now: datetime,
) -> OffsetDecision:
    """Compute the target offset from impact factors + rule-based adjustments."""
    reasons: list[str] = []
    offset_delta = 0.0

    # 1. Sum offset contributions from impact factors
    for f in factors:
        if abs(f.offset_contribution) > 0.01:
            offset_delta += f.offset_contribution
            reasons.append(f"{f.name} {f.offset_contribution:+.1f}: {f.description}")

    # 2. Pre-heat: room enters comfort in <2h, below target
    for rs in room_states:
        if (
            rs.comfort_starts_in_h is not None
            and rs.comfort_starts_in_h < 2.0
            and rs.current_temp is not None
            and rs.current_temp < rs.target_temp - 0.5
        ):
            boost = 1.0
            offset_delta += boost
            reasons.append(
                f"Pre-heat: {rs.config.name} comfort in {rs.comfort_starts_in_h:.1f}h, "
                f"temp {rs.current_temp:.1f} < target {rs.target_temp:.1f}"
            )

    # 3. Spot price influence
    if spot_price is not None:
        if spot_price < 0.25:  # cheap
            boost = min(1.0, (0.25 - spot_price) * 4)
            offset_delta += boost * 0.5
            reasons.append(f"Cheap hour {spot_price:.2f} PLN -> pre-heat +{boost * 0.5:.1f}")
        elif spot_price > 0.60:  # expensive
            reduction = min(1.0, (spot_price - 0.60) * 2)
            offset_delta -= reduction * 0.5
            reasons.append(f"Expensive {spot_price:.2f} PLN -> coast {-reduction * 0.5:.1f}")

    # 4. House generally warm -> reduce
    valid_temps = [
        rs.current_temp for rs in room_states
        if rs.current_temp is not None and not rs.is_stale and rs.in_comfort_period
    ]
    if valid_temps:
        avg = sum(valid_temps) / len(valid_temps)
        comfort_avg = sum(
            rs.config.comfort_temp for rs in room_states
            if rs.current_temp is not None and not rs.is_stale and rs.in_comfort_period
        ) / len(valid_temps)
        if avg > comfort_avg + 1.0:
            offset_delta -= 0.5
            reasons.append(f"House warm ({avg:.1f} C avg) -> reduce -0.5")

    # 5. Inlet temp falling -> thermal mass depleting
    if (
        thermal_charge.inlet_trend_c_per_h is not None
        and thermal_charge.inlet_trend_c_per_h < -1.0
    ):
        offset_delta += 0.5
        reasons.append(
            f"Thermal mass depleting (inlet {thermal_charge.inlet_trend_c_per_h:+.1f} C/h) -> +0.5"
        )

    # 6. Storm/outage resilience
    if thermal_charge.hours_to_16c < 12:
        boost = 0.5 * (1.0 - thermal_charge.hours_to_16c / 12.0)
        offset_delta += boost
        reasons.append(
            f"Low resilience ({thermal_charge.hours_to_16c:.0f}h to 16 C) -> +{boost:.1f}"
        )

    # Compute target offset from zero (absolute, not relative to current)
    target_offset = offset_delta

    # Apply bounds
    bounds = config.offset_bounds
    target_offset = max(bounds.min, min(bounds.max, target_offset))

    # Rate-limit the step toward target
    change = target_offset - current_offset
    if abs(change) > bounds.max_change_per_cycle:
        applied = current_offset + bounds.max_change_per_cycle * (
            1.0 if change > 0 else -1.0
        )
    else:
        applied = target_offset

    # Hold time
    action = "adjust"
    if last_change_time is not None:
        elapsed_min = (now - last_change_time).total_seconds() / 60
        if elapsed_min < bounds.min_hold_minutes:
            applied = current_offset
            action = "hold"
            reasons.append(
                f"Hold: {elapsed_min:.0f}/{bounds.min_hold_minutes:.0f} min since last change"
            )

    # Hysteresis: skip small changes
    if abs(applied - current_offset) < 0.3 and action != "hold":
        applied = current_offset
        action = "hold"
        if reasons:
            reasons.append("Hysteresis: change < 0.3")

    if action == "adjust" and abs(applied - current_offset) > 0.01:
        reasons.append(f"Offset: {current_offset:+.1f} -> {applied:+.1f}")

    return OffsetDecision(
        target_offset=target_offset,
        applied_offset=applied,
        factors=factors,
        reasons=reasons,
        action=action,
        thermal_charge=thermal_charge,
        power_outage_hours_to_16c=thermal_charge.hours_to_16c,
    )
