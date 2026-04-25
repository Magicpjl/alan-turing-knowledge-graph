from __future__ import annotations

import json
from pathlib import Path

from turing_kg.io_utils import normalize_name, read_text
from turing_kg.llm import BaseLLMClient, LLMUnavailable, NoopLLMClient
from turing_kg.models import EntityLinkCandidate


class LLMReranker:
    def __init__(
        self,
        prompt_path: str | Path = "prompts/llm_reranker.md",
        llm_client: BaseLLMClient | None = None,
    ) -> None:
        self.prompt_template = read_text(prompt_path)
        self.llm_client = llm_client or NoopLLMClient()

    def rerank(
        self,
        mention: str,
        candidates: list[EntityLinkCandidate],
        *,
        context: str = "",
        expected_type: str | None = None,
        relation: str | None = None,
    ) -> list[EntityLinkCandidate]:
        if not candidates:
            return []
        if self.llm_client.available:
            try:
                reranked = self._rerank_with_llm(mention, candidates, context=context, expected_type=expected_type, relation=relation)
                if reranked:
                    return reranked
            except (LLMUnavailable, KeyError, ValueError, json.JSONDecodeError):
                pass
        return self._heuristic_rerank(mention, candidates, context=context, expected_type=expected_type, relation=relation)

    def _rerank_with_llm(
        self,
        mention: str,
        candidates: list[EntityLinkCandidate],
        *,
        context: str,
        expected_type: str | None,
        relation: str | None,
    ) -> list[EntityLinkCandidate]:
        prompt = "\n\n".join(
            [
                self.prompt_template,
                f"Mention: {mention}",
                f"Expected type: {expected_type}",
                f"Relation: {relation}",
                f"Context: {context}",
                "Candidates:\n" + json.dumps([candidate.to_dict() for candidate in candidates], ensure_ascii=False, indent=2),
            ]
        )
        data = self.llm_client.complete_json(prompt, temperature=0.0, max_tokens=900)
        ordered_ids = [item.get("entity_id") for item in data.get("candidates", []) if item.get("entity_id")]
        if not ordered_ids:
            return []
        by_id = {candidate.entity_id: candidate for candidate in candidates}
        reranked: list[EntityLinkCandidate] = []
        for entity_id in ordered_ids:
            if entity_id not in by_id:
                continue
            candidate = by_id[entity_id]
            rationale = next(
                (
                    item.get("rationale", "LLM reranked supplied candidate")
                    for item in data.get("candidates", [])
                    if item.get("entity_id") == entity_id
                ),
                "LLM reranked supplied candidate",
            )
            candidate.rationale = rationale
            reranked.append(candidate)
        used = {candidate.entity_id for candidate in reranked}
        reranked.extend(candidate for candidate in candidates if candidate.entity_id not in used)
        return reranked

    def _heuristic_rerank(
        self,
        mention: str,
        candidates: list[EntityLinkCandidate],
        *,
        context: str,
        expected_type: str | None,
        relation: str | None,
    ) -> list[EntityLinkCandidate]:
        mention_key = normalize_name(mention)
        context_key = normalize_name(context)

        def sort_key(candidate: EntityLinkCandidate) -> tuple[float, float, float]:
            exact_alias = 1.0 if mention_key in {normalize_name(alias) for alias in candidate.aliases or [candidate.canonical_name]} else 0.0
            relation_bias = 0.0
            if relation in {"worked_at", "educated_at"} and candidate.type == "Organization":
                relation_bias = 0.03
            elif relation in {"born_in", "died_in", "located_in"} and candidate.type == "Place":
                relation_bias = 0.03
            elif relation in {"worked_on", "developed"} and candidate.type == "MachineOrSystem":
                relation_bias = 0.03
            context_bias = 0.02 if normalize_name(candidate.canonical_name) in context_key else 0.0
            return (exact_alias + relation_bias + context_bias, candidate.score, len(candidate.candidate_sources))

        ordered = sorted(candidates, key=sort_key, reverse=True)
        for candidate in ordered:
            candidate.rationale = (
                "Heuristic rerank kept supplied candidates in score order using "
                f"type={expected_type}, relation={relation}, and local context."
            )
        return ordered
