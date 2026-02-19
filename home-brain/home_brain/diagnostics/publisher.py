"""Publish diagnostic sensors to Home Assistant."""

import json
import logging

from ..controller.offset import OffsetDecision
from ..ha.client import HAClient
from ..rooms.state import RoomState

log = logging.getLogger(__name__)

PREFIX = "sensor.home_brain"


async def publish_diagnostics(
    client: HAClient,
    decision: OffsetDecision,
    room_states: list[RoomState],
    suggestions: list[str],
) -> None:
    """Publish all diagnostic sensors to HA."""
    tc = decision.thermal_charge

    # Main sensors
    await client.set_sensor_state(
        f"{PREFIX}_offset",
        str(round(decision.applied_offset, 1)),
        {
            "unit_of_measurement": "C",
            "friendly_name": "Home Brain Offset",
            "action": decision.action,
            "target_offset": round(decision.target_offset, 1),
            "reasons": decision.reasons[:10],
        },
    )

    await client.set_sensor_state(
        f"{PREFIX}_thermal_charge",
        str(round(tc.charge_pct, 0)),
        {
            "unit_of_measurement": "%",
            "friendly_name": "Thermal Charge",
            "avg_room_temp": round(tc.avg_room_temp_c, 1),
            "inlet_temp": round(tc.inlet_temp_c, 1) if tc.inlet_temp_c else None,
            "inlet_trend": (
                round(tc.inlet_trend_c_per_h, 2) if tc.inlet_trend_c_per_h else None
            ),
        },
    )

    await client.set_sensor_state(
        f"{PREFIX}_hours_to_16c",
        str(round(decision.power_outage_hours_to_16c, 1)),
        {
            "unit_of_measurement": "h",
            "friendly_name": "Hours to 16 C (no heating)",
        },
    )

    # Impact factors
    factors_json = [
        {
            "name": f.name,
            "delta_c": round(f.delta_c, 2),
            "offset_contribution": round(f.offset_contribution, 2),
            "confidence": round(f.confidence, 2),
            "description": f.description,
        }
        for f in decision.factors
    ]
    await client.set_sensor_state(
        f"{PREFIX}_impact_factors",
        str(len([f for f in decision.factors if abs(f.offset_contribution) > 0.01])),
        {
            "friendly_name": "Active Impact Factors",
            "factors": factors_json,
        },
    )

    # Per-room sensors
    for rs in room_states:
        rid = rs.config.id
        attrs = {
            "friendly_name": f"{rs.config.name} Target",
            "unit_of_measurement": "C",
            "current_temp": round(rs.current_temp, 1) if rs.current_temp else None,
            "in_comfort": rs.in_comfort_period,
            "comfort_in_h": (
                round(rs.comfort_starts_in_h, 1) if rs.comfort_starts_in_h else None
            ),
        }
        if rs.current_humidity is not None:
            attrs["humidity"] = round(rs.current_humidity, 1)
        if rs.current_co2 is not None:
            attrs["co2"] = round(rs.current_co2, 0)

        await client.set_sensor_state(
            f"{PREFIX}_{rid}_target",
            str(round(rs.target_temp, 1)),
            attrs,
        )

    # Suggestions
    if suggestions:
        await client.set_sensor_state(
            f"{PREFIX}_suggestions",
            suggestions[0][:250],
            {
                "friendly_name": "Home Brain Suggestions",
                "all_suggestions": suggestions[:5],
            },
        )
