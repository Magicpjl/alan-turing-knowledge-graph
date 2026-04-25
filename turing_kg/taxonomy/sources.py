from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from turing_kg.io_utils import load_yaml, read_json, write_json
from turing_kg.models import TaxonomyNode


class LocalSeedSource:
    source_name = "local_seed"

    def __init__(self, path: str | Path = "data/local_seed_entities.yml") -> None:
        self.path = Path(path)

    def load(self) -> list[TaxonomyNode]:
        data = load_yaml(self.path)
        return [TaxonomyNode.from_dict(row) for row in data.get("nodes", [])]


class RemoteSource:
    source_name = "remote"

    def __init__(self, cache_dir: str | Path = "outputs/cache", enabled: bool = False) -> None:
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled

    def cache_path(self) -> Path:
        return self.cache_dir / f"{self.source_name}.json"

    def load_cached(self) -> list[dict[str, Any]]:
        return read_json(self.cache_path(), default=[]) or []

    def save_cached(self, rows: list[dict[str, Any]]) -> None:
        write_json(self.cache_path(), rows)

    def fetch(self) -> list[dict[str, Any]]:
        return []

    def load(self, refresh: bool = False) -> tuple[list[TaxonomyNode], dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        status = {"source": self.source_name, "enabled": self.enabled, "refreshed": False, "error": None, "count": 0}
        if refresh and self.enabled:
            try:
                rows = self.fetch()
                self.save_cached(rows)
                status["refreshed"] = True
            except requests.RequestException as exc:
                status["error"] = str(exc)
                rows = self.load_cached()
        else:
            rows = self.load_cached()
        status["count"] = len(rows)
        return [TaxonomyNode.from_dict(row) for row in rows], status


class WikidataSource(RemoteSource):
    source_name = "wikidata"

    def __init__(self, endpoint: str, seed_qids: list[str], cache_dir: str | Path = "outputs/cache", enabled: bool = False) -> None:
        super().__init__(cache_dir, enabled)
        self.endpoint = endpoint
        self.seed_qids = seed_qids

    def fetch(self) -> list[dict[str, Any]]:
        # A deliberately narrow fetcher. The local seed remains the authoritative
        # reproducible baseline; this only enriches labels/descriptions when enabled.
        query = """
        SELECT ?item ?itemLabel ?itemDescription WHERE {
          VALUES ?item { %s }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        }
        """ % " ".join(f"wd:{qid}" for qid in self.seed_qids)
        response = requests.get(
            self.endpoint,
            params={"query": query, "format": "json"},
            headers={"Accept": "application/sparql-results+json", "User-Agent": "turing-kg/0.1"},
            timeout=30,
        )
        response.raise_for_status()
        rows = []
        for binding in response.json().get("results", {}).get("bindings", []):
            name = binding.get("itemLabel", {}).get("value")
            qid = binding.get("item", {}).get("value", "").rsplit("/", 1)[-1]
            if not name or not qid:
                continue
            rows.append(
                {
                    "canonical_name": name,
                    "aliases": [name],
                    "type": "Person",
                    "parent_path": ["Alan Turing KG", "People", "Wikidata refresh"],
                    "description": binding.get("itemDescription", {}).get("value", ""),
                    "source_ids": {"wikidata": qid},
                }
            )
        return rows


class EmptyConfiguredRemoteSource(RemoteSource):
    def __init__(self, source_name: str, cache_dir: str | Path = "outputs/cache", enabled: bool = False) -> None:
        super().__init__(cache_dir, enabled)
        self.source_name = source_name
