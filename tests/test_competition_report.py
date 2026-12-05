"""HTML 阅读版保留源笔记，并对 Markdown 与数学内容安全转义。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from smartclass.desktop.report import export_report  # noqa: E402


def test_export_marks_up_math_without_touching_code_or_currency(tmp_path):
    source = tmp_path / "课堂笔记 示范.md"
    text = r"""
# 过滤与光学

分数 $\frac{1}{2}$，行内 \(e^{i\theta}\)，正弦 $\sin \theta$。

$$
\int_0^1 x\,dx = \frac{1}{2}
$$

\[
\sqrt{x^2+y^2}
\] 后面的文字也保留。

另有 $$q=\frac{a}{b}$$ 后续内容。

价格 $5 和 $10，转义 \$20，内联代码 ` $not_math$ \(also_code\) `。

~~~tex
$x$
\[
still code
\]
~~~

| 数值 | 说明 |
| --- | --- |
| $x^2$ | 表格公式 |

$z$ 加上 3
"""
    payload = text.encode("utf-8-sig")
    source.write_bytes(payload)
    result = export_report(source, "课堂笔记")
    output = result.read_text(encoding="utf-8")

    assert source.read_bytes() == payload
    assert result == source.with_name("课堂笔记 示范（阅读版）.html")
    assert output.count("<math ") == 8
    assert 'display="inline"' in output and 'display="block"' in output
    assert "<mfrac>" in output and "<msqrt>" in output and "<msup>" in output and "θ" in output
    assert "后面的文字也保留。" in output and "后续内容。" in output
    assert "价格 $5 和 $10，转义 $20" in output
    assert r'<code>$not_math$ \(also_code\)</code>' in output
    assert '<pre><code class="language-tex">$x$' in output
    assert "<table>" in output


def test_invalid_formula_and_raw_html_become_safe_readable_text(tmp_path):
    source = tmp_path / "notes.md"
    source.write_text(
        "# 笔记\n\n"
        r"公式 $\madeUpMacro{x < y}$；原始标签 <script>alert(1)</script>。" "\n\n"
        r"数学内文字 $\text{<svg onload=alert(1)>}$。" "\n\n"
        r"定义命令 $\newcommand{\bad}{\bad}\bad$。" "\n\n"
        "![外部图片说明](https://example.com/figure.png)\n\n"
        "[链接](javascript:alert(1))",
        encoding="utf-8",
    )
    result = export_report(source, '<script>标题</script>').read_text(encoding="utf-8")

    assert "<script>" not in result and "<svg" not in result
    assert r"\madeUpMacro{x &lt; y}" in result and r"\newcommand" in result
    assert result.count('class="formula-source"') >= 2
    assert "&lt;script&gt;标题&lt;/script&gt;" in result
    assert "<img " not in result and "https://example.com/figure.png" not in result
    assert "外部图片说明" in result and 'href="javascript:' not in result
    assert "Content-Security-Policy" in result and "default-src 'none'" in result


def test_export_reuses_identical_copy_and_leaves_existing_report_untouched(tmp_path):
    source = tmp_path / "homework_2026-12-05.md"
    source.write_text("# 作业\n\n初稿 $x$", encoding="utf-8")
    reserved = source.with_name("作业要求_2026-12-05（阅读版）.html")
    reserved.write_text("手工保留", encoding="utf-8")

    first = export_report(source, "作业要求")
    assert first.name == "作业要求_2026-12-05（阅读版 2）.html"
    assert export_report(source, "作业要求") == first
    source.write_text("# 作业\n\n修订 $y$", encoding="utf-8")
    second = export_report(source, "作业要求")
    assert second.name == "作业要求_2026-12-05（阅读版 3）.html"
    assert "初稿" in first.read_text(encoding="utf-8") and "修订" in second.read_text(encoding="utf-8")
    assert reserved.read_text(encoding="utf-8") == "手工保留"
    assert not list(tmp_path.glob(".report-*.tmp"))
