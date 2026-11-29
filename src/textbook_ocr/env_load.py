"""Load .env.local / .env without printing secrets."""

from __future__ import annotations

import os
from pathlib import Path

from .config import ROOT


def load_env(dotenv_path: Path | None = None) -> Path | None:
    """
    Load KEY=VALUE lines into os.environ (does not override existing).
    Prefer .env.local then .env under project root.
    """
    candidates = []
    if dotenv_path is not None:
        candidates.append(dotenv_path)
    candidates.extend([ROOT / ".env.local", ROOT / ".env"])

    loaded: Path | None = None
    for path in candidates:
        if not path.exists():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip("'").strip('"')
            if key and key not in os.environ:
                os.environ[key] = val
        loaded = path
        break
    return loaded


def zhizengzeng_settings() -> dict[str, str]:
    load_env()
    key = os.environ.get("ZHIZENGZENG_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
    base = (
        os.environ.get("ZHIZENGZENG_API_BASE")
        or os.environ.get("OPENAI_API_BASE")
        or "https://api.zhizengzeng.com/v1"
    ).rstrip("/")
    model = (
        os.environ.get("ZHIZENGZENG_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or "gpt-4o-mini"
    )
    if not key or key.startswith("YOUR_"):
        raise RuntimeError(
            "Missing API key. Set ZHIZENGZENG_API_KEY in .env.local "
            "(OpenAI-compatible 智增增)."
        )
    return {"api_key": key, "api_base": base, "model": model}
