"""把课堂 Markdown 导出为保留公式的离线 HTML。"""
from __future__ import annotations

import html
import os
import re
from itertools import count
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree.ElementTree import tostring

from latex2mathml.converter import Converter
from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.dollarmath.index import math_inline_dollar


_MATH_TAGS = set(
    "math mi mn mo ms mtext mspace mrow mfrac msqrt mroot mstyle mpadded mphantom menclose "
    "msub msup msubsup munder mover munderover mmultiscripts mprescripts none "
    "mtable mtr mtd mlabeledtr mfenced".split()
)
_MATH_ATTRS = set(
    "xmlns display displaystyle mathvariant mathsize mathcolor mathbackground scriptlevel "
    "width height depth voffset lspace rspace linethickness notation open close separators "
    "accent accentunder stretchy fence form symmetric movablelimits largeop minsize maxsize "
    "columnalign rowalign columnlines rowlines columnspacing rowspacing columnspan rowspan".split()
)
_NUMERIC_REFERENCE = re.compile(r"&#(?:[0-9]+|x[0-9a-fA-F]+);")
_UNRESOLVED_COMMAND = re.compile(r"\\[A-Za-z]+")
_MACRO_DEFINITION = re.compile(r"\\(?:def|gdef|edef|xdef|newcommand|renewcommand|providecommand)\b")
_BRACKET_PAIRS = {r"\(": r"\)", r"\[": r"\]"}
_PARSE_DOLLARS = math_inline_dollar(allow_space=False, allow_digits=True, allow_double=True)


def _dollar_math(state: StateInline, silent: bool) -> bool:
    start = state.pos
    if state.src[start] != "$" or (start > 0 and state.src[start - 1].isdigit()):
        return False
    if not _PARSE_DOLLARS(state, True):
        return False
    end = state.pos
    state.pos = start
    # 禁止金额边界黏连数字，同时避免插件在段首用负下标误读段尾数字。
    if end > state.posMax or state.src[end:end + 1].isdigit():
        return False
    return _PARSE_DOLLARS(state, silent)


def _bracket_math(state: StateInline, silent: bool) -> bool:
    opening = state.src[state.pos:state.pos + 2]
    closing = _BRACKET_PAIRS.get(opening)
    if closing is None:
        return False
    start = state.pos + 2
    end = state.src.find(closing, start, state.posMax)
    if end < 0 or not state.src[start:end].strip():
        return False
    if not silent:
        token = state.push("math_bracket", "math", 0)
        token.content = state.src[start:end]
        token.markup = opening
    state.pos = end + 2
    return True


def _mathml(tex: str, display: bool) -> str:
    fallback = f'<code class="formula-source" title="公式原文">{html.escape(tex)}</code>'
    if _MACRO_DEFINITION.search(tex):
        return fallback
    try:
        root = Converter(display="block" if display else "inline").convert_to_element(tex)
        for node in root.iter():
            if node.tag not in _MATH_TAGS:
                return fallback
            if node.tag == "mi" and node.text and _UNRESOLVED_COMMAND.fullmatch(node.text):
                return fallback
            for name in tuple(node.attrib):
                if name not in _MATH_ATTRS:
                    del node.attrib[name]
            if node.text:
                # 转换器把部分字符记录为数字实体。先解码，再由 XML 序列化统一转义。
                node.text = _NUMERIC_REFERENCE.sub(lambda match: html.unescape(match[0]), node.text)
        return tostring(root, encoding="unicode")
    except Exception:
        # 单条公式的语法或转换错误不影响其余课堂内容。
        return fallback


def _render_formula(renderer, tokens, index, options, env) -> str:
    token = tokens[index]
    display = token.type in {"math_block", "math_inline_double"} or token.markup == r"\["
    element = "div" if token.block else "span"
    css = "formula formula-display" if display else "formula"
    return f'<{element} class="{css}">{_mathml(token.content.strip(), display)}</{element}>'


def _render_image_label(renderer, tokens, index, options, env) -> str:
    alt = renderer.renderInlineAsText(tokens[index].children or [], options, env)
    # 留下图片的可读说明，打开 HTML 时无需读取外部资源。
    return html.escape(alt)


def _render_markdown(text: str) -> str:
    renderer = MarkdownIt("commonmark", {"html": False}).enable("table")
    renderer.use(dollarmath_plugin, allow_labels=False, allow_blank_lines=False)
    renderer.inline.ruler.at("math_inline", _dollar_math)
    renderer.inline.ruler.before("escape", "math_bracket", _bracket_math)
    for name in ("math_inline", "math_block", "math_inline_double", "math_bracket"):
        renderer.add_render_rule(name, _render_formula)
    renderer.add_render_rule("image", _render_image_label)
    return renderer.render(text)


def _html_document(text: str, title: str) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{html.escape(title)}</title>
<style>
  html {{ color-scheme: light; background: #f1f4f9; color: #17243a; }}
  body {{ margin: 0; font: 16px/1.75 "Segoe UI", "Microsoft YaHei", sans-serif; }}
  main {{ box-sizing: border-box; max-width: 56rem; margin: 2rem auto; padding: 1.8rem 2.6rem;
          background: #fff; border: 1px solid #dfe7f2; border-radius: 16px; overflow-wrap: anywhere; }}
  h1, h2, h3 {{ color: #15284d; line-height: 1.35; }}
  h1 {{ font-size: 1.9rem; }}
  a {{ color: #184fb0; }}
  blockquote {{ margin-left: 0; padding-left: 1rem; border-left: 3px solid #a4bfe9; }}
  pre {{ padding: .8rem 1rem; overflow-x: auto; background: #f3f6fa; border-radius: 8px; }}
  code {{ font-family: Consolas, monospace; }}
  table {{ display: block; overflow-x: auto; border-collapse: collapse; }}
  th, td {{ padding: .35rem .7rem; border: 1px solid #dbe4ef; }}
  math {{ font-family: "Cambria Math", math; }}
  .formula-display {{ display: block; max-width: 100%; overflow-x: auto; padding: .3rem 0; }}
  .formula-display .formula-source {{ white-space: pre-wrap; }}
  @media (max-width: 40rem) {{ main {{ margin: 0; padding: 1.2rem; border-radius: 0; }} }}
  @media print {{ html, main {{ background: white; }} main {{ margin: 0; padding: 0; border: 0; }} }}
</style>
</head>
<body><main>
{_render_markdown(text)}
</main></body>
</html>
"""


def export_report(source: Path, title: str) -> Path:
    """保留 Markdown，并原子写入同目录的 HTML 阅读版。"""
    data = _html_document(source.read_text(encoding="utf-8-sig"), title).encode("utf-8")
    prefix, separator, suffix = source.stem.partition("_")
    translated = {"notes": "课堂笔记", "homework": "作业要求"}.get(prefix)
    stem = f"{translated}{separator}{suffix}" if translated else source.stem
    staged = None
    try:
        with NamedTemporaryFile(prefix=".report-", suffix=".tmp", dir=source.parent, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(data)
        for index in count(1):
            label = "阅读版" if index == 1 else f"阅读版 {index}"
            path = source.with_name(f"{stem}（{label}）.html")
            if not path.is_symlink() and path.is_file() and path.stat().st_size == len(data):
                if path.read_bytes() == data:
                    return path
            try:
                if os.name == "nt":
                    staged.rename(path)  # Windows 的同目录重命名不会覆盖已有文件。
                else:
                    path.hardlink_to(staged)
            except FileExistsError:
                continue
            return path
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
