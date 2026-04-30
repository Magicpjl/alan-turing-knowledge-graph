from __future__ import annotations

from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

from turing_kg.config import load_taxonomy_config
from turing_kg.io_utils import normalize_name, write_json, write_jsonl
from turing_kg.models import SourceDoc, TaxonomyNode
from turing_kg.taxonomy.index import TaxonomyIndex
from turing_kg.taxonomy.sources import (
    EmptyConfiguredRemoteSource,
    LocalSeedSource,
    ROOT_PATHS,
    TuringDigitalArchiveSource,
    WikidataSource,
    WikipediaTaxonomySource,
)


def compute_authority(node: TaxonomyNode, weights: dict[str, float]) -> float:
    if not node.source_ids:
        return 0.0
    weighted = [float(weights.get(source, 0.5)) for source in node.source_ids]
    # Reward corroboration without letting source count dominate exact authority.
    return min(1.0, max(weighted) * 0.72 + min(len(weighted), 5) * 0.065)


_RUNTIME_PERSON_RE = re.compile(r"^[A-Z][A-Za-z.'-]+(?: [A-Z][A-Za-z.'-]+){1,3}$")
_RUNTIME_SKIP_PREFIXES = (
    "about ",
    "home",
    "news",
    "overview",
    "collection",
    "collections",
    "research",
    "history",
)


def build_runtime_taxonomy_nodes(
    source_docs: list[SourceDoc],
    *,
    seed_nodes: list[TaxonomyNode] | None = None,
) -> list[TaxonomyNode]:
    seed_type_hints: dict[str, str] = {}
    for node in seed_nodes or []:
        for alias in [node.canonical_name, *node.aliases]:
            normalized = normalize_name(alias)
            if normalized and normalized not in seed_type_hints:
                seed_type_hints[normalized] = node.type

    rows: dict[tuple[str, str], TaxonomyNode] = {}
    for doc in source_docs:
        if doc.source_type == "local_seed":
            continue
        title = _runtime_page_title(doc)
        if not title:
            continue
        node_type = _runtime_type_for_title(title, doc, seed_type_hints)
        if not node_type:
            continue
        node = TaxonomyNode(
            canonical_name=title,
            aliases=_runtime_aliases(title),
            type=node_type,
            parent_path=[*ROOT_PATHS.get(node_type, ROOT_PATHS["Concept"]), "Runtime Corpus"],
            description=_runtime_description(doc),
            source_ids=_runtime_source_ids(doc, title),
            entity_origin="runtime_discovered",
        )
        key = (node.type, normalize_name(node.canonical_name))
        existing = rows.get(key)
        if existing is None:
            rows[key] = node
            continue
        existing.aliases = list(dict.fromkeys([*existing.aliases, *node.aliases]))
        existing.source_ids.update(node.source_ids)
        if len(node.description) > len(existing.description):
            existing.description = node.description

    return sorted(rows.values(), key=lambda item: (item.type, item.canonical_name))


def _runtime_page_title(doc: SourceDoc) -> str:
    metadata = dict(doc.metadata or {})
    title = str(metadata.get("page_title") or doc.title or "").strip()
    if " / " in title:
        title = title.split(" / ", 1)[0].strip()
    title = re.sub(r"^[A-Z][A-Za-z.&' -]{2,40}:\s+", "", title).strip()
    title = re.sub(r"\s+\|\s+.*$", "", title).strip()
    title = title.replace("_", " ").strip()
    normalized = normalize_name(title)
    if not normalized:
        return ""
    if normalized.startswith(_RUNTIME_SKIP_PREFIXES):
        return ""
    return title


