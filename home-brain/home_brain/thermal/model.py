"""Building thermal model. Physics ported from simulator/backend/.../thermal.go."""

import math
from dataclasses import dataclass

from ..rooms.state import RoomState


@dataclass
class ThermalChargeState:
    charge_pct: float
    inlet_temp_c: float | None
    inlet_trend_c_per_h: float | None
    avg_room_temp_c: float
    hours_to_16c: float
    hours_to_comfort: float


class BuildingThermalModel:
    """Physics-based building thermal simulation."""

    def __init__(
        self,
        heat_loss_w_per_c: float = 150.0,
        thermal_mass_kwh_per_c: float = 2.0,
        setpoint_c: float = 21.0,
    ):
        self.heat_loss_w_per_c = heat_loss_w_per_c
        self.thermal_mass_j = thermal_mass_kwh_per_c * 3.6e6  # kWh/C -> J/C
        self.setpoint_c = setpoint_c

        # Inlet temp tracking for thermal charge monitoring
        self._inlet_history: list[tuple[float, float]] = []  # (timestamp_s, temp_c)

    def heat_loss_w(self, indoor_c: float, outdoor_c: float) -> float:
        """Current heat loss in watts."""
        return max(0.0, self.heat_loss_w_per_c * (indoor_c - outdoor_c))

    def cooling_rate_c_per_h(self, indoor_c: float, outdoor_c: float) -> float:
        """Degrees lost per hour at current delta-T (HP off)."""
        loss_w = self.heat_loss_w(indoor_c, outdoor_c)
        return loss_w * 3600 / self.thermal_mass_j

    def hours_to_threshold(
        self, current_c: float, threshold_c: float, outdoor_c: float
    ) -> float:
        """Hours until indoor drops to threshold (HP off, exponential decay).

        T(t) = outdoor + (current - outdoor) * exp(-t/tau)
        tau = thermal_mass_j / (heat_loss_w_per_c * 3600)
        """
        if current_c <= threshold_c:
            return 0.0

        delta = current_c - outdoor_c
        if delta <= 0:
            return float("inf")

        target_delta = threshold_c - outdoor_c
        if target_delta <= 0:
            return float("inf")

        tau_h = self.thermal_mass_j / (self.heat_loss_w_per_c * 3600)
        return tau_h * math.log(delta / target_delta)

    def hours_to_heat(
        self,
        current_c: float,
        target_c: float,
        outdoor_c: float,
        hp_max_w: float,
        cop: float,
    ) -> float:
        """Hours to heat from current to target with HP at full power.

        net_power = hp_max_w * cop - heat_loss_w(midpoint, outdoor)
        time = thermal_mass_j * delta_c / net_power
        """
        if current_c >= target_c:
            return 0.0

        delta_c = target_c - current_c
        midpoint = (current_c + target_c) / 2.0
        hp_thermal_w = hp_max_w * cop
        loss_w = self.heat_loss_w(midpoint, outdoor_c)
        net_w = hp_thermal_w - loss_w

        if net_w <= 0:
            return float("inf")

        return (self.thermal_mass_j * delta_c) / (net_w * 3600)

    def power_outage_simulation(
        self,
        current_c: float,
        outdoor_temps_hourly: list[float],
        hours: int = 48,
    ) -> list[float]:
        """Simulate indoor temp hour-by-hour with NO heating.

        Uses hourly outdoor temp forecast for realistic decay curve.
        Returns list of indoor temps for each hour.
        """
        temps = [current_c]
        indoor = current_c
        tau_h = self.thermal_mass_j / (self.heat_loss_w_per_c * 3600)

        n = min(hours, len(outdoor_temps_hourly))
        for i in range(n):
            outdoor = outdoor_temps_hourly[i]
            # Exponential decay over 1 hour
            indoor = outdoor + (indoor - outdoor) * math.exp(-1.0 / tau_h)
            indoor = max(indoor, outdoor)  # can't go below outdoor
            temps.append(indoor)

        return temps

    def record_inlet_temp(self, timestamp_s: float, inlet_c: float) -> None:
        """Record inlet temperature for trend tracking."""
        self._inlet_history.append((timestamp_s, inlet_c))
        # Keep last 2 hours of data
        cutoff = timestamp_s - 7200
        self._inlet_history = [
            (t, v) for t, v in self._inlet_history if t >= cutoff
        ]

    def inlet_trend_c_per_h(self) -> float | None:
        """Linear trend of inlet temp over recent history (C/h).

        Negative = thermal mass depleting.
        """
        if len(self._inlet_history) < 2:
            return None

        t0, v0 = self._inlet_history[0]
        t1, v1 = self._inlet_history[-1]
        dt_h = (t1 - t0) / 3600.0

        if dt_h < 0.15:  # need at least ~10 min of data
            return None

        return (v1 - v0) / dt_h

    def thermal_charge_pct(self, room_states: list[RoomState]) -> float:
        """0-100% based on weighted average of room temps vs setback/comfort range.

        Rooms in comfort period get 2x weight.
        """
        if not room_states:
            return 50.0

        total_weight = 0.0
        weighted_charge = 0.0

        for rs in room_states:
            if rs.current_temp is None or rs.is_stale:
                continue

            weight = 2.0 if rs.in_comfort_period else 1.0
            setback = rs.config.setback_temp
            comfort = rs.config.comfort_temp
            span = comfort - setback

            if span <= 0:
                charge = 100.0 if rs.current_temp >= comfort else 0.0
            else:
                charge = (rs.current_temp - setback) / span * 100.0
                charge = max(0.0, min(150.0, charge))

            weighted_charge += charge * weight
            total_weight += weight

        if total_weight == 0:
            return 50.0

        return weighted_charge / total_weight

    def compute_charge_state(
        self,
        room_states: list[RoomState],
        outdoor_temps_hourly: list[float],
        inlet_temp_c: float | None,
        hp_max_w: float,
        cop: float,
    ) -> ThermalChargeState:
        """Compute full thermal charge state for diagnostics."""
        charge_pct = self.thermal_charge_pct(room_states)

        # Average room temp
        valid_temps = [
            rs.current_temp for rs in room_states
            if rs.current_temp is not None and not rs.is_stale
        ]
        avg_room = sum(valid_temps) / len(valid_temps) if valid_temps else self.setpoint_c

        # Power outage: hours to 16C
        if outdoor_temps_hourly:
            sim = self.power_outage_simulation(avg_room, outdoor_temps_hourly)
            hours_to_16 = next(
                (i for i, t in enumerate(sim) if t <= 16.0),
                len(sim),
            )
        else:
            hours_to_16 = self.hours_to_threshold(avg_room, 16.0, 0.0)

        # Hours to heat back to comfort if below target
        hours_to_comfort = 0.0
        outdoor_now = outdoor_temps_hourly[0] if outdoor_temps_hourly else 0.0
        if avg_room < self.setpoint_c:
            hours_to_comfort = self.hours_to_heat(
                avg_room, self.setpoint_c, outdoor_now, hp_max_w, max(cop, 1.0)
            )

        return ThermalChargeState(
            charge_pct=charge_pct,
            inlet_temp_c=inlet_temp_c,
            inlet_trend_c_per_h=self.inlet_trend_c_per_h(),
            avg_room_temp_c=avg_room,
            hours_to_16c=float(hours_to_16),
            hours_to_comfort=hours_to_comfort,
        )
