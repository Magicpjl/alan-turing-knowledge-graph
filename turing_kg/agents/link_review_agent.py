from __future__ import annotations

from typing import Any


class LinkReviewAgent:
    def review(self, link_row: dict[str, Any]) -> dict[str, Any]:
        confidence = float(link_row.get("confidence", 0.0))
        top_candidates = link_row.get("top_k_candidates", [])
        margin = 0.0
        if len(top_candidates) >= 2:
            margin = float(top_candidates[0].get("score", 0.0)) - float(top_candidates[1].get("score", 0.0))
        return {
            "agent": "link_review_agent",
            "status": "reviewed_locally",
            "confidence": round(confidence, 4),
            "margin": round(margin, 4),
            "recommendation": "manual_review_link" if confidence >= 0.65 else "prefer_nil",
        }
