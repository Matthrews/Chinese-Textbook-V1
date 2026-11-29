"""Build editable .docx — keep reading order; tables stay tables."""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt, Cm, Inches
from docx.table import Table
from docx.text.paragraph import Paragraph

from .config import RubyStyle
from .layout import BlockKind, DocBlock, TableCell
from .pinyin_ruby import count_cjk, mixed_line_to_runs_xml
from .structure import ClassifiedLine, LineRole


def _set_run_font(
    run,
    style: RubyStyle,
    size_pt: float,
    *,
    east_asia_font: str | None = None,
    bold: bool = False,
    spacing_twips: int = 0,
) -> None:
    ea = east_asia_font or style.east_asia_font
    run.font.size = Pt(size_pt)
    run.font.name = style.latin_font
    run.bold = bold
    r = run._element
    rpr = r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), style.latin_font)
    rfonts.set(qn("w:hAnsi"), style.latin_font)
    rfonts.set(qn("w:eastAsia"), ea)
    rfonts.set(qn("w:cs"), style.latin_font)
    if spacing_twips:
        # Remove prior spacing nodes then set tracking
        for old in list(rpr.findall(qn("w:spacing"))):
            rpr.remove(old)
        sp = OxmlElement("w:spacing")
        sp.set(qn("w:val"), str(int(spacing_twips)))
        rpr.append(sp)


def _ea_font_for_role(role: LineRole, style: RubyStyle) -> str:
    if role in {
        LineRole.LESSON_TITLE,
        LineRole.SECTION_HEADER,
        LineRole.EXERCISE_TITLE,
        LineRole.TEXT_BLOCK_MARK,
        LineRole.NOTE_HEADER,
    }:
        return style.title_east_asia_font
    return style.east_asia_font


def _apply_document_theme_fonts(document: Document, style: RubyStyle) -> None:
    normal = document.styles["Normal"]
    normal.font.name = style.latin_font
    normal.font.size = Pt(style.body_size_pt)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), style.latin_font)
    rfonts.set(qn("w:hAnsi"), style.latin_font)
    rfonts.set(qn("w:eastAsia"), style.east_asia_font)
    rfonts.set(qn("w:cs"), style.latin_font)


def _add_page_number_field(paragraph) -> None:
    """Insert Word PAGE field so pagination follows Word layout (not OCR page labels)."""
    run1 = paragraph.add_run()
    fld1 = OxmlElement("w:fldChar")
    fld1.set(qn("w:fldCharType"), "begin")
    run1._r.append(fld1)

    run2 = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = " PAGE "
    run2._r.append(instr)

    run3 = paragraph.add_run()
    fld2 = OxmlElement("w:fldChar")
    fld2.set(qn("w:fldCharType"), "end")
    run3._r.append(fld2)


def apply_print_page_setup(
    document: Document,
    style: RubyStyle,
    *,
    footer_english: str = "",
    footer_author: str = "Author: Jansen Zhu",
) -> None:
    """
    Margins + footer: left author, right English volume (Vol. 1) + auto PAGE.
    OCR running heads like「4 · 第 1 课　上册」never go in body or footer Chinese.
    """
    from docx.enum.text import WD_TAB_ALIGNMENT

    for section in document.sections:
        section.top_margin = Cm(2.0)
        section.bottom_margin = Cm(2.0)
        section.left_margin = Cm(2.2)
        section.right_margin = Cm(2.2)
        footer = section.footer
        footer.is_linked_to_previous = False
        for p in list(footer.paragraphs):
            p.clear()
        p = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        if p.runs:
            p.clear()
        # Left author · right Vol. N + PAGE via right tab at content width (EMU)
        content_w = section.page_width - section.left_margin - section.right_margin
        p.paragraph_format.tab_stops.add_tab_stop(content_w, WD_TAB_ALIGNMENT.RIGHT)

        author = (footer_author or "").strip()
        if author:
            ar = p.add_run(author)
            ar.font.name = style.latin_font
            ar.font.size = Pt(10)
        p.add_run("\t")
        label = (footer_english or "").strip()
        if label:
            lab = p.add_run(f"{label}  ")
            lab.font.name = style.latin_font
            lab.font.size = Pt(10)
        _add_page_number_field(p)
        for run in p.runs:
            run.font.name = style.latin_font
            run.font.size = Pt(10)


