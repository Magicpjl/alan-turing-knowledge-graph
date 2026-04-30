from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from turing_kg.corpus import corpus_summary_from_docs
from turing_kg.io_utils import normalize_name, read_json, read_jsonl, stable_id, write_json


EXPLICIT_FACT_PRIORITY = {
    "developed": 0,
    "worked_at": 1,
    "worked_on": 2,
    "authored": 3,
    "proposed": 4,
    "part_of": 5,
    "influenced_by": 6,
    "influenced": 7,
    "born_in": 8,
    "died_in": 9,
    "mentions": 10,
    "source_of": 11,
    "related_to": 12,
}

DERIVED_FACT_PRIORITY = {
    "same_as": 0,
    "has_role": 1,
    "has_time": 2,
    "influenced_by": 3,
}

KEY_FILES = [
    "demo_bundle.json",
    "corpus_summary.json",
    "graph_snapshot.json",
    "review_snapshot.json",
    "frontend_config.json",
    "evaluation.json",
    "relation_coverage.json",
    "report.md",
    "graph.cypher",
    "source_docs.jsonl",
    "entities.jsonl",
    "facts.jsonl",
    "derived_facts.jsonl",
    "sameas_candidates.jsonl",
]


def build_frontend_config(
    *,
    output_dir_label: str,
    browser_url: str = "http://localhost:7474",
    bolt_url: str = "bolt://localhost:7687",
    user: str = "neo4j",
    password: str = "turing-kg-pass",
    generated_by: str = "turing_kg.demo",
) -> dict[str, Any]:
    return {
        "output_dir_label": output_dir_label,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generated_by": generated_by,
        "neo4j": {
            "browser_url": browser_url,
            "bolt_url": bolt_url,
            "user": user,
            "password": password,
        },
    }


def write_frontend_config(
    path: str | Path,
    *,
    output_dir_label: str,
    browser_url: str = "http://localhost:7474",
    bolt_url: str = "bolt://localhost:7687",
    user: str = "neo4j",
    password: str = "turing-kg-pass",
    generated_by: str = "turing_kg.demo",
) -> dict[str, Any]:
    config = build_frontend_config(
        output_dir_label=output_dir_label,
        browser_url=browser_url,
        bolt_url=bolt_url,
        user=user,
        password=password,
        generated_by=generated_by,
    )
    write_json(path, config)
    return config


