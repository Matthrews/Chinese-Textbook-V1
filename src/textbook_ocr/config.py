"""Shared configuration and path helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# Project root = repo root (…/Chinese Textbook V1)
ROOT = Path(__file__).resolve().parents[2]
INTERNAL_DIR = ROOT / "internal"
DOCS_DIR = ROOT / "docs"
REPORTS_DIR = ROOT / "reports"
CACHE_DIR = ROOT / "cache"

# Section headers that must never receive pinyin
SECTION_HEADERS = frozenset(
    {
        "生词",
        "专名",
        "课文",
        "注释",
        "练习",
        "会话",
        "对话",
        "语法",
        "语音",
        "汉字",
        "听力",
        "阅读",
        "写作",
        "文化",
        "复习",
        "综合练习",
        "词语",
        "词汇",
        "拼音",
        "注音",
    }
)

# Vocab table column names that already carry pinyin — do not double-annotate
VOCAB_PINYIN_COLUMNS = frozenset({"拼音", "注音", "pinyin", "Pinyin"})
VOCAB_WORD_COLUMNS = frozenset({"词语", "生词", "词汇", "词", "汉字", "字"})

CJK_RE_PATTERN = r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]"

# --- Print typography (project best practice; see preferences.md) ---
PRINT_BODY_FONT_CJK = "SimSun"  # 宋体 — body Chinese
PRINT_TITLE_FONT_CJK = "SimHei"  # 黑体 — titles / section headers
PRINT_LATIN_FONT = "Times New Roman"  # English + ruby pinyin
PRINT_BODY_PT = 12.0  # slightly larger base so tracking has room
PRINT_TITLE_PT = 16.0
PRINT_SECTION_PT = 13.0
# Ruby pinyin above hanzi: smaller than body; Bold typeface for print clarity
# (Word often ignores w:b on ruby — we also bind "Times New Roman Bold" by name)
PRINT_PHONETIC_PT = 10.0
PRINT_RUBY_RAISE_PT = 15.0  # vertical clearance (~hpsRaise 30)
PRINT_LINE_SPACING = 1.65
# Extra space after each ruby base char (twips = 1/20 pt). 80 ≈ 4 pt.
PRINT_CJK_SPACING_TWIPS = 80
# Vocab-table 拼音 column (plain Latin, not ruby; syllables spaced with " ")
PRINT_TABLE_PINYIN_PT = 11.0
# Bold only for ruby phonetic above hanzi — never for table 拼音 column
PRINT_PHONETIC_BOLD = True


@dataclass
class RubyStyle:
    """
    OOXML ruby + print typography.

    Locked print stack (preferences.md):
      正文 SimSun 12pt · 标题 SimHei · 注音 TNR 9pt bold
      生词表拼音列 TNR 11pt regular, syllables separated by spaces
    """

    phonetic_half_points: int = int(PRINT_PHONETIC_PT * 2)  # 18 → 9 pt
    base_half_points: int = int(PRINT_BODY_PT * 2)  # 24 → 12 pt
    raise_half_points: int = int(PRINT_RUBY_RAISE_PT * 2)  # 30
    align: str = "center"
    body_line_spacing: float = PRINT_LINE_SPACING
    east_asia_font: str = PRINT_BODY_FONT_CJK
    title_east_asia_font: str = PRINT_TITLE_FONT_CJK
    latin_font: str = PRINT_LATIN_FONT
    phonetic_font: str = PRINT_LATIN_FONT
    body_size_pt: float = PRINT_BODY_PT
    title_size_pt: float = PRINT_TITLE_PT
    section_size_pt: float = PRINT_SECTION_PT
    # Horizontal room under wide syllables (zhuāng, xué, sheng…)
    cjk_spacing_twips: int = PRINT_CJK_SPACING_TWIPS
    phonetic_bold: bool = PRINT_PHONETIC_BOLD
    table_pinyin_pt: float = PRINT_TABLE_PINYIN_PT


@dataclass
class PipelineOptions:
    dpi: int = 300
    ocr_engine: str = "ai"  # ai | auto | paddle | easyocr | tesseract | vision
    lang: str = "ch"  # paddle: ch (CN+EN); tesseract: chi_sim+eng
    add_pinyin: bool = True
    keep_no_pinyin_backup: bool = True
    ruby: RubyStyle = field(default_factory=RubyStyle)
    page_from: int | None = None  # 1-based inclusive
    page_to: int | None = None
    force_reocr: bool = False
    # ai = 智增增视觉按页识别（默认）；faithful/structured = 本地 OCR
    mode: str = "ai"
    # Final deliverable should not embed page scans (keeps Word lean like reference)
    embed_page_images: bool = False


def ensure_dirs() -> None:
    for d in (INTERNAL_DIR, DOCS_DIR, REPORTS_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)
