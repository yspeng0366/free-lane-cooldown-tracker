import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import pytest

from cooldown_tracker.__main__ import main


def run_cli(capsys, *argv):
    main(list(argv))
    return capsys.readouterr().out


class TestCliReadmeFlow:
    def test_record_status_next(self, tmp_path, capsys):
        ledger = str(tmp_path / "ledger.jsonl")
        out = run_cli(capsys, "record", "--lane", "lane-a", "--status", "429",
                      "--at", "2026-01-01T00:00:00+00:00",
                      "--retry-after", "30", "--ledger", ledger)
        rec = json.loads(out)
        assert rec["status"] == 429
        assert rec["earliest_retry_at"] == "2026-01-01T00:00:30+00:00"

        out = run_cli(capsys, "status", "--now", "2026-01-01T00:00:10+00:00",
                      "--ledger", ledger)
        data = json.loads(out)
        assert data["lane-a"]["status"] == "cooling"
        assert data["lane-a"]["consecutive_429"] == 1

        out = run_cli(capsys, "next", "--now", "2026-01-01T00:00:10+00:00",
                      "--ledger", ledger)
        assert out.strip().splitlines() == ["lane-a"]

    def test_success_lane_first_in_next(self, tmp_path, capsys):
        ledger = str(tmp_path / "ledger.jsonl")
        run_cli(capsys, "record", "--lane", "lane-a", "--status", "429",
                "--at", "2026-01-01T00:00:00+00:00",
                "--retry-after", "300", "--ledger", ledger)
        run_cli(capsys, "record", "--lane", "lane-b", "--status", "200",
                "--at", "2026-01-01T00:00:00+00:00", "--ledger", ledger)
        out = run_cli(capsys, "next", "--now", "2026-01-01T00:00:10+00:00",
                      "--ledger", ledger)
        assert out.strip().splitlines() == ["lane-b", "lane-a"]

    def test_naive_timestamp_exits_2(self, tmp_path, capsys):
        ledger = str(tmp_path / "ledger.jsonl")
        with pytest.raises(SystemExit) as exc:
            main(["record", "--lane", "lane-a", "--status", "429",
                  "--at", "2026-01-01T00:00:00",
                  "--ledger", ledger])
        assert exc.value.code == 2

    def test_config_file_drives_backoff(self, tmp_path, capsys):
        cfg = tmp_path / "config.yaml"
        cfg.write_text(
            "backoff_base_seconds: 10  # 示例\n"
            "ledger_path: PLACEHOLDER\n".replace(
                "PLACEHOLDER", str(tmp_path / "cfg-ledger.jsonl")),
            encoding="utf-8")
        out = run_cli(capsys, "--config", str(cfg), "record",
                      "--lane", "lane-a", "--status", "429",
                      "--at", "2026-01-01T00:00:00+00:00")
        rec = json.loads(out)
        # 无头退避基准 10 秒（配置值），而非默认 60 秒
        assert rec["earliest_retry_at"] == "2026-01-01T00:00:10+00:00"

    def test_no_subcommand_exits_2(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main([])
        assert exc.value.code == 2