def build_demo_bundle(output_dir: str | Path, *, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    output = Path(output_dir)
    taxonomy_report = read_json(output / "taxonomy_report.json", default={}) or {}
    metrics = metrics or read_json(output / "evaluation.json", default={}) or {}
    relation_coverage = metrics.get("relation_coverage") or read_json(output / "relation_coverage.json", default={}) or {}
    raw_extractions = read_jsonl(output / "raw_extractions.jsonl")
    candidate_facts = read_jsonl(output / "candidate_facts.jsonl")
    linked_facts = read_jsonl(output / "linked_facts.jsonl")
    entities = read_jsonl(output / "entities.jsonl")
    facts = read_jsonl(output / "facts.jsonl")
    derived_facts = read_jsonl(output / "derived_facts.jsonl")
    derived_entities = read_jsonl(output / "derived_entities.jsonl")
    sameas_candidates = read_jsonl(output / "sameas_candidates.jsonl")
    conflicts = read_jsonl(output / "conflicts.jsonl")
    mentions = read_jsonl(output / "mentions.jsonl")
    unresolved_mentions = read_jsonl(output / "unresolved_mentions.jsonl")
    taxonomy_proposals = read_jsonl(output / "taxonomy_proposals.jsonl")
    source_docs = read_jsonl(output / "source_docs.jsonl")
    corpus_summary = read_json(output / "corpus_summary.json", default=None) or corpus_summary_from_docs(source_docs)

    pipeline_summary = {
        "taxonomy_nodes": int(taxonomy_report.get("node_count", 0)),
        "taxonomy_aliases": int(taxonomy_report.get("alias_count", 0)),
        "raw_extracted_facts": len(raw_extractions),
        "candidate_facts": len(candidate_facts),
        "mentions": len(mentions),
        "unresolved_mentions": len(unresolved_mentions),
        "linked_entities": len(entities),
        "derived_entities": len(derived_entities),
        "fused_facts": len(facts),
        "derived_facts": len(derived_facts),
        "sameas_candidates": len(sameas_candidates),
        "sameas_auto_accept": sum(1 for row in sameas_candidates if row.get("status") == "accepted_auto"),
        "conflict_groups": len(conflicts),
        "taxonomy_proposals": len(taxonomy_proposals),
    }

    bundle = {
        "title": "Alan Turing KG Defense Demo",
        "output_dir_label": output.name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pipeline_summary": pipeline_summary,
        "taxonomy_sources": taxonomy_report.get("sources", []),
        "metrics": metrics,
        "relation_coverage": relation_coverage,
        "corpus_summary": corpus_summary,
        "artifacts": {
            "key_files": KEY_FILES,
            "available_files": sorted(path.name for path in output.iterdir() if path.is_file()) if output.exists() else [],
        },
        "examples": {
            "facts": _select_fact_examples(facts, priority_map=EXPLICIT_FACT_PRIORITY, limit=8),
            "derived_facts": _select_fact_examples(derived_facts, priority_map=DERIVED_FACT_PRIORITY, limit=8),
            "sameas_candidates": [_compact_sameas(row) for row in sameas_candidates[:6]],
            "nil_clusters": _collect_nil_clusters(linked_facts, limit=5),
            "coverage_improvements": _coverage_improvements(relation_coverage),
            "unresolved_examples": [_compact_mention(row) for row in unresolved_mentions[:8]],
            "relation_counts": {
                "explicit": _counter_rows(Counter(row.get("relation", "") for row in facts if row.get("relation"))),
                "derived": _counter_rows(Counter(row.get("relation", "") for row in derived_facts if row.get("relation"))),
            },
        },
        "report_excerpt": _report_excerpt(output / "report.md"),
    }
    return bundle


def write_demo_artifacts(output_dir: str | Path, *, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    output = Path(output_dir)
    bundle = build_demo_bundle(output, metrics=metrics)
    write_json(output / "corpus_summary.json", bundle.get("corpus_summary", {}))
    write_json(output / "graph_snapshot.json", build_graph_snapshot(output))
    write_json(output / "review_snapshot.json", build_review_snapshot(output, metrics=metrics))
    frontend_config_path = output / "frontend_config.json"
    if not frontend_config_path.exists():
        write_frontend_config(frontend_config_path, output_dir_label=output.name)
    bundle["artifacts"]["available_files"] = sorted(path.name for path in output.iterdir() if path.is_file()) if output.exists() else []
    write_json(output / "demo_bundle.json", bundle)
    return bundle


def build_graph_snapshot(output_dir: str | Path) -> dict[str, Any]:
    output = Path(output_dir)
    entities = read_jsonl(output / "entities.jsonl")
    explicit_facts = read_jsonl(output / "facts.jsonl")
    derived_facts = read_jsonl(output / "derived_facts.jsonl")
    source_docs = read_jsonl(output / "source_docs.jsonl")
    mentions = read_jsonl(output / "mentions.jsonl")
    linked_facts = read_jsonl(output / "linked_facts.jsonl")

    alias_index: dict[str, list[str]] = {}
    entity_ids: set[str] = set()
    entity_nodes: list[dict[str, Any]] = []
    for entity in entities:
        entity_id = str(entity.get("entity_id", "")).strip()
        if not entity_id:
            continue
        entity_ids.add(entity_id)
        entity_nodes.append(
            {
                "id": entity_id,
                "name": entity.get("canonical_name", entity_id),
                "type": entity.get("type", "Entity"),
                "node_kind": "entity",
                "title": entity.get("canonical_name", entity_id),
                "mention_count": int(entity.get("mention_count", 0) or 0),
                "entity_origin": entity.get("entity_origin", "unknown"),
                "resolution_status": entity.get("resolution_status", "unknown"),
                "aliases": list(entity.get("aliases", []))[:8],
                "source_ids": entity.get("source_ids", {}),
                "source_type": "",
                "provider": "",
                "content_kind": "",
                "url": "",
                "corpus_profile": "",
            }
        )
        for name in [entity.get("canonical_name", ""), *list(entity.get("aliases", []))]:
            normalized = normalize_name(str(name))
            if not normalized:
                continue
            alias_index.setdefault(normalized, [])
            if entity_id not in alias_index[normalized]:
                alias_index[normalized].append(entity_id)

    fact_edges: list[dict[str, Any]] = []
    for is_derived, rows in ((False, explicit_facts), (True, derived_facts)):
        for index, row in enumerate(rows):
            source_id = _resolve_graph_entity_id(row, "subject", entity_ids, alias_index)
            target_id = _resolve_graph_entity_id(row, "object", entity_ids, alias_index)
            if not source_id or not target_id:
                continue
            edge_id = str(row.get("claim_id") or row.get("fact_id") or f"edge-{int(is_derived)}-{index}")
            qualifiers = list(row.get("qualifiers", []))
            provenance = list(row.get("provenance", []))
            fact_edges.append(
                {
                    "id": edge_id,
                    "source": source_id,
                    "target": target_id,
                    "relation": row.get("relation", "related_to"),
                    "edge_kind": "fact",
                    "confidence": round(float(row.get("confidence", 0.0)), 4),
                    "support_count": int(row.get("support_count", 0) or 0),
                    "source_docs": list(row.get("source_docs", [])),
                    "qualifiers": qualifiers,
                    "derived": is_derived or row.get("fact_origin") == "derived",
                    "derivation_type": row.get("derivation_type", ""),
                    "fact_origin": row.get("fact_origin", "fused"),
                    "provenance_count": len(provenance),
                    "evidence_preview": _edge_evidence_preview(provenance),
                }
            )

    evidence_edges = _build_evidence_edges(
        source_docs=source_docs,
        mentions=mentions,
        linked_facts=linked_facts,
        entity_ids=entity_ids,
    )
    source_doc_mention_counts = Counter()
    for edge in evidence_edges:
        source_doc_mention_counts[str(edge["source"])] += int(edge.get("support_count", 0) or 0)

    source_doc_nodes = [
        {
            "id": str(doc.get("id", "")),
            "name": doc.get("title", doc.get("id", "")),
            "title": doc.get("title", doc.get("id", "")),
            "type": "SourceDoc",
            "node_kind": "source_doc",
            "mention_count": int(source_doc_mention_counts.get(str(doc.get("id", "")), 0)),
            "entity_origin": "source_doc",
            "resolution_status": "source_doc",
            "aliases": [],
            "source_ids": {"url": str(doc.get("url", ""))} if str(doc.get("url", "")).strip() else {},
            "source_type": str(doc.get("source_type", "unknown")),
            "provider": str(dict(doc.get("metadata", {})).get("provider", "")),
            "content_kind": str(dict(doc.get("metadata", {})).get("content_kind", "")),
            "url": str(doc.get("url", "")),
            "corpus_profile": str(dict(doc.get("metadata", {})).get("corpus_profile", "")),
        }
        for doc in source_docs
        if str(doc.get("id", "")).strip()
    ]
    nodes = [*entity_nodes, *source_doc_nodes]
    edges = [*fact_edges, *evidence_edges]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "entity_node_count": len(entity_nodes),
            "source_doc_node_count": len(source_doc_nodes),
            "fact_edge_count": len(fact_edges),
            "evidence_edge_count": len(evidence_edges),
            "explicit_edge_count": sum(1 for edge in fact_edges if not edge["derived"]),
            "derived_edge_count": sum(1 for edge in fact_edges if edge["derived"]),
        },
        "focus": _default_graph_focus(nodes, edges),
        "nodes": sorted(
            nodes,
            key=lambda row: (
                0 if row.get("node_kind") == "entity" else 1,
                -int(row["mention_count"]),
                str(row["type"]),
                str(row["name"]),
            ),
        ),
        "edges": sorted(
            edges,
            key=lambda row: (
                0 if row.get("edge_kind") == "fact" else 1,
                row["derived"],
                str(row["relation"]),
                -float(row["confidence"]),
                str(row["source"]),
                str(row["target"]),
            ),
        ),
        "relation_counts": _counter_rows(Counter(str(edge["relation"]) for edge in edges)),
        "type_counts": [
            {"type": entity_type, "count": count}
            for entity_type, count in sorted(
                Counter(str(node["type"]) for node in entity_nodes).items(),
                key=lambda item: (-item[1], item[0]),
            )
        ],
    }


