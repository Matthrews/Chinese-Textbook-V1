"""Classify OCR lines: titles, section headers, body, vocab, exercises, etc."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from .config import SECTION_HEADERS, VOCAB_PINYIN_COLUMNS, VOCAB_WORD_COLUMNS
from .ocr import OcrLine, OcrPage

_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")

# 第1课 / 第一课 / Lesson 1
LESSON_TITLE = re.compile(
    r"^(第\s*[一二三四五六七八九十百零〇0-9]+\s*课"
    r"|Lesson\s*\d+"
    r"|Unit\s*\d+"
    r"|第\s*[一二三四五六七八九十百零〇0-9]+\s*单元)",
    re.IGNORECASE,
)

# 一、… / （一）… / 1. … exercise titles
EXERCISE_TITLE = re.compile(
    r"^([一二三四五六七八九十]+[、．.]|\([一二三四五六七八九十]+\)|（[一二三四五六七八九十]+）|\d+[\.、．)]\s*)"
)

# Bare section numbers like "1." or "（1）" alone / short
BARE_NUMBER = re.compile(
    r"^([一二三四五六七八九十]+[、．.]?|\(?[0-9]+\)?[.\)．]?|（[0-9]+）)$"
)

# Running head-ish: short, often page-edge, repeated lesson name fragments
RUNNING_HEAD_MAX_LEN = 18


class LineRole(str, Enum):
    LESSON_TITLE = "lesson_title"
    SECTION_HEADER = "section_header"
    EXERCISE_TITLE = "exercise_title"
    BARE_NUMBER = "bare_number"
    RUNNING_HEAD = "running_head"
    TABLE_HEADER = "table_header"
    VOCAB_ROW = "vocab_row"  # already has pinyin column content
    TEXT_BLOCK_MARK = "text_block_mark"  # 课文灰底方块号 【文1】
    NOTE_HEADER = "note_header"  # 注释标题条 【注1】去法国的…
    NOTE_EXAMPLE = "note_example"  # ① ② ③ 示例
    BODY = "body"
    ENGLISH = "english"
    CAPTION = "caption"
    EMPTY = "empty"


@dataclass
class ClassifiedLine:
    text: str
    role: LineRole
    add_pinyin: bool
    confidence: float = 1.0
    page_number: int = 0
    y_center: float = 0.0
    height: float = 0.0
    raw: OcrLine | None = None
    # Optional marker payload, e.g. "1" for 【文1】 / 【注1】
    marker: str = ""


_TEXT_MARK = re.compile(r"^【文(\d{1,2})】$")
_NOTE_MARK = re.compile(r"^【注(\d{1,2})】(.*)$")
_NOTE_EXAMPLE = re.compile(r"^[①②③④⑤⑥⑦⑧⑨⑩]\s*")
_INLINE_REF = re.compile(r"【\d{1,2}】")


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "").strip()


def _is_section_header(text: str) -> bool:
    t = _norm(text)
    if t in SECTION_HEADERS:
        return True
    # e.g. "一、生词" / "生词表"
    for h in SECTION_HEADERS:
        if t == h or t.endswith(h) and len(t) <= len(h) + 4:
            if LESSON_TITLE.match(text.strip()):
                return False
            if t in {h, f"{h}表", f"一{h}", f"二{h}"} or t.startswith(h):
                if len(t) <= len(h) + 3:
                    return True
    # Patterns like 【生词】 or ◆课文
    stripped = re.sub(r"^[【\[（(◆●■□►›>]+|[】\]）)]+$", "", t)
    return stripped in SECTION_HEADERS


def _looks_like_table_header(text: str) -> bool:
    t = _norm(text)
    # Common textbook vocab headers jammed into one OCR line
    parts = re.split(r"[\s\|/／·•,，]+", text.strip())
    tokens = [_norm(p) for p in parts if _norm(p)]
    hits = 0
    for tok in tokens:
        if tok in VOCAB_WORD_COLUMNS | VOCAB_PINYIN_COLUMNS | {"词性", "释义", "英文", "英语", "意思", "号", "序号"}:
            hits += 1
    if hits >= 2:
        return True
    if "拼音" in t and ("词语" in t or "生词" in t or "词汇" in t):
        return True
    return False


def _looks_like_vocab_row_with_pinyin(text: str) -> bool:
    """
    Vocab lines that already contain a pinyin column — skip adding ruby.
    Heuristic: CJK word + latin pinyin-like token + optional gloss.
    """
    # e.g. "你好  nǐ hǎo  hello" or "1  学习  xuéxí  to study"
    if not _CJK.search(text):
        return False
    # Tone-marked or numbered pinyin tokens
    py = re.findall(
        r"\b[a-züāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]+[1-5]?\b",
        text,
        flags=re.IGNORECASE,
    )
    # Filter out pure English gloss words that aren't pinyin-shaped
    py_like = [p for p in py if re.search(r"[āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]|[aeiouüv]{1,3}[ngr]*[1-5]?", p, re.I)]
    cjk_chunks = _CJK.findall(text)
    if len(cjk_chunks) <= 6 and len(py_like) >= 1 and len(text) < 80:
        # Likely a vocab entry already showing pinyin
        return True
    return False


def _is_mostly_english(text: str) -> bool:
    cjk = len(_CJK.findall(text))
    latin = len(_LATIN.findall(text))
    if latin == 0:
        return False
    if cjk == 0 and latin >= 2:
        return True
    return latin >= cjk * 2 and cjk <= 2


def _is_running_head(line: OcrLine, page: OcrPage, text: str) -> bool:
    t = text.strip()
    if not t or len(_norm(t)) > RUNNING_HEAD_MAX_LEN:
        return False
    # Near top or bottom of page
    margin = page.height * 0.08 if page.height else 80
    near_edge = line.y_center < margin or line.y_center > (page.height - margin)
    if not near_edge:
        return False
    # Short lesson refs / page numbers
    if re.fullmatch(r"\d{1,3}", _norm(t)):
        return True
    if LESSON_TITLE.search(t) and len(_norm(t)) <= RUNNING_HEAD_MAX_LEN:
        return True
    if _norm(t) in SECTION_HEADERS:
        return True
    return len(_norm(t)) <= 8 and near_edge


def classify_line(line: OcrLine, page: OcrPage) -> ClassifiedLine:
    text = (line.text or "").strip()
    if not text:
        return ClassifiedLine(text="", role=LineRole.EMPTY, add_pinyin=False, page_number=page.page_number)

    tm = _TEXT_MARK.match(text)
    if tm:
        return ClassifiedLine(
            text=text,
            role=LineRole.TEXT_BLOCK_MARK,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
            marker=tm.group(1),
        )

    nm = _NOTE_MARK.match(text)
    if nm:
        # Keep visible: 【1】引文… (note bar)
        display = f"【{nm.group(1)}】{nm.group(2)}"
        return ClassifiedLine(
            text=display,
            role=LineRole.NOTE_HEADER,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
            marker=nm.group(1),
        )

    if _NOTE_EXAMPLE.match(text):
        return ClassifiedLine(
            text=text,
            role=LineRole.NOTE_EXAMPLE,
            add_pinyin=bool(_CJK.search(_INLINE_REF.sub("", text))),
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    # Titles before running-head heuristic (titles often sit in the top margin).
    if LESSON_TITLE.match(text.strip()) or LESSON_TITLE.match(_norm(text)):
        return ClassifiedLine(
            text=text,
            role=LineRole.LESSON_TITLE,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if _is_section_header(text):
        return ClassifiedLine(
            text=text,
            role=LineRole.SECTION_HEADER,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if _is_running_head(line, page, text):
        return ClassifiedLine(
            text=text,
            role=LineRole.RUNNING_HEAD,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if _looks_like_table_header(text):
        return ClassifiedLine(
            text=text,
            role=LineRole.TABLE_HEADER,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if BARE_NUMBER.match(text.strip()) or BARE_NUMBER.match(_norm(text)):
        return ClassifiedLine(
            text=text,
            role=LineRole.BARE_NUMBER,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if EXERCISE_TITLE.match(text.strip()) and len(_norm(text)) <= 40:
        # Exercise titles like 一、选择正确答案 — no pinyin on the title line
        return ClassifiedLine(
            text=text,
            role=LineRole.EXERCISE_TITLE,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if _looks_like_vocab_row_with_pinyin(text):
        return ClassifiedLine(
            text=text,
            role=LineRole.VOCAB_ROW,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    if _is_mostly_english(text):
        return ClassifiedLine(
            text=text,
            role=LineRole.ENGLISH,
            add_pinyin=False,
            confidence=line.confidence,
            page_number=page.page_number,
            y_center=line.y_center,
            height=line.height,
            raw=line,
        )

    # Caption heuristic: short line under denser illustration region — treat as body
    # but caller may mark CAPTION; default BODY with pinyin for CJK.
    return ClassifiedLine(
        text=text,
        role=LineRole.BODY,
        add_pinyin=bool(_CJK.search(text)),
        confidence=line.confidence,
        page_number=page.page_number,
        y_center=line.y_center,
        height=line.height,
        raw=line,
    )


def classify_page(page: OcrPage) -> list[ClassifiedLine]:
    return [classify_line(ln, page) for ln in page.lines]


def classify_document(pages: list[OcrPage]) -> list[ClassifiedLine]:
    out: list[ClassifiedLine] = []
    for page in pages:
        out.extend(classify_page(page))
        # Page break marker (no pinyin)
        out.append(
            ClassifiedLine(
                text="",
                role=LineRole.EMPTY,
                add_pinyin=False,
                page_number=page.page_number,
            )
        )
    return out
