import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

import pytest

from cooldown_tracker.config import load_config, lane_params


def write_config(tmp_path, text):
    p = tmp_path / "config.yaml"
    p.write_text(text, encoding="utf-8")
    return str(p)


class TestLoadConfig:
    def test_example_config_loads(self, tmp_path):
        import shutil
        src = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "config.example.yaml"))
        dst = str(tmp_path / "config.example.yaml")
        shutil.copy(src, dst)
        cfg = load_config(dst)
        assert cfg["backoff_base_seconds"] == 60
        assert cfg["backoff_factor"] == 2
        assert cfg["backoff_cap_seconds"] == 3600
        assert cfg["ledger_path"] == "./run-data/cooldown-ledger.jsonl"
        assert set(cfg["lanes"]) == {"lane-a", "lane-b", "lane-c"}
        assert cfg["lanes"]["lane-a"]["backoff_base_seconds"] == 60

    def test_per_lane_override(self, tmp_path):
        path = write_config(tmp_path, (
            "backoff_base_seconds: 60  # 示例\n"
            "lanes:\n"
            "  lane-a:\n"
            "    backoff_base_seconds: 30  # 示例\n"
        ))
        cfg = load_config(path)
        assert lane_params(cfg, "lane-a")["base_seconds"] == 30
        assert lane_params(cfg, "lane-z")["base_seconds"] == 60

    def test_defaults_when_keys_missing(self, tmp_path):
        path = write_config(tmp_path, "ledger_path: ./x.jsonl\n")
        cfg = load_config(path)
        assert cfg["backoff_base_seconds"] == 60
        assert cfg["lanes"] == {}

    def test_unknown_top_key_rejected(self, tmp_path):
        path = write_config(tmp_path, "bogus_key: 1\n")
        with pytest.raises(ValueError):
            load_config(path)

    def test_unknown_lane_key_rejected(self, tmp_path):
        path = write_config(tmp_path, (
            "lanes:\n"
            "  lane-a:\n"
            "    bogus: 1\n"
        ))
        with pytest.raises(ValueError):
            load_config(path)

    def test_bad_number_rejected(self, tmp_path):
        path = write_config(tmp_path, "backoff_base_seconds: 0\n")
        with pytest.raises(ValueError):
            load_config(path)
        path2 = write_config(tmp_path, "backoff_factor: 0\n")
        with pytest.raises(ValueError):
            load_config(path2)

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(OSError):
            load_config(str(tmp_path / "nope.yaml"))
