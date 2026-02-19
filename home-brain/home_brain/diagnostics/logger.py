"""Structured JSON logging for cycle summaries."""

import json
import logging
from datetime import datetime

from ..controller.offset import OffsetDecision
from ..rooms.state import RoomState

log = logging.getLogger(__name__)


def log_cycle_summary(
    decision: OffsetDecision,
    room_states: list[RoomState],
    cycle_num: int,
    elapsed_s: float,
) -> None:
    """Log a structured summary of the current cycle."""
    tc = decision.thermal_charge

    rooms_summary = []
    for rs in room_states:
        entry = {"id": rs.config.id, "name": rs.config.name}
        if rs.current_temp is not None:
            entry["temp"] = round(rs.current_temp, 1)
        entry["target"] = round(rs.target_temp, 1)
        entry["comfort"] = rs.in_comfort_period
        if rs.is_stale:
            entry["stale"] = True
        rooms_summary.append(entry)

    active_factors = [
        {"name": f.name, "offset": round(f.offset_contribution, 2), "desc": f.description}
        for f in decision.factors
        if abs(f.offset_contribution) > 0.01
    ]

    summary = {
        "cycle": cycle_num,
        "elapsed_s": round(elapsed_s, 1),
        "action": decision.action,
        "offset": round(decision.applied_offset, 1),
        "target_offset": round(decision.target_offset, 1),
        "thermal_charge_pct": round(tc.charge_pct, 0),
        "avg_room_c": round(tc.avg_room_temp_c, 1),
        "hours_to_16c": round(tc.hours_to_16c, 1),
        "active_factors": active_factors,
        "reasons": decision.reasons[:5],
        "rooms": rooms_summary,
    }

    log.info("Cycle %d: %s", cycle_num, json.dumps(summary, ensure_ascii=False))
