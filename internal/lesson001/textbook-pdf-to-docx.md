# Textbook PDF → editable Word (with pinyin)

## When to use
Scanned Chinese textbook PDFs (image-only) that need OCR into editable `.docx` with optional ruby pinyin.

## Desired result
One editable Word file: Chinese + English preserved in original order; body Chinese has per-character pinyin above; titles have no pinyin.

## Steps
1. Copy source PDF into Project store `internal/` (workers cannot see coordinator uploads).
2. OCR all pages (CN + EN). Preserve chapters, tables, dialogues, notes, exercises.
3. Build `.docx` without inventing content; keep source typos; no extra pinyin in vocab columns that already have a 拼音 column.
4. Add OOXML ruby: one syllable per CJK character, tone marks, `rubyAlign=center`, readable phonetic size (~10–12 pt).
5. Skip pinyin on: lesson titles, section headers (生词/专名/课文/注释/练习/会话), exercise titles (`一、`…), bare section numbers, running heads, table headers, vocab 词语+拼音 cells.
6. Deliver `docs/<name>.docx`; keep `*-no-pinyin.docx` backup when useful.
7. Spot-check layout after user review; enlarge/center/relayout as needed.

## Exceptions
- Illustrations/comics: captions only, not drawings.
- Truncated OCR: note in report; fix on request by page.

## Checks
- Page count matches PDF; CJK count stable vs no-pinyin backup; rubies are single-char bases; titles have zero rubies.

## References
- Preference: titles without pinyin; body per-char centered pinyin.
- Lesson 1 outputs: `docs/001-textbook.docx`, `docs/001-textbook-no-pinyin.docx`
