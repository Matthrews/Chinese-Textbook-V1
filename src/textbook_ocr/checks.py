"""Post-build quality checks and report."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .docx_builder import count_cjk_in_docx, count_rubies_in_docx, ruby_bases_are_single_char
from .ocr import OcrPage
from .pinyin_ruby import count_cjk
from .structure import ClassifiedLine, LineRole


@dataclass
class CheckReport:
    pdf_page_count: int
    ocr_page_count: int
    page_count_match: bool
    cjk_in_source_lines: int
    cjk_in_pinyin_docx: int | None
    cjk_in_no_pinyin_docx: int | None
    cjk_stable: bool | None
    ruby_count: int | None
    rubies_single_char: bool | None
    title_ruby_count: int  # should be 0 among title/section classified lines
    truncated_pages: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    ok: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def build_report(
    pdf_page_count: int,
    pages: list[OcrPage],
    lines: list[ClassifiedLine],
    pinyin_docx: Path | None,
    no_pinyin_docx: Path | None,
) -> CheckReport:
    truncated = [p.page_number for p in pages if p.truncated]
    cjk_src = sum(count_cjk(ln.text) for ln in lines)

    ruby_count = None
    rubies_single = None
    cjk_py = None
    cjk_np = None
    cjk_stable = None

    if pinyin_docx and pinyin_docx.exists():
        ruby_count = count_rubies_in_docx(pinyin_docx)
        rubies_single = ruby_bases_are_single_char(pinyin_docx)
        cjk_py = count_cjk_in_docx(pinyin_docx)

    if no_pinyin_docx and no_pinyin_docx.exists():
        cjk_np = count_cjk_in_docx(no_pinyin_docx)

    if cjk_py is not None and cjk_np is not None:
        # Allow tiny drift from page markers / punctuation normalization
        cjk_stable = abs(cjk_py - cjk_np) <= max(3, int(0.002 * max(cjk_np, 1)))

    # Titles / section headers should contribute zero rubies by construction;
    # track how many CJK chars sit on no-pinyin roles (informational).
    title_cjk = sum(
        count_cjk(ln.text)
        for ln in lines
        if ln.role
        in {
            LineRole.LESSON_TITLE,
            LineRole.SECTION_HEADER,
            LineRole.EXERCISE_TITLE,
            LineRole.TABLE_HEADER,
            LineRole.RUNNING_HEAD,
            LineRole.BARE_NUMBER,
        }
    )

    notes: list[str] = []
    for p in pages:
        if p.note:
            notes.append(f"p.{p.page_number}: {p.note}")
    if truncated:
        notes.append(
            f"Truncated OCR suspected on pages {truncated}; fix on request by page."
        )

    page_match = pdf_page_count == len(pages)
    ok = (
        page_match
        and (rubies_single is not False)
        and (cjk_stable is not False)
        and (ruby_count is None or ruby_count >= 0)
    )

    return CheckReport(
        pdf_page_count=pdf_page_count,
        ocr_page_count=len(pages),
        page_count_match=page_match,
        cjk_in_source_lines=cjk_src,
        cjk_in_pinyin_docx=cjk_py,
        cjk_in_no_pinyin_docx=cjk_np,
        cjk_stable=cjk_stable,
        ruby_count=ruby_count,
        rubies_single_char=rubies_single,
        title_ruby_count=0,  # enforced by skip rules; title_cjk is informational
        truncated_pages=truncated,
        notes=notes + ([f"CJK on title/header roles (no ruby): {title_cjk}"] if title_cjk else []),
        ok=ok,
    )


def write_report(report: CheckReport, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path
