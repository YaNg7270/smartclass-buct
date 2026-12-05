"""离线体验：本地编码合成短片并导出预置的课堂产物。"""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

from ..config import Config, runs_root


@dataclass(frozen=True)
class Sample:
    key: str
    course: str
    weekday: int
    start: str
    end: str
    title: str
    formula: str
    explanation: str
    transcript: str
    notes: str
    homework: str


_SAMPLES = (
    Sample(
        "physics", "普通物理", 1, "08:00", "09:35",
        "Two-wave interference", "Path difference = k * wavelength",
        "Bright fringes form where two waves arrive in phase.",
        "[00:00] 两束同频波在同一点相遇时，亮度取决于它们到达时的相位差。\n"
        "[00:04] 如果两个波源同相发出，光程差等于波长的整数倍时，两束光相长叠加。\n",
        "同相光源的光程差为整数倍波长时，形成亮纹；为半整数倍波长时，形成暗纹。\n"
        "先确认光源的初相位，再用光程差判断条纹。\n",
        "画出两个同相点光源及屏幕，标出至屏幕中心的两条光路并解释中心亮纹。\n",
    ),
    Sample(
        "filtration", "化工原理", 2, "14:00", "15:35",
        "Constant-rate filtration", "dP = viscosity * velocity * (Rm + Rc)",
        "As the filter cake grows, more pressure is needed at the same flow rate.",
        "[00:00] 今天看恒速过滤。压差要克服滤材和滤饼的阻力。\n"
        "[00:04] 流速固定时，滤饼增厚会让阻力升高，因此要增加压差来保持流速。\n",
        "压差等于流体黏度、表观滤速与总阻力的乘积。总阻力由滤材阻力和滤饼阻力组成。\n"
        "恒速过滤时，滤饼阻力增加意味着所需压差上升。\n\n"
        "$$\\Delta p = \\mu v (R_m + R_c)$$\n",
        "画出恒速过滤过程中压差随时间变化的示意图。用一句话解释曲线上升的原因。\n",
    ),
    Sample(
        "database", "数据库原理", 3, "10:00", "11:35",
        "Grouping rows in SQL", "SELECT course, COUNT(*) ... GROUP BY course",
        "GROUP BY creates one result row per course.",
        "[00:00] 要统计各门课的记录条数，先按课程字段对数据分组。\n"
        "[00:04] 对每组使用 COUNT(*) 统计行数，每个课程组输出一行。\n",
        "WHERE 在分组前筛选记录，HAVING 在聚合后筛选分组。\n"
        "统计每门课的记录条数时，选择课程列、分组后用 COUNT(*) 计数。\n",
        "写一条 SQL 查询统计每门课的记录条数，仅保留超过五条记录的课程组。\n",
    ),
)
_SOURCE = "离线演示预置内容。示例为编写的虚构讲解，未调用识别或总结服务。"


def _lecture(monday: date, sample: Sample) -> dict[str, str]:
    day = (monday + timedelta(days=sample.weekday)).isoformat()
    return {"id": f"demo-{day}-{sample.key}", "course": sample.course, "date": day,
            "start": sample.start, "end": sample.end}


def demo_lectures(monday: date) -> list[dict[str, str]]:
    return [_lecture(monday, sample) for sample in _SAMPLES]


def _write_board(path: Path, sample: Sample) -> None:
    from PIL import Image, ImageDraw, ImageFont

    def font(size: int):
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # Pillow 10.0
            return ImageFont.load_default()

    image = Image.new("RGB", (960, 540), "#eef4ff")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((40, 40, 920, 500), radius=30, fill="#f9fbff")
    draw.rounded_rectangle((72, 74, 268, 112), radius=19, fill="#e7eeff")
    draw.text((89, 85), "SMARTCLASS  /  DEMO", fill="#2659ce", font=font(16))
    draw.text((72, 158), sample.title, fill="#10234c", font=font(46))
    draw.rounded_rectangle((72, 245, 888, 350), radius=18, fill="#2659ce")
    draw.text((96, 278), sample.formula, fill="#ffffff", font=font(29))
    draw.text((72, 389), sample.explanation, fill="#324767", font=font(22))
    draw.text((72, 455), "Synthetic slide  |  No campus session or online model",
              fill="#4e6280", font=font(16))
    image.save(path)


def _encode(cfg: Config, slide: Path, video: Path, cancelled: Callable[[], bool]) -> bool:
    args = [cfg.paths.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-loop", "1", "-framerate", "12", "-i", str(slide), "-t", "8", "-an",
            "-c:v", "libx264", "-threads", "1", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)]
    with subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
        while True:
            if cancelled():
                if proc.poll() is None:
                    proc.kill()
                proc.communicate()
                return False
            try:
                _, errors = proc.communicate(timeout=0.15)
            except subprocess.TimeoutExpired:
                continue
            if proc.returncode != 0:
                raise RuntimeError("示例短片编码失败。" + errors.decode("utf-8", errors="replace").strip())
            return True


def run_demo(cfg: Config, lecture: dict[str, str], *, slides: bool, digest: bool,
             progress: Callable[[str], None], cancelled: Callable[[], bool]) -> dict[str, str | None] | None:
    if cancelled():
        return None
    day = date.fromisoformat(lecture["date"])
    monday = day - timedelta(days=day.weekday())
    sample = next((sample for sample in _SAMPLES if _lecture(monday, sample) == lecture), None)
    if sample is None:
        raise ValueError("请选择课表中的一节演示课程。")

    root = (runs_root(cfg) / "_demo").resolve()
    root.mkdir(parents=True, exist_ok=True)
    notes = "notes_示例.md"
    homework = "homework_示例.md"
    with tempfile.TemporaryDirectory(prefix=".demo-", dir=root) as staging:
        temp = Path(staging)
        output = temp / "output"
        output.mkdir()
        slide = temp / "slide.png"
        progress("正在本地编码示例短片")
        _write_board(slide, sample)
        if not _encode(cfg, slide, output / "演示短片.mp4", cancelled):
            return None

        progress("正在导出预置课堂资料")
        files = {
            "说明.txt": f"{_SOURCE}\n示例短片由本地媒体工具实时编码，内容为无声合成讲解幻灯片。\n",
            "transcript.txt": f"{_SOURCE}\n\n{sample.transcript}",
        }
        if slides:
            files["slides.txt"] = f"{_SOURCE}\n\n[00:00] {sample.title}\n{sample.formula}\n{sample.explanation}\n"
        if digest:
            files[notes] = f"# {sample.course}课堂笔记（示例）\n\n{_SOURCE}\n\n{sample.notes}"
            files[homework] = f"# {sample.course}作业要求（示例）\n\n{_SOURCE}\n\n{sample.homework}"
        for filename, content in files.items():
            if cancelled():
                return None
            (output / filename).write_text(content, encoding="utf-8")
        if cancelled():
            return None
        target = root / f"{day.isoformat()}_{sample.key}_{temp.name.removeprefix('.demo-')}"
        output.rename(target)
    return {"directory": str(target), "notes": str(target / notes) if digest else None,
            "homework": str(target / homework) if digest else None}
