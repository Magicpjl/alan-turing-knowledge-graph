from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import requests

from turing_kg.corpus import parse_archive_title
from turing_kg.io_utils import load_yaml, normalize_name, read_json, write_json
from turing_kg.models import TaxonomyNode


ROOT_PATHS = {
    "Person": ["Alan Turing KG", "People"],
    "Organization": ["Alan Turing KG", "Organizations"],
    "Place": ["Alan Turing KG", "Places"],
    "Publication": ["Alan Turing KG", "Publications"],
    "Concept": ["Alan Turing KG", "Concepts"],
    "MachineOrSystem": ["Alan Turing KG", "Machines and Systems"],
    "Event": ["Alan Turing KG", "Events"],
    "ArchiveItem": ["Alan Turing KG", "Archive Items"],
    "HonorOrLegacy": ["Alan Turing KG", "Honors and Legacy"],
}

WIKIDATA_TYPE_MAP = {
    "human": "Person",
    "person": "Person",
    "organization": "Organization",
    "research institute": "Organization",
    "university": "Organization",
    "college": "Organization",
    "school": "Organization",
    "city": "Place",
    "district": "Place",
    "town": "Place",
    "village": "Place",
    "country": "Place",
    "place": "Place",
    "scientific article": "Publication",
    "book": "Publication",
    "article": "Publication",
    "academic journal article": "Publication",
    "event": "Event",
    "historical event": "Event",
    "war": "Event",
    "computer": "MachineOrSystem",
    "machine": "MachineOrSystem",
    "computing machine": "MachineOrSystem",
    "award": "HonorOrLegacy",
    "honor": "HonorOrLegacy",
    "digital library": "ArchiveItem",
    "archive": "ArchiveItem",
    "concept": "Concept",
    "scientific theory": "Concept",
    "mathematical model": "Concept",
}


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

    def __init__(
        self,
        endpoint: str,
        seed_qids: list[str],
        *,
        type_hints: dict[str, str] | None = None,
        cache_dir: str | Path = "outputs/cache",
        enabled: bool = False,
    ) -> None:
        super().__init__(cache_dir, enabled)
        self.endpoint = endpoint
        self.seed_qids = seed_qids
        self.type_hints = type_hints or {}

    def fetch(self) -> list[dict[str, Any]]:
        qids = sorted({qid for qid in self.seed_qids if qid})
        if not qids:
            return []
        query = """
        PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
        SELECT ?item ?itemLabel ?itemDescription ?typeLabel
               (GROUP_CONCAT(DISTINCT ?altLabel; separator="||") AS ?altLabels)
        WHERE {
          VALUES ?item { %s }
          OPTIONAL { ?item wdt:P31 ?type . }
          OPTIONAL { ?item skos:altLabel ?altLabel FILTER(LANG(?altLabel) = "en") }
          SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        }
        GROUP BY ?item ?itemLabel ?itemDescription ?typeLabel
        """ % " ".join(f"wd:{qid}" for qid in qids)
        response = requests.get(
            self.endpoint,
            params={"query": query, "format": "json"},
            headers={"Accept": "application/sparql-results+json", "User-Agent": "turing-kg/0.1"},
            timeout=30,
        )
        response.raise_for_status()
        rows: list[dict[str, Any]] = []
        for binding in response.json().get("results", {}).get("bindings", []):
            qid = binding.get("item", {}).get("value", "").rsplit("/", 1)[-1]
            name = binding.get("itemLabel", {}).get("value")
            if not qid or not name:
                continue
            type_label = binding.get("typeLabel", {}).get("value", "")
            mapped_type = _map_wikidata_type(type_label, fallback=self.type_hints.get(qid, "Concept"))
            aliases = [name]
            alt_labels = str(binding.get("altLabels", {}).get("value", "")).strip()
            if alt_labels:
                aliases.extend(label.strip() for label in alt_labels.split("||") if label.strip())
            rows.append(
                {
                    "canonical_name": name,
                    "aliases": aliases,
                    "type": mapped_type,
                    "parent_path": [*ROOT_PATHS.get(mapped_type, ROOT_PATHS["Concept"]), "Wikidata"],
                    "description": binding.get("itemDescription", {}).get("value", ""),
                    "source_ids": {"wikidata": qid},
                }
            )
        return rows