def build_review_snapshot(output_dir: str | Path, *, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    output = Path(output_dir)
    metrics = metrics or read_json(output / "evaluation.json", default={}) or {}
    raw_extractions = read_jsonl(output / "raw_extractions.jsonl")
    candidate_facts = read_jsonl(output / "candidate_facts.jsonl")
    mentions = read_jsonl(output / "mentions.jsonl")
    unresolved_mentions = read_jsonl(output / "unresolved_mentions.jsonl")
    linked_facts = read_jsonl(output / "linked_facts.jsonl")
    sameas_candidates = read_jsonl(output / "sameas_candidates.jsonl")
    nil_clusters = _collect_nil_clusters(linked_facts, limit=None)
    link_status_distribution = metrics.get("link_status_distribution") or _build_link_status_distribution(linked_facts)
    fact_bearing_unresolved_ids = _fact_bearing_unresolved_ids(raw_extractions, candidate_facts, linked_facts)
    raw_unresolved_count = len(unresolved_mentions)
    fact_bearing_unresolved_count = sum(
        1 for row in unresolved_mentions if str(row.get("mention_id", "")).strip() in fact_bearing_unresolved_ids
    )
    review_link_count = int(link_status_distribution.get("status_counts", {}).get("review", 0) or 0)
    nil_link_count = int(link_status_distribution.get("status_counts", {}).get("nil", 0) or 0)

    compact_linked_facts = [_compact_linked_fact(row) for row in linked_facts]
    compact_linked_facts.sort(
        key=lambda row: (
            0 if row["has_review"] else 1,
            0 if row["has_nil"] else 1,
            -float(row["confidence"]),
            str(row["relation"]),
        )
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "mention_count": len(mentions),
            "unresolved_mention_count": raw_unresolved_count,
            "raw_unresolved_mention_count": raw_unresolved_count,
            "fact_bearing_unresolved_mention_count": fact_bearing_unresolved_count,
            "heuristic_only_unresolved_mention_count": max(0, raw_unresolved_count - fact_bearing_unresolved_count),
            "linked_fact_count": len(linked_facts),
            "sameas_candidate_count": len(sameas_candidates),
            "nil_cluster_count": len(nil_clusters),
            "nil_link_count": nil_link_count,
            "review_link_count": review_link_count,
        },
        "problem_buckets": {
            "unresolved_by_detector": _detector_bucket_rows(unresolved_mentions),
            "review_by_type_relation": _link_issue_bucket_rows(linked_facts, status="review"),
            "nil_by_type_relation": _link_issue_bucket_rows(linked_facts, status="nil"),
        },
        "link_status_distribution": link_status_distribution,
        "sameas_candidates": [_compact_sameas(row) for row in sameas_candidates],
        "nil_clusters": nil_clusters,
        "unresolved_mentions": [_compact_review_mention(row) for row in unresolved_mentions],
        "mentions": [_compact_review_mention(row) for row in mentions],
        "linked_facts": compact_linked_facts,
    }


