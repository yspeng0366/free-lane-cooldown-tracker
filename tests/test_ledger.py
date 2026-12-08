import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import tempfile
from datetime import datetime, timezone
import pytest

from cooldown_tracker.ledger import (
    record_call,
    load_records,
    lane_state,
    all_lane_states,
)

UTC = timezone.utc


def ts(s):
    return datetime.fromisoformat(s)


@pytest.fixture
def ledger_path(tmp_path):
    return str(tmp_path / "ledger.jsonl")


class TestRecordLoad:
    def test_roundtrip(self, ledger_path):
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429,
                          retry_after="30")
        assert rec["lane"] == "lane-a"
        assert rec["status"] == 429
        loaded = load_records(ledger_path)
        assert len(loaded) == 1
        assert loaded[0]["lane"] == "lane-a"

    def test_file_not_exists_returns_empty(self, ledger_path):
        assert load_records(ledger_path) == []


class TestConsecutive429:
    def test_429_accumulates(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:01:00+00:00"), 429)
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:02:00+00:00"), 429)
        assert rec["consecutive_429"] == 3

    def test_2xx_resets(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:01:00+00:00"), 200)
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:02:00+00:00"), 429)
        assert rec["consecutive_429"] == 1

    def test_500_keeps_count(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:01:00+00:00"), 500)
        assert rec["consecutive_429"] == 1


class TestLaneState:
    def test_lane_state_after_429(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429,
                    retry_after="30")
        st = lane_state(ledger_path, "lane-a", ts("2026-01-01T00:00:10+00:00"))
        assert st["status"] == "cooling"
        assert st["earliest_retry_at"] == "2026-01-01T00:00:30+00:00"

    def test_lane_state_after_200_available(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429,
                    retry_after="30")
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:01:00+00:00"), 200)
        st = lane_state(ledger_path, "lane-a", ts("2026-01-01T00:02:00+00:00"))
        assert st["status"] == "available"  # 成功后无冷却，立即可用
        assert st["earliest_retry_at"] == "2026-01-01T00:01:00+00:00"
        assert st["consecutive_429"] == 0

    def test_500_first_is_unknown(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 500)
        st = lane_state(ledger_path, "lane-a", ts("2026-01-01T00:00:10+00:00"))
        assert st["status"] == "unknown"
        assert st["earliest_retry_at"] is None
        assert st["last_status"] == 500

    def test_500_during_cooling_preserves_earliest(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429,
                    retry_after="60")
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:30+00:00"), 500)
        st = lane_state(ledger_path, "lane-a", ts("2026-01-01T00:00:40+00:00"))
        assert st["status"] == "cooling"
        assert st["earliest_retry_at"] == "2026-01-01T00:01:00+00:00"
        assert st["consecutive_429"] == 1

    def test_success_lane_sorts_before_cooling_lane(self, ledger_path):
        from cooldown_tracker.cooldown import next_available_lane
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429,
                    retry_after="300")
        record_call(ledger_path, "lane-b", ts("2026-01-01T00:00:00+00:00"), 200)
        states = all_lane_states(ledger_path, ts("2026-01-01T00:00:10+00:00"))
        assert states["lane-b"]["status"] == "available"
        assert states["lane-a"]["status"] == "cooling"
        mapped = {lane: (None if st["earliest_retry_at"] is None
                         else ts(st["earliest_retry_at"]))
                  for lane, st in states.items()}
        assert next_available_lane(mapped, ts("2026-01-01T00:00:10+00:00")) == [
            "lane-b", "lane-a"]

    def test_lane_state_unknown_when_empty(self, ledger_path):
        st = lane_state(ledger_path, "lane-x", ts("2026-01-01T00:00:00+00:00"))
        assert st["status"] == "unknown"
        assert st["consecutive_429"] == 0

    def test_all_lane_states(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        record_call(ledger_path, "lane-b", ts("2026-01-01T00:00:00+00:00"), 200)
        states = all_lane_states(ledger_path, ts("2026-01-01T00:00:00+00:00"))
        assert "lane-a" in states
        assert "lane-b" in states
        assert states["lane-a"]["status"] == "cooling"


class TestValidation:
    def test_invalid_status_raises(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 99)

    def test_status_too_large_raises(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 600)

    def test_naive_recorded_at_raises(self, ledger_path):
        naive = datetime(2026, 1, 1, 0, 0, 0)
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", naive, 429)

    def test_bool_status_raises(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), True)


class TestCrossLaneIsolation:
    def test_other_lane_429_does_not_raise_count(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        rec = record_call(ledger_path, "lane-b", ts("2026-01-01T00:00:00+00:00"), 429)
        assert rec["consecutive_429"] == 1
        assert rec["earliest_retry_at"] == "2026-01-01T00:01:00+00:00"
        st = lane_state(ledger_path, "lane-a", ts("2026-01-01T00:00:10+00:00"))
        assert st["consecutive_429"] == 1

    def test_other_lane_2xx_does_not_clear_count(self, ledger_path):
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        record_call(ledger_path, "lane-b", ts("2026-01-01T00:00:30+00:00"), 200)
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:01:00+00:00"), 429)
        assert rec["consecutive_429"] == 2

    def test_backfill_out_of_order(self, ledger_path):
        # 先记 00:02 的 429，再补录 00:00 的 429：按时间重算，计数为 2，
        # 最早重试由 00:02 那条（无头退避 n=2 -> 120 秒）决定
        record_call(ledger_path, "lane-a", ts("2026-01-01T00:02:00+00:00"), 429)
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"), 429)
        assert rec["consecutive_429"] == 2
        assert rec["earliest_retry_at"] == "2026-01-01T00:04:00+00:00"

    def test_blank_retry_after_falls_back(self, ledger_path):
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                          429, retry_after="   ")
        assert rec["earliest_retry_at"] == "2026-01-01T00:01:00+00:00"


class TestRemainingValidation:
    def test_remaining_digit_string_normalized(self, ledger_path):
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                          200, remaining="42")
        assert rec["remaining"] == 42

    def test_remaining_int_ok(self, ledger_path):
        rec = record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                          200, remaining=0)
        assert rec["remaining"] == 0

    def test_remaining_free_text_rejected(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                        200, remaining="Bearer sk-abc123")

    def test_remaining_negative_rejected(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                        200, remaining=-1)

    def test_illegal_retry_after_rejected_even_for_200(self, ledger_path):
        with pytest.raises(ValueError):
            record_call(ledger_path, "lane-a", ts("2026-01-01T00:00:00+00:00"),
                        200, retry_after="not-a-date")
