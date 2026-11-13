"""校园登录态的复用、导入和失效通知。"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smartclass import browser, cli, state  # noqa: E402
from smartclass.config import Config, load_config  # noqa: E402


SITE = "https://class.example.test"


def _home(*accounts, status=200):
    page = Mock(url=SITE + "/Default.aspx")
    page.goto.return_value.status = status
    page.wait_for_function.return_value.json_value.side_effect = accounts
    return page


def _cookie(name, domain, expires=-1):
    return {"name": name, "value": "fixture", "domain": domain, "path": "/", "expires": expires}


def test_windows_cookie_reader_is_busy_not_a_logged_out_account(tmp_path):
    """有程序仅仅读取 Cookie 文件，也可能让 Chromium 启动成空会话。"""
    if sys.platform != "win32":
        pytest.skip("Windows 文件共享语义")
    cfg = Config()
    cfg.site.profile_dir = str(tmp_path)
    path = tmp_path / "Default" / "Network" / "Cookies"
    browser._check_profile_available(cfg.site.profile_dir)  # 第一次打开不用已有 profile
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture")
    with path.open("rb"):
        with pytest.raises(state.Busy, match="占用"):
            with browser.browser_session(cfg):
                pytest.fail("文件占用时不应启动浏览器")
    browser._check_profile_available(cfg.site.profile_dir)
    assert path.read_bytes() == b"fixture"


def test_login_paths_follow_config_when_working_directory_changes(tmp_path, monkeypatch):
    """终端与计划任务可能有不同的工作目录，但应打开同一个 profile 和导入文件。"""
    config_dir = tmp_path / "配置目录"
    config_dir.mkdir()
    config = config_dir / "smartclass.toml"
    config.write_text('[site]\nprofile_dir = "data/_profile"\nstorage_state = "seed.json"\n',
                      encoding="utf-8")

    for cwd in (tmp_path, config_dir):
        monkeypatch.chdir(cwd)
        site = load_config(str(config)).site
        assert Path(site.profile_dir) == config_dir / "data" / "_profile"
        assert Path(site.storage_state) == config_dir / "seed.json"


def test_working_profile_takes_precedence_over_old_seed(tmp_path):
    """即使配置了旧文件，已登录的用户也应保持自己的会话。"""
    cfg = Config()
    cfg.site.base_url = SITE
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"cookies": [_cookie("old", "class.example.test")]}), encoding="utf-8")
    cfg.site.storage_state = str(old)
    page = _home("member")

    browser.ensure_logged_in(page, cfg, headed=False)
    page.context.add_cookies.assert_not_called()
    page.context.new_page.assert_not_called()


def test_guest_recovers_from_valid_site_state_only(tmp_path):
    """一天前的 cookie、兄弟域以及不同端口的 localStorage 都不能覆盖本站状态。"""
    cfg = Config()
    cfg.site.base_url = SITE
    page = _home("guest", "member")
    seed = tmp_path / "seed.json"
    session = _cookie("session", "class.example.test")
    shared = _cookie("school", ".example.test", 4102444800)
    items = [{"name": "platform_token", "value": "test-value"}]
    other_items = [{"name": "unrelated", "value": "test-other"}]
    source = {
        "cookies": [session, shared, _cookie("expired", "class.example.test", 1),
                    _cookie("elsewhere", "other.example.test"), _cookie("lookalike", ".ample.test")],
        "origins": [{"origin": SITE + ":444", "localStorage": other_items},
                    {"origin": "https://other.example.test", "localStorage": other_items},
                    {"origin": SITE, "localStorage": items}],
    }
    original = json.dumps(source).encode("utf-8")
    seed.write_bytes(original)
    cfg.site.storage_state = str(seed)

    browser.ensure_logged_in(page, cfg, headed=False)
    page.context.add_cookies.assert_called_once_with([session, shared])
    imported = page.context.new_page.return_value
    assert imported.evaluate.call_args.args[1] == items
    assert imported.goto.call_args.args[0].startswith(SITE + "/")
    assert page.goto.call_count == 2
    assert seed.read_bytes() == original


def test_guest_after_import_needs_manual_login_without_waiting(tmp_path):
    """有可导入的 cookie 也可能已被服务端撤销，无头任务应及时退出。"""
    cfg = Config()
    cfg.site.base_url = SITE
    seed = tmp_path / "revoked.json"
    seed.write_text(json.dumps({"cookies": [_cookie("revoked", "class.example.test")]}),
                    encoding="utf-8")
    cfg.site.storage_state = str(seed)
    page = _home("guest", "guest")

    with pytest.raises(browser.LoginRequired, match="scls login"):
        browser.ensure_logged_in(page, cfg, headed=False)
    page.wait_for_timeout.assert_not_called()


def test_unknown_identity_and_unavailable_site_do_not_prompt_for_login():
    cfg = Config()
    cfg.site.base_url = SITE
    incomplete = _home()
    incomplete.wait_for_function.side_effect = browser.PlaywrightTimeout("身份信息缺失")
    for page in (incomplete, _home(status=503)):
        with pytest.raises(RuntimeError) as caught:
            browser.ensure_logged_in(page, cfg, headed=False)
        assert not isinstance(caught.value, browser.LoginRequired)
        page.context.add_cookies.assert_not_called()


def test_daily_marks_only_a_confirmed_login_failure(tmp_path, monkeypatch):
    """含有「登录」两字的普通网络异常也不应让定时任务误报需要重新认证。"""
    cfg = Config()
    cfg.paths.runs_root = str(tmp_path)
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    notice = Mock()
    monkeypatch.setattr(state, "_notify", notice)
    monkeypatch.setattr(cli, "_run_pipeline", Mock(side_effect=[
        RuntimeError("访问校园登录页时网络中断"), browser.LoginRequired("校园平台要求验证")]))

    assert cli.main(["daily"]) == 1
    assert not state.login_needed(cfg)
    notice.assert_not_called()
    assert cli.main(["daily"]) == 2
    assert state.login_needed(cfg)
    notice.assert_called_once()
