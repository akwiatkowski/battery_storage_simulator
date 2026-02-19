"""Tests for CycleHistory persistence."""

from pathlib import Path

from home_brain.web.history import CycleHistory, CycleSnapshot


def _make_snapshot(ts: float = 1000.0, offset: float = -1.0, cycle: int = 1) -> CycleSnapshot:
    return CycleSnapshot(
        timestamp=ts,
        offset=offset,
        target_offset=offset,
        action="hold",
        thermal_charge_pct=50.0,
        hours_to_16c=4.0,
        inlet_temp_c=35.0,
        inlet_trend_c_per_h=0.0,
        room_temps={"office1": 21.0},
        room_humidities={"office1": 45.0},
        room_info={"office1": {"name": "Office", "floor": "ground", "comfort_temp": 21.0, "setback_temp": 18.0, "in_comfort": True}},
        pressure_hpa=1013.0,
        outdoor_temp_c=5.0,
        spot_price=0.5,
        factors=[],
        reasons=["test"],
        suggestions=[],
        elapsed_s=0.1,
        cycle_count=cycle,
    )


class TestHistoryPersistence:
    def test_save_and_load(self, tmp_path: Path):
        path = tmp_path / "history.json"
        h1 = CycleHistory(persist_path=path)
        h1.append(_make_snapshot(ts=1000, offset=-1.0, cycle=1))
        h1.append(_make_snapshot(ts=1600, offset=-1.5, cycle=2))
        h1.save()

        h2 = CycleHistory(persist_path=path)
        h2.load()
        assert len(h2) == 2
        items = h2.to_list()
        assert items[0]["offset"] == -1.0
        assert items[1]["offset"] == -1.5

    def test_load_nonexistent(self, tmp_path: Path):
        path = tmp_path / "missing.json"
        h = CycleHistory(persist_path=path)
        h.load()
        assert len(h) == 0

    def test_load_corrupt_file(self, tmp_path: Path):
        path = tmp_path / "bad.json"
        path.write_text("not json")
        h = CycleHistory(persist_path=path)
        h.load()
        assert len(h) == 0

    def test_append_after_load(self, tmp_path: Path):
        path = tmp_path / "history.json"
        h1 = CycleHistory(persist_path=path)
        h1.append(_make_snapshot(ts=1000, cycle=1))
        h1.save()

        h2 = CycleHistory(persist_path=path)
        h2.load()
        h2.append(_make_snapshot(ts=1600, cycle=2))
        h2.save()

        h3 = CycleHistory(persist_path=path)
        h3.load()
        assert len(h3) == 2

    def test_maxlen_respected_on_load(self, tmp_path: Path):
        path = tmp_path / "history.json"
        h1 = CycleHistory(maxlen=5, persist_path=path)
        for i in range(10):
            h1.append(_make_snapshot(ts=1000 + i * 600, cycle=i + 1))
        h1.save()
        assert len(h1) == 5

        h2 = CycleHistory(maxlen=5, persist_path=path)
        h2.load()
        assert len(h2) == 5
        # Should have the last 5 entries
        items = h2.to_list()
        assert items[0]["cycle_count"] == 6

    def test_no_persist_path(self):
        h = CycleHistory()
        h.append(_make_snapshot())
        h.save()  # should not raise
        h.load()  # should not raise


class TestPrepend:
    def test_prepend_before_existing(self):
        h = CycleHistory()
        h.append(_make_snapshot(ts=2000, offset=-1.0, cycle=3))
        h.append(_make_snapshot(ts=2600, offset=-1.5, cycle=4))

        backfill = [
            _make_snapshot(ts=1000, offset=-0.5, cycle=1),
            _make_snapshot(ts=1600, offset=-0.8, cycle=2),
        ]
        h.prepend(backfill)

        items = h.to_list()
        assert len(items) == 4
        assert items[0]["timestamp"] == 1000
        assert items[1]["timestamp"] == 1600
        assert items[2]["timestamp"] == 2000
        assert items[3]["timestamp"] == 2600

    def test_prepend_respects_maxlen(self):
        h = CycleHistory(maxlen=3)
        h.append(_make_snapshot(ts=3000, cycle=5))

        backfill = [
            _make_snapshot(ts=1000, cycle=1),
            _make_snapshot(ts=1600, cycle=2),
            _make_snapshot(ts=2000, cycle=3),
            _make_snapshot(ts=2600, cycle=4),
        ]
        h.prepend(backfill)

        # maxlen=3, so oldest entries get dropped
        items = h.to_list()
        assert len(items) == 3
        # Should keep the most recent 3
        assert items[-1]["timestamp"] == 3000

    def test_prepend_empty(self):
        h = CycleHistory()
        h.append(_make_snapshot(ts=1000))
        h.prepend([])
        assert len(h) == 1
