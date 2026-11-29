"""Preserve reading order; rebuild multi-column OCR clusters as Word tables."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from .markers import normalize_page_markers
from .ocr import OcrLine, OcrPage
from .structure import ClassifiedLine, LineRole, classify_line

_CJK = re.compile(r"[\u4e00-\u9fff]")
_PINYINISH = re.compile(
    r"^[a-züāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü\s\-·\.]+$",
    re.IGNORECASE,
)
_POS = re.compile(r"^(名|动|形|副|量|介|连|助|叹|代|数|词|缀|/|名/动|副/形|名/动)+$")


class BlockKind(str, Enum):
    PARA = "para"
    TABLE = "table"
    PAGE_IMAGE = "page_image"  # source scan for this page
    PAGE_BREAK = "page_break"


@dataclass
class TableCell:
    text: str
    x_left: float = 0.0
    add_pinyin: bool = False


@dataclass
class DocBlock:
    kind: BlockKind
    page_number: int = 0
    # paragraph
    line: ClassifiedLine | None = None
    # table: list of rows, each row is list of cells (aligned columns)
    rows: list[list[TableCell]] = field(default_factory=list)
    # True when table already has a pinyin column (生词表) — never add ruby
    has_pinyin_column: bool = False
    y_top: float = 0.0
    # faithful mode: path to rendered page PNG
    image_path: Path | None = None


def _row_tolerance(page: OcrPage) -> float:
    # Cluster fragments that sit on the same visual row
    return max(18.0, (page.height or 2000) * 0.012)


def _cluster_rows(lines: list[OcrLine], tol: float) -> list[list[OcrLine]]:
    if not lines:
        return []
    ordered = sorted(lines, key=lambda ln: (ln.y_center, ln.x_left))
    rows: list[list[OcrLine]] = []
    cur: list[OcrLine] = [ordered[0]]
    y_ref = ordered[0].y_center
    for ln in ordered[1:]:
        if abs(ln.y_center - y_ref) <= tol:
            cur.append(ln)
            # keep row anchor as median-ish running mean
            y_ref = sum(x.y_center for x in cur) / len(cur)
        else:
            rows.append(sorted(cur, key=lambda x: x.x_left))
            cur = [ln]
            y_ref = ln.y_center
    rows.append(sorted(cur, key=lambda x: x.x_left))
    return rows


def _looks_like_pinyin_token(text: str) -> bool:
    t = (text or "").strip()
    if not t or _CJK.search(t):
        return False
    if " " in t and not _PINYINISH.match(t):
        # multi-word English gloss
        words = t.split()
        if len(words) >= 2 and all(w.isalpha() for w in words):
            return False
    return bool(_PINYINISH.match(t)) and any(c.isalpha() for c in t)


def _is_table_row(cells: list[OcrLine]) -> bool:
    """A table row has 3+ fragments, or 2+ with a numbered first cell + word."""
    if len(cells) >= 3:
        return True
    if len(cells) == 2:
        a, b = cells[0].text.strip(), cells[1].text.strip()
        if re.fullmatch(r"\d{1,3}", a) and (_CJK.search(b) or b.isalpha()):
            return True
    return False


def _stable_column_edges(table_rows: list[list[OcrLine]], page_width: float) -> list[float]:
    """Cluster x_left values into column anchors."""
    xs = sorted(ln.x_left for row in table_rows for ln in row)
    if not xs:
        return []
    tol = max(28.0, page_width * 0.035)
    anchors = [xs[0]]
    for x in xs[1:]:
        if x - anchors[-1] > tol:
            anchors.append(x)
        else:
            # soften anchor toward mean of cluster — keep first for stability
            pass
    return anchors


def _assign_columns(row: list[OcrLine], anchors: list[float]) -> list[str]:
    if not anchors:
        return [ln.text.strip() for ln in row]
    cells = [""] * len(anchors)
    for ln in row:
        # nearest anchor
        idx = min(range(len(anchors)), key=lambda i: abs(ln.x_left - anchors[i]))
        text = ln.text.strip()
        if cells[idx]:
            # same column collision: append with space
            cells[idx] = f"{cells[idx]} {text}".strip()
        else:
            cells[idx] = text
    return cells


def _row_has_vocab_shape(texts: list[str]) -> bool:
    """号 + 词 + 拼音(+词性) + 英文 典型生词表。"""
    if len(texts) < 3:
        return False
    nonempty = [t for t in texts if t.strip()]
    if len(nonempty) < 3:
        return False
    has_cjk = any(_CJK.search(t) for t in texts)
    has_py = any(_looks_like_pinyin_token(t) for t in texts)
    has_en = any(
        bool(re.search(r"[A-Za-z]{2,}", t)) and (" " in t or t.lower() in {"to", "a", "an"} or len(re.findall(r"[A-Za-z]+", t)) >= 1)
        and not _looks_like_pinyin_token(t)
        for t in texts
        if t.strip()
    )
    # English gloss often "to guess" — treat as en if has latin and not pure pinyin
    has_en = False
    for t in texts:
        t = t.strip()
        if not t or _CJK.search(t) or _POS.match(t):
            continue
        if _looks_like_pinyin_token(t):
            continue
        if re.search(r"[A-Za-z]", t):
            has_en = True
    return has_cjk and (has_py or has_en)


def _detect_pinyin_column(rows: list[list[str]]) -> bool:
    if not rows:
        return False
    cols = max(len(r) for r in rows)
    for c in range(cols):
        vals = [r[c].strip() for r in rows if c < len(r) and r[c].strip()]
        if len(vals) < 2:
            continue
        py_hits = sum(1 for v in vals if _looks_like_pinyin_token(v))
        if py_hits >= max(2, int(0.5 * len(vals))):
            return True
    return False


def _merge_table_rows(rows: list[list[OcrLine]], page: OcrPage) -> DocBlock | None:
    if len(rows) < 2:
        return None
    # Require majority of rows to look tabular
    tabular = sum(1 for r in rows if _is_table_row(r))
    if tabular < max(2, int(0.6 * len(rows))):
        return None

    anchors = _stable_column_edges(rows, float(page.width or 1000))
    if len(anchors) < 2:
        return None

    matrix: list[list[str]] = [_assign_columns(r, anchors) for r in rows]
    # Drop trailing empty columns
    while len(anchors) > 2:
        last = len(anchors) - 1
        if any(last < len(row) and row[last].strip() for row in matrix):
            break
        anchors = anchors[:-1]
        matrix = [row[: len(anchors)] for row in matrix]

    # Vocab-shaped OR any 3+ column stable block counts as table
    vocabish = sum(1 for row in matrix if _row_has_vocab_shape(row))
    if vocabish < 1 and len(anchors) < 3:
        return None

    has_py_col = _detect_pinyin_column(matrix)
    # Also treat as pinyin-bearing if many cells are pinyin-like anywhere
    if not has_py_col:
        flat = [c for row in matrix for c in row if c.strip()]
        if flat and sum(1 for c in flat if _looks_like_pinyin_token(c)) >= max(3, len(flat) // 5):
            has_py_col = True

    table_rows: list[list[TableCell]] = []
    for row in matrix:
        cells: list[TableCell] = []
        for text in row:
            # Never ruby inside vocab/pinyin tables; otherwise only body CJK without separate py col
            add_py = (not has_py_col) and bool(_CJK.search(text)) and len(text) <= 40
            cells.append(TableCell(text=text, add_pinyin=add_py))
        table_rows.append(cells)

    y_top = min(ln.y_center for r in rows for ln in r)
    return DocBlock(
        kind=BlockKind.TABLE,
        page_number=page.page_number,
        rows=table_rows,
        has_pinyin_column=has_py_col,
        y_top=y_top,
    )


def build_page_blocks(page: OcrPage) -> list[DocBlock]:
    """
    Group OCR into paragraphs + tables in visual order.
    Consecutive multi-cell rows → one table; other rows → one para per fragment
    (left-to-right) to avoid inventing merges.
    """
    page = normalize_page_markers(page)
    usable = [ln for ln in page.lines if (ln.text or "").strip()]
    if not usable:
        return []

    tol = _row_tolerance(page)
    rows = _cluster_rows(usable, tol)

    blocks: list[DocBlock] = []
    i = 0
    while i < len(rows):
        row = rows[i]
        if _is_table_row(row):
            j = i + 1
            while j < len(rows) and _is_table_row(rows[j]):
                # break if large vertical gap (new section)
                gap = rows[j][0].y_center - rows[j - 1][0].y_center
                if gap > tol * 4.5:
                    break
                j += 1
            table = _merge_table_rows(rows[i:j], page)
            if table is not None and len(table.rows) >= 2:
                blocks.append(table)
                i = j
                continue
            # fall through: emit as paras
        # Single-cell / non-table row → paragraphs in x order
        for ln in row:
            cl = classify_line(ln, page)
            if cl.role == LineRole.RUNNING_HEAD:
                continue
            # Fragments that are bare numbers alone stay as short paras (or skip if orphan)
            blocks.append(
                DocBlock(
                    kind=BlockKind.PARA,
                    page_number=page.page_number,
                    line=cl,
                    y_top=ln.y_center,
                )
            )
        i += 1
    return blocks


def build_document_blocks(pages: list[OcrPage]) -> list[DocBlock]:
    out: list[DocBlock] = []
    for page in pages:
        out.extend(build_page_blocks(page))
        out.append(DocBlock(kind=BlockKind.PAGE_BREAK, page_number=page.page_number))
    return out


def flatten_blocks_to_lines(blocks: list[DocBlock]) -> list[ClassifiedLine]:
    """For reports / CJK checks — expand tables into synthetic lines."""
    lines: list[ClassifiedLine] = []
    for b in blocks:
        if b.kind == BlockKind.PARA and b.line is not None:
            lines.append(b.line)
        elif b.kind == BlockKind.TABLE:
            for row in b.rows:
                text = "\t".join(c.text for c in row if c.text).strip()
                if not text:
                    continue
                lines.append(
                    ClassifiedLine(
                        text=text,
                        role=LineRole.VOCAB_ROW if b.has_pinyin_column else LineRole.BODY,
                        add_pinyin=False if b.has_pinyin_column else any(c.add_pinyin for c in row),
                        page_number=b.page_number,
                        y_center=b.y_top,
                    )
                )
        elif b.kind == BlockKind.PAGE_BREAK:
            lines.append(
                ClassifiedLine(
                    text="",
                    role=LineRole.EMPTY,
                    add_pinyin=False,
                    page_number=b.page_number,
                )
            )
    return lines
