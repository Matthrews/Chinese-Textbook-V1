"""
Normalize 汉语口语速成-style layout markers that OCR often mangles:

- 课文灰底方块序号 ■1 ■2 ■3（常与首行粘连：`11飞龙` / `2 望月`）
- 注释条目标题：灰底号 + 深色引文句（`2|是公司派我来学习的。`）
- 文内上标注码 【2】【3】（常成 `【2我` / `［0` / `［S` / 句末 `即`）
- 栏目名 OCR 错字：注將→注释，课又→课文
"""

from __future__ import annotations

import re
from dataclasses import replace

from .ocr import OcrLine, OcrPage

# 栏目错识
_SECTION_TYPOS = {
    "注將": "注释",
    "注泽": "注释",
    "注澤": "注释",
    "课又": "课文",
    "課又": "课文",
    "生訶": "生词",
    "生訶表": "生词表",
}

# 文内注码：未闭合 / 全角异形括号
_OPEN_REF = re.compile(r"[【\[\［]\s*(\d{1,2})(?![】\]］])")
# 常见把上标数字认成字母/0
_GLITCH_REF = re.compile(r"[【\[\［]\s*([0OSSooclI|］])(?![】\]］])")
_GLITCH_MAP = {
    "0": "4",
    "O": "4",
    "o": "4",
    "S": "5",
    "s": "5",
    "c": "5",
    "l": "1",
    "I": "1",
    "|": "1",
    "］": "1",
}

# 句末单独「即/阳」多为 【3】【4】 的 residual OCR
_TRAILING_REF_GLYPH = re.compile(r"。([即阳])$")
_TRAILING_REF_MAP = {"即": "3", "阳": "4"}

# 课文方块号粘在对话首行：11飞龙： / 2望月： / 3韩国
_STUCK_TEXT_NUM = re.compile(
    r"^(?P<num>\d{1,2})\s*(?P<body>(?:"
    r"[一-龥]{1,4}[：:]|"  # 飞龙：
    r"[一-龥]{2,})"  # 望月他们班…
    r".*)$"
)

# 注释标题：`2|是公司…` / `1 去法国…` / `2．是公司…`
_NOTE_HEADER = re.compile(
    r"^(?P<num>\d{1,2})\s*[|｜／/．.、:：\-—]?\s*(?P<body>.+)$"
)

_SPEAKER = re.compile(r"^[一-龥A-Za-z·・]{1,8}[：:]")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def _norm_section(text: str) -> str:
    t = re.sub(r"\s+", "", text or "")
    return _SECTION_TYPOS.get(t, t)


def normalize_text_markers(text: str) -> str:
    """Fix inline refs and section-name typos inside a single string."""
    t = (text or "").strip()
    if not t:
        return t

    if t in _SECTION_TYPOS:
        t = _SECTION_TYPOS[t]
    else:
        for bad, good in _SECTION_TYPOS.items():
            if t.startswith(bad):
                t = good + t[len(bad) :]
                break

    def _glitch(m: re.Match[str]) -> str:
        ch = m.group(1)
        n = _GLITCH_MAP.get(ch, ch if ch.isdigit() else "")
        return f"【{n}】" if n else m.group(0)

    t = _GLITCH_REF.sub(_glitch, t)
    t = _OPEN_REF.sub(lambda m: f"【{m.group(1)}】", t)
    # 统一已有括号形式
    t = re.sub(r"[\[\［]\s*(\d{1,2})\s*[\]］]", r"【\1】", t)

    def _trail(m: re.Match[str]) -> str:
        n = _TRAILING_REF_MAP.get(m.group(1))
        return f"。【{n}】" if n else m.group(0)

    t = _TRAILING_REF_GLYPH.sub(_trail, t)
    return t


def _left_margin(page: OcrPage, ln: OcrLine) -> bool:
    return ln.x_left <= max(120.0, (page.width or 1500) * 0.09)


def _clone_line(ln: OcrLine, text: str, *, x_left: float | None = None) -> OcrLine:
    return OcrLine(
        text=text,
        confidence=ln.confidence,
        bbox=ln.bbox,
        y_center=ln.y_center,
        x_left=ln.x_left if x_left is None else x_left,
        height=ln.height,
    )


