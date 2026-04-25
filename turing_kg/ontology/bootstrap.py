from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from turing_kg.config import SchemaManager
from turing_kg.io_utils import load_yaml, read_text
from turing_kg.llm import BaseLLMClient, LLMUnavailable, NoopLLMClient


class OntologyBootstrapper:
    """LLM-assisted ontology bootstrap with deterministic fallback.

    The checked-in configs are the reviewed baseline. This class documents and
    automates the same workflow for future extensions: seed topics -> competency
    questions -> implied entity types and relations.
    """

    def __init__(
        self,
        schema: SchemaManager,
        competency_path: str | Path = "configs/competency_questions.yml",
        prompt_path: str | Path = "prompts/competency_questions.md",
        llm_client: BaseLLMClient | None = None,
    ) -> None:
        self.schema = schema
        self.competency_path = Path(competency_path)
        self.prompt_template = read_text(prompt_path)
        self.llm_client = llm_client or NoopLLMClient()

    def generate_competency_questions(self, seed_topics: list[str]) -> list[dict[str, Any]]:
        if self.llm_client.available:
            try:
                return self._generate_with_llm(seed_topics)
            except (LLMUnavailable, KeyError, ValueError, json.JSONDecodeError):
                pass
        existing = load_yaml(self.competency_path)
        if existing.get("questions"):
            return existing["questions"]
        return self._heuristic_questions(seed_topics)

    def infer_schema_candidates(self, questions: list[dict[str, Any]]) -> dict[str, list[str]]:
        types: set[str] = set()
        relations: set[str] = set()
        for question in questions:
            types.update(type_ for type_ in question.get("implied_types", []) if self.schema.entity_type_exists(type_))
            relations.update(rel for rel in question.get("implied_relations", []) if self.schema.relation_exists(rel))
        return {"entity_types": sorted(types), "relations": sorted(relations)}

    def _generate_with_llm(self, seed_topics: list[str]) -> list[dict[str, Any]]:
        prompt = "\n\n".join(
            [
                self.prompt_template,
                "Seed topics:\n" + json.dumps(seed_topics, ensure_ascii=False, indent=2),
                "Allowed entity types:\n" + json.dumps(list(self.schema.entity_types), ensure_ascii=False),
                "Allowed relations:\n" + json.dumps(list(self.schema.relations), ensure_ascii=False),
                'Return JSON: {"questions": [{"id": "CQ001", "question": "...", "implied_types": [], "implied_relations": []}]}',
            ]
        )
        data = self.llm_client.complete_json(prompt, temperature=0.1, max_tokens=1800)
        questions = data.get("questions", [])
        for item in questions:
            item["implied_types"] = [type_ for type_ in item.get("implied_types", []) if self.schema.entity_type_exists(type_)]
            item["implied_relations"] = [rel for rel in item.get("implied_relations", []) if self.schema.relation_exists(rel)]
        return questions

    def _heuristic_questions(self, seed_topics: list[str]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for idx, topic in enumerate(seed_topics, start=1):
            rows.append(
                {
                    "id": f"CQ{idx:03d}",
                    "question": f"Which typed entities and provenance-backed facts are needed for {topic}?",
                    "implied_types": list(self.schema.entity_types),
                    "implied_relations": ["related_to", "mentions", "source_of"],
                }
            )
        return rows
