from __future__ import annotations

from typing import Any

from turing_kg.io_utils import normalize_name


class EvidenceCheckerAgent:
    def review(self, fact: dict[str, Any]) -> dict[str, Any]:
        evidence = normalize_name(fact.get("evidence_span", ""))
        subject_seen = normalize_name(fact.get("subject", "")) in evidence
        object_seen = normalize_name(fact.get("object", "")) in evidence
        if subject_seen and object_seen:
            recommendation = "keep_candidate"
        elif subject_seen or object_seen:
            recommendation = "keep_unresolved"
        else:
            recommendation = "reject_candidate"
        return {
            "agent": "evidence_checker_agent",
            "status": "reviewed_locally",
            "subject_seen": subject_seen,
            "object_seen": object_seen,
            "recommendation": recommendation,
        }
