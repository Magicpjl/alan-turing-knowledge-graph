from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from turing_kg.io_utils import ensure_dir, write_jsonl


def cypher_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def cypher_label(value: str) -> str:
    label = re.sub(r"[^A-Za-z0-9_]", "_", value)
    if not label or label[0].isdigit():
        label = f"L_{label}"
    return label


def export_entities(path: str | Path, entities: list[dict[str, Any]]) -> None:
    write_jsonl(path, entities)


def export_facts(path: str | Path, facts: list[dict[str, Any]]) -> None:
    write_jsonl(path, facts)


def export_cypher(path: str | Path, entities: list[dict[str, Any]], facts: list[dict[str, Any]]) -> None:
    path = Path(path)
    ensure_dir(path.parent)
    lines: list[str] = [
        "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.id IS UNIQUE;",
        "CREATE CONSTRAINT fact_id IF NOT EXISTS FOR (f:Fact) REQUIRE f.id IS UNIQUE;",
        "CREATE CONSTRAINT source_doc_id IF NOT EXISTS FOR (d:SourceDoc) REQUIRE d.id IS UNIQUE;",
    ]
    for entity in entities:
        labels = ":".join(["Entity", cypher_label(entity["type"])])
        lines.append(
            f"MERGE (e:{labels} {{id: {cypher_value(entity['entity_id'])}}}) "
            f"SET e.name = {cypher_value(entity['canonical_name'])}, "
            f"e.type = {cypher_value(entity['type'])}, "
            f"e.aliases = {cypher_value(entity.get('aliases', []))}, "
            f"e.source_ids = {cypher_value(json.dumps(entity.get('source_ids', {}), ensure_ascii=False))}, "
            f"e.mention_count = {int(entity.get('mention_count', 0))}, "
            f"e.link_confidence_max = {float(entity.get('link_confidence_max', 0.0)):.4f}, "
            f"e.entity_origin = {cypher_value(entity.get('entity_origin', 'seed'))}, "
            f"e.resolution_status = {cypher_value(entity.get('resolution_status', 'linked'))};"
        )
    for fact in facts:
        if not fact.get("subject_id") or not fact.get("object_id"):
            continue
        relation_type = cypher_label(fact["relation"]).upper()
        claim_id = fact.get("claim_id") or fact.get("fact_id")
        lines.append(
            f"MERGE (f:Fact {{id: {cypher_value(claim_id)}}}) "
            f"SET f.relation = {cypher_value(fact['relation'])}, "
            f"f.confidence = {float(fact.get('confidence', 0.0)):.4f}, "
            f"f.source_based_confidence = {float(fact.get('source_based_confidence', 0.0)):.4f}, "
            f"f.support_count = {int(fact.get('support_count', 0))}, "
            f"f.qualifiers = {cypher_value(json.dumps(fact.get('qualifiers', []), ensure_ascii=False))}, "
            f"f.conflict_status = {cypher_value(fact.get('conflict_status', ''))}, "
            f"f.fact_origin = {cypher_value(fact.get('fact_origin', 'fused'))}, "
            f"f.derivation_type = {cypher_value(fact.get('derivation_type', ''))};"
        )
        lines.append(
            f"MATCH (s:Entity {{id: {cypher_value(fact.get('subject_id'))}}}), "
            f"(o:Entity {{id: {cypher_value(fact.get('object_id'))}}}), "
            f"(f:Fact {{id: {cypher_value(claim_id)}}}) "
            "MERGE (s)-[:FACT_SUBJECT]->(f) "
            "MERGE (f)-[:FACT_OBJECT]->(o) "
            f"MERGE (s)-[rel:{relation_type} {{claim_id: {cypher_value(claim_id)}}}]->(o) "
            f"SET rel.confidence = {float(fact.get('confidence', 0.0)):.4f}, "
            f"rel.support_count = {int(fact.get('support_count', 0))}, "
            f"rel.relation = {cypher_value(fact['relation'])};"
        )
        for provenance in fact.get("provenance", []):
            source_doc = provenance.get("source_doc")
            if not source_doc:
                continue
            lines.append(
                f"MERGE (d:SourceDoc {{id: {cypher_value(source_doc)}}}) "
                f"SET d.title = {cypher_value(provenance.get('title'))}, "
                f"d.source_type = {cypher_value(provenance.get('source_type'))}, "
                f"d.url = {cypher_value(provenance.get('url'))};"
            )
            lines.append(
                f"MATCH (f:Fact {{id: {cypher_value(claim_id)}}}), "
                f"(d:SourceDoc {{id: {cypher_value(source_doc)}}}) "
                f"MERGE (f)-[:SUPPORTED_BY {{evidence_span: {cypher_value(provenance.get('evidence_span', ''))}}}]->(d);"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(
    path: str | Path,
    *,
    taxonomy_report: dict[str, Any],
    raw_count: int,
    valid_count: int,
    rejected_count: int,
    entity_count: int,
    fused_count: int,
    derived_count: int,
    sameas_count: int,
    conflict_count: int,
    metrics: dict[str, Any] | None = None,
    agentic_review_enabled: bool = False,
) -> None:
    path = Path(path)
    ensure_dir(path.parent)
    metrics = metrics or {}
    lines = [
        "# Alan Turing KG Report",
        "",
        "## Pipeline Summary",
        "",
        f"- Taxonomy nodes: {taxonomy_report.get('node_count', 0)}",
        f"- Taxonomy aliases: {taxonomy_report.get('alias_count', 0)}",
        f"- Raw extracted facts: {raw_count}",
        f"- Valid candidate facts: {valid_count}",
        f"- Rejected facts: {rejected_count}",
        f"- Linked entities: {entity_count}",
        f"- Fused facts: {fused_count}",
        f"- Derived facts: {derived_count}",
        f"- sameAs candidates: {sameas_count}",
        f"- Conflict groups: {conflict_count}",
        f"- Agentic review enabled: {agentic_review_enabled}",
        "",
        "## Taxonomy Sources",
        "",
    ]
    for source in taxonomy_report.get("sources", []):
        lines.append(
            f"- {source.get('source')}: count={source.get('count')}, "
            f"enabled={source.get('enabled')}, refreshed={source.get('refreshed')}, "
            f"error={source.get('error')}"
        )
    lines.extend(["", "## Evaluation", ""])
    if metrics:
        for key, value in metrics.items():
            lines.append(f"- {key}: `{json.dumps(value, ensure_ascii=False)}`")
    else:
        lines.append("- Evaluation was not run.")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
