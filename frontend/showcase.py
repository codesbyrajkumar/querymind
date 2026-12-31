import json
from pathlib import Path

import streamlit as st

from backend.app.core.config import PROJECT_ROOT
from scripts.build_showcase_runs import build_showcase_runs

DEFAULT_SHOWCASE_PATH = PROJECT_ROOT / "docs" / "showcase_runs.json"


@st.cache_data
def _read_showcase_json(path_str: str, mtime_ns: int) -> list[dict[str, object]]:
    content = Path(path_str).read_text(encoding="utf-8")
    parsed = json.loads(content)
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def load_showcase_runs(
    path: Path | None = None,
    allow_live_build: bool = False,
    warehouse_path: Path | None = None,
) -> list[dict[str, object]]:
    target = path if path is not None else DEFAULT_SHOWCASE_PATH
    if target.exists():
        try:
            return _read_showcase_json(str(target), target.stat().st_mtime_ns)
        except (OSError, ValueError):
            return []
    if allow_live_build:
        return build_showcase_runs(warehouse_path=warehouse_path, mode="deterministic")
    return []