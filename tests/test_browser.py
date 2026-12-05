"""校园登录态的复用、导入和失效通知。"""
from __future__ import annotations

import json
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smartclass import browser, cli, state  # noqa: E402
from smartclass.config import Config, load_config  # noqa: E402
from smartclass.discover import Session  # noqa: E402


SITE = "https://class.example.test"


def _home(*accounts, status=200):
    page = Mock(url=SITE + "/Default.aspx")
    page.goto.return_value.status = status
    page.wait_for_function.return_value.json_value.side_effect = accounts
    return page


def _cookie(name, domain, expires=-1):
    return {"name": name, "value": "fixture", "domain": domain, "path": "/", "expires": expires}


def _stub_launcher(monkeypatch, ctx):
    pw = Mock()
    launch = pw.chromium.launch_persistent_context
    launch.return_value = ctx
    monkeypatch.setattr("playwright.sync_api.sync_playwright", lambda: nullcontext(pw))
    return launch


def test_startup_focuses_campus_page_and_closes_only_restored_blanks(tmp_path, monkeypatch):
    """旧会话可能恢复十几个空白标签；登录后才新开的认证弹窗应保留。"""
    cfg = Config()
    cfg.site.profile_dir = str(tmp_path)
    cfg.site.base_url = SITE
    blanks = [Mock(url="about:blank") for _ in range(12)]
    campus = _home()
    other = Mock(url="https://other.example.test/")
    popup = Mock(url="about:blank")
    ctx = Mock()
    ctx.pages = [*blanks[:2], campus, other, *blanks[2:]]
    launch = _stub_launcher(monkeypatch, ctx)

    with browser.browser_session(cfg, headed=True) as (_, page):
        assert page is campus
        page.bring_to_front.assert_called_once_with()
        for blank in blanks:
            blank.close.assert_called_once_with()
        ctx.pages.append(popup)

    options = launch.call_args.kwargs
    assert options["user_data_dir"] == str(tmp_path)
    assert "--restore-last-session" in options["args"]
    assert options["ignore_default_args"] == ["about:blank"]
    ctx.new_page.assert_not_called()
    for tab in (campus, other, popup):
        tab.close.assert_not_called()


def test_startup_reuses_one_blank_and_creates_a_page_only_if_empty(tmp_path, monkeypatch):
    cfg = Config()
    cfg.site.profile_dir = str(tmp_path)
    ctx = Mock()
    first = Mock(url="chrome://newtab/")
    extra = Mock(url="chrome://new-tab-page/")
    ctx.pages = [first, extra]
    _stub_launcher(monkeypatch, ctx)

    with browser.browser_session(cfg) as (_, page):
        assert page is first
    first.close.assert_not_called()
    first.bring_to_front.assert_not_called()
    extra.close.assert_called_once_with()
    ctx.new_page.assert_not_called()

    ctx.pages = []
    with browser.browser_session(cfg) as (_, page):
        assert page is ctx.new_page.return_value
    ctx.new_page.assert_called_once_with()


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


def test_headed_list_continues_in_authenticated_popup_after_original_closes(monkeypatch):
    """认证替换原标签页后，后续查课要使用仍打开的页面。"""
    cfg = Config()
    cfg.site.base_url = SITE
    page = _home("guest")
    page.evaluate.return_value = "guest"
    old = _home()
    popup = _home()
    popup.evaluate.return_value = "member"
    popup.is_closed.return_value = False
    ctx = page.context
    ctx.pages = [page, old]
    check = _home("member")
    ctx.new_page.return_value = check

    def replace_tab(event, timeout):
        assert event == "close"
        page.is_closed.return_value = True
        ctx.pages = [old, popup]
        raise browser.PlaywrightTimeout("窗口仍打开")

    ctx.wait_for_event.side_effect = replace_tab
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    monkeypatch.setattr(cli, "browser_session", lambda cfg, headed: nullcontext((ctx, page)))
    session = Session("fixture", course="测试课", date="2026-11-18", start="08:00", end="08:45")
    discover = Mock(return_value=[session])
    monkeypatch.setattr(cli, "discover", discover)

    assert cli.main(["list", "--headed", "--date", session.date]) == 0
    assert discover.call_args.args[1] is popup
    old.evaluate.assert_not_called()
    popup.goto.assert_not_called()
    page.goto.assert_called_once()
    ctx.new_page.assert_called_once_with()
    check.goto.assert_called_once()
    check.close.assert_called_once_with()


