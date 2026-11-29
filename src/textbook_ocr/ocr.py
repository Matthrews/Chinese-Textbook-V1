"""Multi-engine OCR for Chinese + English textbook pages."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tqdm import tqdm

from .config import CACHE_DIR


@dataclass
class OcrLine:
    text: str
    confidence: float = 1.0
    bbox: list[list[float]] | None = None  # [[x,y], ...]
    # Rough layout hints from vertical position / size
    y_center: float = 0.0
    x_left: float = 0.0
    height: float = 0.0


@dataclass
class OcrPage:
    page_index: int  # 0-based
    page_number: int  # 1-based
    width: int
    height: int
    lines: list[OcrLine] = field(default_factory=list)
    engine: str = ""
    truncated: bool = False
    note: str = ""

    @property
    def plain_text(self) -> str:
        return "\n".join(ln.text for ln in self.lines if ln.text.strip())


class OcrEngine(ABC):
    name: str = "base"

    @abstractmethod
    def recognize(self, image_path: Path) -> list[OcrLine]:
        ...


def _bbox_stats(bbox: list[list[float]] | None) -> tuple[float, float, float]:
    if not bbox:
        return 0.0, 0.0, 0.0
    ys = [p[1] for p in bbox]
    xs = [p[0] for p in bbox]
    return (sum(ys) / len(ys), min(xs), max(ys) - min(ys))


class PaddleOcrEngine(OcrEngine):
    name = "paddle"

    def __init__(self, lang: str = "ch") -> None:
        from paddleocr import PaddleOCR

        # use_angle_cls helps skewed textbook scans
        self._ocr = PaddleOCR(use_angle_cls=True, lang=lang, show_log=False)

    def recognize(self, image_path: Path) -> list[OcrLine]:
        result = self._ocr.ocr(image_path.as_posix(), cls=True)
        lines: list[OcrLine] = []
        if not result:
            return lines
        # PaddleOCR returns [page_result]; page_result is list of [bbox, (text, conf)]
        page = result[0] if result and isinstance(result[0], list) else result
        if not page:
            return lines
        for item in page:
            if not item:
                continue
            bbox, (text, conf) = item[0], item[1]
            y, x, h = _bbox_stats(bbox)
            lines.append(
                OcrLine(
                    text=text or "",
                    confidence=float(conf or 0),
                    bbox=bbox,
                    y_center=y,
                    x_left=x,
                    height=h,
                )
            )
        lines.sort(key=lambda ln: (round(ln.y_center / 8), ln.x_left))
        return lines


class EasyOcrEngine(OcrEngine):
    name = "easyocr"

    def __init__(self) -> None:
        import easyocr

        self._reader = easyocr.Reader(["ch_sim", "en"], gpu=False)

    def recognize(self, image_path: Path) -> list[OcrLine]:
        raw = self._reader.readtext(image_path.as_posix())
        lines: list[OcrLine] = []
        for bbox, text, conf in raw:
            y, x, h = _bbox_stats(bbox)
            lines.append(
                OcrLine(
                    text=text or "",
                    confidence=float(conf or 0),
                    bbox=[[float(p[0]), float(p[1])] for p in bbox],
                    y_center=y,
                    x_left=x,
                    height=h,
                )
            )
        lines.sort(key=lambda ln: (round(ln.y_center / 8), ln.x_left))
        return lines


class VisionOcrEngine(OcrEngine):
    """macOS Vision framework — works on Python 3.14 without torch/paddle."""

    name = "vision"

    def __init__(self) -> None:
        import Vision  # noqa: F401
        from Foundation import NSURL  # noqa: F401
        from Quartz import (  # noqa: F401
            CGImageSourceCreateWithURL,
            CGImageSourceCreateImageAtIndex,
        )

        self._Vision = Vision
        self._NSURL = NSURL
        self._CGImageSourceCreateWithURL = CGImageSourceCreateWithURL
        self._CGImageSourceCreateImageAtIndex = CGImageSourceCreateImageAtIndex

    def recognize(self, image_path: Path) -> list[OcrLine]:
        from PIL import Image

        with Image.open(image_path) as im:
            w, h = im.size

        url = self._NSURL.fileURLWithPath_(image_path.resolve().as_posix())
        src = self._CGImageSourceCreateWithURL(url, None)
        if src is None:
            return []
        cg = self._CGImageSourceCreateImageAtIndex(src, 0, None)
        if cg is None:
            return []

        req = self._Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(self._Vision.VNRequestTextRecognitionLevelAccurate)
        # zh-Hans + en for Chinese textbooks
        try:
            req.setRecognitionLanguages_(["zh-Hans", "en-US"])
            req.setUsesLanguageCorrection_(True)
        except Exception:  # noqa: BLE001
            pass

        handler = self._Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(
            cg, None
        )
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            return []

        lines: list[OcrLine] = []
        for obs in req.results() or []:
            cand = obs.topCandidates_(1)
            if not cand:
                continue
            text = str(cand[0].string() or "").strip()
            if not text:
                continue
            conf = float(cand[0].confidence() or 0.0)
            # Vision bbox is normalized (origin bottom-left)
            bb = obs.boundingBox()
            x0 = float(bb.origin.x) * w
            y0 = (1.0 - float(bb.origin.y) - float(bb.size.height)) * h
            x1 = x0 + float(bb.size.width) * w
            y1 = y0 + float(bb.size.height) * h
            bbox = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
            lines.append(
                OcrLine(
                    text=text,
                    confidence=conf,
                    bbox=bbox,
                    y_center=(y0 + y1) / 2,
                    x_left=x0,
                    height=y1 - y0,
                )
            )
        lines.sort(key=lambda ln: (round(ln.y_center / 12), ln.x_left))
        return lines


class TesseractOcrEngine(OcrEngine):
    name = "tesseract"

    def __init__(self, lang: str = "chi_sim+eng") -> None:
        import shutil

        import pytesseract
        from PIL import Image

        if not shutil.which("tesseract"):
            raise RuntimeError("tesseract binary not found on PATH")
        self._pytesseract = pytesseract
        self._Image = Image
        self._lang = lang

    def recognize(self, image_path: Path) -> list[OcrLine]:
        img = self._Image.open(image_path)
        data = self._pytesseract.image_to_data(
            img, lang=self._lang, output_type=self._pytesseract.Output.DICT
        )
        # Group by line number
        buckets: dict[tuple[int, int], list[tuple[int, str, float, int, int, int, int]]] = {}
        n = len(data["text"])
        for i in range(n):
            text = (data["text"][i] or "").strip()
            if not text:
                continue
            key = (data["block_num"][i], data["line_num"][i])
            buckets.setdefault(key, []).append(
                (
                    data["left"][i],
                    text,
                    float(data["conf"][i]) if data["conf"][i] != "-1" else 0.0,
                    data["left"][i],
                    data["top"][i],
                    data["width"][i],
                    data["height"][i],
                )
            )
        lines: list[OcrLine] = []
        for items in buckets.values():
            items.sort(key=lambda t: t[0])
            text = "".join(t[1] for t in items) if _mostly_cjk("".join(t[1] for t in items)) else " ".join(
                t[1] for t in items
            )
            # Prefer joining CJK without spaces, Latin with spaces
            parts = [t[1] for t in items]
            text = _join_mixed(parts)
            conf = sum(t[2] for t in items) / max(len(items), 1)
            left = min(t[3] for t in items)
            top = min(t[4] for t in items)
            right = max(t[3] + t[5] for t in items)
            bottom = max(t[4] + t[6] for t in items)
            bbox = [[left, top], [right, top], [right, bottom], [left, bottom]]
            lines.append(
                OcrLine(
                    text=text,
                    confidence=conf / 100.0 if conf > 1 else conf,
                    bbox=bbox,
                    y_center=(top + bottom) / 2,
                    x_left=float(left),
                    height=float(bottom - top),
                )
            )
        lines.sort(key=lambda ln: (round(ln.y_center / 8), ln.x_left))
        return lines


_CJK = re.compile(r"[\u4e00-\u9fff]")


def _mostly_cjk(s: str) -> bool:
    cjk = len(_CJK.findall(s))
    return cjk > 0 and cjk >= len(re.sub(r"\s", "", s)) * 0.4


def _join_mixed(parts: list[str]) -> str:
    if not parts:
        return ""
    out = [parts[0]]
    for p in parts[1:]:
        prev = out[-1]
        if _CJK.search(prev[-1:]) and _CJK.search(p[:1]):
            out.append(p)
        elif prev[-1:].isalnum() and p[:1].isalnum() and not _CJK.search(prev[-1:] + p[:1]):
            out.append(" " + p)
        else:
            out.append(p if not prev[-1:].isspace() else p)
            if not _CJK.search(prev[-1:]) and not _CJK.search(p[:1]) and not prev.endswith(" "):
                out[-1] = " " + p if not p.startswith(" ") else p
    # cleanup double spaces
    return re.sub(r" {2,}", " ", "".join(out)).strip()


def create_engine(name: str = "auto", lang: str = "ch") -> OcrEngine:
    name = (name or "auto").lower()
    errors: list[str] = []

    def try_paddle() -> OcrEngine | None:
        try:
            return PaddleOcrEngine(lang=lang if lang != "chi_sim+eng" else "ch")
        except Exception as e:  # noqa: BLE001
            errors.append(f"paddle: {e}")
            return None

    def try_easy() -> OcrEngine | None:
        try:
            return EasyOcrEngine()
        except Exception as e:  # noqa: BLE001
            errors.append(f"easyocr: {e}")
            return None

    def try_tess() -> OcrEngine | None:
        try:
            tess_lang = "chi_sim+eng" if lang in {"ch", "chinese", "auto"} else lang
            return TesseractOcrEngine(lang=tess_lang)
        except Exception as e:  # noqa: BLE001
            errors.append(f"tesseract: {e}")
            return None

    def try_vision() -> OcrEngine | None:
        try:
            return VisionOcrEngine()
        except Exception as e:  # noqa: BLE001
            errors.append(f"vision: {e}")
            return None

    if name == "paddle":
        eng = try_paddle()
        if eng:
            return eng
    elif name == "easyocr":
        eng = try_easy()
        if eng:
            return eng
    elif name == "tesseract":
        eng = try_tess()
        if eng:
            return eng
    elif name == "vision":
        eng = try_vision()
        if eng:
            return eng
    else:
        # Prefer paddle/easyocr when available; Vision is solid on modern macOS + Py3.14
        for factory in (try_paddle, try_easy, try_vision, try_tess):
            eng = factory()
            if eng:
                return eng

    raise RuntimeError(
        "No OCR engine available. Install paddleocr/easyocr, tesseract, "
        "or pyobjc-framework-Vision (macOS). "
        + " | ".join(errors)
    )


def ocr_cache_path(image_path: Path, engine_name: str) -> Path:
    out_dir = CACHE_DIR / "ocr" / engine_name
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / f"{image_path.stem}.json"


def _serialize_page(page: OcrPage) -> dict[str, Any]:
    return {
        "page_index": page.page_index,
        "page_number": page.page_number,
        "width": page.width,
        "height": page.height,
        "engine": page.engine,
        "truncated": page.truncated,
        "note": page.note,
        "lines": [asdict(ln) for ln in page.lines],
    }


def _deserialize_page(data: dict[str, Any]) -> OcrPage:
    lines = [OcrLine(**ln) for ln in data.get("lines", [])]
    return OcrPage(
        page_index=data["page_index"],
        page_number=data["page_number"],
        width=data["width"],
        height=data["height"],
        lines=lines,
        engine=data.get("engine", ""),
        truncated=bool(data.get("truncated")),
        note=data.get("note", ""),
    )


def ocr_images(
    images: list[Path],
    engine_name: str = "auto",
    lang: str = "ch",
    force: bool = False,
) -> list[OcrPage]:
    from PIL import Image

    engine = create_engine(engine_name, lang=lang)
    pages: list[OcrPage] = []

    for idx, img_path in enumerate(tqdm(images, desc=f"OCR ({engine.name})", unit="page")):
        # page number from filename page-0001.png
        m = re.search(r"(\d+)", img_path.stem)
        page_number = int(m.group(1)) if m else idx + 1
        cache = ocr_cache_path(img_path, engine.name)

        if cache.exists() and not force:
            page = _deserialize_page(json.loads(cache.read_text(encoding="utf-8")))
            pages.append(page)
            continue

        with Image.open(img_path) as im:
            w, h = im.size

        lines = engine.recognize(img_path)
        truncated = False
        note = ""
        # Heuristic: nearly empty page that is not blank-looking
        text_len = sum(len(ln.text) for ln in lines)
        if text_len < 8 and h > 500:
            truncated = True
            note = "Possible truncated/failed OCR (very little text detected)."

        page = OcrPage(
            page_index=idx,
            page_number=page_number,
            width=w,
            height=h,
            lines=lines,
            engine=engine.name,
            truncated=truncated,
            note=note,
        )
        cache.write_text(
            json.dumps(_serialize_page(page), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        pages.append(page)

    return pages
