"""Ring buffer storing recent cycle snapshots for the dashboard."""

from __future__ import annotations

import json
import logging
from collections import deque
from dataclasses import asdict, dataclass, fields
from pathlib import Path

log = logging.getLogger(__name__)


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

_SNAPSHOT_FIELDS = {f.name for f in fields(CycleSnapshot)}


def _dict_to_snapshot(d: dict) -> CycleSnapshot:
    """Create a CycleSnapshot from a dict, ignoring unknown keys."""
    filtered = {k: v for k, v in d.items() if k in _SNAPSHOT_FIELDS}
    return CycleSnapshot(**filtered)


class CycleHistory:
    """Ring buffer of cycle snapshots with optional disk persistence."""

    def __init__(self, maxlen: int = MAX_ENTRIES, persist_path: Path | None = None) -> None:
        self._buf: deque[CycleSnapshot] = deque(maxlen=maxlen)
        self._persist_path = persist_path

    def append(self, snap: CycleSnapshot) -> None:
        self._buf.append(snap)

    def prepend(self, snapshots: list[CycleSnapshot]) -> None:
        """Prepend snapshots to the beginning. Existing entries are preserved at the end."""
        existing = list(self._buf)
        self._buf.clear()
        for s in snapshots:
            self._buf.append(s)
        for s in existing:
            self._buf.append(s)
        # deque maxlen enforces the limit (drops from the left/oldest)

    def to_list(self) -> list[dict]:
        return [asdict(s) for s in self._buf]

    def latest(self) -> dict | None:
        if not self._buf:
            return None
        return asdict(self._buf[-1])

    def __len__(self) -> int:
        return len(self._buf)

    def save(self) -> None:
        """Persist history to disk."""
        if not self._persist_path:
            return
        try:
            self._persist_path.parent.mkdir(parents=True, exist_ok=True)
            data = [asdict(s) for s in self._buf]
            self._persist_path.write_text(json.dumps(data))
        except Exception as e:
            log.warning("Failed to save history: %s", e)

    def load(self) -> None:
        """Load history from disk."""
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            data = json.loads(self._persist_path.read_text())
            for entry in data[-MAX_ENTRIES:]:
                self._buf.append(_dict_to_snapshot(entry))
            log.info("Loaded %d history entries from disk", len(self._buf))
        except Exception as e:
            log.warning("Failed to load history: %s", e)
