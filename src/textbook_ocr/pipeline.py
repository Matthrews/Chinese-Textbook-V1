"""End-to-end: PDF → page images → OCR → .docx (+ no-pinyin backup)."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

from .checks import CheckReport, build_report, write_report
from .config import DOCS_DIR, INTERNAL_DIR, REPORTS_DIR, PipelineOptions, ensure_dirs
from .docx_builder import build_document_from_blocks, save_document
from .ai_page import recognize_pages_with_ai
from .faithful import build_faithful_document_blocks
from .layout import build_document_blocks, flatten_blocks_to_lines
from .ocr import OcrLine, OcrPage, ocr_images
from .pdf_render import render_pdf_pages
from .pinyin_ruby import count_cjk


@dataclass
class PipelineResult:
    source_pdf: Path
    internal_pdf: Path
    pinyin_docx: Path | None
    no_pinyin_docx: Path | None
    report_path: Path
    report: CheckReport


def copy_to_internal(pdf_path: Path, dest_name: str | None = None) -> Path:
    """Workers/OCR only see files under internal/."""
    ensure_dirs()
    pdf_path = pdf_path.resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)
    name = dest_name or pdf_path.name
    dest = INTERNAL_DIR / name
    if pdf_path.resolve() != dest.resolve():
        shutil.copy2(pdf_path, dest)
    return dest


def default_stem(pdf_path: Path) -> str:
    return pdf_path.stem


def run_pipeline(
    pdf_path: Path,
    *,
    output_stem: str | None = None,
    options: PipelineOptions | None = None,
    copy_source: bool = True,
) -> PipelineResult:
    options = options or PipelineOptions()
    ensure_dirs()

    pdf_path = pdf_path.resolve()
    internal_pdf = copy_to_internal(pdf_path) if copy_source else pdf_path
    if not internal_pdf.exists():
        raise FileNotFoundError(
            f"PDF not found at {internal_pdf}. Place the source under internal/ first."
        )

    stem = output_stem or default_stem(internal_pdf)

    images, meta = render_pdf_pages(
        internal_pdf,
        dpi=options.dpi,
        page_from=options.page_from,
        page_to=options.page_to,
    )

    mode = (options.mode or "ai").lower()
    engine = (options.ocr_engine or "ai").lower()
    raw_ai: list = []

    if mode == "ai" or engine == "ai":
        blocks, raw_ai = recognize_pages_with_ai(
            images,
            force=options.force_reocr,
            embed_images=options.embed_page_images,
        )
        # Synthetic OcrPage list for checks (CJK / page count)
        pages = []
        for i, img in enumerate(images):
            m = __import__("re").search(r"(\d+)", img.stem)
            pn = int(m.group(1)) if m else i + 1
            texts = [
                b.line.text
                for b in blocks
                if b.page_number == pn and b.line and b.line.text
            ]
            for b in blocks:
                if b.page_number == pn and b.kind.value == "table":
                    for row in b.rows:
                        texts.append("\t".join(c.text for c in row))
            pages.append(
                OcrPage(
                    page_index=i,
                    page_number=pn,
                    width=0,
                    height=0,
                    lines=[OcrLine(text=t) for t in texts if t],
                    engine="ai",
                )
            )
        if raw_ai:
            (REPORTS_DIR / f"{stem}-ai-raw.json").write_text(
                json.dumps(raw_ai, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    else:
        pages = ocr_images(
            images,
            engine_name=engine,
            lang=options.lang,
            force=options.force_reocr,
        )
        if mode == "structured":
            blocks = build_document_blocks(pages)
        else:
            if options.embed_page_images:
                blocks = build_faithful_document_blocks(pages, images)
            else:
                from .faithful import build_faithful_page_blocks
                from .layout import BlockKind, DocBlock

                blocks = []
                for page in pages:
                    blocks.extend(build_faithful_page_blocks(page, image_path=None))
                    blocks.append(
                        DocBlock(kind=BlockKind.PAGE_BREAK, page_number=page.page_number)
                    )

    lines = flatten_blocks_to_lines(blocks)

    dump = []
    for b in blocks:
        if b.kind.value == "page_image":
            dump.append(
                {
                    "kind": "page_image",
                    "page": b.page_number,
                    "image": str(b.image_path) if b.image_path else None,
                }
            )
        elif b.kind.value == "para" and b.line and b.line.text:
            dump.append(
                {
                    "kind": "para",
                    "page": b.page_number,
                    "role": b.line.role.value,
                    "add_pinyin": b.line.add_pinyin,
                    "text": b.line.text,
                }
            )
        elif b.kind.value == "table":
            dump.append(
                {
                    "kind": "table",
                    "page": b.page_number,
                    "has_pinyin_column": b.has_pinyin_column,
                    "rows": [[c.text for c in row] for row in b.rows],
                }
            )
    (REPORTS_DIR / f"{stem}-lines.json").write_text(
        json.dumps(dump, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    pinyin_path: Path | None = None
    no_pinyin_path: Path | None = None

    if options.keep_no_pinyin_backup or not options.add_pinyin:
        no_doc = build_document_from_blocks(
            blocks, style=options.ruby, with_pinyin=False, title=""
        )
        no_pinyin_path = save_document(no_doc, DOCS_DIR / f"{stem}-no-pinyin.docx")

    if options.add_pinyin:
        py_doc = build_document_from_blocks(
            blocks, style=options.ruby, with_pinyin=True, title=""
        )
        pinyin_path = save_document(py_doc, DOCS_DIR / f"{stem}.docx")

    report = build_report(
        pdf_page_count=meta["page_count"]
        if options.page_from is None and options.page_to is None
        else meta["rendered"],
        pages=pages,
        lines=lines,
        pinyin_docx=pinyin_path,
        no_pinyin_docx=no_pinyin_path,
    )
    report.notes.append(
        f"mode={mode}; ocr={engine}; embed_page_images={options.embed_page_images}; "
        f"cjk_chars≈{sum(count_cjk(ln.text) for ln in lines)}"
    )
    report_path = write_report(report, REPORTS_DIR / f"{stem}-report.json")

    return PipelineResult(
        source_pdf=pdf_path,
        internal_pdf=internal_pdf,
        pinyin_docx=pinyin_path,
        no_pinyin_docx=no_pinyin_path,
        report_path=report_path,
        report=report,
    )