def _append_runs_xml(paragraph: Paragraph, runs_xml: str) -> None:
    if not runs_xml:
        return
    from lxml import etree

    wrapper = (
        '<w:root xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{runs_xml}</w:root>"
    )
    node = etree.fromstring(wrapper.encode("utf-8"))
    for child in node:
        paragraph._p.append(child)


def _style_paragraph(
    paragraph: Paragraph,
    role: LineRole,
    style: RubyStyle,
    *,
    with_ruby: bool = False,
) -> None:
    """Minimal spacing — prefer source order over redesign."""
    pf = paragraph.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(2)
    pf.line_spacing_rule = WD_LINE_SPACING.SINGLE
    # Pinyin needs extra leading so syllables don't collide with the next line
    pf.line_spacing = style.body_line_spacing if with_ruby else 1.2

    if role == LineRole.LESSON_TITLE:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        pf.space_before = Pt(6)
        pf.space_after = Pt(6)
    elif role in {LineRole.SECTION_HEADER, LineRole.EXERCISE_TITLE}:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.space_before = Pt(6)
        pf.space_after = Pt(3)
    elif role == LineRole.TEXT_BLOCK_MARK:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.space_before = Pt(8)
        pf.space_after = Pt(2)
    elif role == LineRole.NOTE_HEADER:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        pf.space_before = Pt(8)
        pf.space_after = Pt(4)
    else:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT


def _size_for_role(role: LineRole, style: RubyStyle) -> float:
    if role == LineRole.LESSON_TITLE:
        return style.title_size_pt
    if role in {
        LineRole.SECTION_HEADER,
        LineRole.EXERCISE_TITLE,
        LineRole.NOTE_HEADER,
        LineRole.TEXT_BLOCK_MARK,
    }:
        return style.section_size_pt
    return style.body_size_pt


def _fill_paragraph_text(
    paragraph: Paragraph,
    text: str,
    style: RubyStyle,
    *,
    with_pinyin: bool,
    role: LineRole = LineRole.BODY,
    size_pt: float | None = None,
) -> None:
    size_pt = size_pt if size_pt is not None else _size_for_role(role, style)
    ea = _ea_font_for_role(role, style)
    local = RubyStyle(
        phonetic_half_points=style.phonetic_half_points,
        base_half_points=int(round(size_pt * 2)),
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
    use_ruby = bool(with_pinyin and count_cjk(text))
    if use_ruby:
        # clear default empty run if any
        runs_xml = mixed_line_to_runs_xml(text, local, with_pinyin=True)
        _append_runs_xml(paragraph, runs_xml)
    else:
        run = paragraph.add_run(text)
        _set_run_font(run, style, size_pt, east_asia_font=ea)
        if role in {
            LineRole.LESSON_TITLE,
            LineRole.SECTION_HEADER,
            LineRole.TEXT_BLOCK_MARK,
            LineRole.NOTE_HEADER,
        }:
            run.bold = True


def add_classified_paragraph(
    document: Document,
    line: ClassifiedLine,
    style: RubyStyle,
    with_pinyin: bool,
) -> None:
    if line.role == LineRole.EMPTY and not line.text:
        return
    if line.role == LineRole.RUNNING_HEAD:
        return

    use_ruby = bool(with_pinyin and line.add_pinyin and count_cjk(line.text))
    p = document.add_paragraph()
    _style_paragraph(p, line.role, style, with_ruby=use_ruby)
    _fill_paragraph_text(
        p,
        line.text,
        style,
        with_pinyin=use_ruby,
        role=line.role,
    )


def _set_table_borders(table: Table) -> None:
    """Light borders — readable as a table without redesigning the book."""
    tbl = table._tbl
    tbl_pr = tbl.tblPr if tbl.tblPr is not None else OxmlElement("w:tblPr")
    if tbl.tblPr is None:
        tbl.insert(0, tbl_pr)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "808080")
        borders.append(el)
    # replace existing borders
    existing = tbl_pr.find(qn("w:tblBorders"))
    if existing is not None:
        tbl_pr.remove(existing)
    tbl_pr.append(borders)


