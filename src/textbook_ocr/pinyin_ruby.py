"""Per-character pinyin and OOXML ruby helpers."""

from __future__ import annotations

import re
from xml.sax.saxutils import escape

from pypinyin import Style, lazy_pinyin

from .config import RubyStyle

_CJK_CHAR = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")


def char_pinyin(ch: str) -> str:
    """Return tone-marked pinyin for a single CJK char, or '' if not applicable."""
    if not _CJK_CHAR.fullmatch(ch):
        return ""
    syllables = lazy_pinyin(ch, style=Style.TONE, errors=lambda x: [""])  # type: ignore[arg-type]
    if not syllables:
        return ""
    py = syllables[0] or ""
    # Guard: never attach multi-syllable blob to one base char
    if " " in py.strip():
        py = py.strip().split()[0]
    return py


def is_cjk(ch: str) -> bool:
    return bool(_CJK_CHAR.fullmatch(ch))


def count_cjk(text: str) -> int:
    return len(_CJK_CHAR.findall(text or ""))


# Tone-marked + plain vowels for syllable splitting
_VOWELS = (
    "aeiouüvAEIOUÜV"
    "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ"
    "ĀÁǍÀĒÉĚÈĪÍǏÌŌÓǑÒŪÚǓÙǕǗǙǛ"
)
_SYLLABLE_RE = re.compile(
    rf"(?:zh|ch|sh|[bpmfdtnlgkhjqxzcsryw])?[{re.escape(_VOWELS)}]+(?:ng|n|r)?[1-5]?",
    re.IGNORECASE,
)


def space_pinyin_syllables(py: str) -> str:
    """Insert spaces between syllables: wèile → wèi le (not letter-spacing)."""
    s = (py or "").strip()
    if not s or " " in s:
        return s
    parts = _SYLLABLE_RE.findall(s)
    if not parts:
        return s
    joined = "".join(parts)
    # Only rewrite when we consumed the whole string
    if joined.lower() != re.sub(r"\s+", "", s).lower():
        return s
    return " ".join(parts)


def spaced_pinyin_from_word(word: str, fallback_py: str = "") -> str:
    """Prefer per-char pinyin from 词语 (syllable-spaced); else split fallback string."""
    chars = [c for c in (word or "") if is_cjk(c)]
    if chars:
        parts = lazy_pinyin("".join(chars), style=Style.TONE)
        spaced = " ".join(p for p in parts if p)
        if spaced:
            return spaced
    return space_pinyin_syllables(fallback_py) or (fallback_py or "").strip()


def _rpr(
    font_ea: str,
    font_latin: str,
    half_points: int,
    *,
    spacing_twips: int = 0,
    bold: bool = False,
) -> str:
    spacing = ""
    if spacing_twips:
        # w:spacing expands after each glyph (tracking)
        spacing = f'<w:spacing w:val="{int(spacing_twips)}"/>'
    # Word often ignores w:b on ruby <w:rt>; still set it for non-ruby runs
    # and pair with the Bold face name when bold=True (see ruby_run_xml).
    bold_xml = '<w:b w:val="1"/><w:bCs w:val="1"/>' if bold else ""
    return (
        f"<w:rPr>"
        f'<w:rFonts w:ascii="{escape(font_latin)}" w:hAnsi="{escape(font_latin)}" '
        f'w:eastAsia="{escape(font_ea)}" w:cs="{escape(font_latin)}"/>'
        f"{bold_xml}"
        f"{spacing}"
        f'<w:sz w:val="{half_points}"/>'
        f'<w:szCs w:val="{half_points}"/>'
        f"</w:rPr>"
    )


def ruby_run_xml(
    base_char: str,
    pinyin: str,
    style: RubyStyle,
    *,
    base_bold: bool = False,
) -> str:
    """
    One OOXML run containing a single-character ruby.
    Smaller bold phonetic + expanded CJK tracking so neighbors do not collide.
    """
    base = escape(base_char)
    rt = escape(pinyin)
    ea = style.east_asia_font
    lat = style.latin_font
    base_sz = style.base_half_points
    py_sz = style.phonetic_half_points
    raise_sz = style.raise_half_points
    track = int(getattr(style, "cjk_spacing_twips", 0) or 0)
    py_bold = bool(getattr(style, "phonetic_bold", True))
    # Word ruby rendering often drops w:b — bind the Bold typeface by name
    # ("Times New Roman Bold") so phonetic weight is visible on Mac/Windows.
    py_base = style.phonetic_font or style.latin_font
    py_font = f"{py_base} Bold" if py_bold and not py_base.lower().endswith(" bold") else py_base

    return (
        f"<w:r>"
        f"<w:ruby>"
        f"<w:rubyPr>"
        f'<w:rubyAlign w:val="{escape(style.align)}"/>'
        f'<w:hps w:val="{py_sz}"/>'
        f'<w:hpsRaise w:val="{raise_sz}"/>'
        f'<w:hpsBaseText w:val="{base_sz}"/>'
        f'<w:lid w:val="zh-CN"/>'
        f"</w:rubyPr>"
        f"<w:rt>"
        f"<w:r>"
        f"{_rpr(py_font, py_font, py_sz, bold=py_bold)}"
        f'<w:t xml:space="preserve">{rt}</w:t>'
        f"</w:r>"
        f"</w:rt>"
        f"<w:rubyBase>"
        f"<w:r>"
        f"{_rpr(ea, lat, base_sz, spacing_twips=track, bold=base_bold)}"
        f"<w:t>{base}</w:t>"
        f"</w:r>"
        f"</w:rubyBase>"
        f"</w:ruby>"
        f"</w:r>"
    )


def plain_run_xml(
    text: str,
    style: RubyStyle,
    half_points: int | None = None,
    *,
    east_asia_font: str | None = None,
    bold: bool = False,
) -> str:
    if text == "":
        return ""
    sz = half_points if half_points is not None else style.base_half_points
    ea = east_asia_font or style.east_asia_font
    return (
        f"<w:r>"
        f"{_rpr(ea, style.latin_font, sz, bold=bold)}"
        f'<w:t xml:space="preserve">{escape(text)}</w:t>'
        f"</w:r>"
    )


def mixed_line_to_runs_xml(
    text: str,
    style: RubyStyle,
    with_pinyin: bool,
    *,
    base_bold: bool = False,
) -> str:
    """
    Convert a line to concatenated OOXML runs.
    When with_pinyin: each CJK char → one ruby; non-CJK kept as plain runs (merged).
    """
    if not text:
        return ""
    if not with_pinyin:
        return plain_run_xml(text, style, bold=base_bold)

    parts: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        if buf:
            parts.append(plain_run_xml("".join(buf), style, bold=base_bold))
            buf = []

    for ch in text:
        if is_cjk(ch):
            flush()
            py = char_pinyin(ch)
            if py:
                parts.append(ruby_run_xml(ch, py, style, base_bold=base_bold))
            else:
                parts.append(plain_run_xml(ch, style, bold=base_bold))
        else:
            buf.append(ch)
    flush()
    return "".join(parts)