def test_competition_login_opens_campus_login_then_verifies_manual_completion(monkeypatch):
    """首页探测到游客后，竞赛按钮直接打开登录页，也接受用户在新标签完成认证。"""
    cfg = Config()
    base_url = cfg.site.base_url
    page = _home("guest")
    page.url = base_url + "/Default.aspx"
    page.evaluate.return_value = "guest"
    old = _home()
    popup = _home()
    popup.url = base_url + "/Default.aspx"
    popup.evaluate.return_value = "member"
    popup.is_closed.return_value = False
    verification = _home("member")
    verification.url = popup.url
    ctx = page.context
    ctx.pages = [page, old]
    ctx.new_page.return_value = verification

    def visit(url, wait_until):
        page.url = url
        return Mock(status=200)

    def finish_login(event, timeout):
        assert page.url == "https://buct.smartclass.cn/Login.aspx"
        page.bring_to_front.assert_called_once_with()
        page.is_closed.return_value = True
        ctx.pages = [old, popup]
        raise browser.PlaywrightTimeout("用户刚刚完成操作")

    page.goto.side_effect = visit
    ctx.wait_for_event.side_effect = finish_login
    clear_login_needed = Mock()
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    monkeypatch.setattr(cli, "browser_session", lambda cfg, headed: nullcontext((ctx, page)))
    monkeypatch.setattr(cli, "clear_login_needed", clear_login_needed)

    assert cli.main(["login", "--competition-login"]) == 0
    assert [call.args[0] for call in page.goto.call_args_list] == [
        base_url + "/Default.aspx", base_url + "/Login.aspx",
    ]
    old.evaluate.assert_not_called()
    verification.goto.assert_called_once_with(base_url + "/Default.aspx",
                                               wait_until="domcontentloaded")
    verification.close.assert_called_once_with()
    clear_login_needed.assert_called_once_with(cfg)


def test_competition_login_keeps_authenticated_profile():
    cfg = Config()
    cfg.site.base_url = SITE
    page = _home("member")
    page.context.pages = [page]

    assert browser.ensure_logged_in(page, cfg, headed=True, open_login_page=True) is page
    page.goto.assert_called_once_with(SITE + "/Default.aspx", wait_until="domcontentloaded")
    page.context.wait_for_event.assert_not_called()


def test_competition_login_reports_login_page_network_error():
    cfg = Config()
    cfg.site.base_url = SITE
    page = _home("guest")
    page.goto.side_effect = [Mock(status=200), Mock(status=503)]
    page.context.pages = [page]

    with pytest.raises(RuntimeError, match="校园登录页访问失败.*503") as caught:
        browser.ensure_logged_in(page, cfg, headed=True, open_login_page=True)

    assert not isinstance(caught.value, browser.LoginRequired)
    page.goto.assert_called_with(SITE + "/Login.aspx", wait_until="domcontentloaded")
    page.context.wait_for_event.assert_not_called()


def test_closing_login_window_exits_with_actionable_message():
    cfg = Config()
    cfg.site.base_url = SITE
    page = _home("guest")
    page.evaluate.return_value = "guest"
    ctx = page.context
    ctx.pages = [page]
    ctx.wait_for_event.return_value = None  # 浏览器上下文已发出 close

    with pytest.raises(RuntimeError, match="登录窗口已关闭.*scls login") as caught:
        browser.ensure_logged_in(page, cfg, headed=True)
    assert not isinstance(caught.value, browser.LoginRequired)
    page.goto.assert_called_once_with(SITE + "/Default.aspx", wait_until="domcontentloaded")
    ctx.new_page.assert_not_called()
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


