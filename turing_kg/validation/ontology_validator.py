from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from turing_kg.config import SchemaManager
from turing_kg.io_utils import normalize_name, read_text
from turing_kg.llm import BaseLLMClient, LLMUnavailable, NoopLLMClient
from turing_kg.models import FactCandidate
from turing_kg.taxonomy.index import TaxonomyIndex


DATE_PATTERN = re.compile(r"^\d{4}(?:-\d{2}(?:-\d{2})?)?$")


class OntologyValidator:
    def __init__(
        self,
        schema: SchemaManager,
        taxonomy: TaxonomyIndex,
        prompt_path: str | Path = "prompts/lightweight_grounding.md",
        grounding_client: BaseLLMClient | None = None,
    ) -> None:
        self.schema = schema
        self.taxonomy = taxonomy
        self.prompt_template = read_text(prompt_path)
        self.grounding_client = grounding_client or NoopLLMClient()

    def validate_many(self, facts: list[FactCandidate]) -> tuple[list[FactCandidate], list[dict[str, Any]]]:
        valid: list[FactCandidate] = []
        rejected: list[dict[str, Any]] = []
        for fact in facts:
            ok, validation = self.validate(fact)
            fact.validation = validation
            if ok:
                fact.confidence = max(0.0, min(1.0, fact.confidence + validation.get("confidence_adjustment", 0.0)))
                valid.append(fact)
            else:
                rejected.append({**fact.to_dict(), "validation": validation})
        return valid, rejected

    def validate(self, fact: FactCandidate) -> tuple[bool, dict[str, Any]]:
        errors: list[str] = []
        warnings: list[str] = []
        if not self.schema.relation_exists(fact.relation):
            errors.append(f"unknown_relation:{fact.relation}")
        if not self.schema.entity_type_exists(fact.subject_type):
            errors.append(f"unknown_subject_type:{fact.subject_type}")
        if not self.schema.entity_type_exists(fact.object_type):
            errors.append(f"unknown_object_type:{fact.object_type}")
        if self.schema.relation_exists(fact.relation) and not self.schema.relation_allows_types(
            fact.relation, fact.subject_type, fact.object_type
        ):
            errors.append(
                "domain_range_violation:"
                f"{fact.subject_type}-{fact.relation}-{fact.object_type}"
            )
        allowed_qualifiers = set(self.schema.allowed_qualifiers(fact.relation))
        for qualifier in fact.qualifiers:
            name = qualifier.get("name")
            value = str(qualifier.get("value", ""))
            if name not in allowed_qualifiers:
                errors.append(f"invalid_qualifier:{name}")
            spec = self.schema.qualifier_spec(name or "")
            if spec.get("value_type") == "date" and not DATE_PATTERN.match(value):
                errors.append(f"invalid_time_format:{name}={value}")
        grounding = self._ground_fact(fact)
        if not grounding["supported"]:
            errors.append("evidence_not_grounded")
        if fact.confidence < 0.55:
            warnings.append("low_extractor_confidence")
        return not errors, {
            "valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "grounding": grounding,
            "confidence_adjustment": grounding.get("confidence_adjustment", 0.0),
        }

    def _ground_fact(self, fact: FactCandidate) -> dict[str, Any]:
        if self.grounding_client.available:
            try:
                prompt = "\n\n".join(
                    [
                        self.prompt_template,
                        f"Fact: {fact.subject} {fact.relation} {fact.object}",
                        f"Evidence span: {fact.evidence_span}",
                    ]
                )
                data = self.grounding_client.complete_json(prompt, temperature=0.0, max_tokens=300)
                return {
                    "supported": bool(data.get("supported")),
                    "reason": data.get("reason", ""),
                    "confidence_adjustment": float(data.get("confidence_adjustment", 0.0)),
                    "checker": f"llm:{self.grounding_client.name}",
                }
            except (LLMUnavailable, KeyError, ValueError):
                pass
        return self._heuristic_ground_fact(fact)

    def _aliases_for(self, name: str, expected_type: str | None = None) -> list[str]:
        aliases = [name]
        for match in self.taxonomy.lookup_alias(name, expected_type=expected_type):
            node = self.taxonomy.get(match["node_id"])
            if node:
                aliases.extend(node.aliases)
        return aliases

    def _title_contexts_for(self, fact: FactCandidate) -> list[str]:
        contexts: list[str] = []
        for provenance in fact.provenance:
            title = str(provenance.get("title", "")).strip()
            if not title:
                continue
            variants = [title]
            if "/" in title:
                variants.append(title.split("/", 1)[0].strip())
            if "|" in title:
                variants.append(title.split("|", 1)[0].strip())
            for value in variants:
                normalized = normalize_name(value)
                if normalized and normalized not in contexts:
                    contexts.append(normalized)
        return contexts

    def _relation_cue_seen(self, fact: FactCandidate, evidence: str) -> bool:
        relation_seen = fact.relation.replace("_", " ") in evidence
        aliases = self.schema.relation_spec(fact.relation).get("aliases", [])
        relation_seen = relation_seen or any(normalize_name(alias) in evidence for alias in aliases)

        if fact.relation == "participated_in" and "during" in evidence:
            relation_seen = True
        if fact.relation == "collaborated_with" and any(
            cue in evidence
            for cue in (
                "worked with",
                "with alan turing",
                "with turing",
                "friend of alan turing",
                "contemporary and friend of alan turing",
            )
        ):
            relation_seen = True
        if fact.relation == "related_to" and any(
            cue in evidence
            for cue in (
                "named after",
                "related to",
                "honors",
                "honours",
                "associated with",
            )
        ):
            relation_seen = True
        if fact.relation == "worked_on" and fact.object_type == "MachineOrSystem" and any(
            cue in evidence
            for cue in (
                "breaking enigma",
                "cryptanalysis of the enigma",
                "driving force behind the bombe",
                "key contributor to the allied cryptanalysis of the enigma",
            )
        ):
            relation_seen = True
        if fact.relation == "influenced" and any(
            cue in evidence
            for cue in (
                "founder of theoretical computer science and artificial intelligence",
                "founder of artificial intelligence",
                "credited as being the founder of",
                "credited as the founder of",
                "key figure in artificial intelligence",
            )
        ):
            relation_seen = True
        return relation_seen

    def _heuristic_ground_fact(self, fact: FactCandidate) -> dict[str, Any]:
        evidence = normalize_name(fact.evidence_span)
        title_contexts = self._title_contexts_for(fact)

        def seen_in_evidence_or_title(aliases: list[str]) -> bool:
            normalized_aliases = [normalize_name(alias) for alias in aliases if normalize_name(alias)]
            return any(
                alias in evidence or any(alias in title_context for title_context in title_contexts)
                for alias in normalized_aliases
            )

        subject_seen = seen_in_evidence_or_title(self._aliases_for(fact.subject, fact.subject_type))
        object_seen = seen_in_evidence_or_title(self._aliases_for(fact.object, fact.object_type))
        relation_seen = self._relation_cue_seen(fact, evidence)
        supported = subject_seen and object_seen and (relation_seen or fact.relation in {"born_in", "died_in", "located_in", "related_to"})
        if not supported and subject_seen and object_seen:
            supported = fact.confidence >= 0.8
        reason = f"subject_seen={subject_seen}, object_seen={object_seen}, relation_cue_seen={relation_seen}"
        adjustment = 0.02 if supported and relation_seen else (-0.06 if not supported else 0.0)
        return {
            "supported": supported,
            "reason": reason,
            "confidence_adjustment": adjustment,
            "checker": "heuristic_grounder",
        }
