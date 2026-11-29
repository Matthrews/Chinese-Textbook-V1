"""CLI: textbook-ocr / python -m textbook_ocr."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import INTERNAL_DIR, PipelineOptions, RubyStyle, ensure_dirs
from .pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="textbook-ocr",
        description="Scanned Chinese textbook PDF → editable Word with ruby pinyin",
    )
    p.add_argument(
        "pdf",
        nargs="?",
        type=Path,
        help="Source PDF (copied into internal/). If omitted, use --from-internal.",
    )
    p.add_argument(
        "--from-internal",
        type=str,
        default=None,
        help="Filename already in internal/ (e.g. 001-textbook.pdf)",
    )
    p.add_argument(
        "--stem",
        type=str,
        default=None,
        help="Output stem under docs/ (default: PDF stem). Lesson 1 → 001-textbook",
    )
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument(
        "--ocr",
        choices=["ai", "auto", "paddle", "easyocr", "tesseract", "vision"],
        default="ai",
        help="ai=智增增视觉（默认，读 .env.local）",
    )
    p.add_argument("--lang", default="ch", help="OCR language hint (paddle: ch)")
    p.add_argument("--page-from", type=int, default=None, help="1-based inclusive")
    p.add_argument("--page-to", type=int, default=None, help="1-based inclusive")
    p.add_argument(
        "--mode",
        choices=["ai", "faithful", "structured"],
        default="ai",
        help="ai=智增增按页识图（默认）；faithful/structured=本地 OCR",
    )
    p.add_argument(
        "--no-page-images",
        action="store_true",
        help="In faithful mode, do not embed source page scans in the docx",
    )
    p.add_argument("--force-reocr", action="store_true")
    p.add_argument("--no-pinyin", action="store_true", help="Only write *-no-pinyin.docx")
    p.add_argument(
        "--skip-no-pinyin-backup",
        action="store_true",
        help="Do not write *-no-pinyin.docx when building with pinyin",
    )
    p.add_argument(
        "--phonetic-pt",
        type=float,
        default=8.0,
        help="Ruby phonetic size pt (print default: 8; must stay < body)",
    )
    p.add_argument(
        "--base-pt",
        type=float,
        default=12.0,
        help="Ruby base / body size pt (print default: 12)",
    )
    p.add_argument(
        "--ruby-gap-pt",
        type=float,
        default=6.0,
        help="Extra vertical space; raise ≈ phonetic + gap",
    )
    p.add_argument(
        "--cjk-spacing",
        type=float,
        default=4.0,
        help="Extra horizontal tracking after each ruby hanzi (pt)",
    )
    p.add_argument(
        "--line-spacing",
        type=float,
        default=1.65,
        help="Body line spacing when ruby pinyin is present",
    )
    p.add_argument(
        "--east-asia-font",
        default="SimSun",
        help="Body CJK font (print default: SimSun 宋体)",
    )
    p.add_argument(
        "--title-font",
        default="SimHei",
        help="Title/section CJK font (print default: SimHei 黑体)",
    )
    p.add_argument(
        "--latin-font",
        default="Times New Roman",
        help="English font (print default: Times New Roman)",
    )
    p.add_argument(
        "--phonetic-font",
        default="Times New Roman",
        help="Ruby pinyin font (print default: Times New Roman)",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    ensure_dirs()

    if args.from_internal:
        pdf = INTERNAL_DIR / args.from_internal
        copy_source = False
    elif args.pdf:
        pdf = args.pdf
        copy_source = True
    else:
        print(
            "Provide a PDF path or --from-internal NAME.pdf\n"
            f"Place sources in: {INTERNAL_DIR}",
            file=sys.stderr,
        )
        return 2

    if not pdf.exists():
        print(f"PDF not found: {pdf}", file=sys.stderr)
        return 1

    ruby = RubyStyle(
        phonetic_half_points=int(round(args.phonetic_pt * 2)),
        base_half_points=int(round(args.base_pt * 2)),
        raise_half_points=int(round((args.phonetic_pt + args.ruby_gap_pt) * 2)),
        east_asia_font=args.east_asia_font,
        title_east_asia_font=args.title_font,
        latin_font=args.latin_font,
        phonetic_font=args.phonetic_font,
        body_size_pt=args.base_pt,
        body_line_spacing=args.line_spacing,
        cjk_spacing_twips=int(round(args.cjk_spacing * 20)),
    )
    options = PipelineOptions(
        dpi=args.dpi,
        ocr_engine=args.ocr,
        lang=args.lang,
        add_pinyin=not args.no_pinyin,
        keep_no_pinyin_backup=not args.skip_no_pinyin_backup,
        ruby=ruby,
        page_from=args.page_from,
        page_to=args.page_to,
        force_reocr=args.force_reocr,
        mode=args.mode,
        embed_page_images=not args.no_page_images,
    )

    result = run_pipeline(
        pdf,
        output_stem=args.stem,
        options=options,
        copy_source=copy_source,
    )

    print("Done.")
    print(f"  internal : {result.internal_pdf}")
    if result.pinyin_docx:
        print(f"  docx     : {result.pinyin_docx}")
    if result.no_pinyin_docx:
        print(f"  backup   : {result.no_pinyin_docx}")
    print(f"  report   : {result.report_path}")
    print(json.dumps(result.report.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
