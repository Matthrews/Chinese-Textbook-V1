"""CLI: curated OCR markdown → docs/*.docx with reference-quality ruby."""

from __future__ import annotations

import argparse
from pathlib import Path

from .config import DOCS_DIR, ensure_dirs
from .docx_builder import count_cjk_in_docx, count_rubies_in_docx, ruby_bases_are_single_char
from .md_lesson import export_lesson_from_markdown


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build textbook docx from OCR markdown")
    ap.add_argument("markdown", type=Path, help="Path to 001-ocr-text.md style file")
    ap.add_argument("--stem", default="001-textbook", help="Output stem under docs/")
    args = ap.parse_args(argv)
    ensure_dirs()
    out = DOCS_DIR / f"{args.stem}.docx"
    np = DOCS_DIR / f"{args.stem}-no-pinyin.docx"
    alias = DOCS_DIR / f"{args.stem}-pinyin.docx"
    export_lesson_from_markdown(
        args.markdown, out, also_no_pinyin=np, also_pinyin_alias=alias
    )
    print(f"docx     : {out}")
    print(f"backup   : {np}")
    print(f"alias    : {alias}")
    print(f"rubies   : {count_rubies_in_docx(out)}")
    print(f"cjk      : {count_cjk_in_docx(out)} (backup {count_cjk_in_docx(np)})")
    print(f"single   : {ruby_bases_are_single_char(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
