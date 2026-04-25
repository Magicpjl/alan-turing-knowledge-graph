from __future__ import annotations

from pathlib import Path
from typing import Any

from turing_kg.config import load_taxonomy_config
from turing_kg.io_utils import write_json
from turing_kg.models import TaxonomyNode
from turing_kg.taxonomy.index import TaxonomyIndex
from turing_kg.taxonomy.sources import EmptyConfiguredRemoteSource, LocalSeedSource, WikidataSource


def compute_authority(node: TaxonomyNode, weights: dict[str, float]) -> float:
    if not node.source_ids:
        return 0.0
    weighted = [float(weights.get(source, 0.5)) for source in node.source_ids]
    # Reward corroboration without letting source count dominate exact authority.
    return min(1.0, max(weighted) * 0.72 + min(len(weighted), 5) * 0.065)


def build_taxonomy(
    taxonomy_config_path: str | Path = "configs/turing_taxonomy.yml",
    seed_path: str | Path = "data/local_seed_entities.yml",
    output_dir: str | Path = "outputs",
    refresh_remote: bool = False,
) -> tuple[TaxonomyIndex, dict[str, Any]]:
    config = load_taxonomy_config(taxonomy_config_path)
    weights = config.get("authority_weights", {})
    dimensions = int(config.get("index", {}).get("vector_dimensions", 256))

    seed_nodes = LocalSeedSource(seed_path).load()
    for node in seed_nodes:
        node.authority_score = compute_authority(node, weights)

    index = TaxonomyIndex(seed_nodes, dimensions=dimensions)
    source_status = [{"source": "local_seed", "enabled": True, "refreshed": False, "error": None, "count": len(seed_nodes)}]

    remote = config.get("remote_sources", {})
    wikidata_cfg = remote.get("wikidata", {})
    remote_sources = [
        WikidataSource(
            endpoint=wikidata_cfg.get("endpoint", "https://query.wikidata.org/sparql"),
            seed_qids=wikidata_cfg.get("seed_qids", []),
            cache_dir=Path(output_dir) / "cache",
            enabled=bool(wikidata_cfg.get("enabled_by_default", False) or refresh_remote),
        ),
        EmptyConfiguredRemoteSource("dbpedia", cache_dir=Path(output_dir) / "cache", enabled=bool(remote.get("dbpedia", {}).get("enabled_by_default", False) or refresh_remote)),
        EmptyConfiguredRemoteSource("wikipedia", cache_dir=Path(output_dir) / "cache", enabled=bool(remote.get("wikipedia", {}).get("enabled_by_default", False) or refresh_remote)),
        EmptyConfiguredRemoteSource("turing_digital_archive", cache_dir=Path(output_dir) / "cache", enabled=bool(remote.get("turing_digital_archive", {}).get("enabled_by_default", False) or refresh_remote)),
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
