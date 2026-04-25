from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from turing_kg.fusion.provenance_merger import merge_provenance
from turing_kg.io_utils import stable_id


SOURCE_WEIGHTS = {
    "wikidata": 0.9,
    "turing_digital_archive": 0.88,
    "dbpedia": 0.78,
    "wikipedia": 0.75,
    "local_seed": 0.65,
    "unknown": 0.55,
}


def qualifier_key(qualifiers: list[dict[str, Any]]) -> str:
    normalized = sorted(
        [{"name": item.get("name"), "value": str(item.get("value"))} for item in qualifiers],
        key=lambda item: (item["name"] or "", item["value"] or ""),
    )
    return json.dumps(normalized, sort_keys=True)


class Corroborator:
    def corroborate(self, linked_facts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        groups: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for fact in linked_facts:
            key = (
                fact.get("subject_id", fact["subject"]),
                fact["relation"],
                fact.get("object_id", fact["object"]),
                qualifier_key(fact.get("qualifiers", [])),
            )
            groups[key].append(fact)

        fused: list[dict[str, Any]] = []
        group_rows: list[dict[str, Any]] = []
        for key, rows in groups.items():
            representative = max(rows, key=lambda row: row.get("confidence", 0.0))
            provenance = merge_provenance(rows)
            source_docs = sorted({prov.get("source_doc") for prov in provenance if prov.get("source_doc")})
            source_confidence = self._source_confidence(rows)
            confidence = min(1.0, max(row.get("confidence", 0.0) for row in rows) * 0.72 + source_confidence * 0.28)
            claim_id = stable_id("claim", *key)
            fused_row = {
                "claim_id": claim_id,
                "fact_id": claim_id,
                "candidate_fact_ids": [row["fact_id"] for row in rows],
                "subject": representative["subject"],
                "relation": representative["relation"],
                "object": representative["object"],
                "qualifiers": representative.get("qualifiers", []),
                "subject_type": representative["subject_type"],
                "object_type": representative["object_type"],
                "subject_id": representative.get("subject_id"),
                "object_id": representative.get("object_id"),
                "confidence": round(confidence, 4),
                "source_based_confidence": round(source_confidence, 4),
                "support_count": len(source_docs),
                "source_docs": source_docs,
                "provenance": provenance,
                "alternative_claims": [],
            }
            fused.append(fused_row)
            group_rows.append(
                {
                    "claim_id": claim_id,
                    "group_key": list(key),
                    "candidate_fact_ids": [row["fact_id"] for row in rows],
                    "support_count": len(source_docs),
                    "source_docs": source_docs,
                }
            )
        return sorted(fused, key=lambda row: row["claim_id"]), group_rows

    def _source_confidence(self, rows: list[dict[str, Any]]) -> float:
        negative_log = 0.0
        for row in rows:
            source_types = {prov.get("source_type", "unknown") for prov in row.get("provenance", [])} or {"unknown"}
            weight = max(SOURCE_WEIGHTS.get(source_type, 0.55) for source_type in source_types)
            confidence = max(0.01, min(0.99, float(row.get("confidence", 0.0)) * weight))
            negative_log += math.log(1.0 - confidence)
        return 1.0 - math.exp(negative_log)
