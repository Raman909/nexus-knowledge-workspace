"""File-based persistence helpers shared by every store.

- ``store_lock`` is a single process-wide asyncio lock. All store mutations take
  it so concurrent research jobs / chat / uploads cannot interleave a partial
  write across the JSON files. (Requires a single Uvicorn worker.)
- ``atomic_write_json`` writes to a temp file then ``os.replace`` (atomic on the
  same volume), with a retry loop because OneDrive intermittently holds a handle
  during sync and raises PermissionError on replace.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

# Process-wide lock guarding all store mutations.
store_lock = asyncio.Lock()


def load_json(path: str | os.PathLike, default: Any) -> Any:
    p = Path(path)
    if not p.exists():
        return default
    try:
        with open(p, "r", encoding="utf-8") as f:
            content = f.read().strip()
        if not content:
            return default
        return json.loads(content)
    except (json.JSONDecodeError, OSError):
        return default


async def atomic_write_json(path: str | os.PathLike, data: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{p}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if attempt == 4:
                raise
            # OneDrive sync holds the handle; back off and retry.
            await asyncio.sleep(0.2 * (attempt + 1))
