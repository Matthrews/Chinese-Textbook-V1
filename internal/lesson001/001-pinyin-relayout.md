---
cursor:
  subagentId: "bc-d73d7ea0-4229-5aa1-8c87-abd258d460c0"
---

# Pinyin relayout (001)

Rebuilt rubies from `docs/001-textbook-no-pinyin.docx` (not patched from the broken concatenated layout). Screenshot path `f187493a-328e-45b1-a0f3-8e92250640c8.png` was not present on this VM; requirements from the assignment text were applied.

## Outputs

| Path | Role |
|------|------|
| `/cursor/stores/bc-dcc21c6e-f081-427f-8a2c-627da0334bd5/docs/001-textbook.docx` | Main file (rebuilt) |
| `/cursor/stores/bc-dcc21c6e-f081-427f-8a2c-627da0334bd5/docs/001-textbook-pinyin.docx` | Byte-identical mirror |
| `/cursor/stores/bc-dcc21c6e-f081-427f-8a2c-627da0334bd5/docs/001-textbook-no-pinyin.docx` | Untouched backup (0 rubies) |

## Layout

- **Per-character ruby:** each CJK char → its own `<w:ruby>` with tone-marked syllable in `<w:rt>`, base char in `<w:rubyBase>`
- **Alignment:** `w:rubyAlign=center`
- **Size:** phonetic **12 pt** (`hps`/`sz`/`szCs` = 24 half-points); `hpsRaise=36`; `hpsBaseText=22` (~11 pt body)
- **Spaces** (e.g. `飞　龙`) stay as normal runs between separate rubies — they do not merge syllables
- **Wording:** plain text (excluding ruby rt) identical to no-pinyin backup

## Titles skipped (no pinyin)

| Category | Examples |
|----------|----------|
| Lesson title | `第 1 课　认识一下` |
| Section headers | `生词 NEW WORDS`, `● 专名`, `课文 TEXTS`, `注释 NOTES`, `练习 EXERCISES`, `会话 DIALOGUE` |
| Exercise titles | `一、选两个…`, `二、用“一边……”…`, … `七、用本课的生词填空` |
| Standalone section numbers | bare `1` / `2` / `3` (dialogue block labels) |
| Running heads / footers | `认识一下 · 3`, `2 · 第 1 课`, `上册 · Vol. 1`, book-series lines |
| Page / OCR meta | `—— Page N ——`, OCR provenance line, `（插图…）` |
| Table headers | `#`, `词语`, `拼音`, `词性`, `英文` |

Also skipped (same as prior ruby pass): **词语** and **拼音** columns in vocab/专名 tables (pinyin already in the 拼音 column).

## Body kept pinyin

Dialogues, narrative, 注释 explanations, numbered example *sentences* (e.g. `① 天气越来越凉快。`), note quotation lines, exercise item sentences, 会话 lines, exercise word-grid (复习/预习/…).

## Counts

| Check | Result |
|-------|--------|
| Ruby annotations | **1785** (was 1993 before title skip) |
| CJK chars (backup = output) | **2070 = 2070** |
| Unannotated CJK | 285 (titles + vocab 词语 cells) |
| Bad rubies (multi-char base / empty rt / wrong size) | **0** |
| `001-textbook.docx` == `001-textbook-pinyin.docx` | yes |
| python-docx + ZIP integrity | OK |
