from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import requests

from turing_kg.io_utils import ensure_dir, normalize_name, read_json, stable_id, write_json


TYPE_KEYWORDS = {
    "Person": ("person", "mathematician", "scientist", "logician", "cryptanalyst", "academic", "researcher"),
    "Organization": ("organization", "university", "college", "school", "laboratory", "institute", "agency", "society"),
    "Place": ("city", "town", "district", "village", "county", "place", "park", "region", "site", "location"),
    "Publication": ("paper", "book", "article", "publication", "essay", "manuscript"),
    "Concept": ("concept", "theory", "field", "topic", "problem", "test", "game"),
    "MachineOrSystem": ("machine", "computer", "system", "device", "engine"),
    "Event": ("event", "war", "conference", "project", "episode"),
    "ArchiveItem": ("archive", "collection", "record", "letter", "file", "notebook"),
    "HonorOrLegacy": ("award", "memorial", "honor", "legacy", "law", "note"),
}

SOURCE_AUTHORITY = {
    "wikidata": 0.88,
    "wikipedia": 0.74,
    "dbpedia": 0.7,
}


class ExternalEntityResolver:
    def __init__(
        self,
        cache_dir: str | Path,
        *,
        enabled: bool = False,
        refresh: bool = False,
        timeout: int = 10,
    ) -> None:
        self.cache_dir = ensure_dir(cache_dir)
        self.enabled = enabled
        self.refresh = refresh
        self.timeout = timeout

    def lookup(self, mention: str, *, expected_type: str | None = None, limit: int = 6) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        cache_path = self._cache_path(mention, expected_type)
        cached = read_json(cache_path, default=[]) or []
        if cached and not self.refresh:
            return list(cached)
        try:
            rows = self._fetch_all(mention, expected_type=expected_type, limit=limit)
        except requests.RequestException:
            return list(cached)
        if rows:
            write_json(cache_path, rows)
            return rows
        return list(cached)

    def _cache_path(self, mention: str, expected_type: str | None) -> Path:
        suffix = expected_type or "any"
        key = stable_id("lookup", normalize_name(mention), suffix, length=20)
        return self.cache_dir / f"{key}.json"

    def _fetch_all(self, mention: str, *, expected_type: str | None, limit: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        rows.extend(self._fetch_wikidata(mention, expected_type=expected_type, limit=limit))
        rows.extend(self._fetch_wikipedia(mention, expected_type=expected_type, limit=limit))
        rows.extend(self._fetch_dbpedia(mention, expected_type=expected_type, limit=limit))
        deduped: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = (normalize_name(row["canonical_name"]), row["type"])
            if key not in deduped:
                deduped[key] = row
                continue
            existing = deduped[key]
            existing["aliases"] = sorted(set(existing.get("aliases", [])) | set(row.get("aliases", [])))
            existing["candidate_sources"] = sorted(set(existing.get("candidate_sources", [])) | set(row.get("candidate_sources", [])))
            existing["source_ids"].update(row.get("source_ids", {}))
            existing["authority_score"] = max(existing.get("authority_score", 0.0), row.get("authority_score", 0.0))
            if len(row.get("description", "")) > len(existing.get("description", "")):
                existing["description"] = row["description"]
        return list(deduped.values())[:limit]

    def _fetch_wikidata(self, mention: str, *, expected_type: str | None, limit: int) -> list[dict[str, Any]]:
        response = requests.get(
            "https://www.wikidata.org/w/api.php",
            params={
                "action": "wbsearchentities",
                "search": mention,
                "language": "en",
                "format": "json",
                "limit": limit,
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        rows = []
        for item in response.json().get("search", []):
            description = item.get("description", "")
            mapped_type = self._map_type(description, expected_type=expected_type)
            if expected_type and mapped_type != expected_type:
                continue
            qid = item.get("id")
            label = item.get("label")
            if not qid or not label:
                continue
            rows.append(
                {
                    "entity_id": stable_id("remote", "wikidata", qid),
                    "canonical_name": label,
                    "type": mapped_type,
                    "aliases": [label],
                    "description": description,
                    "source_ids": {"wikidata": qid},
                    "authority_score": SOURCE_AUTHORITY["wikidata"],
                    "candidate_sources": ["wikidata"],
                    "entity_origin": "remote",
                }
            )
        return rows

    def _fetch_wikipedia(self, mention: str, *, expected_type: str | None, limit: int) -> list[dict[str, Any]]:
        response = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "opensearch",
                "search": mention,
                "limit": limit,
                "namespace": 0,
                "format": "json",
            },
            timeout=self.timeout,
        )
        response.raise_for_status()
        data = response.json()
        titles = data[1] if len(data) > 1 else []
        descriptions = data[2] if len(data) > 2 else []
        urls = data[3] if len(data) > 3 else []
        rows = []
        for index, title in enumerate(titles):
            description = descriptions[index] if index < len(descriptions) else ""
            mapped_type = self._map_type(description, expected_type=expected_type)
            if expected_type and mapped_type != expected_type:
                continue
            rows.append(
                {
                    "entity_id": stable_id("remote", "wikipedia", title),
                    "canonical_name": title,
                    "type": mapped_type,
                    "aliases": [title],
                    "description": description,
                    "source_ids": {
                        "wikipedia": title.replace(" ", "_"),
                        "wikipedia_url": urls[index] if index < len(urls) else "",
                    },
                    "authority_score": SOURCE_AUTHORITY["wikipedia"],
                    "candidate_sources": ["wikipedia"],
                    "entity_origin": "remote",
                }
            )
        return rows

    def _fetch_dbpedia(self, mention: str, *, expected_type: str | None, limit: int) -> list[dict[str, Any]]:
        response = requests.get(
            f"https://lookup.dbpedia.org/api/search?query={quote_plus(mention)}&maxResults={limit}",
            headers={"Accept": "application/json"},
            timeout=self.timeout,
        )
        response.raise_for_status()
        rows = []
        for item in response.json().get("docs", []):
            label = item.get("label")
            resource = item.get("resource", [])
            if not label or not resource:
                continue
            description = " ".join(item.get("comment", []))
            mapped_type = self._map_type(description, expected_type=expected_type)
            if expected_type and mapped_type != expected_type:
                continue
            rows.append(
                {
                    "entity_id": stable_id("remote", "dbpedia", resource[0]),
                    "canonical_name": label,
                    "type": mapped_type,
                    "aliases": [label],
                    "description": description,
                    "source_ids": {"dbpedia": resource[0]},
                    "authority_score": SOURCE_AUTHORITY["dbpedia"],
                    "candidate_sources": ["dbpedia"],
                    "entity_origin": "remote",
                }
            )
        return rows

    def _map_type(self, description: str, *, expected_type: str | None = None) -> str:
        text = normalize_name(description)
        if expected_type and expected_type in TYPE_KEYWORDS:
            expected_hits = sum(1 for keyword in TYPE_KEYWORDS[expected_type] if keyword in text)
            if expected_hits:
                return expected_type
        for type_name, keywords in TYPE_KEYWORDS.items():
            if any(keyword in text for keyword in keywords):
                return type_name
        return expected_type or "Concept"