def normalize_page_markers(page: OcrPage) -> OcrPage:
    """
    Expand/normalize OCR lines so layout markers become explicit tokens:
      【文1】 课文段落灰底号
      【注2】 注释条目标题号
      【2】   文内上标注码（留在正文中）
    """
    out: list[OcrLine] = []
    in_notes = False
    note_index_guess = 0

    for ln in page.lines:
        raw = (ln.text or "").strip()
        if not raw:
            continue

        text = normalize_text_markers(raw)

        # Track 注释 / 课文 sections
        norm_sec = _norm_section(text)
        if norm_sec == "注释" or text.upper() == "NOTES":
            in_notes = True
            note_index_guess = 0
            out.append(_clone_line(ln, "注释" if norm_sec == "注释" else "NOTES"))
            continue
        if norm_sec in {"课文", "生词", "练习", "专名"} or text.upper() in {
            "TEXTS",
            "NEW WORDS",
            "EXERCISES",
        }:
            in_notes = False
            if norm_sec:
                out.append(_clone_line(ln, norm_sec))
                continue

        # 注释标题条：`2|是公司派我来学习的。`
        if in_notes:
            m = _NOTE_HEADER.match(text)
            if m and _left_margin(page, ln) and len(m.group("body")) >= 4:
                num = m.group("num")
                body = m.group("body").strip()
                # Avoid treating example ① lines — those use circled nums already normalized
                if not body.startswith(("①", "②", "③", "④", "⑤")):
                    note_index_guess = int(num)
                    out.append(_clone_line(ln, f"【注{num}】{body}", x_left=ln.x_left))
                    continue
            # First note header often loses its number → quote-like line after 注释
            if (
                note_index_guess == 0
                and _left_margin(page, ln)
                and _CJK.search(text)
                and not text.startswith(("“", "①", "②", "③", "【注"))
                and (text.endswith(("，", "。", "……", "…")) or "……" in text or len(text) <= 24)
                and not _SPEAKER.match(text)
            ):
                # likely 「去法国的中国人越来越多，」
                note_index_guess = 1
                out.append(_clone_line(ln, f"【注1】{text}"))
                continue

        # 课文灰底序号粘连 / 左缘独立号
        if re.fullmatch(r"\d{1,2}", text) and _left_margin(page, ln) and not in_notes:
            # standalone box number on its own OCR fragment
            out.append(_clone_line(ln, f"【文{text}】"))
            continue

        m = _STUCK_TEXT_NUM.match(text)
        if m and _left_margin(page, ln) and not in_notes:
            num = m.group("num")
            body = m.group("body").strip()
            # `11飞龙` → num could be 11; if body starts with digit, peel one
            if num == "11" and body and not body[0].isdigit():
                # classic Vision merge of box「1」+「飞龙」
                out.append(_clone_line(ln, "【文1】", x_left=ln.x_left))
                out.append(_clone_line(ln, body, x_left=max(ln.x_left + 40, 140)))
                continue
            if len(num) == 1 or (len(num) == 2 and int(num) <= 12):
                # `2 望月：…` / `3望月他们班`
                out.append(_clone_line(ln, f"【文{str(int(num))}】", x_left=ln.x_left))
                out.append(_clone_line(ln, body, x_left=max(ln.x_left + 40, 140)))
                continue

        # Prefix form already spaced: `2 望月` handled above; also `3 望月他们`
        m2 = re.match(r"^(?P<num>\d{1,2})[ \t]+(?P<body>.+)$", text)
        if m2 and _left_margin(page, ln) and not in_notes:
            body = m2.group("body").strip()
            if _SPEAKER.match(body) or (_CJK.search(body) and not body[:1].isdigit()):
                out.append(_clone_line(ln, f"【文{str(int(m2.group('num')))}】"))
                out.append(_clone_line(ln, body, x_left=max(ln.x_left + 40, 140)))
                continue

        out.append(_clone_line(ln, text))

    return replace(page, lines=out)
