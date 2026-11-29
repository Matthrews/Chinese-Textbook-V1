"""Render PDF pages to PNG (pypdfium2 preferred; PyMuPDF optional fallback)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tqdm import tqdm

from .config import CACHE_DIR


def pdf_fingerprint(pdf_path: Path) -> str:
    h = hashlib.sha1()
    with pdf_path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def page_cache_dir(pdf_path: Path, dpi: int) -> Path:
    key = f"{pdf_path.stem}_{pdf_fingerprint(pdf_path)}_dpi{dpi}"
    out = CACHE_DIR / "pages" / key
    out.mkdir(parents=True, exist_ok=True)
    return out


def _open_pdfium(pdf_path: Path):
    import pypdfium2 as pdfium

    return pdfium.PdfDocument(pdf_path.as_posix())


def _render_pdfium(
    pdf_path: Path,
    cache: Path,
    dpi: int,
    start: int,
    end: int,
) -> list[Path]:
    scale = dpi / 72.0
    doc = _open_pdfium(pdf_path)
    images: list[Path] = []
    try:
        for i in tqdm(range(start, end), desc="Render PDF (pdfium)", unit="page"):
            out = cache / f"page-{i + 1:04d}.png"
            if not out.exists():
                page = doc[i]
                bitmap = page.render(scale=scale)
                pil = bitmap.to_pil()
                pil.save(out.as_posix(), format="PNG")
            images.append(out)
    finally:
        doc.close()
    return images


def _render_fitz(
    pdf_path: Path,
    cache: Path,
    dpi: int,
    start: int,
    end: int,
) -> list[Path]:
    import fitz

    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    doc = fitz.open(pdf_path)
    images: list[Path] = []
    try:
        for i in tqdm(range(start, end), desc="Render PDF (fitz)", unit="page"):
            out = cache / f"page-{i + 1:04d}.png"
            if not out.exists():
                pix = doc.load_page(i).get_pixmap(matrix=matrix, alpha=False)
                pix.save(out.as_posix())
            images.append(out)
    finally:
        doc.close()
    return images


def render_pdf_pages(
    pdf_path: Path,
    dpi: int = 300,
    page_from: int | None = None,
    page_to: int | None = None,
) -> tuple[list[Path], dict]:
    """
    Render PDF pages to PNG. Returns (image_paths, meta).
    page_from / page_to are 1-based inclusive.
    """
    pdf_path = pdf_path.resolve()
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    cache = page_cache_dir(pdf_path, dpi)
    meta_path = cache / "meta.json"

    engine = "pypdfium2"
    n: int
    try:
        doc = _open_pdfium(pdf_path)
        try:
            n = len(doc)
        finally:
            doc.close()
    except Exception:
        try:
            import fitz
        except ImportError as e:
            raise RuntimeError(
                "Need pypdfium2 (preferred) or pymupdf to render PDFs. pip install pypdfium2"
            ) from e
        engine = "pymupdf"
        doc = fitz.open(pdf_path)
        try:
            n = doc.page_count
        finally:
            doc.close()

    start = (page_from or 1) - 1
    end = page_to or n
    if start < 0 or end > n or start >= end:
        raise ValueError(f"Invalid page range {page_from}-{page_to} for {n}-page PDF")

    if engine == "pypdfium2":
        images = _render_pdfium(pdf_path, cache, dpi, start, end)
    else:
        images = _render_fitz(pdf_path, cache, dpi, start, end)

    meta = {
        "pdf": str(pdf_path),
        "page_count": n,
        "rendered": len(images),
        "page_from": start + 1,
        "page_to": end,
        "dpi": dpi,
        "engine": engine,
        "images": [p.name for p in images],
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return images, meta
