"""Thermal charge monitoring — inlet temp and air temps."""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class InletTempTracker:
    """Track inlet temperature trend over time."""

    _history: list[tuple[float, float]] = field(default_factory=list)

    def record(self, timestamp_s: float, temp_c: float) -> None:
        self._history.append((timestamp_s, temp_c))
        cutoff = timestamp_s - 7200  # keep 2 hours
        self._history = [(t, v) for t, v in self._history if t >= cutoff]

    def trend_c_per_h(self) -> float | None:
        """Linear trend. Negative = depleting."""
        if len(self._history) < 2:
            return None

        t0, v0 = self._history[0]
        t1, v1 = self._history[-1]
        dt_h = (t1 - t0) / 3600.0

        if dt_h < 0.15:
            return None

        return (v1 - v0) / dt_h

    @property
    def latest(self) -> float | None:
        if not self._history:
            return None
        return self._history[-1][1]