def _select_fact_examples(
    rows: list[dict[str, Any]],
    *,
    priority_map: dict[str, int],
    limit: int,
) -> list[dict[str, Any]]:
    ranked = sorted(
        rows,
        key=lambda row: (
            priority_map.get(str(row.get("relation", "")), 99),
            -float(row.get("confidence", 0.0)),
            str(row.get("subject", "")),
            str(row.get("object", "")),
        ),
    )
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for row in ranked:
        key = (str(row.get("subject", "")), str(row.get("relation", "")), str(row.get("object", "")))
        if key in seen:
            continue
        seen.add(key)
        selected.append(_compact_fact(row))
        if len(selected) >= limit:
            break
    return selected


def _compact_fact(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "claim_id": row.get("claim_id") or row.get("fact_id"),
        "subject": row.get("subject"),
        "relation": row.get("relation"),
        "object": row.get("object"),
        "confidence": round(float(row.get("confidence", 0.0)), 4),
        "qualifiers": row.get("qualifiers", []),
        "source_docs": row.get("source_docs", []),
        "support_count": int(row.get("support_count", 0)),
        "fact_origin": row.get("fact_origin", "fused"),
        "derivation_type": row.get("derivation_type", ""),
    }


def _compact_sameas(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "sameas_id": row.get("sameas_id"),
        "left_name": row.get("left_name"),
        "right_name": row.get("right_name"),
        "score": round(float(row.get("score", 0.0)), 4),
        "status": row.get("status"),
        "reasons": row.get("reasons", []),
        "type": row.get("type"),
    }