def add_table_block(
    document: Document,
    block: DocBlock,
    style: RubyStyle,
    with_pinyin: bool,
) -> None:
    if not block.rows:
        return
    cols = max(len(r) for r in block.rows)
    if cols <= 0:
        return
    norm_rows: list[list[TableCell]] = []
    for r in block.rows:
        cells = list(r)
        while len(cells) < cols:
            cells.append(TableCell(text=""))
        norm_rows.append(cells[:cols])

    table = document.add_table(rows=len(norm_rows), cols=cols)
    table.autofit = True
    _set_table_borders(table)

    for ri, row in enumerate(norm_rows):
        for ci, cell in enumerate(row):
            text = cell.text or ""
            tc = table.cell(ri, ci)
            # Clear default paragraph
            p = tc.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            # Vocab tables with pinyin column: never add ruby
            cell_pinyin = bool(
                with_pinyin
                and cell.add_pinyin
                and not block.has_pinyin_column
                and count_cjk(text)
            )
            if text:
                _fill_paragraph_text(
                    p,
                    text,
                    style,
                    with_pinyin=cell_pinyin,
                    role=LineRole.BODY,
                    size_pt=style.body_size_pt,
                )


def build_document_from_blocks(
    blocks: list[DocBlock],
    style: RubyStyle | None = None,
    with_pinyin: bool = True,
    title: str = "",
) -> Document:
    style = style or RubyStyle()
    doc = Document()
    _apply_document_theme_fonts(doc, style)
    apply_print_page_setup(doc, style)

    if title:
        h = doc.add_paragraph()
        h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = h.add_run(title)
        _set_run_font(
            r, style, style.title_size_pt, east_asia_font=style.title_east_asia_font
        )
        r.bold = True

    # Continuous flow — Word footer PAGE field decides page numbers (no OCR 「第 N 页」)
    for block in blocks:
        if block.kind == BlockKind.PAGE_BREAK:
            continue

        if block.kind == BlockKind.PAGE_IMAGE and block.image_path:
            cap = doc.add_paragraph()
            cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cr = cap.add_run("（本页原图）")
            _set_run_font(cr, style, 9)
            cr.italic = True
            pic = doc.add_paragraph()
            pic.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = pic.add_run()
            # Fit page scan to readable width; keep aspect
            run.add_picture(block.image_path.as_posix(), width=Inches(6.3))
            tip = doc.add_paragraph()
            tip.alignment = WD_ALIGN_PARAGRAPH.CENTER
            tr = tip.add_run("—— 以下为按图 OCR 文本（阅读顺序）——")
            _set_run_font(tr, style, 9)
            tr.italic = True
        elif block.kind == BlockKind.TABLE:
            add_table_block(doc, block, style, with_pinyin=with_pinyin)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_before = Pt(0)
            sp.paragraph_format.space_after = Pt(0)
        elif block.kind == BlockKind.PARA and block.line is not None:
            add_classified_paragraph(doc, block.line, style, with_pinyin=with_pinyin)

    return doc


def build_document(
    lines: list[ClassifiedLine],
    style: RubyStyle | None = None,
    with_pinyin: bool = True,
    title: str = "",
) -> Document:
    """Legacy flat-line builder (tests / fallback)."""
    blocks = [
        DocBlock(kind=BlockKind.PARA, page_number=ln.page_number, line=ln)
        for ln in lines
        if not (ln.role == LineRole.EMPTY and not ln.text)
    ]
    return build_document_from_blocks(blocks, style=style, with_pinyin=with_pinyin, title=title)


def save_document(doc: Document, path: Path) -> Path:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(path.as_posix())
    return path


def count_tables_in_docx(path: Path) -> int:
    import zipfile
    from lxml import etree

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = etree.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    return len(root.findall(".//w:tbl", ns))


def count_rubies_in_docx(path: Path) -> int:
    import zipfile
    from lxml import etree

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = etree.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    return len(root.findall(".//w:ruby", ns))


def count_cjk_in_docx(path: Path) -> int:
    import zipfile
    import re
    from lxml import etree

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = etree.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    texts = [t.text or "" for t in root.findall(".//w:t", ns)]
    blob = "".join(texts)
    return len(re.findall(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]", blob))


def ruby_bases_are_single_char(path: Path) -> bool:
    import zipfile
    from lxml import etree

    with zipfile.ZipFile(path) as zf:
        xml = zf.read("word/document.xml")
    root = etree.fromstring(xml)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    for ruby in root.findall(".//w:ruby", ns):
        base = ruby.find("w:rubyBase", ns)
        if base is None:
            return False
        chars = "".join((t.text or "") for t in base.findall(".//w:t", ns))
        if len(chars) != 1:
            return False
    return True
