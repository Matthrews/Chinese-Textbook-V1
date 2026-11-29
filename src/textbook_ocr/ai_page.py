"""
AI page recognition via 智增增 (OpenAI-compatible vision chat).

One rendered page image → structured JSON blocks → DocBlock list.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from typing import Any

from tqdm import tqdm

from .config import CACHE_DIR
from .env_load import zhizengzeng_settings
from .layout import BlockKind, DocBlock, TableCell
from .structure import ClassifiedLine, LineRole

SYSTEM_PROMPT = """你是中文教材排版识别助手。用户会给你一页扫描教材图片。
请忠实识别页面上的全部文字（中文+英文），保持阅读顺序，不要编造内容，不要改正原文错字。

特别注意这些排版符号（必须保留）：
1. 课文灰底方块序号 1/2/3 … → type=text_mark, number="1"
2. 注释条目标题：灰底号 + 深色引文条 → type=note_header, number="1", text="引文全文"
3. 文内上标注码 [2]【2】等 → 保留在正文里，写成【2】
4. 示例圆圈号 ①②③ → 保留在 text 开头
5. 生词表等多列表格 → type=table（不要拆成散行）
6. 栏目名：生词/课文/注释/练习/专名 等 → type=section
7. 课标题（第X课…）→ type=title

输出严格 JSON（不要 markdown 代码围栏），格式：
{
  "page_label": "可选，页眉课名等",
  "blocks": [
    {"type":"title","text":"...","pinyin":false},
    {"type":"section","text":"生词","pinyin":false},
    {"type":"text_mark","number":"1"},
    {"type":"note_header","number":"2","text":"是公司派我来学习的。","pinyin":false},
    {"type":"para","text":"...","pinyin":true},
    {"type":"example","text":"① ……","pinyin":true},
    {"type":"english","text":"...","pinyin":false},
    {"type":"table","has_pinyin_column":true,"rows":[["1","猜","cāi","动","to guess"]]}
  ]
}

