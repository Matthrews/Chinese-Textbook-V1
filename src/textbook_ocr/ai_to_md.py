"""Convert cached AI page JSON → draft OCR markdown (curate before from_md)."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .config import CACHE_DIR
from .env_load import zhizengzeng_settings


def _esc_cell(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ").strip()


def block_to_md(block: dict[str, Any]) -> list[str]:
    typ = (block.get("type") or "").strip()
    text = (block.get("text") or "").strip()
    out: list[str] = []

    if typ == "title":
        out.append(f"# {text}")
        out.append("")
    elif typ == "section":
        out.append(f"## {text}")
        out.append("")
    elif typ == "text_mark":
        n = block.get("number") or text
        out.append(f"**{n}**")
        out.append("")
    elif typ == "note_header":
        n = block.get("number") or ""
        body = text
        if n and body:
            out.append(f"**{n}　{body}**")
        elif body:
            out.append(f"**{body}**")
        else:
            out.append(f"**{n}**")
        out.append("")
    elif typ == "example":
        out.append(text)
        out.append("")
    elif typ == "english":
        out.append(text)
        out.append("")
    elif typ == "table":
        rows = block.get("rows") or []
        if not rows:
            return out
        # Heuristic header for vocab-like tables
        width = max(len(r) for r in rows)
        first = rows[0]
        looks_header = any(
            str(c).strip() in {"#", "词语", "拼音", "词性", "英文", "号"} for c in first
        )
        if looks_header:
            header = [_esc_cell(str(c)) for c in first]
            data = rows[1:]
        elif width == 5:
            header = ["#", "词语", "拼音", "词性", "英文"]
            data = rows
        elif width == 4:
            header = ["#", "词语", "拼音", "英文"]
            data = rows
        else:
            header = [f"c{i+1}" for i in range(width)]
            data = rows
        out.append("| " + " | ".join(header) + " |")
        out.append("| " + " | ".join(["---"] * len(header)) + " |")
        for r in data:
            cells = [_esc_cell(str(c)) for c in r] + [""] * (len(header) - len(r))
            out.append("| " + " | ".join(cells[: len(header)]) + " |")
        out.append("")
    elif typ in {"para", "caption", "note", ""}:
        if text:
            out.append(text)
            out.append("")
    else:
        if text:
            out.append(text)
            out.append("")
    return out


def pages_json_to_markdown(
    page_jsons: list[tuple[int, dict[str, Any]]],
    *,
    lesson_title: str,
    source_note: str,
) -> str:
    lines: list[str] = [
        f"# OCR extraction: {source_note}",
        "",
        f"Lesson: {lesson_title}",
        "",
        "Notes: Draft from AI page OCR — curate before final from_md.",
        "",
        "---",
        "",
    ]
    for page_no, data in page_jsons:
        lines.append(f"## Page {page_no}")
        lines.append("")
        label = (data.get("page_label") or "").strip()
        if label:
            lines.append(f"*({label})*")
            lines.append("")
        for block in data.get("blocks") or []:
            if isinstance(block, dict):
                lines.extend(block_to_md(block))
        lines.append("---")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def load_cached_pages(page_from: int, page_to: int) -> list[tuple[int, dict[str, Any]]]:
    settings = zhizengzeng_settings()
    cache_dir = CACHE_DIR / "ai" / settings["model"].replace("/", "_")
    out: list[tuple[int, dict[str, Any]]] = []
    for n in range(page_from, page_to + 1):
        path = cache_dir / f"page-{n:04d}.json"
        if not path.exists():
            raise FileNotFoundError(f"Missing AI cache: {path}")
        out.append((n - page_from + 1, json.loads(path.read_text(encoding="utf-8"))))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AI page JSON → draft OCR markdown")
    ap.add_argument("--page-from", type=int, required=True)
    ap.add_argument("--page-to", type=int, required=True)
    ap.add_argument("--lesson", type=str, required=True, help="e.g. 第 2 课　吃点儿什么")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--source", type=str, default="基础篇上册")
    args = ap.parse_args(argv)
    pages = load_cached_pages(args.page_from, args.page_to)
    md = pages_json_to_markdown(
        pages, lesson_title=args.lesson, source_note=f"{args.source} pp.{args.page_from}-{args.page_to}"
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    print(f"wrote {args.out} ({len(pages)} pages)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