def _desktop_campus(tmp_path, monkeypatch) -> None:
    cfg = Config()
    cfg.paths.runs_root = str(tmp_path / "课程资料")
    monkeypatch.setattr(cli, "load_config", lambda path: cfg)
    monkeypatch.setattr(cli, "browser_session", lambda cfg, headed: nullcontext((object(), object())))
    monkeypatch.setattr(cli, "ensure_logged_in", lambda page, cfg, **options: page)


def test_desktop_run_processes_only_the_selected_lecture(tmp_path, monkeypatch, capsys):
    """同课名同日可有两节整课，必须处理所点整课的全部小节。"""
    _desktop_campus(tmp_path, monkeypatch)
    date = "2026-11-18"
    course = "模拟课程"
    sessions = [
        Session("morning", date=date, course=course, start="08:00", end="08:45"),
        Session("afternoon-b", date=date, course=course, start="14:00", end="14:45"),
        Session("afternoon-a", date=date, course=course, start="14:55", end="15:40"),
    ]
    discover = Mock(side_effect=[sessions, sessions[::-1], sessions, sessions])
    monkeypatch.setattr(cli, "discover", discover)

    def prepare(cfg, args, ctx, page, lecture, folder, course_name):
        videos = {}
        for session in lecture.parts:
            video = folder.part(session.slot).ensure().videos / "sample.mp4"
            video.write_bytes(b"synthetic fixture")
            videos[session.slot] = video
        return videos

    prepare_lecture = Mock(side_effect=prepare)
    monkeypatch.setattr(cli, "_prepare_lecture", prepare_lecture)
    monkeypatch.setattr(cli.audio_mod, "extract_audio", lambda cfg, video, mp3, bitrate: mp3)
    monkeypatch.setattr(cli.asr_mod, "transcribe", lambda cfg, folder, *a, **kw:
                        folder.full_transcript.write_text("[00:10] 测试转写", encoding="utf-8"))
    monkeypatch.setattr(cli.vision_mod, "scan", lambda cfg, folder, *a, **kw:
                        folder.slides_path.write_text("测试课件", encoding="utf-8"))
    monkeypatch.setattr(cli.digest_mod, "build_notes", lambda cfg, folder, *a, **kw:
                        folder.notes_path.write_text("测试笔记", encoding="utf-8"))
    monkeypatch.setattr(cli.digest_mod, "build_homework", lambda cfg, folder, *a, **kw:
                        folder.homework_path.write_text("测试作业", encoding="utf-8"))

    listing = tmp_path / "本周.json"
    assert cli.main(["list", "--from", "2026-11-16", "--to", "2026-11-22",
                     "--desktop-result", str(listing)]) == 0
    lectures = json.loads(listing.read_text(encoding="utf-8"))["lectures"]
    assert len(lectures) == 2
    assert lectures[0]["id"] != lectures[1]["id"]
    assert lectures[1] == {"id": lectures[1]["id"], "course": course, "date": date,
                           "start": "14:00", "end": "15:40"}
    assert not capsys.readouterr().out

    run_result = tmp_path / "成果.json"
    run = ["run", "--date", date, "--keep-video", "original", "--desktop-result", str(run_result)]
    try:
        assert cli.main(run + ["--lecture-id", lectures[1]["id"]]) == 0
        payload = json.loads(run_result.read_text(encoding="utf-8"))
        assert Path(payload["directory"]) == tmp_path / "课程资料" / course / date
        assert Path(payload["notes"]).read_text(encoding="utf-8") == "测试笔记"
        assert Path(payload["homework"]).read_text(encoding="utf-8") == "测试作业"
        output = capsys.readouterr().out.splitlines()
        stages = [line for line in output if line.startswith("SCLS_STAGE: ")]
        assert stages == [f"SCLS_STAGE: {name}" for name in (
            "查找录播", "下载录播", "转写与课件识别", "生成笔记与作业", "整理文件")]
        progress = [json.loads(line.removeprefix("SCLS_PROGRESS: "))
                    for line in output if line.startswith("SCLS_PROGRESS: ")]
        assert progress == [{"done": done, "total": 2} for done in range(3)]
        prepare_lecture.assert_called_once()
        assert [part.new_id for part in prepare_lecture.call_args.args[4].parts] == [
            "afternoon-b", "afternoon-a"]
        run_result.unlink()

        assert cli.main(run + ["--lecture-id", "课表已变更"]) == 1
        assert not run_result.exists()
        prepare_lecture.assert_called_once()
        assert "刷新课表" in capsys.readouterr().err

        assert cli.main(run + ["--lecture-id", lectures[0]["id"], "--no-slides", "--no-digest"]) == 0
        assert json.loads(run_result.read_text(encoding="utf-8")) == {
            "directory": payload["directory"], "notes": None, "homework": None,
        }
        output = capsys.readouterr().out.splitlines()
        stages = [line for line in output if line.startswith("SCLS_STAGE: ")]
        assert stages == [f"SCLS_STAGE: {name}" for name in (
            "查找录播", "下载录播", "转写课堂音频", "整理文件")]
        progress = [json.loads(line.removeprefix("SCLS_PROGRESS: "))
                    for line in output if line.startswith("SCLS_PROGRESS: ")]
        assert progress == [{"done": 0, "total": 1}, {"done": 1, "total": 1}]
    finally:
        cli.scheduler.shutdown()


