from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turing_kg.demo import build_graph_snapshot, write_demo_artifacts
from turing_kg.io_utils import read_json, write_json, write_jsonl


class DemoBundleTests(unittest.TestCase):
    def test_write_demo_artifacts_generates_bundle_and_default_frontend_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "demo-out"
            output.mkdir(parents=True, exist_ok=True)
            write_json(output / "taxonomy_report.json", {"node_count": 29, "alias_count": 80, "sources": [{"source": "local_seed", "count": 29}]})
            write_jsonl(
                output / "raw_extractions.jsonl",
                [
                    {"fact_id": "raw-1", "object_mention_id": "mention-unknown-lab"},
                    {"fact_id": "raw-2"},
                ],
            )
            write_jsonl(output / "candidate_facts.jsonl", [{"fact_id": "cand-1", "object_mention_id": "mention-unknown-lab"}])
            write_jsonl(
                output / "entities.jsonl",
                [
                    {"entity_id": "ent-1", "canonical_name": "Alan Turing", "type": "Person", "aliases": ["Alan Turing"], "mention_count": 1},
                    {
                        "entity_id": "ent-2",
                        "canonical_name": "Automatic Computing Engine",
                        "type": "MachineOrSystem",
                        "aliases": ["Automatic Computing Engine", "ACE"],
                        "mention_count": 1,
                    },
                    {
                        "entity_id": "ent-3",
                        "canonical_name": "Manchester University",
                        "type": "Organization",
                        "aliases": ["Manchester University"],
                        "mention_count": 1,
                    },
                    {
                        "entity_id": "ent-4",
                        "canonical_name": "University of Manchester",
                        "type": "Organization",
                        "aliases": ["University of Manchester"],
                        "mention_count": 1,
                    },
                ],
            )
            write_jsonl(output / "derived_entities.jsonl", [{"entity_id": "derived-ent-1"}])
            write_jsonl(
                output / "source_docs.jsonl",
                [
                    {
                        "id": "seed-doc-001",
                        "title": "Seed biography",
                        "text": "Alan Turing studied mathematics and later worked in cryptanalysis.",
                        "source_type": "local_seed",
                        "metadata": {"provider": "local_seed", "content_kind": "seed", "corpus_profile": "large"},
                    },
                    {
                        "id": "wiki-doc-001",
                        "title": "Alan Turing / 简介",
                        "text": "Alan Turing was a British mathematician and computer scientist.",
                        "source_type": "wikipedia",
                        "metadata": {"provider": "wikipedia", "content_kind": "wikipedia", "corpus_profile": "large"},
                    },
                ],
            )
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
                        "fact_id": "linked-1",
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
                    },
                    {
                        "fact_id": "linked-2",
                        "source_doc": "seed-doc-y",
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
            write_jsonl(
                output / "mentions.jsonl",
                [
                    {
                        "mention_id": "mention-alan-turing",
                        "text": "Alan Turing",
                        "source_doc": "seed-doc-001",
                        "expected_type": "Person",
                        "resolved_node_id": "ent-1",
                    },
                    {
                        "mention_id": "mention-unknown-lab",
                        "text": "Unknown Lab",
                        "source_doc": "seed-doc-x",
                        "expected_type": "Organization",
                    },
                ],
            )
            write_jsonl(
                output / "unresolved_mentions.jsonl",
                [
                    {
                        "mention_id": "mention-unknown-lab",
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
            corpus_summary = read_json(output / "corpus_summary.json", default={})
            graph_snapshot = read_json(output / "graph_snapshot.json", default={})
            review_snapshot = read_json(output / "review_snapshot.json", default={})
            frontend_config = read_json(output / "frontend_config.json", default={})

        self.assertEqual(bundle["pipeline_summary"]["taxonomy_nodes"], 29)
        self.assertEqual(bundle["pipeline_summary"]["derived_facts"], 1)
        self.assertEqual(bundle["pipeline_summary"]["sameas_auto_accept"], 1)
        self.assertEqual(bundle["corpus_summary"]["doc_count"], 2)
        self.assertEqual(bundle["corpus_summary"]["profile"], "large")
        self.assertFalse(bundle["corpus_summary"]["seed_only"])
        self.assertEqual(corpus_summary["provider_counts"][0]["provider"], "local_seed")
        self.assertEqual(bundle["examples"]["facts"][0]["relation"], "developed")
        self.assertEqual(bundle["examples"]["derived_facts"][0]["relation"], "same_as")
        self.assertEqual(bundle["examples"]["nil_clusters"][0]["cluster_id"], "nil-1")
        self.assertEqual(bundle["examples"]["coverage_improvements"][0]["id"], "CQ004")
        self.assertEqual(graph_snapshot["summary"]["node_count"], 6)
        self.assertEqual(graph_snapshot["summary"]["entity_node_count"], 4)
        self.assertEqual(graph_snapshot["summary"]["source_doc_node_count"], 2)
        self.assertEqual(graph_snapshot["summary"]["edge_count"], 3)
        self.assertEqual(graph_snapshot["summary"]["fact_edge_count"], 2)
        self.assertEqual(graph_snapshot["summary"]["evidence_edge_count"], 1)
        self.assertEqual(graph_snapshot["summary"]["derived_edge_count"], 1)
        self.assertEqual(graph_snapshot["focus"]["default_center_name"], "Alan Turing")
        self.assertEqual(graph_snapshot["focus"]["default_mode"], "turing_focus")
        self.assertEqual(review_snapshot["summary"]["nil_cluster_count"], 1)
        self.assertEqual(review_snapshot["summary"]["nil_link_count"], 2)
        self.assertEqual(review_snapshot["summary"]["raw_unresolved_mention_count"], 1)
        self.assertEqual(review_snapshot["summary"]["fact_bearing_unresolved_mention_count"], 1)
        self.assertEqual(review_snapshot["summary"]["heuristic_only_unresolved_mention_count"], 0)
        self.assertEqual(review_snapshot["problem_buckets"]["unresolved_by_detector"][0]["detected_by"], "worked_at_capture")
        self.assertEqual(review_snapshot["problem_buckets"]["nil_by_type_relation"][0]["relation"], "worked_at")
        self.assertEqual(review_snapshot["linked_facts"][0]["object_linking"]["link_status"], "nil")
        self.assertEqual(frontend_config["neo4j"]["bolt_url"], "bolt://localhost:7687")
        self.assertEqual(frontend_config["output_dir_label"], "demo-out")

    def test_graph_snapshot_focus_prefers_person_alan_turing_over_archiveitem(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "demo-out"
            output.mkdir(parents=True, exist_ok=True)
            write_jsonl(
                output / "entities.jsonl",
                [
                    {
                        "entity_id": "ent-person",
                        "canonical_name": "Alan Turing",
                        "type": "Person",
                        "aliases": ["Alan Turing", "Turing"],
                        "mention_count": 12,
                    },
                    {
                        "entity_id": "ent-archive",
                        "canonical_name": "Alan Turing",
                        "type": "ArchiveItem",
                        "aliases": ["Alan Turing"],
                        "mention_count": 1,
                    },
                    {
                        "entity_id": "ent-ace",
                        "canonical_name": "Automatic Computing Engine",
                        "type": "MachineOrSystem",
                        "aliases": ["Automatic Computing Engine", "ACE"],
                        "mention_count": 3,
                    },
                ],
            )
            write_jsonl(
                output / "facts.jsonl",
                [
                    {
                        "claim_id": "claim-1",
                        "subject": "Alan Turing",
                        "subject_id": "ent-person",
                        "relation": "developed",
                        "object": "Automatic Computing Engine",
                        "object_id": "ent-ace",
                        "confidence": 0.91,
                        "source_docs": ["seed-doc-001"],
                        "support_count": 1,
                        "provenance": [{"evidence_span": "Alan Turing developed the Automatic Computing Engine."}],
                        "qualifiers": [],
                    }
                ],
            )
            write_jsonl(output / "derived_facts.jsonl", [])

            graph_snapshot = build_graph_snapshot(output)

        self.assertEqual(graph_snapshot["focus"]["default_center_id"], "ent-person")
        self.assertEqual(graph_snapshot["focus"]["default_center_name"], "Alan Turing")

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
