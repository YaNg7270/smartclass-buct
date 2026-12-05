"""比赛版单页工作台。录播任务走 CLI，离线示例走本机媒体工具。"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import Event, Thread

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout,
    QHBoxLayout, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QTextBrowser,
    QVBoxLayout, QWidget,
)

from .. import gateway
from ..config import REPO_ROOT, load_config
from ..runtime import bundled_file, is_distribution_build, portable_root
from ..state import log_dir, state_dir
from ..web.jobs import JobManager
from .demo import demo_lectures, run_demo
from .paper import ASSETS, button, icon, label, scroll_page
from .preferences import ModelSetup, Preferences
from .report import export_report


DAYS = "一二三四五六日"
STAGE_PREFIX = "SCLS_STAGE: "
PROGRESS_PREFIX = "SCLS_PROGRESS: "
OUTPUT_FOLDER = "课堂手记资料"


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def panel(role: str = "panel") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName(role)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(10)
    return frame, layout


class CourseButton(QPushButton):
    def __init__(self, lecture: dict, tone: int):
        self.lecture = lecture
        super().__init__(lecture["course"])
        self.setObjectName("course")
        self.setProperty("tone", str(tone))
        self.setCheckable(True)
        self.setMinimumHeight(48)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        description = f'{lecture["course"]} {lecture["start"]}–{lecture["end"]}'
        self.setAccessibleName(description)
        self.setToolTip(description)

    def resizeEvent(self, event):
        metrics = self.fontMetrics()
        width = max(15, self.width() - 14)
        title = self.lecture["course"]
        times = f'{self.lecture["start"]}–{self.lecture["end"]}'
        if metrics.horizontalAdvance(times) > width:
            times = self.lecture["start"]
        if metrics.horizontalAdvance(title) > width and self.width() < 84:
            split = 1
            while split < len(title) and metrics.horizontalAdvance(title[:split + 1]) <= width:
                split += 1
            remainder = metrics.elidedText(title[split:], Qt.TextElideMode.ElideRight, width)
            title = f"{title[:split]}\n{remainder}"
        else:
            title = metrics.elidedText(title, Qt.TextElideMode.ElideRight, width)
        self.setText(f"{title}\n{times}")
        super().resizeEvent(event)


class WeekGrid(QWidget):
    selected = Signal(dict)

    def __init__(self):
        super().__init__()
        self.layout_grid = QGridLayout(self)
        self.layout_grid.setContentsMargins(0, 0, 0, 0)
        self.layout_grid.setSpacing(1)
        for column in range(1, 8):
            self.layout_grid.setColumnStretch(column, 1)
        self.group = QButtonGroup(self)

    def show_week(self, monday: date, lectures: list[dict]):
        while item := self.layout_grid.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()
        self.layout_grid.addWidget(label("", "day"), 0, 0)
        today = date.today()
        for column in range(1, 8):
            day = monday + timedelta(days=column - 1)
            heading = label(f"周{DAYS[column - 1]}\n{day.day}", "today" if day == today else "day")
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.layout_grid.addWidget(heading, 0, column)

        by_slot = {}
        for lecture in lectures:
            day = (date.fromisoformat(lecture["date"]) - monday).days
            if 0 <= day < 7:
                hour = int(lecture["start"][:2])
                by_slot.setdefault((hour // 2 * 2, day + 1), []).append(lecture)

        bands = sorted(set(range(8, 22, 2)) | {hour for hour, _ in by_slot})
        for row, hour in enumerate(bands, 1):
            time = label(f"{hour:02d}:00", "time")
            time.setFixedWidth(49)
            time.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            self.layout_grid.addWidget(time, row, 0)
            for column in range(1, 8):
                cell = QFrame()
                cell.setObjectName("slot")
                cell.setMinimumHeight(58)
                contents = QVBoxLayout(cell)
                contents.setContentsMargins(3, 3, 3, 3)
                contents.setSpacing(3)
                candidates = by_slot.get((hour, column), [])
                for lecture in sorted(candidates, key=lambda entry: entry["start"]):
                    course = CourseButton(lecture, (column - 1) % 3)
                    self.group.addButton(course)
                    course.clicked.connect(lambda checked, entry=lecture: self.selected.emit(entry))
                    contents.addWidget(course)
                contents.addStretch()
                self.layout_grid.addWidget(cell, row, column)


class CompetitionWindow(QMainWindow):
    demo_stage = Signal(str)
    demo_finished = Signal(object, str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.jobs = JobManager(cfg)
        self.week = monday_of(date.today())
        self.week_cache: dict[date, list[dict]] = {}
        self.list_weeks: tuple[date, ...] = ()
        self.mode = ""
        self.verified = False
        self.relogin = False
        self.selection = None
        self.process = ""
        self.result_dir = None
        self.demo_cancel = None
        self.stopping = False
        self.result = {}
        self.reports: dict[str, Path] = {}
        self.latest_log = ""

        self.distribution_build = is_distribution_build()
        self.setWindowTitle("课堂手记 · 分发版" if self.distribution_build else "课堂手记")
        self.setMinimumSize(780, 565)
        self.resize(1220, 790)
        root = QWidget()
        root.setObjectName("competition")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(16, 8, 16, 14)
        main.setSpacing(10)
        main.addLayout(self._header())

        content = QHBoxLayout()
        content.setSpacing(12)
        self.sidebar = self._sidebar()
        content.addWidget(self.sidebar)
        right = QVBoxLayout()
        right.setSpacing(12)
        right.addWidget(self._action())
        right.addWidget(self._calendar(), 1)
        content.addLayout(right, 1)
        main.addLayout(content, 1)

        self.grid.selected.connect(self._select)
        self.demo_stage.connect(self._show_demo_progress)
        self.demo_finished.connect(self._demo_done)
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._poll)
        self._display_week([], "选择「体验示例」或登录校园平台后查看录播。")
        self._update_controls()

    def _header(self):
        header = QHBoxLayout()
        header.setContentsMargins(3, 2, 3, 2)
        header.setSpacing(8)
        mark = label("", "mark")
        mark.setPixmap(icon("book-open", "#ffffff").pixmap(22, 22))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setFixedSize(36, 36)
        header.addWidget(mark)
        header.addWidget(label(self.windowTitle(), "brand"))
        header.addStretch()
        self.connection = label("尚未连接校园", "quiet")
        header.addWidget(self.connection)
        self.model_setup = button("配置模型", self._open_model_setup, role="secondary")
        self.demo = button("体验示例", self._enter_demo, role="secondary")
        self.campus = button("校园登录", self._enter_campus, role="secondary")
        header.addWidget(self.model_setup)
        header.addWidget(self.demo)
        header.addWidget(self.campus)
        return header

    def _sidebar(self):
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        settings, form = panel()
        form.addWidget(label("处理设置", "heading"))
        form.addWidget(label("保存位置", "caption"))
        self.destination = QComboBox()
        self.destination.addItem("桌面", "desktop")
        self.destination.addItem("软件旁", "software")
        self.destination.setAccessibleName("保存位置")
        self.destination.currentIndexChanged.connect(self._describe_output)
        self._describe_output()
        form.addWidget(self.destination)
        form.addWidget(label("录制画面", "caption"))
        self.tracks = QComboBox()
        self.tracks.addItem("课件画面", "vga")
        self.tracks.addItem("教师画面", "video1")
        form.addWidget(self.tracks)
        form.addSpacing(4)
        form.addWidget(label("生成内容", "caption"))
        form.addWidget(label("文字转写 · 始终生成", "quiet"))
        self.slides = QCheckBox("课件提取")
        self.digest = QCheckBox("课堂笔记与作业")
        for checkbox in (self.slides, self.digest):
            checkbox.setChecked(True)
            form.addWidget(checkbox)

        self.advanced = button("高级设置  ▾", self._toggle_advanced, role="flat")
        self.advanced.setCheckable(True)
        form.addWidget(self.advanced)
        self.advanced_fields = QWidget()
        options = QVBoxLayout(self.advanced_fields)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(6)
        options.addWidget(label("保存视频", "caption"))
        self.retention = QComboBox()
        for text, value in (("压缩保存", "compressed"), ("保留原片", "original"), ("仅保存资料", "none")):
            self.retention.addItem(text, value)
        index = self.retention.findData(self.cfg.retention.keep_video)
        self.retention.setCurrentIndex(max(index, 0))
        options.addWidget(self.retention)
        self.preferences = button("模型配置与导入", self._open_preferences, role="secondary")
        options.addWidget(self.preferences)
        self.logs = button("查看运行日志", self._open_log, role="flat")
        options.addWidget(self.logs)
        license_path = bundled_file("licenses") or ASSETS.parents[2] / "portable" / "THIRD-PARTY.md"
        if license_path.exists():
            options.addWidget(button("第三方许可", lambda: self._open_folder(license_path), role="flat"))
        self.advanced_fields.hide()
        form.addWidget(self.advanced_fields)
        column.addWidget(settings)

        results, links = panel()
        links.addWidget(label("处理结果", "heading"))
        self.result_note = label("选一节课，处理完成后在这里查看。", "quiet")
        links.addWidget(self.result_note)
        self.notes = button("查看课堂笔记", lambda: self._open_markdown("notes", "课堂笔记"), role="secondary")
        self.homework = button("查看作业要求", lambda: self._open_markdown("homework", "作业要求"), role="secondary")
        self.directory = button("打开资料文件夹", self._show_directory, "folder-open", "flat")
        for control in (self.notes, self.homework, self.directory):
            links.addWidget(control)
        column.addWidget(results)
        column.addStretch()
        wrapper = scroll_page(side)
        wrapper.setObjectName("sideScroll")
        wrapper.setFixedWidth(222)
        wrapper.setFrameShape(QFrame.Shape.NoFrame)
        return wrapper

    def _action(self):
        card, box = panel()
        horizontal = QHBoxLayout()
        horizontal.setSpacing(8)
        summary = QVBoxLayout()
        summary.setSpacing(3)
        self.kicker = label("等待选课", "quiet")
        self.headline = label("选择一节课", "selectedTitle")
        summary.addWidget(self.kicker)
        summary.addWidget(self.headline)
        horizontal.addLayout(summary, 1)
        self.start = button("开始处理", self._start, "play", "primary")
        self.stop = button("停止", self._stop, role="secondary")
        self.start.setMinimumWidth(112)
        self.stop.setMinimumWidth(60)
        horizontal.addWidget(self.start, alignment=Qt.AlignmentFlag.AlignVCenter)
        horizontal.addWidget(self.stop, alignment=Qt.AlignmentFlag.AlignVCenter)
        box.addLayout(horizontal)
        self.detail = label("从右下方课表点击一节录播。", "quiet")
        status = QHBoxLayout()
        status.addWidget(self.detail, 1)
        self.progress_label = label("", "quiet")
        self.progress_label.setWordWrap(False)
        status.addWidget(self.progress_label)
        box.addLayout(status)
        self.progress = QProgressBar()
        self.progress.setObjectName("processingProgress")
        self.progress.setAccessibleName("任务进度")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        self.progress.setRange(0, 0)
        box.addWidget(self.progress)
        return card

    def _calendar(self):
        card, box = panel()
        header = QHBoxLayout()
        header.setSpacing(6)
        header.addWidget(label("周课表", "heading"))
        header.addStretch()
        self.prev = button("‹", lambda: self._change_week(self.week - timedelta(days=7)), role="weekButton")
        self.prev.setAccessibleName("上一周")
        self.next = button("›", lambda: self._change_week(self.week + timedelta(days=7)), role="weekButton")
        self.next.setAccessibleName("下一周")
        self.current = button("本周", lambda: self._change_week(monday_of(date.today())), role="secondary")
        self.week_caption = label("", "caption")
        self.week_caption.setWordWrap(False)
        for widget in (self.prev, self.week_caption, self.next, self.current):
            header.addWidget(widget)
        box.addLayout(header)
        self.calendar_note = label("", "quiet")
        box.addWidget(self.calendar_note)
        self.grid = WeekGrid()
        scroller = scroll_page(self.grid)
        scroller.setObjectName("calendarScroll")
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        box.addWidget(scroller, 1)
        return card

    def _display_week(self, lectures, message):
        end = self.week + timedelta(days=6)
        self.week_caption.setText(f"{self.week.month}月{self.week.day}日 – {end.month}月{end.day}日")
        self.calendar_note.setText(message)
        self.grid.show_week(self.week, lectures)
        self.selection = None
        self.kicker.setText("等待选课")
        self.headline.setText("选择一节课")
        self._update_controls()

    def _select(self, lecture):
        self.selection = lecture
        day = date.fromisoformat(lecture["date"])
        self.kicker.setText("已选 1 节课")
        self.headline.setText(lecture["course"])
        self.detail.setText(f'周{DAYS[day.weekday()]} {lecture["start"]}–{lecture["end"]}')
        self._update_controls()

    def _toggle_advanced(self, checked):
        self.advanced.setText("高级设置  ▴" if checked else "高级设置  ▾")
        self.advanced_fields.setVisible(checked)

    def _output_directory(self) -> Path:
        if self.destination.currentData() == "software":
            parent = portable_root() or REPO_ROOT
        else:
            location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation)
            if not location:
                raise OSError("未找到桌面目录。")
            parent = Path(location)
        folder = f"{OUTPUT_FOLDER}（分发版）" if self.distribution_build else OUTPUT_FOLDER
        return (parent / folder).resolve()

    def _describe_output(self):
        try:
            target = str(self._output_directory())
        except OSError:
            target = "未找到桌面目录，请选择「软件旁」。"
        self.destination.setToolTip(target)

    def _prepare_output(self) -> Path | None:
        try:
            target = self._output_directory()
            target.mkdir(parents=True, exist_ok=True)
            # 提前确认该位置可写，避免处理结束后才发现结果没有落盘。
            with NamedTemporaryFile(prefix=".scls-", dir=target):
                pass
            return target
        except OSError:
            alternative = "桌面" if self.destination.currentData() == "software" else "软件旁"
            self.detail.setText(f"无法写入所选位置。请改选「{alternative}」后重试。")
            if not self.result:
                self.result_note.setText("请选择可写的保存位置。")
            return None

    def _enter_demo(self):
        if self.mode != "demo":
            self.week = monday_of(date.today())
        self.mode = "demo"
        self._refresh_demo()

    def _refresh_demo(self):
        self._display_week(demo_lectures(self.week), "离线示例 · 合成课表与预置识别内容")
        self.detail.setText("点击一节示例课程，查看完整的处理流程。")

    def _enter_campus(self):
        if self.process:
            return
        if self.mode != "campus":
            self.week = monday_of(date.today())
        self.mode = "campus"
        if self.verified:
            self._list_week(refresh=True)
        else:
            self._display_week([], "在浏览器完成校园验证后，课表会自动载入。")
            self._launch("login", ["--competition-login"], "请在打开的浏览器窗口完成校园登录。")

    def _change_week(self, week):
        if self.process:
            return
        self.week = week
        if self.mode == "demo":
            self._refresh_demo()
        elif self.mode == "campus" and self.verified:
            self._list_week()

    def _list_week(self, *, refresh=False):
        if not refresh and self.week in self.week_cache:
            self._show_cached_week()
            return

        weeks = tuple(self.week + timedelta(days=offset) for offset in (-7, 0, 7))
        self._display_week([], "正在查询本周录播…")
        self._launch("list", ["--from", weeks[0].isoformat(),
                              "--to", (weeks[-1] + timedelta(days=6)).isoformat()], "正在载入周课表…")
        self.list_weeks = weeks if self.process == "list" else ()

    def _cache_weeks(self, weeks: tuple[date, ...], lectures: list[dict]) -> bool:
        by_week: dict[date, list[dict]] = {week: [] for week in weeks}
        for lecture in lectures:
            try:
                week = monday_of(date.fromisoformat(lecture["date"]))
            except (KeyError, TypeError, ValueError):
                return False
            if week in by_week:
                by_week[week].append(lecture)
        self.week_cache.update(by_week)
        return True

    def _show_cached_week(self):
        lectures = self.week_cache[self.week]
        message = f"本周有 {len(lectures)} 节可用录播" if lectures else "本周没有已发布的录播，可以查看其他周。"
        self._display_week(lectures, message)
        self.detail.setText("点击一张课程卡片选中整节录播。" if lectures else "可以切换到相邻周查看其他录播。")

    def _update_controls(self):
        busy = bool(self.process)
        for control in (self.demo, self.campus, self.slides, self.digest, self.model_setup, self.preferences):
            control.setEnabled(not busy)
        self.model_setup.setVisible(self.cfg.jury_service != "active")
        self.destination.setEnabled(not busy)
        live_ready = self.mode == "campus" and self.verified
        self.tracks.setEnabled(not busy and live_ready)
        self.retention.setEnabled(not busy and live_ready)
        self.campus.setText("校园录播" if self.verified else "重新登录" if self.relogin else "校园登录")
        self.campus.setToolTip("刷新当前周和相邻两周的录播" if live_ready else "")
        if self.process == "login":
            status = "等待校园验证"
        elif self.mode == "demo":
            status = "离线示例"
        elif self.verified:
            status = "校园已登录"
        else:
            status = "校园登录已失效" if self.relogin else "尚未连接校园"
        self.connection.setText(status)
        for control in (self.prev, self.next, self.current):
            control.setEnabled(not busy and (self.mode == "demo" or live_ready))
        self.grid.setEnabled(not busy)
        self.start.setEnabled(not busy and self.selection is not None)
        self.stop.setEnabled(busy and not self.stopping)
        self.stop.setText("停止中…" if self.stopping else "停止")
        self.progress.setVisible(busy)
        self.progress_label.setVisible(busy and bool(self.progress_label.text()))
        self.notes.setVisible(bool(self.result.get("notes")))
        self.homework.setVisible(bool(self.result.get("homework")))
        self.directory.setEnabled(bool(self.result.get("directory")))
        self.logs.setEnabled(bool(self.latest_log))

    def _launch(self, verb, args, message):
        try:
            if verb in {"list", "run"}:
                self.result_dir = TemporaryDirectory(prefix="competition-", dir=state_dir(self.cfg))
                args += ["--desktop-result", str(Path(self.result_dir.name) / "result.json")]
            started = self.jobs.start(verb, args)
        except OSError as exc:
            started = {"ok": False, "error": f"无法写入运行目录：{exc}"}
        if not started["ok"]:
            self._read_result()
            self._failure(verb, started["error"])
            return
        self.detail.setText(message)
        self.process = verb
        self._reset_progress()
        self._update_controls()
        self.timer.start()

    def _read_result(self):
        if self.result_dir is None:
            return {}
        workspace = self.result_dir
        self.result_dir = None
        try:
            payload = json.loads((Path(workspace.name) / "result.json").read_text(encoding="utf-8"))
            return payload if isinstance(payload, dict) else {}
        except (OSError, ValueError):
            return {}
        finally:
            workspace.cleanup()

    def _poll(self):
        status = self.jobs.status()
        self.latest_log = status["log_file"]
        if status["running"]:
            if not self.stopping:
                self._show_run_progress(status["log_tail"])
            return
        self.timer.stop()
        verb, self.process = self.process, ""
        weeks, self.list_weeks = self.list_weeks, ()
        payload = self._read_result()
        if self.stopping:
            self.stopping = False
            self.detail.setText("已停止。可以重新发起处理，已有资料仍可打开。")
            if verb == "list":
                self.calendar_note.setText("查询已停止。点击「校园录播」重新载入。")
        elif status["exit_code"] == 2 and verb in {"list", "run"}:
            self.verified = False
            self.relogin = True
            self.week_cache.clear()
            self._display_week([], "校园会话已失效。点击右上方「重新登录」。")
            self.result_note.setText("此前完成的资料仍可查看。" if self.result else "重新登录后再处理本节课程。")
            self.detail.setText("重新登录后即可继续处理。")
        elif status["exit_code"] == 0 and verb == "login":
            self.verified = True
            self.relogin = False
            self.week_cache.clear()
            self._list_week()
        elif status["exit_code"] == 0 and verb == "list":
            lectures = payload.get("lectures")
            if not (weeks and isinstance(lectures, list) and self._cache_weeks(weeks, lectures)):
                self._failure(verb)
            elif self.mode == "campus" and self.week in weeks:
                self._show_cached_week()
        elif status["exit_code"] == 0 and verb == "run" and payload.get("directory"):
            self._finished(payload)
        else:
            self._failure(verb)
        self._update_controls()

    def _reset_progress(self):
        self.progress.setRange(0, 0)
        self.progress_label.clear()

    def _show_run_progress(self, lines):
        if self.process != "run":
            return
        stages = ["查找录播", "下载录播", "转写与课件识别" if self.slides.isChecked() else "转写课堂音频"]
        if self.digest.isChecked():
            stages.append("生成笔记与作业")
        stages.append("整理文件")
        counts = None
        for line in reversed(lines):
            if counts is None and line.startswith(PROGRESS_PREFIX):
                try:
                    event = json.loads(line[len(PROGRESS_PREFIX):])
                    done, total = event["done"], event["total"]
                    if type(done) is int and type(total) is int and 0 <= done <= total and total > 0:
                        counts = (done, total)
                except (ValueError, TypeError, KeyError):
                    pass
            if line.startswith(STAGE_PREFIX):
                phase = line[len(STAGE_PREFIX):]
                if phase in stages:
                    self.detail.setText(phase + "…")
                    self.progress_label.setText(f"第 {stages.index(phase) + 1}/{len(stages)} 步")
                    self.progress_label.show()
                    if phase == stages[2] and counts:
                        done, total = counts
                        self.detail.setText(f"{phase} · 已完成 {done}/{total} 个小节")
                        self.progress.setRange(0, total)
                        self.progress.setValue(done)
                    else:
                        self.progress.setRange(0, 0)
                return

    def _show_demo_progress(self, message):
        if self.process != "demo" or self.stopping:
            return
        self.detail.setText(message)
        step = 1 if "编码" in message else 2
        self.progress_label.setText(f"第 {step}/2 步")
        self.progress_label.show()

    def _failure(self, verb, reason=""):
        if verb == "login":
            self.detail.setText("登录未完成。检查网络，或点击「校园登录」再试一次。")
        elif verb == "list":
            self.calendar_note.setText("课表载入失败，点击「校园录播」重试。")
            self.detail.setText("检查网络后可重试，也可以使用离线示例。")
        else:
            self.detail.setText("处理未完成。请检查网络后重试，也可以使用离线示例。")
            self.result_note.setText("此前完成的资料仍可查看。" if self.result else "本节处理未完成。")
        self.detail.setToolTip(reason)
        if reason:
            QMessageBox.warning(self, "无法开始", reason)

    def _start(self):
        if self.process or self.selection is None:
            return
        self.detail.setToolTip("")
        self.result_note.setText("此前完成的资料仍可查看。" if self.result else "正在准备本节课程…")
        self._update_controls()
        if self.mode == "demo":
            target = self._prepare_output()
            if target is not None:
                self._start_demo(target)
            return

        modalities = ["asr"]
        if self.slides.isChecked():
            modalities.append("vision")
        if self.digest.isChecked():
            modalities.append("digest")
        cfg = self.cfg
        try:
            # 应用长时间打开时，处理前也要重新检查随包服务有效期。
            if cfg.jury_service:
                cfg = load_config(cfg.config_path)
            configured = all(gateway.endpoint(cfg, modality)[0] and gateway.models_for(cfg, modality)
                             for modality in modalities)
        except (OSError, ValueError):
            configured = False
        if not configured:
            if not self.result:
                self.result_note.setText("可使用离线示例。")
            if cfg.jury_service == "expired":
                self.detail.setText("这份评委包的处理服务已到期。请向参赛者获取更新。")
            else:
                self.detail.setText("处理真实录播前，请先配置模型。")
                self._open_model_setup()
            return
        target = self._prepare_output()
        if target is None:
            return
        args = ["--date", self.selection["date"], "--lecture-id", self.selection["id"],
                "--out", str(target),
                "--tracks", self.tracks.currentData(), "--keep-video", self.retention.currentData()]
        if not self.slides.isChecked():
            args.append("--no-slides")
        if not self.digest.isChecked():
            args.append("--no-digest")
        self._launch("run", args, "正在准备本节录播…")

    def _start_demo(self, target):
        self.process = "demo"
        self.demo_cancel = Event()
        self.detail.setText("正在准备离线示例…")
        self._reset_progress()
        self._update_controls()
        lecture, slides, digest = self.selection, self.slides.isChecked(), self.digest.isChecked()
        cfg = replace(self.cfg, paths=replace(self.cfg.paths, runs_root=str(target)))

        def work():
            try:
                payload = run_demo(cfg, lecture, slides=slides, digest=digest,
                                   progress=self.demo_stage.emit, cancelled=self.demo_cancel.is_set)
            except (OSError, RuntimeError, ValueError) as exc:
                self.demo_finished.emit(None, str(exc))
            else:
                self.demo_finished.emit(payload, "")

        Thread(target=work, name="competition-demo", daemon=True).start()

    def _demo_done(self, payload, error):
        self.process = ""
        self.demo_cancel = None
        self.stopping = False
        if payload:
            self._finished(payload)
        elif error:
            self.result_note.setText("此前完成的资料仍可查看。" if self.result else "示例处理失败。")
            self.detail.setText(error)
        else:
            self.result_note.setText("此前完成的资料仍可查看。" if self.result else "示例已停止。")
            self.detail.setText("已停止。可以重新处理这节示例。")
        self._update_controls()

    def _stop(self):
        if self.process == "demo":
            self.demo_cancel.set()
        elif self.process:
            stopped = self.jobs.cancel()
            if not stopped["ok"]:
                self.detail.setText(stopped["error"])
                return
        else:
            return
        self.stopping = True
        self._reset_progress()
        if self.process == "run":
            self.result_note.setText("此前完成的资料仍可查看。" if self.result else "本节处理已停止。")
        self.detail.setText("正在停止…")
        self._update_controls()

    def _finished(self, payload):
        self.result = payload
        self.reports = {}
        for kind, title in (("notes", "课堂笔记"), ("homework", "作业要求")):
            path = payload.get(kind)
            if path and Path(path).is_file():
                try:
                    self.reports[kind] = export_report(Path(path), title)
                except (OSError, ValueError, UnicodeError):
                    continue  # Markdown 原稿仍可从窗口或资料文件夹查看
        if self.reports:
            self.result_note.setText("资料已生成，可打开网页查看")
        else:
            self.result_note.setText("离线示例已生成" if self.mode == "demo" else "本节资料已生成")
        self.detail.setText("处理完成。在左侧打开笔记、作业或资料文件夹。")

    def _open_model_setup(self):
        dialog = ModelSetup(self.cfg, self)
        result = dialog.exec()
        if result == ModelSetup.MANUAL_SETUP:
            self._open_preferences()
        elif result == QDialog.DialogCode.Accepted:
            self.detail.setText("模型配置已保存。")
        self._update_controls()

    def _open_preferences(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("模型配置")
        dialog.resize(690, 650)
        content = Preferences(self.cfg)
        layout = QVBoxLayout(dialog)
        layout.addWidget(scroll_page(content))
        dialog.exec()

    def _open_markdown(self, kind, title):
        report = self.reports.get(kind)
        if report and report.is_file() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(report))):
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.resize(680, 550)
        content = QTextBrowser()
        content.setOpenLinks(False)
        try:
            content.setMarkdown(Path(self.result[kind]).read_text(encoding="utf-8"))
        except (OSError, UnicodeError):
            content.setPlainText("无法打开这个文件，可从资料文件夹检查。")
        layout = QVBoxLayout(dialog)
        layout.addWidget(content)
        dialog.exec()

    def _open_folder(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.information(self, "文件位置", str(path))

    def _show_directory(self):
        self._open_folder(Path(self.result["directory"]))

    def _open_log(self):
        self._open_folder(log_dir(self.cfg) / self.latest_log)

    def closeEvent(self, event):
        if self.process:
            QMessageBox.information(self, "任务还在运行", "请先点击「停止」，或等待任务完成。")
            event.ignore()
        else:
            super().closeEvent(event)

    def resizeEvent(self, event):
        self.sidebar.setFixedWidth(max(167, min(236, self.width() // 5)))
        super().resizeEvent(event)


def run_competition(config_path: str | None = None) -> int:
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("课堂手记")
    app.setWindowIcon(QIcon(str(ASSETS / "icons" / "smartclass.svg")))
    app.setStyle("Fusion")
    app.setStyleSheet((ASSETS / "competition.qss").read_text(encoding="utf-8"))
    window = CompetitionWindow(load_config(config_path))
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(window.width(), screen.width()), min(window.height(), screen.height()))
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(run_competition())
