from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from turing_kg.io_utils import read_json, read_jsonl, write_json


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
    "frontend_config.json",
    "evaluation.json",
    "relation_coverage.json",
    "report.md",
    "graph.cypher",
    "entities.jsonl",
    "facts.jsonl",
    "derived_facts.jsonl",
    "sameas_candidates.jsonl",
]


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
    config = {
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
    write_json(output / "demo_bundle.json", bundle)
    frontend_config_path = output / "frontend_config.json"
    if not frontend_config_path.exists():
        write_frontend_config(frontend_config_path, output_dir_label=output.name)
    return bundle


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


def _collect_nil_clusters(linked_facts: list[dict[str, Any]], *, limit: int) -> list[dict[str, Any]]:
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
    return rows[:limit]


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
