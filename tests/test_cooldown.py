import sys, os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from datetime import datetime, timedelta, timezone
import pytest

from cooldown_tracker.cooldown import (
    parse_retry_after,
    backoff_seconds,
    earliest_retry_at,
    lane_status,
    next_available_lane,
    reduce_lane_events,
)

UTC = timezone.utc


def ts(s):
    return datetime.fromisoformat(s)


class TestParseRetryAfter:
    def test_none(self):
        now = ts("2026-01-01T00:00:00+00:00")
        assert parse_retry_after(None, now) is None

    def test_int_seconds(self):
        now = ts("2026-01-01T00:00:00+00:00")
        got = parse_retry_after(30, now)
        assert got == ts("2026-01-01T00:00:30+00:00")

    def test_str_with_whitespace(self):
        now = ts("2026-01-01T00:00:00+00:00")
        got = parse_retry_after("  45  ", now)
        assert got == ts("2026-01-01T00:00:45+00:00")

    def test_zero_seconds(self):
        now = ts("2026-01-01T00:00:00+00:00")
        got = parse_retry_after("0", now)
        assert got == now

    def test_negative_seconds_raises(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(ValueError):
            parse_retry_after(-5, now)

    def test_illegal_str_raises(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(ValueError):
            parse_retry_after("not-a-number", now)

    def test_http_date_future(self):
        now = ts("2026-01-01T00:00:00+00:00")
        # 2026-01-01 是星期四；HTTP 日期格式
        got = parse_retry_after("Thu, 01 Jan 2026 00:05:00 GMT", now)
        assert got == ts("2026-01-01T00:05:00+00:00")

    def test_http_date_past_returns_itself(self):
        now = ts("2026-01-01T00:00:00+00:00")
        # 2025-12-31 是星期三，早于 now，返回日期本身（不钳制到 now）
        got = parse_retry_after("Wed, 31 Dec 2025 23:59:00 GMT", now)
        assert got == ts("2025-12-31T23:59:00+00:00")

    def test_http_date_equal_to_now(self):
        now = ts("2026-01-01T00:00:00+00:00")
        got = parse_retry_after("Thu, 01 Jan 2026 00:00:00 GMT", now)
        assert got == now

    def test_blank_string_means_no_header(self):
        now = ts("2026-01-01T00:00:00+00:00")
        assert parse_retry_after("", now) is None
        assert parse_retry_after("   ", now) is None

    def test_invalid_http_date_raises(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(ValueError):
            parse_retry_after("not-a-date", now)

    def test_bool_raises_typeerror(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(TypeError):
            parse_retry_after(True, now)

    def test_float_raises_typeerror(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(TypeError):
            parse_retry_after(1.5, now)


class TestBackoffSeconds:
    def test_n1(self):
        assert backoff_seconds(1) == 60

    def test_n2(self):
        assert backoff_seconds(2) == 120

    def test_n3(self):
        assert backoff_seconds(3) == 240

    def test_cap_truncation(self):
        # 60 * 2**(n-1)：n=6 时 1920，未到上限；n=7 时 3840，截断为 3600
        assert backoff_seconds(6) == 1920
        assert backoff_seconds(7) == 3600

    def test_huge_n_returns_cap(self):
        assert backoff_seconds(1000) == 3600

    def test_bad_params_raise(self):
        with pytest.raises(ValueError):
            backoff_seconds(1, base_seconds=0)
        with pytest.raises(ValueError):
            backoff_seconds(1, base_seconds=-60)
        with pytest.raises(ValueError):
            backoff_seconds(1, factor=0)
        with pytest.raises(ValueError):
            backoff_seconds(1, cap_seconds=0)

    def test_n0_raises(self):
        with pytest.raises(ValueError):
            backoff_seconds(0)

    def test_negative_raises(self):
        with pytest.raises(ValueError):
            backoff_seconds(-1)


class TestEarliestRetryAt:
    def test_recorded_none(self):
        assert earliest_retry_at(None, 30, 1) is None

    def test_with_retry_after(self):
        rec = ts("2026-01-01T00:00:00+00:00")
        got = earliest_retry_at(rec, 30, 1)
        assert got == ts("2026-01-01T00:00:30+00:00")

    def test_without_header_backoff(self):
        rec = ts("2026-01-01T00:00:00+00:00")
        got = earliest_retry_at(rec, None, 2)
        assert got == ts("2026-01-01T00:02:00+00:00")

    def test_blank_header_falls_back_to_backoff(self):
        rec = ts("2026-01-01T00:00:00+00:00")
        got = earliest_retry_at(rec, "   ", 2)
        assert got == ts("2026-01-01T00:02:00+00:00")

    def test_naive_recorded_raises(self):
        naive = datetime(2026, 1, 1, 0, 0, 0)
        with pytest.raises(ValueError):
            earliest_retry_at(naive, 30, 1)


class TestLaneStatus:
    def test_boundary_now_equals_earliest(self):
        now = ts("2026-01-01T00:00:00+00:00")
        assert lane_status(now, now) == "available"

    def test_cooling(self):
        now = ts("2026-01-01T00:00:00+00:00")
        earliest = now + timedelta(seconds=60)
        assert lane_status(earliest, now) == "cooling"

    def test_available(self):
        now = now = ts("2026-01-01T00:00:00+00:00")
        earliest = now - timedelta(seconds=1)
        assert lane_status(earliest, now) == "available"

    def test_unknown(self):
        now = ts("2026-01-01T00:00:00+00:00")
        assert lane_status(None, now) == "unknown"

    def test_naive_now_raises(self):
        naive = datetime(2026, 1, 1)
        with pytest.raises(ValueError):
            lane_status(None, naive)

    def test_naive_earliest_raises(self):
        now = ts("2026-01-01T00:00:00+00:00")
        with pytest.raises(ValueError):
            lane_status(datetime(2026, 1, 1, 0, 0, 30), now)


class TestNextAvailableLane:
    def test_empty_input(self):
        now = ts("2026-01-01T00:00:00+00:00")
        assert next_available_lane({}, now) == []

    def test_sorted_by_earliest(self):
        now = ts("2026-01-01T00:00:00+00:00")
        data = {
            "lane-a": now + timedelta(seconds=10),
            "lane-b": now + timedelta(seconds=5),
        }
        got = next_available_lane(data, now)
        assert got == ["lane-b", "lane-a"]

    def test_available_first(self):
        now = ts("2026-01-01T00:00:00+00:00")
        data = {
            "lane-a": now - timedelta(seconds=1),
            "lane-b": now + timedelta(seconds=5),
        }
        got = next_available_lane(data, now)
        assert got == ["lane-a", "lane-b"]

    def test_unknown_last(self):
        now = ts("2026-01-01T00:00:00+00:00")
        data = {
            "lane-a": now + timedelta(seconds=5),
            "lane-b": None,
            "lane-c": now - timedelta(seconds=1),
        }
        got = next_available_lane(data, now)
        assert got == ["lane-c", "lane-a", "lane-b"]

    def test_naive_now_raises(self):
        naive = datetime(2026, 1, 1)
        with pytest.raises(ValueError):
            next_available_lane({}, naive)

    def test_same_earliest_sorted_by_lane_name(self):
        now = ts("2026-01-01T00:00:00+00:00")
        data = {
            "lane-b": now + timedelta(seconds=5),
            "lane-a": now + timedelta(seconds=5),
        }
        got = next_available_lane(data, now)
        assert got == ["lane-a", "lane-b"]


def ev(at, status, retry_after=None):
    return {"recorded_at": ts(at), "status": status, "retry_after": retry_after}


class TestReduceLaneEvents:
    def test_empty_events(self):
        got = reduce_lane_events([])
        assert got == {"consecutive_429": 0, "earliest_retry_at": None,
                       "last_status": None}

    def test_429_then_2xx_available_at_success_time(self):
        got = reduce_lane_events([
            ev("2026-01-01T00:00:00+00:00", 429, "30"),
            ev("2026-01-01T00:01:00+00:00", 200),
        ])
        assert got["consecutive_429"] == 0
        assert got["earliest_retry_at"] == ts("2026-01-01T00:01:00+00:00")
        assert got["last_status"] == 200

    def test_500_first_is_unknown(self):
        got = reduce_lane_events([ev("2026-01-01T00:00:00+00:00", 500)])
        assert got["consecutive_429"] == 0
        assert got["earliest_retry_at"] is None
        assert got["last_status"] == 500

    def test_500_during_cooling_preserves_earliest(self):
        got = reduce_lane_events([
            ev("2026-01-01T00:00:00+00:00", 429, "60"),
            ev("2026-01-01T00:00:30+00:00", 500),
        ])
        assert got["consecutive_429"] == 1
        assert got["earliest_retry_at"] == ts("2026-01-01T00:01:00+00:00")

    def test_out_of_order_events_sorted_by_time(self):
        got = reduce_lane_events([
            ev("2026-01-01T00:02:00+00:00", 429),
            ev("2026-01-01T00:00:00+00:00", 429),
        ])
        assert got["consecutive_429"] == 2
        # 第二条（00:02）无头退避 n=2 -> 120 秒
        assert got["earliest_retry_at"] == ts("2026-01-01T00:04:00+00:00")

    def test_blank_header_falls_back(self):
        got = reduce_lane_events([
            ev("2026-01-01T00:00:00+00:00", 429, "   "),
        ])
        assert got["earliest_retry_at"] == ts("2026-01-01T00:01:00+00:00")

    def test_2xx_does_not_clear_other_lane(self):
        # 归约只看传入的同一车道事件：这里只传本车道事件，
        # 跨车道隔离由 ledger 层测试覆盖；本测试确认 2xx 后 429 从 1 开始
        got = reduce_lane_events([
            ev("2026-01-01T00:00:00+00:00", 429),
            ev("2026-01-01T00:01:00+00:00", 200),
            ev("2026-01-01T00:02:00+00:00", 429),
        ])
        assert got["consecutive_429"] == 1
        assert got["earliest_retry_at"] == ts("2026-01-01T00:03:00+00:00")

    def test_invalid_event_raises(self):
        with pytest.raises(ValueError):
            reduce_lane_events([{"recorded_at": datetime(2026, 1, 1),
                                 "status": 429, "retry_after": None}])
        with pytest.raises(ValueError):
            reduce_lane_events([ev("2026-01-01T00:00:00+00:00", 99)])