def _compact_mention(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_doc": row.get("source_doc"),
        "text": row.get("text"),
        "expected_type": row.get("expected_type"),
        "detected_by": row.get("detected_by"),
        "resolution_status": row.get("resolution_status"),
    }


def _collect_nil_clusters(linked_facts: list[dict[str, Any]], *, limit: int | None) -> list[dict[str, Any]]:
    clusters: dict[str, dict[str, Any]] = {}
    for row in linked_facts:
        for side, other_side in (("subject", "object"), ("object", "subject")):
            link = row.get(f"{side}_linking", {})
            if link.get("link_status") != "nil":
                continue
            cluster_id = link.get("nil_cluster_id")
            if not cluster_id:
                continue
            cluster = clusters.setdefault(
                cluster_id,
                {
                    "cluster_id": cluster_id,
                    "expected_type": link.get("expected_type"),
                    "mentions": [],
                    "source_docs": set(),
                },
            )
            cluster["mentions"].append(
                {
                    "mention": link.get("mention"),
                    "source_doc": row.get("source_doc"),
                    "relation": row.get("relation"),
                    "neighbor": row.get(other_side),
                }
            )
            cluster["source_docs"].add(row.get("source_doc"))
    rows: list[dict[str, Any]] = []
    for cluster in clusters.values():
        mentions = cluster["mentions"][:4]
        rows.append(
            {
                "cluster_id": cluster["cluster_id"],
                "expected_type": cluster["expected_type"],
                "mention_count": len(cluster["mentions"]),
                "source_doc_count": len(cluster["source_docs"]),
                "mentions": mentions,
            }
        )
    rows.sort(key=lambda row: (-row["mention_count"], row["cluster_id"]))
    return rows[:limit] if limit is not None else rows


def _resolve_graph_entity_id(
    row: dict[str, Any],
    side: str,
    entity_ids: set[str],
    alias_index: dict[str, list[str]],
) -> str | None:
    direct_id = str(row.get(f"{side}_id", "")).strip()
    if direct_id and direct_id in entity_ids:
        return direct_id
    normalized_name = normalize_name(str(row.get(side, "")))
    candidates = alias_index.get(normalized_name, [])
    if len(candidates) == 1:
        return candidates[0]
    return None


def _build_evidence_edges(
    *,
    source_docs: list[dict[str, Any]],
    mentions: list[dict[str, Any]],
    linked_facts: list[dict[str, Any]],
    entity_ids: set[str],
) -> list[dict[str, Any]]:
    source_doc_ids = {str(row.get("id", "")).strip() for row in source_docs if str(row.get("id", "")).strip()}
    mention_to_entity: dict[str, str] = {}
    for mention in mentions:
        mention_id = str(mention.get("mention_id", "")).strip()
        resolved = str(mention.get("resolved_node_id", "")).strip()
        if mention_id and resolved in entity_ids:
            mention_to_entity[mention_id] = resolved
    for row in linked_facts:
        for side in ("subject", "object"):
            link = row.get(f"{side}_linking", {}) or {}
            mention_id = str(link.get("mention_id", "")).strip()
            entity_id = str(row.get(f"{side}_id", "")).strip()
            if mention_id and entity_id in entity_ids:
                mention_to_entity.setdefault(mention_id, entity_id)

    aggregated: dict[tuple[str, str], dict[str, Any]] = {}
    for mention in mentions:
        mention_id = str(mention.get("mention_id", "")).strip()
        source_doc = str(mention.get("source_doc", "")).strip()
        entity_id = mention_to_entity.get(mention_id)
        if not mention_id or not source_doc or not entity_id:
            continue
        if source_doc not in source_doc_ids or entity_id not in entity_ids:
            continue
        bucket = aggregated.setdefault(
            (source_doc, entity_id),
            {
                "id": stable_id("evidence", source_doc, entity_id),
                "source": source_doc,
                "target": entity_id,
                "relation": "mentions",
                "edge_kind": "evidence",
                "confidence": 1.0,
                "support_count": 0,
                "source_docs": [source_doc],
                "qualifiers": [],
                "derived": False,
                "derivation_type": "",
                "fact_origin": "evidence",
                "provenance_count": 0,
                "evidence_preview": "",
                "_texts": [],
            },
        )
        text = str(mention.get("text", "")).strip()
        if text and text not in bucket["_texts"]:
            bucket["_texts"].append(text)
        bucket["support_count"] += 1
        bucket["provenance_count"] += 1

    edges: list[dict[str, Any]] = []
    for bucket in aggregated.values():
        preview_texts = list(bucket.pop("_texts", []))
        bucket["evidence_preview"] = "、".join(preview_texts[:4])
        edges.append(bucket)
    return sorted(edges, key=lambda row: (-int(row["support_count"]), str(row["source"]), str(row["target"])))


