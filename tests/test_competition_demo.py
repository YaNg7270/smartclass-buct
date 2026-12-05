"""原生离线示例不会访问课程账号或模型服务。"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smartclass.config import Config  # noqa: E402
from smartclass.desktop import demo  # noqa: E402


def test_demo_export_contains_prepared_material_for_the_selected_lesson(tmp_path, monkeypatch):
    cfg = Config()
    cfg.paths.runs_root = str(tmp_path)
    week = demo.demo_lectures(date(2026, 11, 30))
    assert [lecture["date"] for lecture in week] == ["2026-12-01", "2026-12-02", "2026-12-03"]
    assert week == demo.demo_lectures(date(2026, 11, 30))
    assert week[0]["id"] != demo.demo_lectures(date(2026, 12, 7))[0]["id"]

    def encode(cfg, source, dest, cancelled):
        assert source.stat().st_size > 0 and not cancelled()
        dest.write_bytes(b"sample media")
        return True

    monkeypatch.setattr(demo, "_encode", encode)
    updates = []
    result = demo.run_demo(cfg, week[1], slides=True, digest=True, progress=updates.append,
                           cancelled=lambda: False)
    folder = Path(result["directory"])
    assert folder.is_relative_to(tmp_path / "_demo")
    assert (folder / "演示短片.mp4").read_bytes() == b"sample media"
    assert "恒速过滤" in (folder / "transcript.txt").read_text(encoding="utf-8")
    assert "未调用识别或总结服务" in Path(result["notes"]).read_text(encoding="utf-8")
    assert "压差随时间" in Path(result["homework"]).read_text(encoding="utf-8")
    assert (folder / "slides.txt").is_file()
    assert updates == ["正在本地编码示例短片", "正在导出预置课堂资料"]

    repeated = demo.run_demo(cfg, week[1], slides=False, digest=False, progress=updates.append,
                             cancelled=lambda: False)
    assert repeated["directory"] != result["directory"]
    assert repeated["notes"] is None and repeated["homework"] is None
    assert not (Path(repeated["directory"]) / "slides.txt").exists()
    assert Path(result["notes"]).is_file()


def test_cancelled_demo_removes_unpublished_output(tmp_path, monkeypatch):
    cfg = Config()
    cfg.paths.runs_root = str(tmp_path)
    lecture = demo.demo_lectures(date(2026, 11, 30))[0]
    stopping = False

    def encode(cfg, source, dest, cancelled):
        nonlocal stopping
        dest.write_bytes(b"unfinished media")
        stopping = True
        return True

    monkeypatch.setattr(demo, "_encode", encode)
    result = demo.run_demo(cfg, lecture, slides=True, digest=True, progress=lambda text: None,
                           cancelled=lambda: stopping)
    assert result is None
    assert not list((tmp_path / "_demo").iterdir())


def test_demo_cancels_local_encoder(monkeypatch):
    class Encoder:
        killed = False
        drained = False

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            pass

        def poll(self):
            return None

        def kill(self):
            self.killed = True

        def communicate(self):
            self.drained = True
            return b"", b""

    encoder = Encoder()
    monkeypatch.setattr(demo.subprocess, "Popen", lambda *args, **kwargs: encoder)
    assert not demo._encode(Config(), Path("slide.png"), Path("video.mp4"), lambda: True)
    assert encoder.killed and encoder.drained
