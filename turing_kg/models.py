from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .io_utils import dedupe_preserve_order, normalize_name, stable_id


@dataclass
class SourceDoc:
    id: str
    title: str
    text: str
    source_type: str = "unknown"
    url: str | None = None
    retrieved_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.metadata = self._hydrate_metadata(self.metadata)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SourceDoc":
        return cls(
            id=str(data["id"]),
            title=data.get("title", str(data["id"])),
            text=data.get("text", ""),
            source_type=data.get("source_type", "unknown"),
            url=data.get("url"),
            retrieved_at=data.get("retrieved_at"),
            metadata=data.get("metadata", {}),
        )

    def _hydrate_metadata(self, metadata: dict[str, Any] | None) -> dict[str, Any]:
        hydrated = dict(metadata or {})
        hydrated.setdefault("provider", self._default_provider())
        hydrated.setdefault("content_kind", self._default_content_kind())
        return hydrated

    def _default_provider(self) -> str:
        if self.source_type == "local_seed":
            return "local_seed"
        if self.source_type == "wikipedia":
            return "wikipedia"
        return self.source_type or "unknown"

    def _default_content_kind(self) -> str:
        if self.source_type == "local_seed":
            return "seed"
        if self.source_type == "wikipedia":
            return "wikipedia"
        return "html"

    def provenance(self, evidence_span: str) -> dict[str, Any]:
        return {
            "source_doc": self.id,
            "title": self.title,
            "source_type": self.source_type,
            "url": self.url,
            "retrieved_at": self.retrieved_at,
            "evidence_span": evidence_span,
        }


