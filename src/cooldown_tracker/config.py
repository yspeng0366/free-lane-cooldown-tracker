"""配置加载：只读本项目 config.example.yaml 的扁平子集（标准库，无依赖）。

支持的形状：
    backoff_base_seconds: 60        # 示例
    backoff_factor: 2               # 示例
    backoff_cap_seconds: 3600       # 示例
    default_cooldown_seconds: 60    # 示例
    ledger_path: ./run-data/cooldown-ledger.jsonl  # 示例路径
    lanes:
      lane-a:
        backoff_base_seconds: 60    # 示例
        ...
顶层键与车道内键只接受上面列出的名字，未知键一律抛 ValueError；
数字必须为正整数（factor 允许为 1）。未写出的参数用模块默认值。
"""

from cooldown_tracker.cooldown import (
    DEFAULT_BASE_SECONDS,
    DEFAULT_CAP_SECONDS,
    DEFAULT_FACTOR,
)

TOP_LEVEL_KEYS = {
    "backoff_base_seconds",
    "backoff_factor",
    "backoff_cap_seconds",
    "default_cooldown_seconds",
    "ledger_path",
}
LANE_KEYS = {
    "backoff_base_seconds",
    "backoff_factor",
    "backoff_cap_seconds",
    "default_cooldown_seconds",
}

DEFAULTS = {
    "backoff_base_seconds": DEFAULT_BASE_SECONDS,
    "backoff_factor": DEFAULT_FACTOR,
    "backoff_cap_seconds": DEFAULT_CAP_SECONDS,
    "default_cooldown_seconds": DEFAULT_BASE_SECONDS,
}


def _strip_comment(line):
    # 行内 # 后为注释（本配置的值里不含 #，可直接截断）
    if "#" in line:
        line = line[:line.index("#")]
    return line.rstrip()


def _parse_int(value, key):
    try:
        num = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"配置 {key} 必须为整数，得到 {value!r}") from exc
    if key == "backoff_factor":
        if num < 1:
            raise ValueError("配置 backoff_factor 必须 >= 1")
    elif num <= 0:
        raise ValueError(f"配置 {key} 必须 > 0")
    return num


def load_config(path):
    """读配置文件，返回 dict。

    返回键：lanes（{车道名: {参数名: int}}）、ledger_path（str 或 None）、
    以及四个顶层退避参数（未写出时为默认值）。
    """
    with open(path, "r", encoding="utf-8") as f:
        raw_lines = f.read().splitlines()

    config = dict(DEFAULTS)
    config["ledger_path"] = None
    config["lanes"] = {}
    current_lane = None

    for raw in raw_lines:
        line = _strip_comment(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()
        if ":" not in stripped:
            raise ValueError(f"配置行无法解析：{raw!r}")
        key, _, value = stripped.partition(":")
        key = key.strip()
        value = value.strip().strip('"').strip("'")

        if indent == 0:
            current_lane = None
            if key == "lanes":
                if value:
                    raise ValueError("lanes 行不应带值")
                continue
            if key not in TOP_LEVEL_KEYS:
                raise ValueError(f"未知配置键：{key!r}")
            if key == "ledger_path":
                if not value:
                    raise ValueError("ledger_path 不能为空")
                config["ledger_path"] = value
            else:
                config[key] = _parse_int(value, key)
        elif indent == 2:
            if not key:
                raise ValueError(f"配置行无法解析：{raw!r}")
            current_lane = key
            if value:
                raise ValueError(f"车道 {key!r} 行不应带值")
            if key in config["lanes"]:
                raise ValueError(f"车道重复：{key!r}")
            config["lanes"][key] = dict(DEFAULTS)
        elif indent == 4:
            if current_lane is None:
                raise ValueError(f"配置行缺少所属车道：{raw!r}")
            if key not in LANE_KEYS:
                raise ValueError(f"未知车道配置键：{key!r}")
            config["lanes"][current_lane][key] = _parse_int(value, key)
        else:
            raise ValueError(f"配置行缩进异常：{raw!r}")

    return config


def lane_params(config, lane):
    """取某车道的退避参数；配置里没有该车道时用顶层默认值。

    返回键固定为 base_seconds / factor / cap_seconds。
    """
    params = {
        "base_seconds": DEFAULT_BASE_SECONDS,
        "factor": DEFAULT_FACTOR,
        "cap_seconds": DEFAULT_CAP_SECONDS,
    }
    if config is None:
        return params
    params = {
        "base_seconds": config.get("backoff_base_seconds", params["base_seconds"]),
        "factor": config.get("backoff_factor", params["factor"]),
        "cap_seconds": config.get("backoff_cap_seconds", params["cap_seconds"]),
    }
    lane_cfg = (config.get("lanes") or {}).get(lane)
    if lane_cfg:
        params = {
            "base_seconds": lane_cfg.get("backoff_base_seconds", params["base_seconds"]),
            "factor": lane_cfg.get("backoff_factor", params["factor"]),
            "cap_seconds": lane_cfg.get("backoff_cap_seconds", params["cap_seconds"]),
        }
    return params
