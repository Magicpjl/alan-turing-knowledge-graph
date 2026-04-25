from __future__ import annotations

from typing import Any


class SameAsReviewAgent:
    def review(self, sameas_candidate: dict[str, Any]) -> dict[str, Any]:
        score = float(sameas_candidate.get("score", 0.0))
        if sameas_candidate.get("status") == "accepted_auto" or score >= 0.93:
            recommendation = "accept_same_as_candidate"
        elif score >= 0.8:
            recommendation = "manual_review_same_as_candidate"
        else:
            recommendation = "reject_same_as_candidate"
        return {
            "agent": "sameas_review_agent",
            "status": "reviewed_locally",
            "recommendation": recommendation,
            "score": round(score, 4),
        }
