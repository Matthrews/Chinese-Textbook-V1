"""Post-review micro-adjustments: enlarge body, tighten titles, recentre lesson titles."""

from __future__ import annotations

import argparse
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt


def enlarge_body(
    doc: Document,
    body_pt: float = 11.0,
    phonetic_pt: float = 12.0,
    ruby_gap_pt: float = 6.0,
    line_spacing: float = 1.5,
) -> None:
    """Bump plain runs, ruby sizes, and pinyin–hanzi gap."""
    body_hp = int(round(body_pt * 2))
    py_hp = int(round(phonetic_pt * 2))
    raise_hp = int(round((phonetic_pt + ruby_gap_pt) * 2))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

    for p in doc.paragraphs:
        p.paragraph_format.line_spacing = line_spacing
        for r in p.runs:
            if r.font.size is None or r.font.size.pt <= body_pt + 1:
                r.font.size = Pt(body_pt)

    # Adjust ruby properties in XML
    body = doc.element.body
    for ruby in body.findall(".//w:ruby", ns):
        pr = ruby.find("w:rubyPr", ns)
        if pr is None:
            continue
        for tag, val in (
            ("w:hps", str(py_hp)),
            ("w:hpsRaise", str(raise_hp)),
            ("w:hpsBaseText", str(body_hp)),
        ):
            el = pr.find(tag, ns)
            if el is not None:
                el.set(qn("w:val"), val)
        # phonetic run size
        for t_sz in ruby.findall("w:rt/.//w:sz", ns):
            t_sz.set(qn("w:val"), str(py_hp))
        for t_sz in ruby.findall("w:rubyBase/.//w:sz", ns):
            t_sz.set(qn("w:val"), str(body_hp))


def center_titles_matching(doc: Document, predicates: list[str] | None = None) -> int:
    """Center paragraphs whose text starts with lesson/section patterns."""
    import re

    preds = predicates or [r"^第.+课", r"^Lesson\s*\d+", r"^Unit\s*\d+"]
    rx = [re.compile(p) for p in preds]
    n = 0
    for p in doc.paragraphs:
        text = (p.text or "").strip()
        if any(r.match(text) for r in rx):
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Spot-check relayout for textbook docx")
    ap.add_argument("docx", type=Path)
    ap.add_argument("--body-pt", type=float, default=11.0)
    ap.add_argument("--phonetic-pt", type=float, default=12.0)
    ap.add_argument("--ruby-gap-pt", type=float, default=6.0)
    ap.add_argument("--line-spacing", type=float, default=1.5)
    ap.add_argument("-o", "--output", type=Path, default=None)
    args = ap.parse_args(argv)

    doc = Document(args.docx.as_posix())
    enlarge_body(
        doc,
        body_pt=args.body_pt,
        phonetic_pt=args.phonetic_pt,
        ruby_gap_pt=args.ruby_gap_pt,
        line_spacing=args.line_spacing,
    )
    centered = center_titles_matching(doc)
    out = args.output or args.docx
    doc.save(out.as_posix())
    print(f"Saved {out} (centered {centered} title-like paragraphs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