规则：
- pinyin=true 表示该段正文汉字需要加注音；标题/栏目/已有拼音列的表格/纯英文 = false
- table.has_pinyin_column=true 时单元格不加注音
- 插图只识别图注文字，不描述图画
- 若某区域看不清，仍输出可见部分，并在该 block 加 "uncertain": true
"""

USER_PROMPT = (
    "请识别这一页教材内容，按上述 JSON schema 返回。"
    "保留灰底序号、注释标题条、【n】上标和表格结构。"
)


def _image_to_data_url(path: Path, max_side: int = 1800) -> str:
    from io import BytesIO

    from PIL import Image

    with Image.open(path) as im:
        im = im.convert("RGB")
        w, h = im.size
        scale = min(1.0, max_side / max(w, h))
        if scale < 1.0:
            im = im.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=85, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _extract_json(text: str) -> dict[str, Any]:
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    # find outermost object
    start = t.find("{")
    end = t.rfind("}")
    if start < 0 or end <= start:
        raise ValueError(f"No JSON object in model response: {t[:200]!r}")
    return json.loads(t[start : end + 1])


def call_vision_page(
    image_path: Path,
    *,
    force: bool = False,
    retries: int = 3,
    extra_user_hint: str = "",
) -> dict[str, Any]:
    """Call 智增增 vision chat for one page; cache JSON under cache/ai/."""
    settings = zhizengzeng_settings()
    cache_dir = CACHE_DIR / "ai" / settings["model"].replace("/", "_")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"{image_path.stem}.json"

    if cache_path.exists() and not force:
        return json.loads(cache_path.read_text(encoding="utf-8"))

    from openai import OpenAI

    client = OpenAI(api_key=settings["api_key"], base_url=settings["api_base"])
    data_url = _image_to_data_url(image_path)
    user_text = USER_PROMPT
    if extra_user_hint:
        user_text = f"{USER_PROMPT}\n\n{extra_user_hint}"

    last_err: Exception | None = None
    content = ""
    resp = None
    for attempt in range(max(1, retries)):
        try:
            resp = client.chat.completions.create(
                model=settings["model"],
                temperature=0.1,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    },
                ],
                response_format={"type": "json_object"},
            )
            content = resp.choices[0].message.content or ""
            data = _extract_json(content)
            break
        except Exception as e:  # noqa: BLE001 — retry transient/model JSON errors
            last_err = e
            # Strengthen table reminder on retry
            user_text = (
                USER_PROMPT
                + "\n\n重要：生词表必须用 type=table 整表输出（含序号/词语/拼音/词性/英文），"
                "不要把表格行拆成 text_mark。只返回合法 JSON。"
                + (f"\n{extra_user_hint}" if extra_user_hint else "")
            )
            if attempt + 1 >= retries:
                raise
    else:
        raise RuntimeError(f"AI OCR failed for {image_path.name}: {last_err}")

    data["_meta"] = {
        "model": settings["model"],
        "image": image_path.name,
        "usage": {
            "prompt_tokens": getattr(resp.usage, "prompt_tokens", None) if resp else None,
            "completion_tokens": getattr(resp.usage, "completion_tokens", None) if resp else None,
        },
    }
    cache_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def _role_from_type(t: str) -> LineRole:
    mapping = {
        "title": LineRole.LESSON_TITLE,
        "section": LineRole.SECTION_HEADER,
        "text_mark": LineRole.TEXT_BLOCK_MARK,
        "note_header": LineRole.NOTE_HEADER,
        "example": LineRole.NOTE_EXAMPLE,
        "english": LineRole.ENGLISH,
        "para": LineRole.BODY,
        "caption": LineRole.CAPTION,
    }
    return mapping.get(t, LineRole.BODY)


def ai_json_to_blocks(
    data: dict[str, Any],
    page_number: int,
    image_path: Path | None = None,
    *,
    embed_image: bool = True,
) -> list[DocBlock]:
    blocks: list[DocBlock] = []
    if embed_image and image_path is not None and image_path.exists():
        blocks.append(
            DocBlock(
                kind=BlockKind.PAGE_IMAGE,
                page_number=page_number,
                image_path=image_path,
            )
        )

    for raw in data.get("blocks") or []:
        if not isinstance(raw, dict):
            continue
        typ = str(raw.get("type") or "para").lower()
        text_preview = str(raw.get("text") or "")
        has_cjk = bool(re.search(r"[\u4e00-\u9fff]", text_preview))
        if "pinyin" in raw:
            pinyin_flag = bool(raw.get("pinyin"))
        elif typ in {"para", "example", "caption"} and has_cjk:
            pinyin_flag = True
        elif typ in {"title", "section", "english", "text_mark", "note_header"}:
            pinyin_flag = False
        else:
            pinyin_flag = has_cjk and typ not in {"table"}

        if typ == "table":
            rows_in = raw.get("rows") or []
            has_py = bool(raw.get("has_pinyin_column", True))
            table_rows: list[list[TableCell]] = []
            for row in rows_in:
                if not isinstance(row, list):
                    continue
                cells = [
                    TableCell(text=str(c or ""), add_pinyin=False if has_py else bool(re.search(r"[\u4e00-\u9fff]", str(c or ""))))
                    for c in row
                ]
                table_rows.append(cells)
            if table_rows:
                blocks.append(
                    DocBlock(
                        kind=BlockKind.TABLE,
                        page_number=page_number,
                        rows=table_rows,
                        has_pinyin_column=has_py,
                    )
                )
            continue

        if typ == "text_mark":
            num = str(raw.get("number") or raw.get("text") or "").strip()
            num = re.sub(r"\D", "", num) or num
            text = f"【文{num}】" if num else "【文】"
            role = LineRole.TEXT_BLOCK_MARK
            add_py = False
        elif typ == "note_header":
            num = str(raw.get("number") or "").strip()
            body = str(raw.get("text") or "").strip()
            text = f"【{num}】{body}" if num else body
            role = LineRole.NOTE_HEADER
            add_py = False
        else:
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            role = _role_from_type(typ)
            add_py = bool(
                pinyin_flag
                and role in {LineRole.BODY, LineRole.NOTE_EXAMPLE, LineRole.CAPTION}
            )

        blocks.append(
            DocBlock(
                kind=BlockKind.PARA,
                page_number=page_number,
                line=ClassifiedLine(
                    text=text,
                    role=role,
                    add_pinyin=add_py,
                    page_number=page_number,
                    marker=str(raw.get("number") or ""),
                ),
            )
        )

    return blocks


def recognize_pages_with_ai(
    images: list[Path],
    *,
    force: bool = False,
    embed_images: bool = True,
) -> tuple[list[DocBlock], list[dict[str, Any]]]:
    """Recognize each page image with AI; return doc blocks + raw JSON list."""
    all_blocks: list[DocBlock] = []
    raw_pages: list[dict[str, Any]] = []

    for img in tqdm(images, desc="AI page OCR", unit="page"):
        m = re.search(r"(\d+)", img.stem)
        page_number = int(m.group(1)) if m else len(raw_pages) + 1
        data = call_vision_page(img, force=force)
        raw_pages.append(data)
        all_blocks.extend(
            ai_json_to_blocks(
                data,
                page_number=page_number,
                image_path=img,
                embed_image=embed_images,
            )
        )
        all_blocks.append(DocBlock(kind=BlockKind.PAGE_BREAK, page_number=page_number))

    return all_blocks, raw_pages
