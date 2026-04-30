from __future__ import annotations

from typing import Any

from turing_kg.config import SchemaManager
from turing_kg.io_utils import normalize_name, stable_id


TIME_QUALIFIERS = {"point_in_time", "start_time", "end_time"}


class DerivedFactBuilder:
    def __init__(self, schema: SchemaManager) -> None:
        self.schema = schema

    def materialize(
        self,
        fused_facts: list[dict[str, Any]],
        sameas_candidates: list[dict[str, Any]],
        entities: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        entity_index = {entity["entity_id"]: entity for entity in entities}
        value_index = {
            (normalize_name(entity.get("canonical_name", "")), entity.get("type", "")): entity["entity_id"]
            for entity in entities
            if entity.get("canonical_name") and entity.get("type") and entity.get("entity_id")
        }
        derived_entities: dict[str, dict[str, Any]] = {}
        derived_facts: list[dict[str, Any]] = []
        existing_keys = {self._fact_key(fact) for fact in fused_facts}
        derived_keys: set[tuple[str, str, str]] = set()

        for fact in fused_facts:
            qualifiers = fact.get("qualifiers", [])
            for qualifier in qualifiers:
                name = qualifier.get("name")
                value = str(qualifier.get("value", "")).strip()
                if not value:
                    continue
                object_id: str | None = None
                created_entity: dict[str, Any] | None = None
                if name in TIME_QUALIFIERS:
                    object_id, created_entity = self._value_entity(
                        value_index,
                        derived_entities,
                        value=value,
                        entity_type="Concept",
                        origin="derived_time",
                    )
                    row = self._derived_fact(
                        fact,
                        relation="has_time",
                        object_name=value,
                        object_id=object_id,
                        object_type="Concept",
                        derivation_type="qualifier_materialization",
                        base_artifact_ids=[],
                        reason=f"Materialized from qualifier {name}={value}.",
                    )
                    self._append_fact(row, derived_facts, existing_keys, derived_keys)
                if name == "role":
                    object_id, created_entity = self._value_entity(
                        value_index,
                        derived_entities,
                        value=value,
                        entity_type="Concept",
                        origin="derived_role",
                    )
                    row = self._derived_fact(
                        fact,
                        relation="has_role",
                        object_name=value,
                        object_id=object_id,
                        object_type="Concept",
                        derivation_type="qualifier_materialization",
                        base_artifact_ids=[],
                        reason=f"Materialized from qualifier {name}={value}.",
                    )
                    self._append_fact(row, derived_facts, existing_keys, derived_keys)
                if created_entity and object_id:
                    value_index[(normalize_name(value), "Concept")] = object_id

            if fact.get("relation") == "influenced":
                row = self._derived_fact(
                    fact,
                    relation="influenced_by",
                    object_name=str(fact.get("subject", "")),
                    object_id=fact.get("subject_id"),
                    object_type=fact.get("subject_type"),
                    derivation_type="inverse_materialization",
                    base_artifact_ids=[],
                    reason="Materialized inverse relation from influenced.",
                    swap_subject_object=True,
                )
                self._append_fact(row, derived_facts, existing_keys, derived_keys)

        for sameas in sameas_candidates:
            if sameas.get("status") != "accepted_auto":
                continue
            left = entity_index.get(sameas.get("left_entity_id"))
            right = entity_index.get(sameas.get("right_entity_id"))
            if not left or not right:
                continue
            row = {
                "claim_id": stable_id(
                    "claim",
                    "same_as",
                    sameas["left_entity_id"],
                    sameas["right_entity_id"],
                    sameas.get("score", 0.0),
                ),
                "fact_id": stable_id(
                    "claim",
                    "same_as",
                    sameas["left_entity_id"],
                    sameas["right_entity_id"],
                    sameas.get("score", 0.0),
                ),
                "candidate_fact_ids": [],
                "base_claim_ids": [],
                "base_artifact_ids": [sameas["sameas_id"]],
                "subject": left["canonical_name"],
                "relation": "same_as",
                "object": right["canonical_name"],
                "qualifiers": [],
                "subject_type": left["type"],
                "object_type": right["type"],
                "subject_id": left["entity_id"],
                "object_id": right["entity_id"],
                "confidence": round(float(sameas.get("score", 0.0)), 4),
                "source_based_confidence": round(float(sameas.get("score", 0.0)), 4),
                "support_count": 1,
                "source_docs": [],
                "provenance": [],
                "alternative_claims": [],
                "conflict_status": "derived",
                "canonical_value": right["canonical_name"],
                "resolution_reason": f"Materialized from accepted sameAs candidate with score={float(sameas.get('score', 0.0)):.4f}.",
                "fact_origin": "derived",
                "derivation_type": "sameas_materialization",
            }
            self._append_fact(row, derived_facts, existing_keys, derived_keys, symmetric=True)

        return sorted(derived_entities.values(), key=lambda item: (item["type"], item["canonical_name"])), sorted(
            derived_facts,
            key=lambda item: (item["relation"], item["subject"], item["object"], item["fact_id"]),
        )

    def merge_entities(self, entities: list[dict[str, Any]], derived_entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {entity["entity_id"]: dict(entity) for entity in entities}
        for entity in derived_entities:
            if entity["entity_id"] not in merged:
                merged[entity["entity_id"]] = dict(entity)
                continue
            existing = merged[entity["entity_id"]]
            existing["aliases"] = sorted(set(existing.get("aliases", [])) | set(entity.get("aliases", [])))
            existing["source_ids"] = {**existing.get("source_ids", {}), **entity.get("source_ids", {})}
            existing["mention_count"] = int(existing.get("mention_count", 0)) + int(entity.get("mention_count", 0))
        return sorted(merged.values(), key=lambda item: (item["type"], item["canonical_name"]))

    def _value_entity(
        self,
        value_index: dict[tuple[str, str], str],
        derived_entities: dict[str, dict[str, Any]],
        *,
        value: str,
        entity_type: str,
        origin: str,
    ) -> tuple[str, dict[str, Any] | None]:
        key = (normalize_name(value), entity_type)
        existing_id = value_index.get(key)
        if existing_id:
            return existing_id, None
        entity_id = stable_id("ent", origin, entity_type, value)
        entity = {
            "entity_id": entity_id,
            "canonical_name": value,
            "type": entity_type,
            "aliases": [value],
            "source_ids": {"derived": f"{origin}:{value}"},
            "mentions": [],
            "mention_count": 0,
            "link_confidence_max": 0.0,
            "entity_origin": origin,
            "resolution_status": "derived",
        }
        derived_entities[entity_id] = entity
        return entity_id, entity

    def _derived_fact(
        self,
        fact: dict[str, Any],
        *,
        relation: str,
        object_name: str,
        object_id: str | None,
        object_type: str | None,
        derivation_type: str,
        base_artifact_ids: list[str],
        reason: str,
        swap_subject_object: bool = False,
    ) -> dict[str, Any]:
        base_claim_id = fact.get("claim_id") or fact.get("fact_id")
        subject = fact.get("subject")
        subject_id = fact.get("subject_id")
        subject_type = fact.get("subject_type")
        provenance = list(fact.get("provenance", []))
        source_docs = list(fact.get("source_docs", [])) or sorted(
            {prov.get("source_doc") for prov in provenance if prov.get("source_doc")}
        )
        confidence = round(float(fact.get("confidence", 0.0)), 4)
        source_based_confidence = round(float(fact.get("source_based_confidence", confidence)), 4)
        if swap_subject_object:
            subject = fact.get("object")
            subject_id = fact.get("object_id")
            subject_type = fact.get("object_type")
        claim_id = stable_id(
            "claim",
            derivation_type,
            base_claim_id,
            relation,
            subject_id or subject,
            object_id or object_name,
        )
        return {
            "claim_id": claim_id,
            "fact_id": claim_id,
            "candidate_fact_ids": [],
            "base_claim_ids": [base_claim_id] if base_claim_id else [],
            "base_artifact_ids": base_artifact_ids,
            "subject": subject,
            "relation": relation,
            "object": object_name,
            "qualifiers": [],
            "subject_type": subject_type,
            "object_type": object_type,
            "subject_id": subject_id,
            "object_id": object_id,
            "confidence": confidence,
            "source_based_confidence": source_based_confidence,
            "support_count": int(fact.get("support_count", 1)),
            "source_docs": source_docs,
            "provenance": provenance,
            "alternative_claims": [],
            "conflict_status": "derived",
            "canonical_value": object_name,
            "resolution_reason": reason,
            "fact_origin": "derived",
            "derivation_type": derivation_type,
        }

    def _append_fact(
        self,
        row: dict[str, Any],
        rows: list[dict[str, Any]],
        existing_keys: set[tuple[str, str, str]],
        derived_keys: set[tuple[str, str, str]],
        *,
        symmetric: bool = False,
    ) -> None:
        if not row.get("subject_id") or not row.get("object_id"):
            return
        key = self._fact_key(row, symmetric=symmetric)
        if key in existing_keys or key in derived_keys:
            return
        derived_keys.add(key)
        rows.append(row)

    def _fact_key(self, fact: dict[str, Any], *, symmetric: bool = False) -> tuple[str, str, str]:
        subject_id = str(fact.get("subject_id") or fact.get("subject") or "")
        object_id = str(fact.get("object_id") or fact.get("object") or "")
        relation = str(fact.get("relation") or "")
        if symmetric or relation == "same_as":
            left, right = sorted((subject_id, object_id))
            return left, relation, right
        return subject_id, relation, object_id