class WikipediaTaxonomySource(RemoteSource):
    source_name = "wikipedia"

    def __init__(
        self,
        api: str,
        pages: list[str],
        *,
        type_hints: dict[str, str] | None = None,
        cache_dir: str | Path = "outputs/cache",
        enabled: bool = False,
    ) -> None:
        super().__init__(cache_dir, enabled)
        self.api = api
        self.pages = pages
        self.type_hints = type_hints or {}

    def fetch(self) -> list[dict[str, Any]]:
        titles = [title for title in self.pages if title]
        if not titles:
            return []
        response = requests.get(
            self.api,
            params={
                "action": "query",
                "prop": "extracts|info",
                "redirects": 1,
                "titles": "|".join(titles),
                "explaintext": 1,
                "exintro": 1,
                "inprop": "url",
                "format": "json",
                "formatversion": 2,
            },
            headers={"User-Agent": "turing-kg/0.1"},
            timeout=30,
        )
        response.raise_for_status()
        rows: list[dict[str, Any]] = []
        for page in response.json().get("query", {}).get("pages", []):
            if page.get("missing"):
                continue
            title = str(page.get("title", "")).strip()
            if not title:
                continue
            mapped_type = self.type_hints.get(normalize_name(title), "Concept")
            description = _lead_sentence(str(page.get("extract", "")))
            rows.append(
                {
                    "canonical_name": title,
                    "aliases": [title],
                    "type": mapped_type,
                    "parent_path": [*ROOT_PATHS.get(mapped_type, ROOT_PATHS["Concept"]), "Wikipedia"],
                    "description": description,
                    "source_ids": {
                        "wikipedia": title.replace(" ", "_"),
                        "wikipedia_url": page.get("fullurl", f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}"),
                    },
                }
            )
        return rows


class TuringDigitalArchiveSource(RemoteSource):
    source_name = "turing_digital_archive"

    def __init__(
        self,
        base_url: str,
        *,
        seed_items: list[dict[str, Any]] | None = None,
        cache_dir: str | Path = "outputs/cache",
        enabled: bool = False,
    ) -> None:
        super().__init__(cache_dir, enabled)
        self.base_url = base_url
        self.seed_items = seed_items or []

    def fetch(self) -> list[dict[str, Any]]:
        response = requests.get(
            self.base_url,
            headers={"User-Agent": "turing-kg/0.1"},
            timeout=30,
        )
        response.raise_for_status()
        html = response.text
        title = parse_archive_title(html)
        description = _archive_description(html)
        items = self.seed_items or [
            {
                "title": "Turing Digital Archive",
                "path": "",
                "type": "ArchiveItem",
                "aliases": [title] if title != "Turing Digital Archive" else [],
            }
        ]
        rows: list[dict[str, Any]] = []
        for item in items:
            item_type = str(item.get("type", "ArchiveItem"))
            path = str(item.get("path", ""))
            canonical_name = str(item.get("title", "")).strip() or title
            aliases = [canonical_name, *list(item.get("aliases", []))]
            rows.append(
                {
                    "canonical_name": canonical_name,
                    "aliases": aliases,
                    "type": item_type,
                    "parent_path": [*ROOT_PATHS.get(item_type, ROOT_PATHS["ArchiveItem"]), "Turing Digital Archive"],
                    "description": str(item.get("description", "")).strip() or description,
                    "source_ids": {
                        "turing_digital_archive": self.base_url.rstrip("/") + (f"/{path.lstrip('/')}" if path else "/"),
                    },
                }
            )
        return rows


class EmptyConfiguredRemoteSource(RemoteSource):
    def __init__(self, source_name: str, cache_dir: str | Path = "outputs/cache", enabled: bool = False) -> None:
        super().__init__(cache_dir, enabled)
        self.source_name = source_name


def _map_wikidata_type(type_label: str, *, fallback: str) -> str:
    normalized = normalize_name(type_label)
    return WIKIDATA_TYPE_MAP.get(normalized, fallback)


def _lead_sentence(text: str) -> str:
    cleaned = " ".join(text.split())
    if not cleaned:
        return ""
    match = re.search(r"^(.+?[.!?])(?:\s|$)", cleaned)
    return match.group(1).strip() if match else cleaned[:280].strip()


def _archive_description(html: str) -> str:
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    text = text.strip()
    if not text:
        return "Digital archive materials related to Alan Turing."
    return text[:320].strip()
