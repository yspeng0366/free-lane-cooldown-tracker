"""CLI 入口。"""

import argparse
import json
import sys
from datetime import datetime

from cooldown_tracker.config import load_config, lane_params
from cooldown_tracker.ledger import (
    DEFAULT_LEDGER_PATH,
    lane_state,
    load_records,
    record_call,
)
from cooldown_tracker.cooldown import next_available_lane


def _parse_iso_arg(value):
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"非法 ISO 8601 时间戳: {value}") from exc
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("时间戳必须带时区 (aware)")
    return dt


def _fail(msg, code=2):
    print(f"错误: {msg}", file=sys.stderr)
    sys.exit(code)


def _load_config_or_fail(path):
    if path is None:
        return None
    try:
        return load_config(path)
    except (OSError, ValueError) as exc:
        _fail(f"无法加载配置 {path}: {exc}")


def _ledger_path(args, config):
    if args.ledger is not None:
        return args.ledger
    if config is not None and config.get("ledger_path"):
        return config["ledger_path"]
    return DEFAULT_LEDGER_PATH


def _cmd_record(args):
    config = _load_config_or_fail(args.config)
    params = lane_params(config, args.lane)
    try:
        rec = record_call(
            _ledger_path(args, config),
            args.lane,
            args.at,
            args.status,
            retry_after=args.retry_after,
            remaining=args.remaining,
            base_seconds=params["base_seconds"],
            factor=params["factor"],
            cap_seconds=params["cap_seconds"],
        )
    except (ValueError, TypeError) as exc:
        _fail(str(exc))
    print(json.dumps(rec, ensure_ascii=False))


def _cmd_status(args):
    config = _load_config_or_fail(args.config)
    ledger = _ledger_path(args, config)
    try:
        if args.lane:
            params = lane_params(config, args.lane)
            data = lane_state(ledger, args.lane, args.now,
                              params["base_seconds"], params["factor"],
                              params["cap_seconds"])
            print(json.dumps({args.lane: data}, ensure_ascii=False))
        else:
            states = {}
            for lane in sorted({r.get("lane") for r in load_records(ledger)
                                if r.get("lane")}):
                params = lane_params(config, lane)
                states[lane] = lane_state(ledger, lane, args.now,
                                          params["base_seconds"],
                                          params["factor"],
                                          params["cap_seconds"])
            print(json.dumps(states, ensure_ascii=False))
    except (ValueError, TypeError) as exc:
        _fail(str(exc))


def _cmd_next(args):
    config = _load_config_or_fail(args.config)
    ledger = _ledger_path(args, config)
    try:
        states = {}
        for lane in sorted({r.get("lane") for r in load_records(ledger)
                            if r.get("lane")}):
            params = lane_params(config, lane)
            states[lane] = lane_state(ledger, lane, args.now,
                                      params["base_seconds"],
                                      params["factor"],
                                      params["cap_seconds"])
        earliest_by_lane = {}
        for lane, st in states.items():
            iso = st.get("earliest_retry_at")
            earliest_by_lane[lane] = (
                None if iso is None else datetime.fromisoformat(iso))
        ordered = next_available_lane(earliest_by_lane, args.now)
    except (ValueError, TypeError) as exc:
        _fail(str(exc))
    for lane in ordered:
        print(lane)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="cooldown_tracker", description="车道冷却台账")
    parser.add_argument("--config", default=None,
                        help="配置文件路径（见 config.example.yaml）")
    sub = parser.add_subparsers(dest="cmd")

    p_rec = sub.add_parser("record")
    p_rec.add_argument("--lane", required=True)
    p_rec.add_argument("--status", type=int, required=True)
    p_rec.add_argument("--at", type=_parse_iso_arg, required=True)
    p_rec.add_argument("--retry-after", default=None)
    p_rec.add_argument("--remaining", default=None)
    p_rec.add_argument("--ledger", default=None)
    p_rec.set_defaults(func=_cmd_record)

    p_status = sub.add_parser("status")
    p_status.add_argument("--lane", default=None)
    p_status.add_argument("--ledger", default=None)
    p_status.add_argument("--now", type=_parse_iso_arg, required=True)
    p_status.set_defaults(func=_cmd_status)

    p_next = sub.add_parser("next")
    p_next.add_argument("--ledger", default=None)
    p_next.add_argument("--now", type=_parse_iso_arg, required=True)
    p_next.set_defaults(func=_cmd_next)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        sys.exit(2)
    args.func(args)


if __name__ == "__main__":
    main()
