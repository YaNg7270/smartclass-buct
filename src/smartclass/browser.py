"""浏览器层：持久化上下文 + 登录状态检测/引导。"""
from __future__ import annotations

import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout

from .config import Config
from .runtime import bundled_file
from .state import Busy

LOGIN_PATH = "/Login.aspx"

# 首页由服务端提供 userInfo，游客的 UserID 为 0；元素缺失或初始 CSS 均不能证明登录。
_ACCOUNT_READY = """() => {
    const id = window.userInfo?.[0]?.UserID;
    if (typeof id === 'number' || (typeof id === 'string' && id.trim())) {
        if (Number(id) > 0) return 'member';
        if (Number(id) === 0) return 'guest';
    }
    const name = document.querySelector('.personal_img #user_name');
    if (name?.getClientRects().length && name.textContent.trim()) return 'member';
    if (document.querySelector('li.login_area')?.getClientRects().length) return 'guest';
    return false;
}"""


class LoginRequired(RuntimeError):
    """校园平台明确要求本人验证。网络异常和页面改版不属于此类。"""


def _log(msg: str) -> None:
    print(f"[browser] {msg}", file=sys.stderr, flush=True)


def _check_profile_available(profile: str) -> None:
    """Windows 上外部读者也会阻止 Chromium 独占 Cookie 库，导致它悄悄以游客身份运行。"""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    open_file.restype = wintypes.HANDLE
    path = Path(profile) / "Default" / "Network" / "Cookies"
    # GENERIC_READ、无共享、OPEN_EXISTING：不创建、不读取、不更改文件。
    handle = open_file(str(path), 0x80000000, 0, None, 3, 0, None)
    if handle == wintypes.HANDLE(-1).value:
        error = ctypes.get_last_error()
        if error in (2, 3):  # 首次使用，文件/目录尚不存在
            return
        if error in (32, 33):  # 共享冲突或锁冲突
            raise Busy("校园浏览器资料正被其他进程占用。请等它释放后重试，无需重新登录。")
        raise OSError(error, f"校园浏览器资料不可用，请检查文件权限：{path}")
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle(handle)


@contextmanager
def browser_session(cfg: Config, headed: bool = False):
    """打开持久化浏览器上下文（复用 profile 里的登录态）。

    yield (context, page)
    """
    from playwright.sync_api import sync_playwright

    _check_profile_available(cfg.site.profile_dir)
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=cfg.site.profile_dir,
            channel="chromium",
            executable_path=bundled_file("chromium", "chrome.exe"),
            headless=not headed,
            args=["--disable-blink-features=AutomationControlled", "--restore-last-session"],
            # 恢复会话 Cookie 时，Playwright 默认传入的 about:blank 会被逐次追加到旧标签。
            ignore_default_args=["about:blank"],
            viewport={"width": 1440, "height": 900},
        )
        try:
            tabs = ctx.pages
            blanks = [tab for tab in tabs
                      if tab.url in ("about:blank", "chrome://newtab/", "chrome://new-tab-page/")]
            site = _origin(cfg.site.base_url)
            page = next((tab for tab in tabs if _origin(tab.url) == site), None)
            if page is None:
                page = (blanks or tabs)[0] if tabs else ctx.new_page()
            # 只清理启动时已经存在的空白页，后续统一认证可能另开窗口。
            for blank in blanks:
                if blank is not page:
                    blank.close()
            if headed:
                page.bring_to_front()
            page.set_default_timeout(30000)
            yield ctx, page
        finally:
            ctx.close()


def _load_storage_state(ctx, cfg: Config) -> bool:
    """仅在个人 profile 未登录时，尝试导入指定文件中本站尚未到期的状态。"""
    path = cfg.site.storage_state
    if not path:
        return False
    p = Path(path)
    if not p.is_file():
        _log(f"storage_state 文件不存在，忽略：{p}")
        return False
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        site = urlsplit(cfg.site.base_url)
        host = site.hostname
        cookies = [c for c in data.get("cookies", [])
                   if (c["domain"] == host or
                       (c["domain"].startswith(".") and
                        (host == c["domain"][1:] or host.endswith(c["domain"]))))
                   and (c.get("expires", -1) == -1 or c["expires"] > time.time())]
        if cookies:
            ctx.add_cookies(cookies)
        items = next((o.get("localStorage", []) for o in data.get("origins", [])
                      if _origin(o["origin"]) == _origin(cfg.site.base_url)), [])
        if items:
            # 空白同源文档：不让站点脚本先发未认证请求，也不在以后的页面反复覆盖新 token。
            pg = ctx.new_page()
            try:
                url = urljoin(cfg.site.base_url, "/__scls_import__")
                pg.route(url, lambda route: route.fulfill(content_type="text/html", body=""))
                pg.goto(url)
                pg.evaluate("a => { for (const i of a) localStorage.setItem(i.name, i.value); }", items)
            finally:
                pg.close()
        return bool(cookies or items)
    except Exception as exc:
        # Playwright 异常正文可能含导入的凭据。
        _log(f"未能导入 storage_state（{type(exc).__name__}），保留原文件。")
        return False


