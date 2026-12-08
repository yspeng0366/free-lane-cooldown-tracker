# free-lane-cooldown-tracker

纯本地、无网络调用的免费模型车道冷却台账。

免费模型车道常因 HTTP 429 限流被打回，各车道冷却时间各不相同（有的回 `Retry-After` 秒数、有的只给日期重置窗口、有的什么都不给）。本项目是一个纯本地、无网络调用的冷却台账：输入每次调用结果（车道名、时间戳、HTTP 状态、Retry-After 头、剩余额度头——全部由调用方传入，不主动发请求），输出每车道冷却状态（可用 `available` / 冷却中 `cooling` / 未知 `unknown`）、最早可重试时间戳、以及“下一个可用车道”推荐（按最早可重试时间排序）。

本项目**不发任何请求、不做探测、不做调度**，只做调用结果的冷却台账与重试时间计算。

## 与已发布项目的区别

- **quota-burn-scheduler**：烧量排程，主动规划何时烧掉额度。
- **zero-burn-quota-alert**：额度到期前、使用量仍为零时提醒。
- **model-lane-health-probe**：主动 pong 探测车道健康。
- **本项目（free-lane-cooldown-tracker）**：不发请求、不探测、不调度，只做冷却台账与重试时间计算。所有输入由调用方传入，本项目不产生任何出站连接。

## 安装

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
```

只需要运行 CLI、不跑测试时，`pip install -e .` 即可；测试依赖 pytest，只在 `dev` 可选依赖里。

或者不装包，直接：

```bash
export PYTHONPATH=src
```

## 用法示例

记录一条 429（示例车道名 lane-a，示例时间戳，示例 Retry-After 头）：

```bash
python -m cooldown_tracker record \
  --lane lane-a \
  --status 429 \
  --at 2026-01-01T00:00:00+00:00 \
  --retry-after 30 \
  --ledger ./run-data/cooldown-ledger.jsonl
```

查询状态：

```bash
python -m cooldown_tracker status \
  --now 2026-01-01T00:00:10+00:00 \
  --ledger ./run-data/cooldown-ledger.jsonl
```

输出（示例）：

```json
{
  "lane-a": {
    "lane": "lane-a",
    "status": "cooling",
    "consecutive_429": 1,
    "earliest_retry_at": "2026-01-01T00:00:30+00:00",
    "last_status": 429
  }
}
```

查询下一个可用车道（输出全部车道按最早可重试时间排序的列表，已可用的在前、仍在冷却的居中、状态未知的在后）：

```bash
python -m cooldown_tracker next \
  --now 2026-01-01T00:00:10+00:00 \
  --ledger ./run-data/cooldown-ledger.jsonl
```

输出（示例，只有一条车道时）：

```
lane-a
```

台账默认写到 `./run-data/cooldown-ledger.jsonl`（该目录已被 `.gitignore` 忽略，不会随仓库提交）；`--ledger` 可指定其他路径。

## 配置说明

`config.example.yaml` 中的参数含义（所有数字均为**示例**），用 `--config` 接入：

```bash
python -m cooldown_tracker --config config.example.yaml record \
  --lane lane-a --status 429 --at 2026-01-01T00:00:00+00:00
```

- `backoff_base_seconds: 60`：无 `Retry-After` 头时的指数退避基准秒数（示例）。
- `backoff_factor: 2`：指数退避倍率（示例）。
- `backoff_cap_seconds: 3600`：单次退避上限秒数（示例）。
- `default_cooldown_seconds: 60`：默认冷却秒数（示例）。
- `ledger_path: ./run-data/cooldown-ledger.jsonl`：台账 JSONL 文件路径（示例路径）。
- `lanes:`：按车道覆盖上述退避参数；没有列出的车道用顶层默认值。

示例车道名 `lane-a`、`lane-b`、`lane-c` 均为示例，不代表任何真实车道。

## 测试

```bash
python -m pytest tests -q
```

## 许可证

MIT。详见 `LICENSE`。

联系方式示例：contact@example.com（示例邮箱，非真实）。
