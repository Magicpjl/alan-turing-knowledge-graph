from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turing_kg.demo import write_demo_artifacts
from turing_kg.io_utils import read_json, write_json, write_jsonl


class DemoBundleTests(unittest.TestCase):
    def test_write_demo_artifacts_generates_bundle_and_default_frontend_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "demo-out"
            output.mkdir(parents=True, exist_ok=True)
            write_json(output / "taxonomy_report.json", {"node_count": 29, "alias_count": 80, "sources": [{"source": "local_seed", "count": 29}]})
            write_jsonl(output / "raw_extractions.jsonl", [{"fact_id": "raw-1"}, {"fact_id": "raw-2"}])
            write_jsonl(output / "candidate_facts.jsonl", [{"fact_id": "cand-1"}])
            write_jsonl(output / "entities.jsonl", [{"entity_id": "ent-1"}, {"entity_id": "ent-2"}])
            write_jsonl(output / "derived_entities.jsonl", [{"entity_id": "derived-ent-1"}])
            write_jsonl(
                output / "facts.jsonl",
                [
                    {
                        "claim_id": "claim-1",
                        "subject": "Alan Turing",
                        "relation": "developed",
                        "object": "Automatic Computing Engine",
                        "confidence": 0.91,
                        "source_docs": ["seed-doc-023"],
                        "support_count": 1,
                    }
                ],
            )
            write_jsonl(
                output / "derived_facts.jsonl",
                [
                    {
                        "claim_id": "claim-2",
                        "subject": "Manchester University",
                        "relation": "same_as",
                        "object": "University of Manchester",
                        "confidence": 1.0,
                        "source_docs": [],
                        "support_count": 1,
                        "fact_origin": "derived",
                        "derivation_type": "sameas_materialization",
                    }
                ],
            )
            write_jsonl(
                output / "sameas_candidates.jsonl",
                [
                    {
                        "sameas_id": "sameas-1",
                        "left_name": "Manchester University",
                        "right_name": "University of Manchester",
                        "score": 1.0,
                        "status": "accepted_auto",
                        "reasons": ["alias_overlap", "shared_authority_id"],
                        "type": "Organization",
                    }
                ],
            )
            write_jsonl(
                output / "linked_facts.jsonl",
                [
                    {
                        "source_doc": "seed-doc-x",
                        "relation": "worked_at",
                        "subject": "Alan Turing",
                        "object": "Unknown Lab",
                        "subject_linking": {"link_status": "linked"},
                        "object_linking": {
                            "link_status": "nil",
                            "nil_cluster_id": "nil-1",
                            "mention": "Unknown Lab",
                            "expected_type": "Organization",
                        },
                    }
                ],
            )
            write_jsonl(output / "mentions.jsonl", [{"text": "Alan Turing"}, {"text": "Unknown Lab"}])
            write_jsonl(
                output / "unresolved_mentions.jsonl",
                [
                    {
                        "source_doc": "seed-doc-x",
                        "text": "Unknown Lab",
                        "expected_type": "Organization",
                        "detected_by": "worked_at_capture",
                        "resolution_status": "unresolved",
                    }
                ],
            )
            write_jsonl(output / "taxonomy_proposals.jsonl", [{"proposal_id": "prop-1"}])
            (output / "report.md").write_text("# Report\n\n## Summary\n\nDemo report\n", encoding="utf-8")
            metrics = {
                "triple_precision": {"status": "computed", "precision": 1.0},
                "relation_coverage": {
                    "details": [
                        {
                            "id": "CQ004",
                            "coverage_ratio_before_derivation": 0.6667,
                            "coverage_ratio_after_derivation": 1.0,
                            "covered_after_derivation": ["has_role", "worked_at"],
                            "missing_before_derivation": ["has_role"],
                        }
                    ]
                },
            }

            write_demo_artifacts(output, metrics=metrics)

            bundle = read_json(output / "demo_bundle.json", default={})
            frontend_config = read_json(output / "frontend_config.json", default={})

        self.assertEqual(bundle["pipeline_summary"]["taxonomy_nodes"], 29)
        self.assertEqual(bundle["pipeline_summary"]["derived_facts"], 1)
        self.assertEqual(bundle["pipeline_summary"]["sameas_auto_accept"], 1)
        self.assertEqual(bundle["examples"]["facts"][0]["relation"], "developed")
        self.assertEqual(bundle["examples"]["derived_facts"][0]["relation"], "same_as")
        self.assertEqual(bundle["examples"]["nil_clusters"][0]["cluster_id"], "nil-1")
        self.assertEqual(bundle["examples"]["coverage_improvements"][0]["id"], "CQ004")
        self.assertEqual(frontend_config["neo4j"]["bolt_url"], "bolt://localhost:7687")
        self.assertEqual(frontend_config["output_dir_label"], "demo-out")

    def test_write_demo_artifacts_preserves_existing_frontend_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "demo-out"
            output.mkdir(parents=True, exist_ok=True)
            write_json(output / "frontend_config.json", {"neo4j": {"bolt_url": "bolt://localhost:9999"}, "output_dir_label": "custom"})

            write_demo_artifacts(output, metrics={"relation_coverage": {"details": []}})

            frontend_config = read_json(output / "frontend_config.json", default={})

        self.assertEqual(frontend_config["neo4j"]["bolt_url"], "bolt://localhost:9999")
        self.assertEqual(frontend_config["output_dir_label"], "custom")


if __name__ == "__main__":
    unittest.main()
