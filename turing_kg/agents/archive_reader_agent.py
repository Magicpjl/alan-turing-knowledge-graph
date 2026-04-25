from __future__ import annotations

from typing import Any


class ArchiveReaderAgent:
    """Optional low-confidence helper.

    The default implementation is deterministic and local. It records what an
    archive-oriented review would inspect without fetching new evidence.
    """

    def review(self, fact: dict[str, Any]) -> dict[str, Any]:
        provenance = fact.get("provenance", [])
        archive_sources = [
            prov for prov in provenance
            if "archive" in str(prov.get("source_type", "")).casefold()
            or "archive" in str(prov.get("url", "")).casefold()
        ]
        return {
            "agent": "archive_reader_agent",
            "status": "reviewed_locally",
            "archive_source_count": len(archive_sources),
            "recommendation": "keep_candidate" if archive_sources else "needs_external_archive_check",
        }
