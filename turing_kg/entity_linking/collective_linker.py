from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from turing_kg.entity_linking.candidate_generator import CandidateGenerator
from turing_kg.entity_linking.llm_reranker import LLMReranker
from turing_kg.io_utils import normalize_name, stable_id
from turing_kg.models import EntityLinkCandidate, FactCandidate


class CollectiveLinker:
    def __init__(
        self,
        candidate_generator: CandidateGenerator,
        reranker: LLMReranker,
        top_k: int = 5,
        *,
        nil_threshold: float = 0.65,
        review_threshold: float = 0.8,
    ) -> None:
        self.candidate_generator = candidate_generator
        self.reranker = reranker
        self.top_k = top_k
        self.nil_threshold = nil_threshold
        self.review_threshold = review_threshold

    def link_facts(self, facts: list[FactCandidate]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        linked_rows: list[dict[str, Any]] = []
        by_doc_entries: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for fact in facts:
            linked = fact.to_dict()
            subject_link = self._prepare_link(
                mention=fact.subject_surface or fact.subject,
                mention_id=fact.subject_mention_id,
                expected_type=fact.subject_type,
                context=fact.evidence_span,
                relation=fact.relation,
            )
            object_link = self._prepare_link(
                mention=fact.object_surface or fact.object,
                mention_id=fact.object_mention_id,
                expected_type=fact.object_type,
                context=fact.evidence_span,
                relation=fact.relation,
            )
            linked["subject_linking"] = subject_link
            linked["object_linking"] = object_link
            linked_rows.append(linked)
            by_doc_entries[fact.source_doc].extend([subject_link, object_link])

        for entries in by_doc_entries.values():
            self._apply_document_coherence(entries)
            for entry in entries:
                self._finalize_link(entry)

        self._assign_nil_clusters(linked_rows)
        entities = self._entities_from_linked(linked_rows)
        proposals = self._taxonomy_proposals(linked_rows)
        return linked_rows, entities, proposals

    def _prepare_link(
        self,
        *,
        mention: str,
        mention_id: str | None,
        expected_type: str,
        context: str,
        relation: str,
    ) -> dict[str, Any]:
        candidates = self.candidate_generator.generate(
            mention,
            expected_type=expected_type,
            context=context,
            top_k=self.top_k,
        )
        return {
            "mention": mention,
            "mention_id": mention_id,
            "expected_type": expected_type,
            "context": context,
            "relation": relation,
            "_candidates": candidates,
        }

    def _apply_document_coherence(self, entries: list[dict[str, Any]]) -> None:
        if len(entries) < 2:
            return
        candidate_counts: Counter[str] = Counter()
        for entry in entries:
            seen_clusters: set[str] = set()
            for candidate in entry.get("_candidates", []):
                cluster_key = self._candidate_cluster_key(candidate)
                if cluster_key in seen_clusters:
                    continue
                seen_clusters.add(cluster_key)
                candidate_counts[cluster_key] += 1
        for entry in entries:
            for candidate in entry.get("_candidates", []):
                cluster_key = self._candidate_cluster_key(candidate)
                raw = max(0.0, (candidate_counts[cluster_key] - 1) / max(len(entries) - 1, 1))
                candidate.score_breakdown["document_coherence"] = round(0.15 * raw, 4)
                candidate.recalculate_score()

    def _finalize_link(self, entry: dict[str, Any]) -> None:
        reranked = self.reranker.rerank(
            entry["mention"],
            sorted(entry.get("_candidates", []), key=lambda candidate: candidate.score, reverse=True),
            context=entry["context"],
            expected_type=entry["expected_type"],
            relation=entry["relation"],
        )[: self.top_k]
        top_cluster, second_score = self._top_cluster_decision(reranked)
        top = top_cluster["top_candidate"] if top_cluster else None
        gap = round((top.score - second_score), 4) if top else 0.0
        status = self._link_status(top, second_score)
        final_link = top.to_dict() if top and status in {"linked", "review"} else None
        reason = self._decision_reason(status, top, gap)
        entry.update(
            {
                "top_k_candidates": [candidate.to_dict() for candidate in reranked],
                "final_link": final_link,
                "confidence": round(top.score, 4) if top else 0.0,
                "reason": reason,
                "link_status": status,
                "candidate_sources": top.candidate_sources if top else [],
                "score_breakdown": dict(top.score_breakdown) if top else {},
                "nil_cluster_id": None,
            }
        )
        entry.pop("_candidates", None)
        entry.pop("context", None)
        entry.pop("relation", None)

    def _top_cluster_decision(
        self,
        candidates: list[EntityLinkCandidate],
    ) -> tuple[dict[str, Any] | None, float]:
        clusters: dict[str, dict[str, Any]] = {}
        for candidate in candidates:
            cluster_key = self._candidate_cluster_key(candidate)
            cluster = clusters.setdefault(
                cluster_key,
                {
                    "cluster_key": cluster_key,
                    "top_candidate": candidate,
                    "score": candidate.score,
                },
            )
            if candidate.score > cluster["score"]:
                cluster["top_candidate"] = candidate
                cluster["score"] = candidate.score
        if not clusters:
            return None, 0.0
        ranked_clusters = sorted(
            clusters.values(),
            key=lambda item: (
                -float(item["score"]),
                str(item["top_candidate"].canonical_name),
                str(item["cluster_key"]),
            ),
        )
        top_cluster = ranked_clusters[0]
        second_score = float(ranked_clusters[1]["score"]) if len(ranked_clusters) > 1 else 0.0
        return top_cluster, second_score

    def _candidate_cluster_key(self, candidate: EntityLinkCandidate) -> str:
        return self._cluster_key_from_parts(
            candidate.type,
            candidate.canonical_name,
            candidate.aliases,
            candidate.source_ids,
        )

    def _candidate_cluster_key_from_row(self, row: dict[str, Any]) -> str:
        return self._cluster_key_from_parts(
            str(row.get("type", "")),
            str(row.get("canonical_name", "")),
            list(row.get("aliases", [])),
            dict(row.get("source_ids", {})),
        )

    def _cluster_key_from_parts(
        self,
        entity_type: str,
        canonical_name: str,
        aliases: list[str],
        source_ids: dict[str, str],
    ) -> str:
        authority_key = self._candidate_authority_key(source_ids)
        if authority_key:
            return f"{entity_type}|authority|{authority_key}"
        name_keys = {
            key
            for key in (
                self._normalized_cluster_name(canonical_name, entity_type),
                *[self._normalized_cluster_name(alias, entity_type) for alias in aliases],
            )
            if key
        }
        cluster_name = min(name_keys) if name_keys else normalize_name(canonical_name)
        return f"{entity_type}|name|{cluster_name}"

    def _candidate_authority_key(self, source_ids: dict[str, str]) -> str:
        for source_name in ("wikidata", "wikipedia", "wikipedia_url", "dbpedia", "turing_digital_archive"):
            value = str(source_ids.get(source_name, "")).strip()
            if value:
                return f"{source_name}:{normalize_name(value)}"
        return ""

    def _normalized_cluster_name(self, value: str, candidate_type: str) -> str:
        normalized = normalize_name(value)
        normalized = re.sub(r"^the\s+", "", normalized)
        normalized = normalized.replace(" centre", " center")
        if candidate_type == "Organization":
            if normalized.endswith(" university") and " of " not in normalized:
                prefix = normalized[: -len(" university")].strip()
                if prefix:
                    normalized = f"university of {prefix}"
        return normalized

    def _link_status(self, top: EntityLinkCandidate | None, second_score: float) -> str:
        if not top or top.score < self.nil_threshold:
            return "nil"
        if top.score >= self.review_threshold and top.score - second_score >= 0.08:
            return "linked"
        return "review"

    def _decision_reason(self, status: str, top: EntityLinkCandidate | None, gap: float) -> str:
        if not top:
            return "No candidate found from local taxonomy or external enrichment."
        if status == "linked":
            return f"Accepted top candidate with score={top.score:.4f} and margin={gap:.4f}."
        if status == "review":
            return f"Top candidate {top.canonical_name} needs review because score={top.score:.4f} or margin={gap:.4f} is not decisive."
        return f"Predicted NIL because top candidate score={top.score:.4f} is below nil threshold={self.nil_threshold:.2f}."

    def _assign_nil_clusters(self, linked_rows: list[dict[str, Any]]) -> None:
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for row in linked_rows:
            for side, other_side in (("subject", "object"), ("object", "subject")):
                link = row[f"{side}_linking"]
                if link.get("link_status") != "nil":
                    continue
                neighbor = normalize_name(f"{row['relation']} {row.get(other_side + '_surface') or row[other_side]}")
                grouped[(normalize_name(link["mention"]), link["expected_type"])].append(
                    {
                        "row": row,
                        "side": side,
                        "neighbor": neighbor,
                    }
                )

        for (mention_key, expected_type), items in grouped.items():
            clusters: list[dict[str, Any]] = []
            for item in items:
                placed = False
                neighbor_tokens = set(item["neighbor"].split())
                for cluster in clusters:
                    if cluster["neighbors"] & neighbor_tokens:
                        cluster["items"].append(item)
                        cluster["neighbors"].update(neighbor_tokens)
                        placed = True
                        break
                if not placed:
                    clusters.append({"items": [item], "neighbors": set(neighbor_tokens)})
            for cluster in clusters:
                cluster_id = stable_id("nil_cluster", mention_key, expected_type, " ".join(sorted(cluster["neighbors"])))
                for item in cluster["items"]:
                    row = item["row"]
                    side = item["side"]
                    row[f"{side}_linking"]["nil_cluster_id"] = cluster_id

        for row in linked_rows:
            self._apply_row_links(row)

    def _apply_row_links(self, linked: dict[str, Any]) -> None:
        for side in ("subject_linking", "object_linking"):
            status = linked[side]["link_status"]
            final = linked[side].get("final_link")
            if final:
                linked[side]["candidate_sources"] = final.get("candidate_sources", [])
                linked[side]["score_breakdown"] = final.get("score_breakdown", linked[side].get("score_breakdown", {}))
            if status == "nil":
                entity_id = linked[side].get("nil_cluster_id") or stable_id("nil_cluster", linked[side]["mention"], linked[side]["expected_type"])
                linked[side]["nil_cluster_id"] = entity_id
                if side == "subject_linking":
                    linked["subject_id"] = entity_id
                    linked["subject"] = linked.get("subject_surface") or linked["subject"]
                else:
                    linked["object_id"] = entity_id
                    linked["object"] = linked.get("object_surface") or linked["object"]
            elif final:
                if side == "subject_linking":
                    linked["subject_id"] = final["entity_id"]
                    linked["subject"] = final["canonical_name"]
                else:
                    linked["object_id"] = final["entity_id"]
                    linked["object"] = final["canonical_name"]
        linked["linking_confidence"] = round(
            min(linked["subject_linking"].get("confidence", 0.0), linked["object_linking"].get("confidence", 0.0)),
            4,
        )
        confidence = float(linked.get("confidence", 0.0)) * (0.75 + linked["linking_confidence"] * 0.25)
        if "review" in {linked["subject_linking"]["link_status"], linked["object_linking"]["link_status"]}:
            confidence *= 0.92
        if "nil" in {linked["subject_linking"]["link_status"], linked["object_linking"]["link_status"]}:
            confidence *= 0.85
        linked["confidence"] = round(confidence, 4)

    def _entities_from_linked(self, linked_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        entities: dict[str, dict[str, Any]] = {}
        for row in linked_rows:
            for side, type_key in (("subject", "subject_type"), ("object", "object_type")):
                link = row[f"{side}_linking"]
                link_status = link.get("link_status", "nil")
                final = link.get("final_link")
                entity_id = row.get(f"{side}_id")
                if not entity_id:
                    continue
                if final:
                    entity = entities.setdefault(
                        entity_id,
                        {
                            "entity_id": entity_id,
                            "canonical_name": final["canonical_name"],
                            "type": final["type"],
                            "aliases": set(final.get("aliases", []) or [final["canonical_name"]]),
                            "source_ids": dict(final.get("source_ids", {})),
                            "mentions": [],
                            "link_confidence_max": 0.0,
                            "entity_origin": final.get("entity_origin", "seed"),
                            "resolution_status": link_status,
                        },
                    )
                    entity["aliases"].update(final.get("aliases", []))
                    entity["aliases"].add(final["canonical_name"])
                    entity["source_ids"].update(final.get("source_ids", {}))
                    entity["link_confidence_max"] = max(entity["link_confidence_max"], link.get("confidence", 0.0))
                    if link_status == "linked" or entity["resolution_status"] != "linked":
                        entity["resolution_status"] = link_status
                    final_cluster_key = self._candidate_cluster_key_from_row(final)
                    for candidate in link.get("top_k_candidates", []):
                        candidate_entity_id = candidate.get("entity_id")
                        if not candidate_entity_id or candidate_entity_id == entity_id:
                            continue
                        if self._candidate_cluster_key_from_row(candidate) != final_cluster_key:
                            continue
                        shadow = entities.setdefault(
                            candidate_entity_id,
                            {
                                "entity_id": candidate_entity_id,
                                "canonical_name": candidate.get("canonical_name", candidate_entity_id),
                                "type": candidate.get("type", final["type"]),
                                "aliases": set(candidate.get("aliases", []) or [candidate.get("canonical_name", candidate_entity_id)]),
                                "source_ids": dict(candidate.get("source_ids", {})),
                                "mentions": [],
                                "link_confidence_max": 0.0,
                                "entity_origin": candidate.get("entity_origin", final.get("entity_origin", "seed")),
                                "resolution_status": "cluster_alias",
                            },
                        )
                        shadow["aliases"].update(candidate.get("aliases", []))
                        if candidate.get("canonical_name"):
                            shadow["aliases"].add(candidate["canonical_name"])
                        shadow["source_ids"].update(candidate.get("source_ids", {}))
                        shadow["link_confidence_max"] = max(shadow["link_confidence_max"], link.get("confidence", 0.0))
                else:
                    entity = entities.setdefault(
                        entity_id,
                        {
                            "entity_id": entity_id,
                            "canonical_name": row.get(f"{side}_surface") or row[side],
                            "type": row[type_key],
                            "aliases": {row.get(f"{side}_surface") or row[side]},
                            "source_ids": {},
                            "mentions": [],
                            "link_confidence_max": 0.0,
                            "entity_origin": "nil_cluster",
                            "resolution_status": "nil",
                        },
                    )
                entity["aliases"].add(row.get(f"{side}_surface") or row[side])
                entity["mentions"].append(
                    {
                        "source_doc": row["source_doc"],
                        "mention": row.get(f"{side}_surface") or row[side],
                        "mention_id": link.get("mention_id"),
                        "fact_id": row["fact_id"],
                        "link_status": link_status,
                    }
                )
        out = []
        for entity in entities.values():
            entity["aliases"] = sorted(entity["aliases"])
            entity["mention_count"] = len(entity["mentions"])
            entity["link_confidence_max"] = round(entity["link_confidence_max"], 4)
            out.append(entity)
        return sorted(out, key=lambda item: (item["type"], item["canonical_name"]))

    def _taxonomy_proposals(self, linked_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        proposals: dict[str, dict[str, Any]] = {}
        for row in linked_rows:
            for side in ("subject_linking", "object_linking"):
                link = row[side]
                final = link.get("final_link")
                if not final or final.get("entity_origin") != "remote":
                    continue
                proposal_id = stable_id("taxprop", final["entity_id"], final["type"])
                proposal = proposals.setdefault(
                    proposal_id,
                    {
                        "proposal_id": proposal_id,
                        "entity_id": final["entity_id"],
                        "canonical_name": final["canonical_name"],
                        "type": final["type"],
                        "aliases": set(),
                        "source_docs": set(),
                        "source_ids": dict(final.get("source_ids", {})),
                        "candidate_sources": set(final.get("candidate_sources", [])),
                        "max_confidence": 0.0,
                        "resolution_status": link.get("link_status"),
                        "score_breakdown": dict(final.get("score_breakdown", {})),
                    },
                )
                proposal["aliases"].add(link["mention"])
                proposal["source_docs"].add(row["source_doc"])
                proposal["candidate_sources"].update(final.get("candidate_sources", []))
                proposal["max_confidence"] = max(proposal["max_confidence"], link.get("confidence", 0.0))
                if link.get("link_status") == "linked":
                    proposal["resolution_status"] = "linked"
        rows: list[dict[str, Any]] = []
        for proposal in proposals.values():
            proposal["aliases"] = sorted(proposal["aliases"])
            proposal["source_docs"] = sorted(proposal["source_docs"])
            proposal["candidate_sources"] = sorted(proposal["candidate_sources"])
            proposal["max_confidence"] = round(proposal["max_confidence"], 4)
            rows.append(proposal)
        return sorted(rows, key=lambda item: (item["type"], item["canonical_name"]))
