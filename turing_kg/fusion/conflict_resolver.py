from __future__ import annotations

from collections import defaultdict
from typing import Any

from turing_kg.config import SchemaManager


TIME_QUALIFIERS = {"point_in_time", "start_time", "end_time"}


class ConflictResolver:
    def __init__(self, schema: SchemaManager) -> None:
        self.schema = schema

    def resolve(self, fused_facts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        conflicts: list[dict[str, Any]] = []
        by_slot: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for fact in fused_facts:
            if self.schema.is_single_value_relation(fact["relation"]):
                by_slot[(fact.get("subject_id") or fact["subject"], fact["relation"])].append(fact)

        for slot, rows in by_slot.items():
            object_values = {row.get("object_id") or row["object"] for row in rows}
            if len(object_values) <= 1:
                for row in rows:
                    row["canonical_value"] = row["object"]
                    row["conflict_status"] = "uncontested"
                    row["resolution_reason"] = "single surviving value"
                continue
            canonical = max(rows, key=self._row_rank)
            alternatives = [
                {
                    "claim_id": row["claim_id"],
                    "value": row["object"],
                    "object_id": row.get("object_id"),
                    "confidence": row.get("confidence"),
                    "support_count": row.get("support_count"),
                    "source_docs": row.get("source_docs", []),
                    "resolution_reason": self._resolution_reason(row),
                }
                for row in rows
                if row["claim_id"] != canonical["claim_id"]
            ]
            for row in rows:
                row["canonical_value"] = canonical["object"]
                row["conflict_status"] = "canonical" if row["claim_id"] == canonical["claim_id"] else "alternative_retained"
                row["resolution_reason"] = self._resolution_reason(row)
                if row["claim_id"] == canonical["claim_id"]:
                    row["alternative_claims"] = alternatives
            conflicts.append(
                {
                    "slot": {"subject_id": slot[0], "relation": slot[1]},
                    "canonical_claim_id": canonical["claim_id"],
                    "canonical_value": canonical["object"],
                    "canonical_reason": self._resolution_reason(canonical),
                    "alternative_claims": alternatives,
                }
            )

        for fact in fused_facts:
            fact.setdefault("canonical_value", fact["object"])
            fact.setdefault("conflict_status", "not_single_value")
            fact.setdefault("alternative_claims", [])
            fact.setdefault("resolution_reason", self._resolution_reason(fact))
        return fused_facts, conflicts

    def _row_rank(self, row: dict[str, Any]) -> tuple[float, float, float, float]:
        return (
            self._time_completeness(row),
            float(row.get("source_based_confidence", 0.0)),
            float(row.get("support_count", 0)),
            float(row.get("confidence", 0.0)),
        )

    def _time_completeness(self, row: dict[str, Any]) -> float:
        qualifiers = row.get("qualifiers", [])
        if not qualifiers:
            return 0.0
        present = {qualifier.get("name") for qualifier in qualifiers if qualifier.get("name") in TIME_QUALIFIERS}
        return len(present) / len(TIME_QUALIFIERS)

    def _resolution_reason(self, row: dict[str, Any]) -> str:
        return (
            f"time_completeness={self._time_completeness(row):.2f};"
            f"source_based_confidence={float(row.get('source_based_confidence', 0.0)):.4f};"
            f"support_count={float(row.get('support_count', 0)):.1f};"
            f"confidence={float(row.get('confidence', 0.0)):.4f}"
        )
