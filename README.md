# Chinese Textbook OCR → Word (with pinyin)

Scanned (image-only) Chinese textbook PDFs → editable `.docx` with per-character **OOXML ruby pinyin** on body text. Titles / section headers stay bare Chinese (no pinyin).

## Desired result

- One editable Word file: Chinese + English in original reading order
- Body Chinese: one tone-marked syllable above each CJK character (`rubyAlign=center`, ~10–12 pt)
- No invented content; source typos kept
- No extra pinyin on vocab rows that already have a 拼音 column

## Layout

```
internal/     ← put source PDFs here (pipeline reads only this tree)
docs/         ← 001-textbook.docx / 001-textbook-no-pinyin.docx
reports/      ← JSON quality report
cache/        ← page PNGs + OCR JSON
src/textbook_ocr/
```

## Setup

```bash
cd "Chinese Textbook V1"
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

# Install at least one OCR engine (Paddle preferred for Chinese):
pip install "paddleocr" "paddlepaddle"    # or:
pip install easyocr                       # or:
pip install pytesseract                   # + brew install tesseract tesseract-lang
```

> PDF rendering uses **pypdfium2** (wheels work on new Python). On Python 3.14, prefer **Tesseract** / **EasyOCR** if Paddle wheels are unavailable.

## Usage

## Lesson 1 定稿路径（推荐）

参考版质量来自 **整理好的 OCR 文稿 → Word 注音**，不要把扫描原图塞进 docx。

```bash
python -m textbook_ocr.from_md internal/lesson001/001-ocr-text.md --stem 001-textbook
```

- `docs/001-textbook.docx` / `docs/001-textbook-pinyin.docx`
- `docs/001-textbook-no-pinyin.docx`
- 文稿：`internal/lesson001/001-ocr-text.md`

## AI 扫页草稿（智增增）

`.env.local` 配置 `ZHIZENGZENG_*` 后：

```bash
python -m textbook_ocr --from-internal 汉语口语速成-基础篇-上册-第3版.pdf \
  --stem draft --page-from 12 --page-to 21 --no-page-images
```

AI 适合出草稿；定稿请整理成 `001-ocr-text.md` 风格再 `from_md`。

### Useful flags

| Flag | Meaning |
|------|---------|
| `--ocr auto\|paddle\|easyocr\|tesseract` | Engine selection |
| `--page-from N --page-to M` | Partial run (1-based) |
| `--force-reocr` | Ignore OCR cache |
| `--no-pinyin` | Only write `*-no-pinyin.docx` |
| `--phonetic-pt 10 --base-pt 12` | Ruby sizes |

### Spot-check relayout (after you review)

```bash
python -m textbook_ocr.relayout docs/001-textbook.docx --body-pt 12 --phonetic-pt 10
```

## Skip rules (no pinyin)

- Lesson titles (`第一课`, `Lesson 1`, …)
- Section headers: 生词 / 专名 / 课文 / 注释 / 练习 / 会话 / …
- Exercise titles (`一、…`)
- Bare section numbers, running heads, table headers
- Vocab rows that already show a pinyin column

Illustrations/comics: OCR captions only (drawings are not transcribed).

## Checks (report JSON)

- Page count matches PDF (or selected range)
- CJK count stable vs `*-no-pinyin.docx`
- Every ruby base is a **single** CJK character
- Titles/headers receive zero rubies by classification

Truncated OCR pages are listed in the report; re-run with `--page-from/--page-to --force-reocr` to repair.

## Preference / print best practice

See **`preferences.md`** (follow for every later lesson).

| Role | Font | Size |
|------|------|------|
| Body Chinese | **SimSun**（宋体） | **12 pt** (+ tracking under ruby) |
| Titles / sections | **SimHei**（黑体） | 16 / 13 pt |
| English + ruby pinyin | **Times New Roman** | pinyin **8 pt**（须明显小于汉字） |

Ruby: `rubyAlign=center`, `hpsRaise≈28`, 汉字字距约 +4pt，避免拼音挤叠。Titles without pinyin; body per-character tone marks. Final docx: no embedded page scans.

```bash
python -m textbook_ocr.from_md internal/lesson001/001-ocr-text.md --stem 001-textbook
```

> Mac Word: SimSun/SimHei usually map to 宋体/黑体; if missing, install 华文宋体/黑体 or use system Songti SC / Heiti SC only as a local override—not as the project default.