def _edge_evidence_preview(provenance: list[dict[str, Any]]) -> str:
    for item in provenance:
        preview = str(item.get("evidence_span", "")).strip()
        if preview:
            return preview
    return ""


def _build_link_status_distribution(linked_facts: list[dict[str, Any]]) -> dict[str, Any]:
    status_counts: Counter[str] = Counter()
    by_type: dict[str, Counter[str]] = {}
    for row in linked_facts:
        for side in ("subject", "object"):
            link = row.get(f"{side}_linking", {})
            status = str(link.get("link_status", "unknown"))
            expected_type = str(link.get("expected_type") or row.get(f"{side}_type", "Entity"))
            status_counts[status] += 1
            by_type.setdefault(expected_type, Counter())[status] += 1
    return {
        "status_counts": dict(sorted(status_counts.items())),
        "by_type": {
            entity_type: dict(sorted(counter.items()))
            for entity_type, counter in sorted(by_type.items(), key=lambda item: item[0])
        },
    }


def _fact_bearing_unresolved_ids(*fact_rows_groups: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for rows in fact_rows_groups:
        for row in rows:
            for key in ("subject_mention_id", "object_mention_id"):
                mention_id = str(row.get(key, "")).strip()
                if mention_id:
                    ids.add(mention_id)
    return ids


def _detector_bucket_rows(unresolved_mentions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counter = Counter(str(row.get("detected_by") or "unknown") for row in unresolved_mentions)
    return [
        {"detected_by": detected_by, "count": count}
        for detected_by, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def _link_issue_bucket_rows(linked_facts: list[dict[str, Any]], *, status: str) -> list[dict[str, Any]]:
    counter: Counter[tuple[str, str]] = Counter()
    for row in linked_facts:
        relation = str(row.get("relation") or "related_to")
        for side in ("subject", "object"):
            link = row.get(f"{side}_linking", {})
            if str(link.get("link_status") or "") != status:
                continue
            expected_type = str(link.get("expected_type") or row.get(f"{side}_type") or "Entity")
            counter[(expected_type, relation)] += 1
    return [
        {"expected_type": expected_type, "relation": relation, "count": count}
        for (expected_type, relation), count in sorted(counter.items(), key=lambda item: (-item[1], item[0][0], item[0][1]))
    ]


def _default_graph_focus(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, Any]:
    degree_by_node: Counter[str] = Counter()
    for edge in edges:
        degree_by_node[str(edge.get("source", ""))] += 1
        degree_by_node[str(edge.get("target", ""))] += 1

    alan_candidates = [
        node
        for node in nodes
        if str(node.get("node_kind", "entity")) == "entity"
        if normalize_name(str(node.get("name", ""))) == normalize_name("Alan Turing")
    ]
    alan_candidates.sort(
        key=lambda node: (
            0 if str(node.get("type", "")) == "Person" else 1,
            -int(node.get("mention_count", 0) or 0),
            -int(degree_by_node.get(str(node.get("id", "")), 0)),
            str(node.get("id", "")),
        )
    )
    default_node = alan_candidates[0] if alan_candidates else None
    if default_node is None:
        entity_nodes = [node for node in nodes if str(node.get("node_kind", "entity")) == "entity"]
        if entity_nodes:
            default_node = entity_nodes[0]
        elif nodes:
            default_node = nodes[0]
    return {
        "default_center_id": default_node.get("id") if default_node else "",
        "default_center_name": default_node.get("name") if default_node else "",
        "default_mode": "turing_focus",
    }


def _compact_linked_fact(row: dict[str, Any]) -> dict[str, Any]:
    subject_linking = _compact_link_side(row.get("subject_linking", {}))
    object_linking = _compact_link_side(row.get("object_linking", {}))
    return {
        "fact_id": row.get("fact_id"),
        "source_doc": row.get("source_doc"),
        "relation": row.get("relation"),
        "subject": row.get("subject"),
        "object": row.get("object"),
        "subject_type": row.get("subject_type"),
        "object_type": row.get("object_type"),
        "confidence": round(float(row.get("confidence", 0.0)), 4),
        "evidence_span": row.get("evidence_span", ""),
        "qualifiers": list(row.get("qualifiers", [])),
        "subject_linking": subject_linking,
        "object_linking": object_linking,
        "has_review": subject_linking["link_status"] == "review" or object_linking["link_status"] == "review",
        "has_nil": subject_linking["link_status"] == "nil" or object_linking["link_status"] == "nil",
    }


def _compact_link_side(link: dict[str, Any]) -> dict[str, Any]:
    final_link = link.get("final_link") or {}
    return {
        "mention": link.get("mention"),
        "expected_type": link.get("expected_type"),
        "link_status": link.get("link_status", "unknown"),
        "confidence": round(float(link.get("confidence", 0.0)), 4),
        "reason": link.get("reason", ""),
        "nil_cluster_id": link.get("nil_cluster_id"),
        "final_link": {
            "entity_id": final_link.get("entity_id"),
            "canonical_name": final_link.get("canonical_name"),
            "type": final_link.get("type"),
            "score": round(float(final_link.get("score", 0.0)), 4) if final_link else 0.0,
            "matched_by": list(final_link.get("matched_by", [])),
        },
        "top_k_candidates": [_compact_link_candidate(candidate) for candidate in list(link.get("top_k_candidates", []))[:5]],
    }


def _compact_link_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "entity_id": candidate.get("entity_id"),
        "canonical_name": candidate.get("canonical_name"),
        "type": candidate.get("type"),
        "score": round(float(candidate.get("score", 0.0)), 4),
        "matched_by": list(candidate.get("matched_by", [])),
        "candidate_sources": list(candidate.get("candidate_sources", [])),
    }


def _compact_review_mention(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "mention_id": row.get("mention_id"),
        "text": row.get("text"),
        "source_doc": row.get("source_doc"),
        "expected_type": row.get("expected_type"),
        "detected_by": row.get("detected_by"),
        "resolution_status": row.get("resolution_status"),
        "resolved_node_id": row.get("resolved_node_id"),
    }


def _coverage_improvements(relation_coverage: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for detail in relation_coverage.get("details", []):
        before = float(detail.get("coverage_ratio_before_derivation", 0.0))
        after = float(detail.get("coverage_ratio_after_derivation", 0.0))
        if after <= before:
            continue
        rows.append(
            {
                "id": detail.get("id"),
                "coverage_ratio_before_derivation": before,
                "coverage_ratio_after_derivation": after,
                "covered_after_derivation": detail.get("covered_after_derivation", []),
                "missing_before_derivation": detail.get("missing_before_derivation", []),
            }
        )
    return rows


def _counter_rows(counter: Counter[str]) -> list[dict[str, Any]]:
    return [
        {"relation": relation, "count": count}
        for relation, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def _report_excerpt(path: Path, *, max_lines: int = 24) -> str:
    if not path.exists():
        return ""
    lines = [line.rstrip() for line in path.read_text(encoding="utf-8").splitlines()]
    trimmed = [line for line in lines if line.strip()]
    return "\n".join(trimmed[:max_lines])
