"""台账读写：JSON Lines，每行一条调用记录。

台账层只负责读取、追加与字段校验；冷却归约全部调用
cooldown.reduce_lane_events（纯函数），不重复实现计数/退避/状态逻辑。
"""

import json
import os
from datetime import datetime

from cooldown_tracker.cooldown import (
    DEFAULT_BASE_SECONDS,
    DEFAULT_CAP_SECONDS,
    DEFAULT_FACTOR,
    lane_status,
    parse_retry_after,
    reduce_lane_events,
)

DEFAULT_LEDGER_PATH = "./run-data/cooldown-ledger.jsonl"


def _parse_iso(ts):
    if not isinstance(ts, str):
        raise ValueError("时间戳必须为 ISO 8601 字符串")
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        raise ValueError("时间戳必须带时区 (aware)")
    return dt


def _is_2xx(status):
    return 200 <= status <= 299


def _validate_retry_after(retry_after, recorded_at):
    """校验 Retry-After 头：非法值抛错；空白字符串视同无头。"""
    if retry_after is None:
        return None
    # 解析即校验；空白返回 None（调用方按无头退避处理）
    parse_retry_after(retry_after, recorded_at)
    return retry_after


def _validate_remaining(remaining):
    """校验剩余额度头：只接受 None、非负 int、或纯数字字符串（归一化为 int）。

    拒绝任意自由文本，避免把 Authorization 之类的凭据误写入台账。
    """
    if remaining is None:
        return None
    if isinstance(remaining, bool):
        raise ValueError("remaining 必须为非负 int 或纯数字字符串")
    if isinstance(remaining, int):
        if remaining < 0:
            raise ValueError("remaining 必须 >= 0")
        return remaining
    if isinstance(remaining, str):
        stripped = remaining.strip()
        if stripped.isdigit():
            return int(stripped)
        raise ValueError("remaining 必须为纯数字字符串")
    raise ValueError("remaining 必须为非负 int 或纯数字字符串")


def record_call(ledger_path, lane, recorded_at, status, retry_after=None,
                remaining=None, base_seconds=DEFAULT_BASE_SECONDS,
                factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """追加一条调用记录并返回该记录 dict。

    同一车道的计数与最早重试时间按时间顺序重算：新事件按 recorded_at
    插入该车道的时间序列后统一归约，补录历史记录也不会算错；其他车道
    的事件不影响本车道。
    """
    if not isinstance(lane, str) or not lane:
        raise ValueError("lane 必须为非空字符串")
    if not isinstance(recorded_at, datetime) or recorded_at.tzinfo is None:
        raise ValueError("recorded_at 必须为 aware datetime")
    if not isinstance(status, int) or isinstance(status, bool):
        raise ValueError("status 必须为 int")
    if not 100 <= status <= 599:
        raise ValueError("status 必须在 100-599")
    retry_after = _validate_retry_after(retry_after, recorded_at)
    remaining = _validate_remaining(remaining)

    # 只取本车道的已有记录，按时间序列与新事件一起归约
    records = load_records(ledger_path)
    events = []
    for rec in records:
        if rec.get("lane") != lane:
            continue
        events.append({
            "recorded_at": _parse_iso(rec["recorded_at"]),
            "status": rec["status"],
            "retry_after": rec.get("retry_after"),
        })
    events.append({
        "recorded_at": recorded_at,
        "status": status,
        "retry_after": retry_after,
    })
    reduced = reduce_lane_events(events, base_seconds, factor, cap_seconds)
    earliest = reduced["earliest_retry_at"]

    record = {
        "lane": lane,
        "recorded_at": recorded_at.isoformat(),
        "status": status,
        "retry_after": retry_after,
        "remaining": remaining,
        "consecutive_429": reduced["consecutive_429"],
        "earliest_retry_at": earliest.isoformat() if earliest is not None else None,
    }

    parent = os.path.dirname(os.path.abspath(ledger_path))
    os.makedirs(parent, exist_ok=True)
    with open(ledger_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def load_records(ledger_path):
    """读全部记录；文件不存在返回 []。"""
    if not os.path.exists(ledger_path):
        return []
    records = []
    with open(ledger_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            records.append(json.loads(line))
    return records


def lane_state(ledger_path, lane, now, base_seconds=DEFAULT_BASE_SECONDS,
               factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """根据该车道全部记录算出当前状态 dict。

    无记录时 status 为 unknown；最后相关事件是 2xx 时 status 为 available
    （earliest_retry_at 为该次成功时间）；只有非 429 非 2xx 事件时为 unknown。
    """
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now 必须为 aware datetime")
    records = load_records(ledger_path)
    events = []
    for rec in records:
        if rec.get("lane") != lane:
            continue
        events.append({
            "recorded_at": _parse_iso(rec["recorded_at"]),
            "status": rec["status"],
            "retry_after": rec.get("retry_after"),
        })
    if not events:
        return {
            "lane": lane,
            "status": "unknown",
            "consecutive_429": 0,
            "earliest_retry_at": None,
            "last_status": None,
        }
    reduced = reduce_lane_events(events, base_seconds, factor, cap_seconds)
    earliest = reduced["earliest_retry_at"]
    return {
        "lane": lane,
        "status": lane_status(earliest, now),
        "consecutive_429": reduced["consecutive_429"],
        "earliest_retry_at": earliest.isoformat() if earliest is not None else None,
        "last_status": reduced["last_status"],
    }


def all_lane_states(ledger_path, now, base_seconds=DEFAULT_BASE_SECONDS,
                    factor=DEFAULT_FACTOR, cap_seconds=DEFAULT_CAP_SECONDS):
    """返回全部车道状态 dict。"""
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("now 必须为 aware datetime")
    records = load_records(ledger_path)
    lanes = sorted({r.get("lane") for r in records if r.get("lane")})
    result = {}
    for lane in lanes:
        result[lane] = lane_state(ledger_path, lane, now,
                                  base_seconds, factor, cap_seconds)
    return result
