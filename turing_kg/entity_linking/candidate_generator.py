from __future__ import annotations

import difflib
from typing import Any

from turing_kg.io_utils import normalize_name, tokenize
from turing_kg.models import EntityLinkCandidate, TaxonomyNode
from turing_kg.taxonomy.index import TaxonomyIndex

from .external_resolver import ExternalEntityResolver


def lexical_similarity(left: str, right: str) -> float:
    return difflib.SequenceMatcher(None, normalize_name(left), normalize_name(right)).ratio()


class CandidateGenerator:
    def __init__(
        self,
        taxonomy: TaxonomyIndex,
        top_k: int = 8,
        *,
        external_resolver: ExternalEntityResolver | None = None,
    ) -> None:
        self.taxonomy = taxonomy
        self.top_k = top_k
        self.external_resolver = external_resolver

    def generate(
        self,
        mention: str,
        *,
        expected_type: str | None = None,
        context: str = "",
        top_k: int | None = None,
    ) -> list[EntityLinkCandidate]:
        candidates: dict[str, EntityLinkCandidate] = {}
        top_k = top_k or self.top_k
        context_text = " ".join(part for part in [mention, context] if part)

        for match in self.taxonomy.lookup_alias(mention, expected_type=expected_type):
            node = self.taxonomy.get(match["node_id"])
            if not node:
                continue
            self._upsert(candidates, self._node_to_row(node), mention, expected_type, context_text, matched_by="exact_alias", alias_raw=1.0)

        mention_key = normalize_name(mention)
        for node in self.taxonomy.nodes:
            if expected_type and node.type != expected_type:
                continue
            best_alias = max((lexical_similarity(mention_key, alias) for alias in node.aliases), default=0.0)
            if best_alias >= 0.74:
                self._upsert(candidates, self._node_to_row(node), mention, expected_type, context_text, matched_by="fuzzy_alias", alias_raw=best_alias)

        for hit in self.taxonomy.query(context_text, top_k=top_k * 2, type_filter=[expected_type] if expected_type else None):
            row = {
                "entity_id": hit["node_id"],
                "canonical_name": hit["canonical_name"],
                "type": hit["type"],
                "aliases": hit.get("aliases", []),
                "description": hit.get("description", ""),
                "source_ids": hit.get("source_ids", {}),
                "authority_score": float(hit.get("authority_score", 0.0)),
                "candidate_sources": ["taxonomy"],
                "entity_origin": hit.get("entity_origin", "seed"),
            }
            self._upsert(
                candidates,
                row,
                mention,
                expected_type,
                context_text,
                matched_by="taxonomy_retrieval",
                retrieval_raw=float(hit.get("retrieval_score", 0.0)),
            )

        if self.external_resolver:
            for row in self.external_resolver.lookup(mention, expected_type=expected_type, limit=top_k * 2):
                alias_raw = max((lexical_similarity(mention, alias) for alias in row.get("aliases", []) or [row["canonical_name"]]), default=0.0)
                self._upsert(candidates, row, mention, expected_type, context_text, matched_by="external_lookup", alias_raw=alias_raw)

        ranked = sorted(candidates.values(), key=lambda cand: cand.score, reverse=True)
        return ranked[:top_k]

    def _node_to_row(self, node: TaxonomyNode) -> dict[str, Any]:
        return {
            "entity_id": node.node_id,
            "canonical_name": node.canonical_name,
            "type": node.type,
            "aliases": node.aliases,
            "description": node.description,
            "source_ids": node.source_ids,
            "authority_score": node.authority_score,
            "candidate_sources": ["taxonomy", *sorted(node.source_ids.keys())],
            "entity_origin": node.entity_origin,
        }

    def _context_similarity(self, context: str, row: dict[str, Any]) -> float:
        query_tokens = set(tokenize(context))
        name_tokens = set(tokenize(" ".join([row["canonical_name"], *row.get("aliases", [])])))
        candidate_text = " ".join(
            [
                row["canonical_name"],
                " ".join(row.get("aliases", [])),
                row.get("description", ""),
            ]
        )
        candidate_tokens = set(tokenize(candidate_text))
        if not query_tokens or not candidate_tokens:
            return 0.0
        overlap = len(query_tokens & candidate_tokens) / max(len(query_tokens), 1)
        name_overlap = len(query_tokens & name_tokens) / max(len(name_tokens), 1) if name_tokens else 0.0
        return min(1.0, max(overlap, name_overlap))

    def _build_breakdown(
        self,
        *,
        mention: str,
        expected_type: str | None,
        context: str,
        row: dict[str, Any],
        alias_raw: float = 0.0,
        retrieval_raw: float = 0.0,
    ) -> dict[str, float]:
        context_raw = max(retrieval_raw, self._context_similarity(context, row))
        type_score = 1.0 if expected_type and row["type"] == expected_type else 0.0
        authority_raw = min(1.0, float(row.get("authority_score", 0.0)))
        if not alias_raw:
            alias_raw = max((lexical_similarity(mention, alias) for alias in row.get("aliases", []) or [row["canonical_name"]]), default=0.0)
        return {
            "alias_prior": round(0.35 * min(1.0, alias_raw), 4),
            "context_similarity": round(0.25 * min(1.0, context_raw), 4),
            "type_match": round(0.15 * type_score, 4),
            "authority": round(0.10 * authority_raw, 4),
            "document_coherence": 0.0,
        }

    def _upsert(
        self,
        candidates: dict[str, EntityLinkCandidate],
        row: dict[str, Any],
        mention: str,
        expected_type: str | None,
        context: str,
        *,
        matched_by: str,
        alias_raw: float = 0.0,
        retrieval_raw: float = 0.0,
    ) -> None:
        breakdown = self._build_breakdown(
            mention=mention,
            expected_type=expected_type,
            context=context,
            row=row,
            alias_raw=alias_raw,
            retrieval_raw=retrieval_raw,
        )
        candidate = candidates.get(row["entity_id"])
        if not candidate:
            candidate = EntityLinkCandidate(
                entity_id=row["entity_id"],
                canonical_name=row["canonical_name"],
                type=row["type"],
                score=0.0,
                matched_by=[],
                source_ids=dict(row.get("source_ids", {})),
                aliases=list(row.get("aliases", [])),
                description=row.get("description", ""),
                candidate_sources=list(row.get("candidate_sources", [])),
                entity_origin=row.get("entity_origin", "seed"),
                score_breakdown={},
            )
            candidates[row["entity_id"]] = candidate
        for key, value in breakdown.items():
            candidate.score_breakdown[key] = max(candidate.score_breakdown.get(key, 0.0), value)
        candidate.recalculate_score()
        if matched_by not in candidate.matched_by:
            candidate.matched_by.append(matched_by)
        for alias in row.get("aliases", []):
            if alias not in candidate.aliases:
                candidate.aliases.append(alias)
        for source in row.get("candidate_sources", []):
            if source and source not in candidate.candidate_sources:
                candidate.candidate_sources.append(source)
        candidate.source_ids.update(row.get("source_ids", {}))
        if len(row.get("description", "")) > len(candidate.description):
            candidate.description = row["description"]
