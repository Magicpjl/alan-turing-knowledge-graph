from __future__ import annotations

import json
from typing import Any


def merge_provenance(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    merged: list[dict[str, Any]] = []
    for row in rows:
        for prov in row.get("provenance", []):
            key = json.dumps(prov, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            merged.append(prov)
    return merged
