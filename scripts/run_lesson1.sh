#!/usr/bin/env bash
# Example: Lesson 1 textbook PDF → docs/001-textbook.docx
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
# Prefer project venv if present
if [[ -f .venv/bin/activate ]]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi

PDF="${1:-internal/001-textbook.pdf}"
if [[ ! -f "$PDF" ]]; then
  echo "Missing PDF: $PDF" >&2
  echo "Copy your scanned lesson PDF to internal/001-textbook.pdf first." >&2
  exit 1
fi

python -m textbook_ocr --from-internal "$(basename "$PDF")" --stem 001-textbook "$@"