@dataclass
class TaxonomyNode:
    canonical_name: str
    aliases: list[str]
    type: str
    parent_path: list[str]
    description: str
    source_ids: dict[str, str] = field(default_factory=dict)
    authority_score: float = 0.0
    entity_origin: str = "seed"
    node_id: str | None = None

    def __post_init__(self) -> None:
        self.aliases = dedupe_preserve_order([self.canonical_name, *self.aliases])
        if not self.node_id:
            preferred = self.source_ids.get("wikidata") or self.source_ids.get("local_seed")
            self.node_id = stable_id("ent", self.type, preferred or self.canonical_name)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaxonomyNode":
        return cls(
            canonical_name=data["canonical_name"],
            aliases=list(data.get("aliases", [])),
            type=data["type"],
            parent_path=list(data.get("parent_path", [])),
            description=data.get("description", ""),
            source_ids=dict(data.get("source_ids", {})),
            authority_score=float(data.get("authority_score", 0.0)),
            entity_origin=data.get("entity_origin", "seed"),
            node_id=data.get("node_id"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "canonical_name": self.canonical_name,
            "aliases": self.aliases,
            "type": self.type,
            "parent_path": self.parent_path,
            "description": self.description,
            "source_ids": self.source_ids,
            "authority_score": self.authority_score,
            "entity_origin": self.entity_origin,
        }

    def index_text(self) -> str:
        return " ".join([self.canonical_name, *self.aliases, self.type, " ".join(self.parent_path), self.description])


@dataclass
class Mention:
    text: str
    start: int
    end: int
    expected_type: str
    sentence: str
    source_doc: str
    detected_by: str
    normalized_text: str = ""
    mention_id: str | None = None
    resolved_node_id: str | None = None
    resolution_status: str = "unresolved"
    source_ids: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.normalized_text:
            self.normalized_text = normalize_name(self.text)
        if not self.mention_id:
            self.mention_id = stable_id("mention", self.source_doc, self.start, self.end, self.expected_type, self.text)
        if self.resolved_node_id and self.resolution_status == "unresolved":
            self.resolution_status = "local"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Mention":
        return cls(
            text=data["text"],
            start=int(data["start"]),
            end=int(data["end"]),
            expected_type=data["expected_type"],
            sentence=data["sentence"],
            source_doc=data["source_doc"],
            detected_by=data["detected_by"],
            normalized_text=data.get("normalized_text", ""),
            mention_id=data.get("mention_id"),
            resolved_node_id=data.get("resolved_node_id"),
            resolution_status=data.get("resolution_status", "unresolved"),
            source_ids=dict(data.get("source_ids", {})),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mention_id": self.mention_id,
            "text": self.text,
            "start": self.start,
            "end": self.end,
            "expected_type": self.expected_type,
            "sentence": self.sentence,
            "source_doc": self.source_doc,
            "detected_by": self.detected_by,
            "normalized_text": self.normalized_text,
            "resolved_node_id": self.resolved_node_id,
            "resolution_status": self.resolution_status,
            "source_ids": self.source_ids,
        }


@dataclass
class FactCandidate:
    subject: str
    relation: str
    object: str
    qualifiers: list[dict[str, Any]]
    subject_type: str
    object_type: str
    evidence_span: str
    source_doc: str
    confidence: float
    provenance: list[dict[str, Any]] = field(default_factory=list)
    fact_id: str | None = None
    validation: dict[str, Any] = field(default_factory=dict)
    extraction_method: str = "rule_based_schema_constrained"
    subject_mention_id: str | None = None
    object_mention_id: str | None = None
    subject_surface: str | None = None
    object_surface: str | None = None

    def __post_init__(self) -> None:
        if not self.fact_id:
            self.fact_id = stable_id(
                "fact",
                self.source_doc,
                self.subject,
                self.relation,
                self.object,
                self.evidence_span,
            )
        if not self.subject_surface:
            self.subject_surface = self.subject
        if not self.object_surface:
            self.object_surface = self.object

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "FactCandidate":
        return cls(
            subject=data["subject"],
            relation=data["relation"],
            object=data["object"],
            qualifiers=list(data.get("qualifiers", [])),
            subject_type=data["subject_type"],
            object_type=data["object_type"],
            evidence_span=data["evidence_span"],
            source_doc=data["source_doc"],
            confidence=float(data.get("confidence", 0.0)),
            provenance=list(data.get("provenance", [])),
            fact_id=data.get("fact_id"),
            validation=dict(data.get("validation", {})),
            extraction_method=data.get("extraction_method", "rule_based_schema_constrained"),
            subject_mention_id=data.get("subject_mention_id"),
            object_mention_id=data.get("object_mention_id"),
            subject_surface=data.get("subject_surface"),
            object_surface=data.get("object_surface"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "subject": self.subject,
            "relation": self.relation,
            "object": self.object,
            "qualifiers": self.qualifiers,
            "subject_type": self.subject_type,
            "object_type": self.object_type,
            "evidence_span": self.evidence_span,
            "source_doc": self.source_doc,
            "confidence": round(float(self.confidence), 4),
            "provenance": self.provenance,
            "validation": self.validation,
            "extraction_method": self.extraction_method,
            "subject_mention_id": self.subject_mention_id,
            "object_mention_id": self.object_mention_id,
            "subject_surface": self.subject_surface,
            "object_surface": self.object_surface,
        }


@dataclass
class EntityLinkCandidate:
    entity_id: str
    canonical_name: str
    type: str
    score: float
    matched_by: list[str]
    source_ids: dict[str, str] = field(default_factory=dict)
    rationale: str = ""
    aliases: list[str] = field(default_factory=list)
    description: str = ""
    candidate_sources: list[str] = field(default_factory=list)
    score_breakdown: dict[str, float] = field(default_factory=dict)
    entity_origin: str = "seed"

    def recalculate_score(self) -> None:
        self.score = round(sum(float(value) for value in self.score_breakdown.values()), 4)

    def set_score_component(self, name: str, value: float) -> None:
        self.score_breakdown[name] = round(float(value), 4)
        self.recalculate_score()

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "canonical_name": self.canonical_name,
            "type": self.type,
            "score": round(float(self.score), 4),
            "matched_by": self.matched_by,
            "source_ids": self.source_ids,
            "rationale": self.rationale,
            "aliases": self.aliases,
            "description": self.description,
            "candidate_sources": self.candidate_sources,
            "score_breakdown": {key: round(float(value), 4) for key, value in self.score_breakdown.items()},
            "entity_origin": self.entity_origin,
        }