def test_desktop_progress_requires_ocr_completion(tmp_path, monkeypatch, capsys):
    """只有转写和课件识别都返回成功后才计入已完成小节。"""
    cfg = Config()
    cfg.paths.runs_root = str(tmp_path)
    session = Session("fixture", date="2026-11-18", course="模拟课程", start="08:00", end="08:45")
    lecture = cli.group_sessions([session])[0]
    folder = cli.lecture_dir_for(cfg, lecture.course, lecture.date, lecture.span).ensure()
    video = tmp_path / "sample.mp4"
    video.write_bytes(b"synthetic fixture")
    monkeypatch.setattr(cli.audio_mod, "extract_audio", Mock())
    transcribe = Mock()
    monkeypatch.setattr(cli.asr_mod, "transcribe", transcribe)
    monkeypatch.setattr(cli.vision_mod, "scan", Mock(side_effect=RuntimeError("模拟 OCR 失败")))
    args = cli.build_parser().parse_args([
        "run", "--keep-video", "original", "--desktop-result", str(tmp_path / "结果.json"),
    ])

    with pytest.raises(RuntimeError, match="模拟 OCR 失败"):
        cli._process_lecture(cfg, lecture, folder, {session.slot: video}, args)
    transcribe.assert_called_once()
    assert capsys.readouterr().out.splitlines() == [
        "SCLS_STAGE: 转写与课件识别", 'SCLS_PROGRESS: {"done": 0, "total": 1}',
    ]


def test_desktop_empty_week_is_a_successful_listing(tmp_path, monkeypatch):
    _desktop_campus(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "discover", lambda cfg, page, **kw: [])
    output = tmp_path / "空课表.json"
    output.write_text("此前结果", encoding="utf-8")
    assert cli.main(["list", "--desktop-result", str(output)]) == 0
    assert json.loads(output.read_text(encoding="utf-8")) == {"lectures": []}
    assert set(tmp_path.iterdir()) == {output}
    assert cli.main(["list"]) == 1


def test_desktop_login_required_has_a_distinct_exit_status(tmp_path, monkeypatch):
    _desktop_campus(tmp_path, monkeypatch)
    ensure = Mock(side_effect=[browser.LoginRequired("校园平台要求验证"),
                              RuntimeError("访问登录页时网络中断"),
                              browser.LoginRequired("校园平台要求验证"),
                              browser.LoginRequired("校园平台要求验证")])
    monkeypatch.setattr(cli, "ensure_logged_in", ensure)
    output = tmp_path / "result.json"
    args = ["--desktop-result", str(output)]
    try:
        assert cli.main(["list", *args]) == 2
        assert cli.main(["list", *args]) == 1
        assert cli.main(["run", "--date", "2026-11-18", "--lecture-id", "previous", *args]) == 2
        assert cli.main(["list"]) == 1
        assert not output.exists()
    finally:
        cli.scheduler.shutdown()