def _origin(url: str) -> tuple:
    p = urlsplit(url)
    return p.scheme, p.hostname, p.port or (443 if p.scheme == "https" else 80)


def is_logged_in(page, cfg: Config) -> bool:
    """只访问正常首页。只有明确识别出游客或登录页才要求手工验证。"""
    response = page.goto(urljoin(cfg.site.base_url, "/Default.aspx"), wait_until="domcontentloaded")
    if not response or response.status >= 400:
        raise RuntimeError(f"校园首页访问失败（HTTP {response.status if response else '无响应'}）。")
    u = urlsplit(page.url)
    if _origin(page.url) != _origin(cfg.site.base_url):
        # 认证跳转需有明确的表单信号；代理、维护页不能触发重新登录通知。
        if (u.scheme == "https" and (u.hostname or "").endswith(".buct.edu.cn")
                and page.locator('input[type="password"]:visible').count()):
            return False
        raise RuntimeError("校园首页跳转到未识别的站点，请检查网络后重试。")
    if u.path.lower() == LOGIN_PATH.lower():
        return False
    try:
        account = page.wait_for_function(_ACCOUNT_READY, timeout=20000)
    except PlaywrightTimeout as exc:
        raise RuntimeError("校园首页未返回身份信息，请检查网络或页面状态后重试。") from exc
    return account.json_value() == "member"


def _confirmed_login_page(page: Page, member_tab: Page, cfg: Config) -> Page | None:
    """用独立首页核实登录，优先保留用户原来的工作页。"""
    check = page.context.new_page()
    working = None
    try:
        if is_logged_in(check, cfg):
            working = next((tab for tab in (page, member_tab) if not tab.is_closed()), check)
        return working
    finally:
        if working is not check:
            check.close()


def ensure_logged_in(page: Page, cfg: Config, headed: bool, interactive: bool = True,
                     *, open_login_page: bool = False) -> Page:
    """确认登录并返回可继续操作的标签页；统一认证有时会关闭最初的页面。"""
    ctx = page.context
    previous_tabs = set(ctx.pages) - {page} if headed and interactive else set()
    if is_logged_in(page, cfg):
        _log("登录态有效")
        return page
    if _load_storage_state(ctx, cfg) and is_logged_in(page, cfg):
        _log("已恢复配置中指定的登录态")
        return page

    if not interactive or not headed:
        raise LoginRequired("校园平台要求验证，请运行 `scls login` 手工登录一次。")

    closed_message = "登录窗口已关闭。请重新运行 `scls login` 完成手工登录。"
    site = _origin(cfg.site.base_url)
    if open_login_page:
        page.bring_to_front()
        already_open = (_origin(page.url) == site
                        and urlsplit(page.url).path.lower() == LOGIN_PATH.lower())
        if not already_open:
            login_url = urljoin(cfg.site.base_url, LOGIN_PATH)
            response = page.goto(login_url, wait_until="domcontentloaded")
            if not response or response.status >= 400:
                status = response.status if response else "无响应"
                raise RuntimeError(f"校园登录页访问失败（HTTP {status}）。")

    _log("请在校园页面手工登录。等待期间不会刷新页面。")
    deadline = time.monotonic() + cfg.site.login_timeout
    while time.monotonic() < deadline:
        tabs = [tab for tab in ctx.pages if tab not in previous_tabs]
        if not tabs:
            raise RuntimeError(closed_message)
        for tab in tabs:
            if _origin(tab.url) != site:
                continue
            try:
                member = tab.evaluate(_ACCOUNT_READY) == "member"
            except PlaywrightError:
                continue  # 登录跳转中，下一次检查新的文档
            if member:
                try:
                    working = _confirmed_login_page(page, tab, cfg)
                except PlaywrightError:
                    if not ctx.pages:
                        raise RuntimeError(closed_message) from None
                    raise
                if working is not None:
                    _log("校园平台已确认登录。")
                    return working
                break
        # 等待整个上下文的关闭事件，给 Playwright 派发弹窗和导航事件的时间。
        try:
            ctx.wait_for_event("close", timeout=1000)
        except PlaywrightTimeout:
            continue
        raise RuntimeError(closed_message)
    raise LoginRequired(f"等待手工登录超时（{cfg.site.login_timeout}s）。")


def cookie_header(ctx) -> str:
    """把上下文 cookie 拼成 Cookie 头，供 requests 下载时带上。"""
    return "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies())
