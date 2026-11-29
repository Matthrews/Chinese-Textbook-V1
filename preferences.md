# Preferences — Chinese textbook Word (print)

## Typography (required for all future lessons)

Print-first fonts so Word prints clearly on Windows/Mac:

| Role | Font | Size |
|------|------|------|
| Body Chinese | **SimSun**（宋体） | **12 pt** |
| Titles / section headers | **SimHei**（黑体） | title ~16 pt / section ~13 pt |
| English body | **Times New Roman** | ~12 pt |
| Ruby pinyin (above hanzi) | **Times New Roman Bold** (face name) | **10 pt**, centered |
| Vocab-table 拼音 column | **Times New Roman** (regular) | **11 pt**, syllables separated by spaces |

Ruby OOXML: `rubyAlign=center`, `hps=20` (10 pt), `hpsRaise=30`, `hpsBaseText=24` (12 pt). Phonetic uses font **Times New Roman Bold** + `w:b` (Word often ignores `w:b` alone on ruby).

To stop syllables colliding under ruby: expand each ruby base with `w:spacing` ≈ **4 pt** (`cjk_spacing_twips=80`).

Vocab table 拼音 column: insert a **space between syllables** (`wèi le`, `zhí yuán`) — not letter-spacing, not bold.

Body line spacing with pinyin: **1.65**.

Do **not** use Arial / PingFang / screen UI fonts for deliverable `.docx`.
Do **not** set ruby pinyin ≥ body size (causes the “挤在一起” overflow).

## Pinyin rules

- Body Chinese: per-character tone-mark ruby.
- **No** pinyin on: lesson titles, section headers（生词/专名/课文/注释/练习/会话…）, exercise titles（一、…）, bare block numbers, running heads/footers, table headers, vocab **词语** + **拼音** columns when a 拼音 column already exists.
- Keep source typos; do not invent content.

## Deliverable workflow

1. Curate OCR into markdown like `internal/lesson001/001-ocr-text.md`.
2. Build Word: `python -m textbook_ocr.from_md <ocr.md> --stem 00N-textbook`.
3. Deliver `docs/00N-textbook.docx` (+ `-pinyin` alias + `-no-pinyin` backup).
4. Do **not** embed page-scan images in the final docx.
5. Do **not** print OCR running heads/footers in body (`4 · 第 1 课　上册 · Vol. 1`, `认识一下 · 3`, …). Footer: left `Author: Jansen Zhu`; right English only (`Vol. 1`) + Word auto PAGE.

AI page scan (`--mode ai`) is for drafts only; finalize via markdown → `from_md`.

## References

- Workflow: `internal/lesson001/textbook-pdf-to-docx.md`
- Lesson 1 gold OCR: `internal/lesson001/001-ocr-text.md`
- Relayout notes: `internal/lesson001/001-pinyin-relayout.md`
