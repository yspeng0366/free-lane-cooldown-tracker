"""纯函数：Retry-After 解析、指数退避、最早可重试时间、车道状态、车道推荐。

本模块只做纯计算：不读文件、不写文件、不发任何请求。
"""

from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime

DEFAULT_BASE_SECONDS = 60
DEFAULT_FACTOR = 2
DEFAULT_CAP_SECONDS = 3600


def parse_retry_after(value, now):
    """解析 Retry-After 头。

    参数:
        value: None / int / str。空字符串视同“无头”，返回 None。
        now: 当前 aware datetime（秒数格式用它推算绝对时间）。

    返回:
        datetime | None。int 直接当秒数；str 先 strip 再判断纯数字或 HTTP 日期；
        其他类型抛 TypeError。非法值抛 ValueError。负数秒数抛 ValueError。
    """
    if value is None:
        return None

    if isinstance(value, bool):
        raise TypeError("value 不能是 bool")

    if isinstance(value, int):
        seconds = value
    elif isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        # 纯数字（允许正负号，允许空白）
        candidate = stripped
        if candidate[0] in ("+", "-"):
            candidate = candidate[1:]
        if candidate.isdigit():
            seconds = int(stripped)
        else:
            # 当作 HTTP 日期
            try:
                dt = parsedate_to_datetime(stripped)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"非法 Retry-After: {value!r}") from exc
            if dt.tzinfo is None:
                raise ValueError("Retry-After 日期必须带时区")
            return dt
    else:
        raise TypeError(f"value 必须是 None/int/str, got {type(value).__name__}")

    if seconds < 0:
        raise ValueError(f"负数秒数: {seconds}")

    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now 必须为 aware datetime")

    return now + timedelta(seconds=seconds)


def _validate_backoff_params(base_seconds, factor, cap_seconds):
    if isinstance(base_seconds, bool) or not isinstance(base_seconds, int):
        raise ValueError("base_seconds 必须为 int")
    if isinstance(factor, bool) or not isinstance(factor, int):
        raise ValueError("factor 必须为 int")
    if isinstance(cap_seconds, bool) or not isinstance(cap_seconds, int):
        raise ValueError("cap_seconds 必须为 int")
    if base_seconds <= 0:
        raise ValueError("base_seconds 必须 > 0")
    if factor < 1:
        raise ValueError("factor 必须 >= 1")
    if cap_seconds <= 0:
        raise ValueError("cap_seconds 必须 > 0")


def backoff_seconds(consecutive_429, base_seconds=DEFAULT_BASE_SECONDS,
                    factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """无头指数退避秒数。

    公式: min(base * factor ** (n-1), cap)。n<=0 抛 ValueError。
    逐轮相乘、触顶即停，避免超大 n 构造巨整数。
    """
    n = consecutive_429
    if not isinstance(n, int) or isinstance(n, bool):
        raise ValueError("consecutive_429 必须为 int")
    if n <= 0:
        raise ValueError("consecutive_429 必须 >= 1")
    _validate_backoff_params(base_seconds, factor, cap_seconds)
    result = base_seconds
    for _ in range(n - 1):
        result *= factor
        if result >= cap_seconds:
            return cap_seconds
    return min(result, cap_seconds)


def earliest_retry_at(recorded_at, retry_after_value, consecutive_429,
                      base_seconds=DEFAULT_BASE_SECONDS,
                      factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """最早可重试时间。

    recorded_at 必须为 aware datetime（None 时返回 None）。
    有 Retry-After 头且解析出时间时按头算；无头、或头为空白（解析为 None）
    时按退避算。
    返回 datetime | None。
    """
    if recorded_at is None:
        return None
    if not isinstance(recorded_at, datetime) or recorded_at.tzinfo is None:
        raise ValueError("recorded_at 必须为 aware datetime")

    if retry_after_value is not None:
        parsed = parse_retry_after(retry_after_value, recorded_at)
        if parsed is not None:
            return parsed

    # 无头（或空白头）退避
    seconds = backoff_seconds(consecutive_429, base_seconds, factor, cap_seconds)
    return recorded_at + timedelta(seconds=seconds)


def lane_status(earliest, now):
    """车道状态。

    now 必须为 aware datetime；earliest 若非 None 也必须为 aware datetime。
    earliest 为 None 时为 unknown；now >= earliest 为 available；否则 cooling。
    """
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now 必须为 aware datetime")
    if earliest is None:
        return "unknown"
    if not isinstance(earliest, datetime) or earliest.tzinfo is None:
        raise ValueError("earliest 必须为 aware datetime 或 None")
    if now >= earliest:
        return "available"
    return "cooling"


def next_available_lane(earliest_by_lane, now):
    """按最早可重试时间升序返回车道名列表。

    已可用（时间戳 <= now）排最前；None（未知）排最后；空输入返回 []。
    相同最早重试时间的车道按车道名排序，保证输出稳定。
    """
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now 必须为 aware datetime")
    if earliest_by_lane is None:
        return []
    if not earliest_by_lane:
        return []

    available = []
    cooling = []
    unknown = []

    for lane, earliest in earliest_by_lane.items():
        if earliest is None:
            unknown.append(lane)
        elif earliest <= now:
            available.append((earliest, lane))
        else:
            cooling.append((earliest, lane))

    available.sort(key=lambda x: (x[0], x[1]))
    cooling.sort(key=lambda x: (x[0], x[1]))
    unknown.sort()

    result = [lane for _, lane in available]
    result += [lane for _, lane in cooling]
    result += unknown
    return result


def reduce_lane_events(events, base_seconds=DEFAULT_BASE_SECONDS,
                       factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """把同一车道的调用事件归约为当前冷却状态（纯函数）。

    参数:
        events: 事件 dict 列表，每条含 recorded_at（aware datetime）、
            status（100-599 的 int）、retry_after（None/int/str）。
            事件不要求按时间排序，本函数按 recorded_at 稳定排序后归约。
    返回 dict:
        consecutive_429: 连续 429 计数；2xx 清零，其他状态保持。
        earliest_retry_at: datetime | None。最后一条 429 决定冷却时间；
            最后相关事件是 2xx 时为该次成功时间（立即可用）；
            只有非 429 非 2xx 事件、或无事件时为 None。
        last_status: 最后一条事件的 HTTP 状态，无事件时为 None。
    """
    _validate_backoff_params(base_seconds, factor, cap_seconds)
    ordered = sorted(events, key=lambda e: e["recorded_at"])
    count = 0
    earliest = None
    last_status = None
    for ev in ordered:
        recorded_at = ev["recorded_at"]
        if not isinstance(recorded_at, datetime) or recorded_at.tzinfo is None:
            raise ValueError("recorded_at 必须为 aware datetime")
        status = ev["status"]
        if not isinstance(status, int) or isinstance(status, bool):
            raise ValueError("status 必须为 int")
        if not 100 <= status <= 599:
            raise ValueError("status 必须在 100-599")
        last_status = status
        if 200 <= status <= 299:
            count = 0
            earliest = recorded_at
        elif status == 429:
            count += 1
            earliest = earliest_retry_at(
                recorded_at, ev.get("retry_after"), count,
                base_seconds, factor, cap_seconds)
        # 其他状态：保持计数与已有冷却，不新建冷却
    return {
        "consecutive_429": count,
        "earliest_retry_at": earliest,
        "last_status": last_status,
    }
