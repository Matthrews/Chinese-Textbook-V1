"""
Page-faithful mode: recognize one page image at a time.

- Keep OCR text in visual reading order (top→bottom, left→right)
- Do NOT invent structure (no marker rewriting, no forced Word tables)
- Join same-row fragments with tabs when x-gap looks columnar
- Caller embeds the page image above the text so layout can be checked against the scan
"""

from __future__ import annotations

import re
from pathlib import Path

from .config import SECTION_HEADERS as _HEADERS
from .layout import BlockKind, DocBlock, _cluster_rows, _row_tolerance
from .ocr import OcrLine, OcrPage
from .structure import ClassifiedLine, LineRole

_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")
_PINYINISH = re.compile(
    r"[a-züāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]",
    re.IGNORECASE,
)


def _join_row(cells: list[OcrLine], page_width: float) -> str:
    if not cells:
        return ""
    ordered = sorted(cells, key=lambda c: c.x_left)
    parts = [ordered[0].text.strip()]
    for prev, cur in zip(ordered, ordered[1:]):
        gap = cur.x_left - prev.x_left
        # Wide gap → column break (tab); else space / glue CJK
        if gap > max(60.0, page_width * 0.08):
            parts.append("\t")
            parts.append(cur.text.strip())
        else:
            a, b = parts[-1], cur.text.strip()
            if a and b and _CJK.search(a[-1]) and _CJK.search(b[0]):
                parts.append(b)
            else:
                parts.append(" " + b if not a.endswith((" ", "\t")) else b)
    return "".join(parts).strip()


def _should_add_pinyin(text: str) -> bool:
    if not _CJK.search(text):
        return False
    compact = re.sub(r"\s+", "", text)
    if compact in _HEADERS or compact in {"NOTES", "TEXTS", "NEW WORDS"}:
        return False
    # Already has latin pinyin-ish tokens alongside few CJK → vocab-like, skip ruby
    cjk_n = len(_CJK.findall(text))
    if cjk_n <= 8 and _PINYINISH.search(text) and _LATIN.search(text):
        # e.g. "猜  cai  to guess" on one joined row
        if "\t" in text or text.count(" ") >= 2:
            return False
    # Mostly English
    if len(_LATIN.findall(text)) >= max(3, cjk_n * 2) and cjk_n <= 2:
        return False
    return True


def _role_for_text(text: str) -> LineRole:
    compact = re.sub(r"\s+", "", text)
    if compact in _HEADERS:
        return LineRole.SECTION_HEADER
    if re.match(
        r"^(第\s*[一二三四五六七八九十百零〇0-9]+\s*课|Lesson\s*\d+)",
        text.strip(),
        re.I,
    ):
        return LineRole.LESSON_TITLE
    return LineRole.BODY


def build_faithful_page_blocks(
    page: OcrPage,
    image_path: Path | None = None,
) -> list[DocBlock]:
    """One page: optional source image + OCR lines in visual order."""
    blocks: list[DocBlock] = []
    if image_path is not None and image_path.exists():
        blocks.append(
            DocBlock(
                kind=BlockKind.PAGE_IMAGE,
                page_number=page.page_number,
                image_path=image_path,
                y_top=0.0,
            )
        )

    usable = [ln for ln in page.lines if (ln.text or "").strip()]
    if not usable:
        return blocks

    rows = _cluster_rows(usable, _row_tolerance(page))
    width = float(page.width or 1500)
    for row in rows:
        text = _join_row(row, width)
        if not text:
            continue
        role = _role_for_text(text)
        y = sum(c.y_center for c in row) / len(row)
        blocks.append(
            DocBlock(
                kind=BlockKind.PARA,
                page_number=page.page_number,
                line=ClassifiedLine(
                    text=text,
                    role=role,
                    add_pinyin=_should_add_pinyin(text) and role == LineRole.BODY,
                    page_number=page.page_number,
                    y_center=y,
                    height=max(c.height for c in row),
                    raw=row[0],
                ),
                y_top=y,
            )
        )
    return blocks


def build_faithful_document_blocks(
    pages: list[OcrPage],
    images: list[Path],
) -> list[DocBlock]:
    out: list[DocBlock] = []
    for i, page in enumerate(pages):
        img = images[i] if i < len(images) else None
        out.extend(build_faithful_page_blocks(page, img))
        out.append(DocBlock(kind=BlockKind.PAGE_BREAK, page_number=page.page_number))
    return out
