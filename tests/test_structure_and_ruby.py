"""Offline unit tests (no OCR engine required)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from textbook_ocr.config import RubyStyle
from textbook_ocr.docx_builder import (
    build_document,
    count_rubies_in_docx,
    ruby_bases_are_single_char,
    save_document,
)
from textbook_ocr.ocr import OcrLine, OcrPage
from textbook_ocr.pinyin_ruby import char_pinyin, mixed_line_to_runs_xml
from textbook_ocr.structure import LineRole, classify_line


def test_char_pinyin_tone():
    assert char_pinyin("你") in {"nǐ", "ní", "ni"}  # prefer nǐ
    assert "ǐ" in char_pinyin("你") or char_pinyin("你").endswith("3")
    assert char_pinyin("A") == ""


def test_ruby_xml_single_char():
    xml = mixed_line_to_runs_xml("你好", RubyStyle(), with_pinyin=True)
    assert xml.count("<w:ruby>") == 2
    assert "rubyAlign" in xml and "center" in xml


def test_skip_titles():
    page = OcrPage(0, 1, 1000, 1400, [])
    title = classify_line(OcrLine("第一课", y_center=200, height=40), page)
    assert title.role == LineRole.LESSON_TITLE
    assert title.add_pinyin is False

    sec = classify_line(OcrLine("生词", y_center=300, height=30), page)
    assert sec.role == LineRole.SECTION_HEADER
    assert sec.add_pinyin is False

    ex = classify_line(OcrLine("一、选择正确答案", y_center=400, height=28), page)
    assert ex.role == LineRole.EXERCISE_TITLE
    assert ex.add_pinyin is False

    body = classify_line(OcrLine("今天天气很好。", y_center=500, height=28), page)
    assert body.role == LineRole.BODY
    assert body.add_pinyin is True


def test_docx_ruby_roundtrip(tmp_path: Path | None = None):
    from textbook_ocr.structure import ClassifiedLine

    out_dir = tmp_path if tmp_path else ROOT / "cache" / "test_out"
    if not isinstance(out_dir, Path):
        out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    lines = [
        ClassifiedLine("第一课", LineRole.LESSON_TITLE, add_pinyin=False, page_number=1),
        ClassifiedLine("生词", LineRole.SECTION_HEADER, add_pinyin=False, page_number=1),
        ClassifiedLine("今天很好", LineRole.BODY, add_pinyin=True, page_number=1),
    ]
    doc = build_document(lines, with_pinyin=True)
    path = save_document(doc, out_dir / "sample.docx")
    assert count_rubies_in_docx(path) == 4
    assert ruby_bases_are_single_char(path)


if __name__ == "__main__":
    test_char_pinyin_tone()
    test_ruby_xml_single_char()
    test_skip_titles()
    test_docx_ruby_roundtrip()
    print("ok")
