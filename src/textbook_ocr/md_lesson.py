"""
Build Lesson Word from curated OCR markdown (reference quality).

Input format matches internal/lesson001/001-ocr-text.md:
  # title, ## sections, markdown tables, **N** dialogue blocks, body lines.
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from .config import RubyStyle, SECTION_HEADERS
from .docx_builder import (
    _append_runs_xml,
    _apply_document_theme_fonts,
    _set_run_font,
    _set_table_borders,
    apply_print_page_setup,
    save_document,
)
from .pinyin_ruby import count_cjk, mixed_line_to_runs_xml, spaced_pinyin_from_word
from .structure import LineRole

_PAGE = re.compile(r"^##\s+Page\s+(\d+)\s*$", re.I)
_H1 = re.compile(r"^#\s+(.+)$")
_H2 = re.compile(r"^##\s+(.+)$")
_TABLE_SEP = re.compile(r"^\|[\s\-:|]+\|$")
_TABLE_ROW = re.compile(r"^\|(.+)\|$")
# Single-asterisk italic only — must NOT match **bold** (outer * would leave *…*)
_ITALIC_META = re.compile(r"^\*(?!\*)(.+?)\*(?![\w*])\s*$")
_BOLD_LINE = re.compile(r"^\*\*(.+)\*\*\s*$")
_INLINE_BOLD = re.compile(r"\*\*(.+?)\*\*")
_INLINE_ITALIC = re.compile(r"\*(?!\*)([^*]+?)\*(?!\*)")
_NOTE_HEAD_SPLIT = re.compile(r"^(\d{1,2})\s*[　\s]+(.+)$")
_ILLUSTRATION_HINT = re.compile(
    r"people|boarding|meeting|speech|train|comic|illustration|panel|插图|图画|漫画",
    re.I,
)


def _split_inline_bold(text: str) -> list[tuple[str, bool]]:
    """Parse markdown **bold** into (segment, is_bold); asterisks never kept."""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for m in _INLINE_BOLD.finditer(text):
        if m.start() > pos:
            parts.append((text[pos : m.start()], False))
        parts.append((m.group(1), True))
        pos = m.end()
    if pos < len(text):
        parts.append((text[pos:], False))
    if not parts:
        parts.append((text, False))
    return [(t, b) for t, b in parts if t]


def _strip_inline_illustration_notes(text: str) -> str:
    """
    Remove exercise stage directions like *(speech)* / *(two people on a train)*.
    Leaves surrounding Chinese intact; never keep literal *.
    """

    def repl(m: re.Match[str]) -> str:
        inner = m.group(1).strip()
        core = inner[1:-1].strip() if inner.startswith("(") and inner.endswith(")") else inner
        if _ILLUSTRATION_HINT.search(core) or _ILLUSTRATION_HINT.search(inner):
            return ""
        # Other single-asterisk italic → plain text (no stars)
        return inner

    out = _INLINE_ITALIC.sub(repl, text)
    # Collapse spaces left by removals; keep single ideographic spaces
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"　[ \t]+", "　", out)
    out = re.sub(r"[ \t]+　", "　", out)
    out = re.sub(r"[ \t]+([，。！？；：])", r"\1", out)
    return out.strip()


def _read_md_table(
    lines: list[str], start: int
) -> tuple[list[str] | None, list[list[str]], int] | None:
    """Parse one markdown table at lines[start]. Returns (headers|None, rows, next_index)."""
    if start >= len(lines) or not _TABLE_ROW.match(lines[start].strip()):
        return None
    first = [c.strip() for c in lines[start].strip().strip("|").split("|")]
    j = start + 1
    has_sep = j < len(lines) and _TABLE_SEP.match(lines[j].strip())
    peek = lines[j].strip() if j < len(lines) else ""
    if not has_sep and not _TABLE_ROW.match(peek):
        return None
    if has_sep:
        j += 1
        headers: list[str] | None = first
        rows: list[list[str]] = []
    else:
        headers = None
        rows = [first]
    while j < len(lines) and _TABLE_ROW.match(lines[j].strip()):
        rows.append([c.strip() for c in lines[j].strip().strip("|").split("|")])
        j += 1
    return headers, rows, j


def _skip_merge_noise(lines: list[str], i: int) -> int:
    """Skip blanks, ---, page markers, running heads between split vocab tables."""
    n = len(lines)
    while i < n:
        raw = lines[i].rstrip()
        s = raw.strip()
        if not s or s == "---" or (s.startswith("---") and s.endswith("---")):
            i += 1
            continue
        if _PAGE.match(s):
            i += 1
            continue
        m = _ITALIC_META.match(s)
        if m:
            note = m.group(1).strip()
            if (
                _is_running_head(note)
                or note.startswith("page ")
                or "illustration" in note.lower()
                or "comic" in note.lower()
                or "插图" in note
            ):
                i += 1
                continue
            break
        if _is_running_head(s):
            i += 1
            continue
        break
    return i


def _same_vocab_schema(a: list[str] | None, b: list[str] | None) -> bool:
    if not a or not b:
        return False
    if not (_is_vocab_header_row(a) and _is_vocab_header_row(b)):
        return False
    return [x.strip() for x in a] == [x.strip() for x in b]


def _set_cell_shading(cell, fill_hex: str) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    for old in list(tc_pr.findall(qn("w:shd"))):
        tc_pr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_run_emphasis_dot(run) -> None:
    """Chinese textbook emphasis mark (着重号) under character."""
    rpr = run._element.get_or_add_rPr()
    for old in list(rpr.findall(qn("w:em"))):
        rpr.remove(old)
    em = OxmlElement("w:em")
    em.set(qn("w:val"), "dot")
    rpr.append(em)


def _set_cell_margins(cell, *, left: int = 40, right: int = 40, top: int = 20, bottom: int = 20) -> None:
    """Cell padding in twips (tight so number box hugs the digit)."""
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    for old in list(tc_pr.findall(qn("w:tcMar"))):
        tc_pr.remove(old)
    mar = OxmlElement("w:tcMar")
    for edge, val in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        node = OxmlElement(f"w:{edge}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        mar.append(node)
    tc_pr.append(mar)


def _set_cell_width(cell, twips: int) -> None:
    tc = cell._tc
    tc_pr = tc.get_or_add_tcPr()
    for old in list(tc_pr.findall(qn("w:tcW"))):
        tc_pr.remove(old)
    tc_w = OxmlElement("w:tcW")
    tc_w.set(qn("w:w"), str(int(twips)))
    tc_w.set(qn("w:type"), "dxa")
    tc_pr.append(tc_w)


def _clear_table_borders(table) -> None:
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    if tbl_pr is None:
        tbl_pr = OxmlElement("w:tblPr")
        tbl.insert(0, tbl_pr)
    for old in list(tbl_pr.findall(qn("w:tblBorders"))):
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "nil")
        el.set(qn("w:sz"), "0")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "auto")
        borders.append(el)
    tbl_pr.append(borders)


def _add_note_header_bar(doc: Document, text: str, style: RubyStyle) -> None:
    """
    Match 注释标题条: compact gray number + dark quote bar (no empty gap).
    Emphasis dots under 边 in 一边…一边… patterns.
    """
    from docx.shared import RGBColor

    m = _NOTE_HEAD_SPLIT.match(text.strip())
    num = m.group(1) if m else ""
    body = m.group(2).strip() if m else text.strip()

    # Content width ≈ page (A4 11906) − margins 2.2cm×2 ≈ 940 twips each → ~10000
    content_twips = 10000
    num_twips = 420  # ~0.74 cm — just the digit, no sprawl

    cols = 2 if num else 1
    col_widths = [num_twips, content_twips - num_twips] if num else [content_twips]
    table = doc.add_table(rows=1, cols=cols)
    table.autofit = False
    _clear_table_borders(table)

    tbl = table._tbl
    tbl_pr = tbl.tblPr
    if tbl_pr is None:
        tbl_pr = OxmlElement("w:tblPr")
        tbl.insert(0, tbl_pr)
    for old in list(tbl_pr.findall(qn("w:tblW"))):
        tbl_pr.remove(old)
    tbl_w = OxmlElement("w:tblW")
    tbl_w.set(qn("w:w"), str(content_twips))
    tbl_w.set(qn("w:type"), "dxa")
    tbl_pr.append(tbl_w)
    for old in list(tbl_pr.findall(qn("w:tblLayout"))):
        tbl_pr.remove(old)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)

    # Word uses tblGrid for fixed column widths (tcW alone is ignored when autofit races)
    for old in list(tbl.findall(qn("w:tblGrid"))):
        tbl.remove(old)
    grid = OxmlElement("w:tblGrid")
    for w in col_widths:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(int(w)))
        grid.append(gc)
    # Insert grid right after tblPr
    tbl_pr.addnext(grid)

    if num:
        c0 = table.cell(0, 0)
        _set_cell_shading(c0, "B0B0B0")
        _set_cell_width(c0, num_twips)
        _set_cell_margins(c0, left=60, right=60, top=40, bottom=40)
        p0 = c0.paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        r0 = p0.add_run(num)
        _set_run_font(
            r0,
            style,
            style.section_size_pt,
            east_asia_font=style.title_east_asia_font,
            bold=True,
        )
        r0.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
        body_cell = table.cell(0, 1)
        _set_cell_width(body_cell, content_twips - num_twips)
    else:
        body_cell = table.cell(0, 0)
        _set_cell_width(body_cell, content_twips)

    _set_cell_shading(body_cell, "333333")
    _set_cell_margins(body_cell, left=80, right=80, top=40, bottom=40)
    p = body_cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    for ch in body:
        run = p.add_run(ch)
        _set_run_font(
            run,
            style,
            style.body_size_pt,
            east_asia_font=style.title_east_asia_font,
            bold=True,
        )
        run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        if ch == "边" and "一边" in body:
            _set_run_emphasis_dot(run)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)
_EXERCISE_TITLE = re.compile(
    r"^[一二三四五六七八九十]+[、．.]"
)
_BARE_NUM = re.compile(r"^\d{1,2}$")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _ref_ruby_style() -> RubyStyle:
    """Project print defaults (preferences.md / config.RubyStyle)."""
    return RubyStyle()


_VOL_EN_RE = re.compile(r"\bVol\.?\s*\d+\b", re.I)


def _strip_outer_parens(text: str) -> str:
    t = text.strip()
    if len(t) >= 2 and t[0] in "（(" and t[-1] in "）)":
        return t[1:-1].strip()
    return t


def _is_running_head(text: str) -> bool:
    """OCR page headers/footers — never print in body (English Vol. goes to Word footer)."""
    t = _strip_outer_parens(text.strip())
    if not t:
        return True
    if t.startswith("（") and t.endswith("）"):
        return True
    if "SHORT-TERM" in t.upper() or ("汉语口语速成" in t and "·" in t and len(t) < 80):
        if t.startswith("汉语口语速成") or t.startswith("SHORT-TERM"):
            return True
    if re.match(r"^认识一下\s*[·•]\s*\d+$", t):
        return True
    if re.match(r"^\d+\s*[·•]\s*第\s*\d+\s*课", t):
        return True
    # (4 · 第 1 课　　上册 · Vol. 1) / 上册 · Vol. 1 / 上册 Vol. 1
    if re.search(r"第\s*\d+\s*课", t) and ("上册" in t or _VOL_EN_RE.search(t)):
        return True
    if "上册" in t and _VOL_EN_RE.search(t):
        return True
    if re.fullmatch(r"上册\s*[·•]?\s*Vol\.?\s*\d+", t, re.I):
        return True
    if _VOL_EN_RE.fullmatch(t):
        return True
    return False


def _extract_footer_english(md_text: str) -> str:
    """Only English volume label for footer (e.g. Vol. 1) — never Chinese running heads."""
    m = _VOL_EN_RE.search(md_text or "")
    if not m:
        return ""
    raw = m.group(0)
    num = re.search(r"\d+", raw)
    return f"Vol. {num.group(0)}" if num else raw


def _should_pinyin(text: str, role: LineRole) -> bool:
    if role != LineRole.BODY and role != LineRole.NOTE_EXAMPLE:
        return False
    if not _CJK.search(text):
        return False
    if _BARE_NUM.match(text.strip()):
        return False
    if _EXERCISE_TITLE.match(text.strip()) and len(re.sub(r"\s+", "", text)) <= 40:
        # exercise title line may include Chinese instruction — skip whole title line
        if text.strip()[0] in "一二三四五六七八九十":
            return False
    # parenthetical english gloss lines stay as-is but still pinyin CJK if any
    return True


def _role_for_heading(text: str) -> LineRole:
    compact = re.sub(r"\s+", "", text)
    for h in SECTION_HEADERS:
        if compact.startswith(h) or h in compact[:6]:
            return LineRole.SECTION_HEADER
    if compact.startswith("专名") or text.strip().startswith("●"):
        return LineRole.SECTION_HEADER
    if "练习" in compact[:6] or "EXERCISES" in text.upper():
        return LineRole.SECTION_HEADER
    if "课文" in compact[:6] or "TEXTS" in text.upper():
        return LineRole.SECTION_HEADER
    if "注释" in compact[:6] or "NOTES" in text.upper():
        return LineRole.SECTION_HEADER
    if "会话" in compact[:6] or "DIALOGUE" in text.upper():
        return LineRole.SECTION_HEADER
    if "生词" in compact[:6] or "NEW WORDS" in text.upper():
        return LineRole.SECTION_HEADER
    if re.match(r"^第\s*\d+\s*课", text.strip()) or "认识一下" in text and "课" in text:
        return LineRole.LESSON_TITLE
    return LineRole.SECTION_HEADER


def _add_para(
    doc: Document,
    text: str,
    style: RubyStyle,
    *,
    role: LineRole,
    with_pinyin: bool,
) -> None:
    text = text.strip()
    if not text:
        return
    # Markdown **…** → Word bold (never leave literal asterisks)
    segments = _split_inline_bold(text)
    plain_for_role = "".join(t for t, _ in segments).strip()
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(3)
    pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    use_ruby = with_pinyin and _should_pinyin(plain_for_role, role)
    pf.line_spacing = style.body_line_spacing if use_ruby else 1.2

    if role == LineRole.LESSON_TITLE:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.space_before = Pt(8)
        pf.space_after = Pt(8)
        size = style.title_size_pt
        ea = style.title_east_asia_font
        role_bold = True
    elif role in {LineRole.SECTION_HEADER, LineRole.EXERCISE_TITLE}:
        size = style.section_size_pt
        ea = style.title_east_asia_font
        role_bold = True
    elif role == LineRole.NOTE_HEADER:
        # Actual book: gray number + dark quote bar — dedicated renderer
        _add_note_header_bar(doc, plain_for_role, style)
        # Remove the empty paragraph we already created
        p._element.getparent().remove(p._element)
        return
    elif _BARE_NUM.match(plain_for_role) and role == LineRole.BARE_NUMBER:
        size = style.section_size_pt
        ea = style.title_east_asia_font
        role_bold = True
    else:
        size = style.body_size_pt
        ea = style.east_asia_font
        role_bold = False

    local = RubyStyle(
        phonetic_half_points=style.phonetic_half_points,
        base_half_points=int(round(size * 2)),
        raise_half_points=style.raise_half_points,
        align=style.align,
        east_asia_font=style.east_asia_font,
        title_east_asia_font=style.title_east_asia_font,
        latin_font=style.latin_font,
        phonetic_font=style.phonetic_font,
        body_size_pt=style.body_size_pt,
        title_size_pt=style.title_size_pt,
        section_size_pt=style.section_size_pt,
        body_line_spacing=style.body_line_spacing,
        cjk_spacing_twips=style.cjk_spacing_twips,
        phonetic_bold=style.phonetic_bold,
        table_pinyin_pt=style.table_pinyin_pt,
    )

    for seg_text, seg_bold in segments:
        is_bold = role_bold or seg_bold
        if use_ruby:
            _append_runs_xml(
                p,
                mixed_line_to_runs_xml(
                    seg_text, local, with_pinyin=True, base_bold=is_bold
                ),
            )
        else:
            run = p.add_run(seg_text)
            _set_run_font(run, style, size, east_asia_font=ea, bold=is_bold)


_VOCAB_HEADER_TOKENS = frozenset(
    {"#", "号", "序号", "词语", "生词", "词", "汉字", "拼音", "注音", "pinyin", "Pinyin", "词性", "英文", "英语", "释义"}
)


def _is_vocab_header_row(cells: list[str]) -> bool:
    return any(c.strip() in _VOCAB_HEADER_TOKENS for c in cells)


def _is_phrase_bank(rows: list[list[str]]) -> bool:
    """Exercise chip grid: only CJK phrases, no vocab headers (课本灰底词表)."""
    if not rows:
        return False
    flat = [c.strip() for r in rows for c in r if c.strip()]
    if len(flat) < 2:
        return False
    if any(c in _VOCAB_HEADER_TOKENS for c in flat):
        return False
    # Most non-empty cells are Chinese phrases
    cjk_cells = sum(1 for c in flat if count_cjk(c) > 0)
    return cjk_cells >= max(2, int(0.8 * len(flat)))


def _set_table_borders_dashed(table) -> None:
    """Dashed gray border like textbook exercise phrase bank."""
    tbl = table._tbl
    tbl_pr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")
    if tbl.tblPr is None:
        tbl.insert(0, tbl_pr)
    for old in list(tbl_pr.findall(qn("w:tblBorders"))):
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        # outer dashed; inner light/none so chips read as one panel
        if edge.startswith("inside"):
            el.set(qn("w:val"), "nil")
            el.set(qn("w:sz"), "0")
        else:
            el.set(qn("w:val"), "dashed")
            el.set(qn("w:sz"), "8")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "808080")
        borders.append(el)
    tbl_pr.append(borders)


def _add_table(
    doc: Document,
    headers: list[str] | None,
    rows: list[list[str]],
    style: RubyStyle,
    with_pinyin: bool,
) -> None:
    """
    Vocab table (with header) or exercise phrase bank (no header, gray panel).
    Phrase bank: no pinyin, no literal | — matches 课本灰底三列词表.
    """
    hdr = [(headers[i] if headers and i < len(headers) else "").strip() for i in range(len(headers or []))]
    # If "headers" are actually first data row (no sep / phrase bank), fold into rows
    data_rows = [list(r) for r in rows]
    has_real_header = bool(hdr) and _is_vocab_header_row(hdr)
    if hdr and not has_real_header:
        data_rows = [hdr] + data_rows
        hdr = []

    phrase_bank = (not has_real_header) and _is_phrase_bank(data_rows)
    cols = max(
        (len(hdr) if has_real_header else 0),
        max((len(r) for r in data_rows), default=0),
    )
    if cols <= 0:
        return

    n_header = 1 if has_real_header else 0
    table = doc.add_table(rows=n_header + len(data_rows), cols=cols)
    table.autofit = True
    if phrase_bank:
        _set_table_borders_dashed(table)
    else:
        _set_table_borders(table)

    def col_kind(i: int) -> str:
        h = hdr[i] if i < len(hdr) else ""
        if h in {"#", "号", "序号"}:
            return "num"
        if h in {"词语", "生词", "词", "汉字"}:
            return "word"
        if h in {"拼音", "注音", "pinyin", "Pinyin"}:
            return "pinyin"
        if h in {"词性"}:
            return "pos"
        if h in {"英文", "英语", "释义"}:
            return "en"
        return "other"

    kinds = [col_kind(i) for i in range(cols)] if has_real_header else ["other"] * cols
    has_pinyin_col = "pinyin" in kinds
    word_ci = next((i for i, k in enumerate(kinds) if k == "word"), -1)

    if has_real_header:
        for ci in range(cols):
            cell = table.cell(0, ci)
            p = cell.paragraphs[0]
            run = p.add_run(hdr[ci] if ci < len(hdr) else "")
            _set_run_font(run, style, style.body_size_pt)
            run.bold = True

    for ri, row in enumerate(data_rows):
        word_text = row[word_ci].strip() if 0 <= word_ci < len(row) else ""
        for ci in range(cols):
            text = row[ci].strip() if ci < len(row) else ""
            cell = table.cell(ri + n_header, ci)
            if phrase_bank:
                _set_cell_shading(cell, "F0F0F0")
                _set_cell_margins(cell, left=80, right=80, top=60, bottom=60)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            kind = kinds[ci] if ci < len(kinds) else "other"

            # Phrase bank / exercise chips: never ruby (课本无拼音)
            add_py = False
            if with_pinyin and count_cjk(text) and not phrase_bank:
                if has_pinyin_col and kind in {"word", "pinyin", "num", "pos", "en"}:
                    add_py = False
                elif not has_pinyin_col and kind == "word":
                    add_py = True
            if add_py:
                local = RubyStyle(
                    phonetic_half_points=style.phonetic_half_points,
                    base_half_points=int(round(style.body_size_pt * 2)),
                    raise_half_points=style.raise_half_points,
                    align=style.align,
                    east_asia_font=style.east_asia_font,
                    title_east_asia_font=style.title_east_asia_font,
                    latin_font=style.latin_font,
                    phonetic_font=style.phonetic_font,
                    body_size_pt=style.body_size_pt,
                    title_size_pt=style.title_size_pt,
                    section_size_pt=style.section_size_pt,
                    body_line_spacing=style.body_line_spacing,
                    cjk_spacing_twips=style.cjk_spacing_twips,
                    phonetic_bold=style.phonetic_bold,
                    table_pinyin_pt=style.table_pinyin_pt,
                )
                _append_runs_xml(p, mixed_line_to_runs_xml(text, local, True))
            elif kind == "pinyin":
                display = spaced_pinyin_from_word(word_text, text)
                run = p.add_run(display)
                _set_run_font(run, style, style.table_pinyin_pt)
            else:
                run = p.add_run(text)
                _set_run_font(run, style, style.body_size_pt)


def build_docx_from_ocr_markdown(
    md_path: Path,
    *,
    with_pinyin: bool = True,
    style: RubyStyle | None = None,
) -> Document:
    style = style or _ref_ruby_style()
    doc = Document()
    _apply_document_theme_fonts(doc, style)
    md_text = md_path.read_text(encoding="utf-8")
    apply_print_page_setup(doc, style, footer_english=_extract_footer_english(md_text))

    lines = md_text.splitlines()
    i = 0
    # Skip YAML / OCR meta until the real lesson title (第 N 课), not "# OCR extraction"
    while i < len(lines):
        s = lines[i].strip()
        if _H1.match(s) and re.search(r"第\s*\d+\s*课", s):
            break
        i += 1
    if i >= len(lines):
        # fallback: first markdown heading
        i = 0
        while i < len(lines) and not lines[i].startswith("#"):
            i += 1

    while i < len(lines):
        raw = lines[i]
        line = raw.rstrip()
        i += 1
        if not line.strip() or line.strip() == "---":
            continue
        if line.startswith("---") and line.endswith("---"):
            continue

        # OCR page markers are structural only — do not print; Word footer paginates
        if _PAGE.match(line):
            continue

        m = _H1.match(line)
        if m:
            _add_para(doc, m.group(1).strip(), style, role=LineRole.LESSON_TITLE, with_pinyin=False)
            continue

        m = _H2.match(line)
        if m:
            title = m.group(1).strip()
            if title.lower().startswith("page "):
                continue
            _add_para(doc, title, style, role=_role_for_heading(title), with_pinyin=False)
            continue

        # markdown table — merge consecutive 生词 chunks split by OCR page breaks
        if _TABLE_ROW.match(line.strip()):
            parsed = _read_md_table(lines, i - 1)
            if parsed is not None:
                headers, rows, i = parsed
                # Same-schema vocab tables (生词) → one Word table; 专名 stays separate
                if headers and _is_vocab_header_row(headers):
                    while True:
                        k = _skip_merge_noise(lines, i)
                        nxt = _read_md_table(lines, k)
                        if nxt is None:
                            break
                        h2, rows2, k2 = nxt
                        if not _same_vocab_schema(headers, h2):
                            break
                        rows.extend(rows2)
                        i = k2
                _add_table(doc, headers, rows, style, with_pinyin=with_pinyin)
                continue

        # **bold** before *italic* — otherwise **…** is eaten as * (*…*) *
        m = _BOLD_LINE.match(line.strip())
        if m:
            inner = m.group(1).strip()
            if _BARE_NUM.match(inner):
                _add_para(doc, inner, style, role=LineRole.BARE_NUMBER, with_pinyin=False)
            elif _EXERCISE_TITLE.match(inner) or re.match(r"^\d+\s", inner) and ("用" in inner or "选" in inner or "改写" in inner or "介绍" in inner or "对话" in inner or "填空" in inner):
                _add_para(doc, inner, style, role=LineRole.EXERCISE_TITLE, with_pinyin=False)
            elif re.match(r"^\d+", inner):
                # note header like 1　去法国的… → gray# + dark bar (no pinyin)
                _add_para(doc, inner, style, role=LineRole.NOTE_HEADER, with_pinyin=False)
            else:
                _add_para(doc, inner, style, role=LineRole.SECTION_HEADER, with_pinyin=False)
            continue

        m = _ITALIC_META.match(line.strip())
        if m:
            # illustration / running head notes — skip or tiny italic
            note = m.group(1).strip()
            if (
                _is_running_head(note)
                or note.startswith("page ")
                or "illustration" in note.lower()
                or "comic" in note.lower()
                or "插图" in note
                or _ILLUSTRATION_HINT.search(note)
            ):
                continue
            _add_para(doc, note, style, role=LineRole.CAPTION, with_pinyin=False)
            continue

        # strip trailing markdown hard-break spaces
        text = line.replace("\u3000", "　").strip()
        text = _strip_inline_illustration_notes(text)
        if not text:
            continue
        # drop pure running heads
        if _is_running_head(text):
            continue
        if text.startswith("Notes:") or text.startswith("Source:"):
            continue

        # example lines ①
        if re.match(r"^[①②③④⑤⑥⑦⑧⑨⑩]", text):
            _add_para(doc, text, style, role=LineRole.NOTE_EXAMPLE, with_pinyin=with_pinyin)
            continue

        # English-only
        if _CJK.search(text) is None and re.search(r"[A-Za-z]", text):
            _add_para(doc, text, style, role=LineRole.ENGLISH, with_pinyin=False)
            continue

        if _BARE_NUM.match(text):
            _add_para(doc, text, style, role=LineRole.BARE_NUMBER, with_pinyin=False)
            continue

        if _EXERCISE_TITLE.match(text) and ("、" in text[:3] or text[1:2] in "、．."):
            _add_para(doc, text, style, role=LineRole.EXERCISE_TITLE, with_pinyin=False)
            continue

        _add_para(doc, text, style, role=LineRole.BODY, with_pinyin=with_pinyin)

    return doc


def export_lesson_from_markdown(
    md_path: Path,
    out_docx: Path,
    *,
    also_no_pinyin: Path | None = None,
    also_pinyin_alias: Path | None = None,
) -> dict:
    style = _ref_ruby_style()
    py_doc = build_docx_from_ocr_markdown(md_path, with_pinyin=True, style=style)
    save_document(py_doc, out_docx)
    result = {"docx": str(out_docx)}
    if also_no_pinyin is not None:
        np = build_docx_from_ocr_markdown(md_path, with_pinyin=False, style=style)
        save_document(np, also_no_pinyin)
        result["no_pinyin"] = str(also_no_pinyin)
    if also_pinyin_alias is not None:
        # byte copy alias
        also_pinyin_alias.write_bytes(out_docx.read_bytes())
        result["pinyin_alias"] = str(also_pinyin_alias)
    return result
