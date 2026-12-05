"""携带版不受启动目录、开发机浏览器缓存和 PATH 影响。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smartclass import runtime  # noqa: E402
from smartclass import jury  # noqa: E402
from smartclass.config import load_config  # noqa: E402
from smartclass.gateway import endpoint  # noqa: E402
from smartclass import schedule  # noqa: E402


def test_moved_competition_executable_uses_account_data_and_bundled_children(tmp_path, monkeypatch):
    root = tmp_path / "移动 目录"
    root.mkdir()
    exe = root / "改过名字.exe"
    unpacked = tmp_path / "_MEI123"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(unpacked), raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "用户应用数据"))
    monkeypatch.delenv("SCLS_CONFIG", raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "smartclass.toml").write_text("[wrong", encoding="utf-8")
    cfg = load_config()
    data_root = tmp_path / "用户应用数据" / "SmartClass-Competition"
    assert cfg.config_path == str(data_root / "smartclass.toml")
    assert cfg.paths.runs_root == str(data_root / "data")
    assert cfg.site.profile_dir == str(data_root / "data" / "_profile")
    assert Path(cfg.paths.ffprobe) == unpacked / "media" / "ffprobe.exe"
    assert runtime.bundled_file("chromium", "chrome.exe") == unpacked / "chromium" / "chrome.exe"
    assert runtime.cli_command("review", [], cfg) == [
        str(exe), "review", "--config", str(data_root / "smartclass.toml")]


def test_frozen_schedule_uses_durable_exe_and_config(tmp_path, monkeypatch):
    import subprocess
    exe = tmp_path / "携带版 测试.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "临时"), raising=False)
    cfg = load_config(str(tmp_path / "我的 设置.toml"))
    calls = []

    def fake_task(args):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(schedule, "_run_schtasks", fake_task)
    schedule.install(cfg)
    task = calls[0][calls[0].index("/TR") + 1]
    assert task == subprocess.list2cmdline([str(exe), "daily", "--config", cfg.config_path])


def test_distribution_uses_its_own_profile_without_jury_expiry(tmp_path, monkeypatch):
    unpacked = tmp_path / "_MEI123"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(unpacked), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "改过名字.exe"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "用户应用数据"))
    for var in ("SCLS_CONFIG", "SCLS_GATEWAY_URL", "SCLS_GATEWAY_KEY"):
        monkeypatch.delenv(var, raising=False)

    jury_profile = unpacked / "jury" / "model.json"
    jury_profile.parent.mkdir(parents=True)
    url = "https://dashscope.aliyuncs.com/api/v1"
    jury_profile.write_text(json.dumps({"url": url, "key": "mock-jury"}), encoding="utf-8")
    assert load_config().jury_service == "unavailable"

    distribution_profile = unpacked / "distribution" / "model.json"
    distribution_profile.parent.mkdir()
    distribution_profile.write_text(json.dumps({"url": url, "key": "mock-distribution"}), encoding="utf-8")
    cfg = load_config()
    data_root = tmp_path / "用户应用数据" / "SmartClass-Distribution"
    assert cfg.config_path == str(data_root / "smartclass.toml")
    assert cfg.site.profile_dir == str(data_root / "data" / "_profile")
    assert cfg.paths.runs_root == str(data_root / "data")
    assert cfg.jury_service == "active"
    for mode in ("asr", "vision", "digest"):
        assert endpoint(cfg, mode)[1] == "mock-distribution"


def test_jury_profile_is_temporary_and_only_uses_the_approved_gateway(tmp_path, monkeypatch):
    from datetime import datetime, timedelta, timezone

    profile = tmp_path / "model.json"
    monkeypatch.setattr(jury, "bundled_file", lambda *parts: profile)
    monkeypatch.delenv("SCLS_GATEWAY_URL", raising=False)
    monkeypatch.delenv("SCLS_GATEWAY_KEY", raising=False)
    local = tmp_path / "smartclass.toml"
    host = "https://fixture.cn-beijing.maas.aliyuncs.com"
    params = {"url": host + "/api/v1", "key": "mock-jury-token"}

    def write_profile(days):
        expires = datetime.now(timezone.utc) + timedelta(days=days)
        profile.write_text(json.dumps({**params, "expires": expires.isoformat()}), encoding="utf-8")

    write_profile(1)
    cfg = load_config(str(local))
    assert cfg.jury_service == "active"
    assert cfg.asr.model == "qwen-audio-3.1-asr-flash"
    assert cfg.vision.model == cfg.digest.model == "qwen4-max"
    assert endpoint(cfg, "asr") == (
        host + "/api/v1/services/aigc/multimodal-generation/generation", "mock-jury-token")
    for mode in ("vision", "digest"):
        assert endpoint(cfg, mode) == (host + "/compatible-mode/v1/chat/completions", "mock-jury-token")
    assert not local.exists()

    local.write_text('[asr]\ngateway_url = "https://personal.example/v1"\nmodel = "local"\n', encoding="utf-8")
    cfg = load_config(str(local))
    assert cfg.jury_service == "" and endpoint(cfg, "asr")[1] == ""
    local.unlink()
    monkeypatch.setenv("SCLS_GATEWAY_URL", "https://personal.example/v1")
    assert endpoint(load_config(str(local)), "asr")[1] == ""
    monkeypatch.delenv("SCLS_GATEWAY_URL")

    write_profile(-1)
    cfg = load_config(str(local))
    assert cfg.jury_service == "expired" and endpoint(cfg, "asr") == ("", "")
    params["url"] = "https://fixture.cn-beijing.maas.aliyuncs.com.example/api/v1"
    write_profile(1)
    cfg = load_config(str(local))
    assert cfg.jury_service == "unavailable" and endpoint(cfg, "asr") == ("", "")
