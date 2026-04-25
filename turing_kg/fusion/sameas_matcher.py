from __future__ import annotations

from itertools import combinations
from typing import Any

from turing_kg.io_utils import normalize_name, stable_id


class SameAsMatcher:
    def candidate_pairs(self, entities: list[dict[str, Any]], linked_facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
        local_neighborhood = self._neighborhood(linked_facts)
        candidates: list[dict[str, Any]] = []
        for left, right in combinations(entities, 2):
            if left["type"] != right["type"]:
                continue
            score, reasons = self._score_pair(left, right, local_neighborhood)
            if score < 0.8:
                continue
            status = "accepted_auto" if score >= 0.93 else "review"
            candidates.append(
                {
                    "sameas_id": stable_id("sameas", left["entity_id"], right["entity_id"]),
                    "left_entity_id": left["entity_id"],
                    "right_entity_id": right["entity_id"],
                    "left_name": left["canonical_name"],
                    "right_name": right["canonical_name"],
                    "type": left["type"],
                    "score": round(score, 4),
                    "reasons": reasons,
                    "status": status,
                }
            )
        return sorted(candidates, key=lambda item: item["score"], reverse=True)

    def _score_pair(
        self,
        left: dict[str, Any],
        right: dict[str, Any],
        neighborhoods: dict[str, set[tuple[str, str]]],
    ) -> tuple[float, list[str]]:
        reasons: list[str] = []
        score = 0.0
        left_names = {normalize_name(left["canonical_name"]), *(normalize_name(alias) for alias in left.get("aliases", []))}
        right_names = {normalize_name(right["canonical_name"]), *(normalize_name(alias) for alias in right.get("aliases", []))}
        if left_names & right_names:
            score += 0.38
            reasons.append("alias_overlap")
        left_sources = {f"{k}:{v}" for k, v in left.get("source_ids", {}).items()}
        right_sources = {f"{k}:{v}" for k, v in right.get("source_ids", {}).items()}
        if left_sources & right_sources:
            score += 0.45
            reasons.append("shared_authority_id")
        left_neighbors = neighborhoods.get(left["entity_id"], set())
        right_neighbors = neighborhoods.get(right["entity_id"], set())
        if left_neighbors and right_neighbors:
            overlap = len(left_neighbors & right_neighbors) / max(len(left_neighbors | right_neighbors), 1)
            if overlap > 0:
                score += min(0.22, overlap * 0.45)
                reasons.append(f"local_relation_overlap={overlap:.2f}")
        if left.get("entity_origin") == right.get("entity_origin"):
            score += 0.05
            reasons.append("source_agreement")
        if left["type"] == right["type"]:
            score += 0.08
            reasons.append("same_type")
        return min(score, 1.0), reasons

    def _neighborhood(self, facts: list[dict[str, Any]]) -> dict[str, set[tuple[str, str]]]:
        neighborhoods: dict[str, set[tuple[str, str]]] = {}
        for fact in facts:
            subj = fact.get("subject_id")
            obj = fact.get("object_id")
            relation = fact.get("relation")
            if subj:
                neighborhoods.setdefault(subj, set()).add((relation, obj))
            if obj:
                neighborhoods.setdefault(obj, set()).add((f"inverse:{relation}", subj))
        return neighborhoods