def _runtime_type_for_title(
    title: str,
    doc: SourceDoc,
    seed_type_hints: dict[str, str],
) -> str:
    normalized = normalize_name(title)
    if normalized in seed_type_hints:
        return seed_type_hints[normalized]

    text = normalize_name(" ".join([title, doc.text[:320]]))
    for alias in _runtime_aliases(title):
        hint = seed_type_hints.get(normalize_name(alias))
        if hint:
            return hint

    if any(keyword in normalized for keyword in ("award", "legacy", "pardon", "law")):
        return "HonorOrLegacy"
    if any(keyword in normalized for keyword in ("archive", "manuscript", "papers", "notebook", "correspondence")):
        return "ArchiveItem"
    if any(
        keyword in normalized
        for keyword in (
            "proposal",
            "report",
            "paper",
            "article",
            "machinery and intelligence",
            "computable numbers",
            "systems of logic",
            "chemical basis",
            "note",
        )
    ):
        return "Publication"
    if any(
        keyword in normalized
        for keyword in (
            "machine",
            "computer",
            "engine",
            "bombe",
            "colossus",
            "mark 1",
            "pilot ace",
            "ace",
            "delilah",
        )
    ):
        return "MachineOrSystem"
    if any(
        keyword in normalized
        for keyword in (
            "university",
            "college",
            "school",
            "laboratory",
            "institute",
            "government code and cypher school",
            "gchq",
        )
    ):
        return "Organization"
    if any(keyword in normalized for keyword in ("park", "hut ", "cambridge", "manchester", "wilmslow", "princeton", "london")):
        return "Place"
    if any(
        keyword in normalized
        for keyword in (
            "thesis",
            "theory",
            "calculus",
            "problem",
            "intelligence",
            "computability",
            "morphogenesis",
            "reaction diffusion",
        )
    ):
        return "Concept"
    if _RUNTIME_PERSON_RE.match(title) and not any(
        token in normalized
        for token in ("school", "college", "university", "archive", "park", "award", "machine", "computer")
    ):
        return "Person"
    if doc.source_type == "wikipedia":
        return "Concept"
    if "born" in text or "mathematician" in text or "scientist" in text or "cryptanalyst" in text:
        return "Person"
    if "museum" in text or "archive" in text:
        return "ArchiveItem"
    return "Concept"


def _runtime_aliases(title: str) -> list[str]:
    aliases = [title]
    if " (" in title and title.endswith(")"):
        aliases.append(title.rsplit(" (", 1)[0].strip())
    aliases.append(re.sub(r"^The\s+", "", title).strip())
    aliases.append(title.replace("–", "-"))
    return [alias for alias in dict.fromkeys(alias for alias in aliases if alias)]


def _runtime_description(doc: SourceDoc) -> str:
    text = " ".join(doc.text.split())
    if not text:
        return doc.title
    return text[:280].strip()


def _runtime_source_ids(doc: SourceDoc, title: str) -> dict[str, str]:
    source_ids: dict[str, str] = {}
    provider = str(doc.metadata.get("provider") or doc.source_type or "unknown").strip()
    if doc.source_type == "wikipedia":
        source_ids["wikipedia"] = title.replace(" ", "_")
        if doc.url:
            source_ids["wikipedia_url"] = doc.url
        return source_ids
    hostname = (urlparse(doc.url or "").hostname or "").casefold()
    if "turingarchive.kings.cam.ac.uk" in hostname and doc.url:
        source_ids["turing_digital_archive"] = doc.url
    elif doc.url:
        source_ids[f"{provider}_url"] = doc.url
    return source_ids


