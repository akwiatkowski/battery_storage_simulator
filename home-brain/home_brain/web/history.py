"""Ring buffer storing recent cycle snapshots for the dashboard."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import asdict, dataclass


@dataclass
class CycleSnapshot:
    timestamp: float
    offset: float
    target_offset: float
    action: str
    thermal_charge_pct: float
    hours_to_16c: float
    inlet_temp_c: float | None
    inlet_trend_c_per_h: float | None
    room_temps: dict[str, float]
    room_humidities: dict[str, float]
    room_info: dict[str, dict]
    pressure_hpa: float | None
    outdoor_temp_c: float | None
    spot_price: float | None
    factors: list[dict]
    reasons: list[str]
    suggestions: list[str]
    elapsed_s: float
    cycle_count: int


MAX_ENTRIES = 144  # 24h at 10-min intervals


class CycleHistory:
    """Thread-safe ring buffer of cycle snapshots."""

    def __init__(self, maxlen: int = MAX_ENTRIES) -> None:
        self._buf: deque[CycleSnapshot] = deque(maxlen=maxlen)

    def append(self, snap: CycleSnapshot) -> None:
        self._buf.append(snap)

    def to_list(self) -> list[dict]:
        return [asdict(s) for s in self._buf]

    def latest(self) -> dict | None:
        if not self._buf:
            return None
        return asdict(self._buf[-1])

    def __len__(self) -> int:
        return len(self._buf)