def build_taxonomy(
    taxonomy_config_path: str | Path = "configs/turing_taxonomy.yml",
    seed_path: str | Path = "data/local_seed_entities.yml",
    output_dir: str | Path = "outputs",
    refresh_remote: bool = False,
    runtime_source_docs: list[SourceDoc] | None = None,
    enable_runtime_nodes: bool = False,
) -> tuple[TaxonomyIndex, dict[str, Any]]:
    config = load_taxonomy_config(taxonomy_config_path)
    weights = config.get("authority_weights", {})
    dimensions = int(config.get("index", {}).get("vector_dimensions", 256))

    seed_nodes = LocalSeedSource(seed_path).load()
    for node in seed_nodes:
        node.authority_score = compute_authority(node, weights)

    index = TaxonomyIndex(seed_nodes, dimensions=dimensions)
    source_status = [{"source": "local_seed", "enabled": True, "refreshed": False, "error": None, "count": len(seed_nodes)}]

    runtime_nodes: list[TaxonomyNode] = []
    if enable_runtime_nodes and runtime_source_docs:
        runtime_nodes = build_runtime_taxonomy_nodes(runtime_source_docs, seed_nodes=seed_nodes)
        for node in runtime_nodes:
            node.authority_score = compute_authority(node, weights)
            index.add_or_merge(node)
        source_status.append(
            {
                "source": "runtime_discovered",
                "enabled": True,
                "refreshed": False,
                "error": None,
                "count": len(runtime_nodes),
            }
        )
        write_jsonl(Path(output_dir) / "runtime_taxonomy_nodes.jsonl", [node.to_dict() for node in runtime_nodes])

    qids = sorted(
        {
            str(node.source_ids.get("wikidata", "")).strip()
            for node in seed_nodes
            if str(node.source_ids.get("wikidata", "")).strip()
        }
    )
    wikidata_type_hints = {
        str(node.source_ids.get("wikidata", "")).strip(): node.type
        for node in seed_nodes
        if str(node.source_ids.get("wikidata", "")).strip()
    }
    wikipedia_type_hints = {
        str(node.source_ids.get("wikipedia", "")).replace("_", " ").casefold(): node.type
        for node in seed_nodes
        if str(node.source_ids.get("wikipedia", "")).strip()
    }

    remote = config.get("remote_sources", {})
    wikidata_cfg = remote.get("wikidata", {})
    remote_sources = [
        WikidataSource(
            endpoint=wikidata_cfg.get("endpoint", "https://query.wikidata.org/sparql"),
            seed_qids=qids or wikidata_cfg.get("seed_qids", []),
            type_hints=wikidata_type_hints,
            cache_dir=Path(output_dir) / "cache",
            enabled=bool(wikidata_cfg.get("enabled_by_default", False) or refresh_remote),
        ),
        WikipediaTaxonomySource(
            api=remote.get("wikipedia", {}).get("api", "https://en.wikipedia.org/w/api.php"),
            pages=list(remote.get("wikipedia", {}).get("pages", [])),
            type_hints=wikipedia_type_hints,
            cache_dir=Path(output_dir) / "cache",
            enabled=bool(remote.get("wikipedia", {}).get("enabled_by_default", False) or refresh_remote),
        ),
        TuringDigitalArchiveSource(
            base_url=remote.get("turing_digital_archive", {}).get("base_url", "https://turingarchive.kings.cam.ac.uk/"),
            seed_items=list(remote.get("turing_digital_archive", {}).get("seed_items", [])),
            cache_dir=Path(output_dir) / "cache",
            enabled=bool(remote.get("turing_digital_archive", {}).get("enabled_by_default", False) or refresh_remote),
        ),
        EmptyConfiguredRemoteSource("dbpedia", cache_dir=Path(output_dir) / "cache", enabled=bool(remote.get("dbpedia", {}).get("enabled_by_default", False) or refresh_remote)),
    ]

    for source in remote_sources:
        nodes, status = source.load(refresh=refresh_remote)
        for node in nodes:
            node.authority_score = compute_authority(node, weights)
            index.add_or_merge(node)
        source_status.append(status)

    index.save(output_dir)
    report = {
        "node_count": len(index.nodes),
        "alias_count": sum(len(values) for values in index.alias_index.values()),
        "sources": source_status,
        "vector_dimensions": dimensions,
    }
    write_json(Path(output_dir) / "taxonomy_report.json", report)
    return index, report
