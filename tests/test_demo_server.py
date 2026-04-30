from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turing_kg.demo import write_demo_artifacts
from turing_kg.demo_server import DemoWorkbenchService
from turing_kg.io_utils import write_json, write_jsonl


class DemoServerTests(unittest.TestCase):
    def test_workbench_service_exposes_read_only_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            output = root / "demo-out"
            output.mkdir(parents=True, exist_ok=True)
            static_root = root / "dist"
            static_root.mkdir(parents=True, exist_ok=True)
            (static_root / "index.html").write_text("<!doctype html><html><body><div id='root'>workbench</div></body></html>", encoding="utf-8")

            write_json(output / "taxonomy_report.json", {"node_count": 2, "alias_count": 3, "sources": [{"source": "local_seed", "count": 2}]})
            write_jsonl(output / "raw_extractions.jsonl", [{"fact_id": "raw-1"}])
            write_jsonl(output / "candidate_facts.jsonl", [{"fact_id": "cand-1"}])
            write_jsonl(
                output / "linked_facts.jsonl",
                [
                    {
                        "fact_id": "fact-1",
                        "source_doc": "seed-1",
                        "subject": "Alan Turing",
                        "object": "ACE",
                        "relation": "developed",
                        "confidence": 0.8,
                        "subject_type": "Person",
                        "object_type": "MachineOrSystem",
                        "subject_linking": {"link_status": "linked", "expected_type": "Person"},
                        "object_linking": {"link_status": "review", "expected_type": "MachineOrSystem"},
                    }
                ],
            )
            write_jsonl(
                output / "entities.jsonl",
                [
                    {"entity_id": "ent_turing", "canonical_name": "Alan Turing", "type": "Person", "aliases": ["Alan Turing"], "mention_count": 1},
                    {"entity_id": "ent_ace", "canonical_name": "ACE", "type": "MachineOrSystem", "aliases": ["ACE"], "mention_count": 1},
                ],
            )
            write_jsonl(
                output / "source_docs.jsonl",
                [
                    {
                        "id": "seed-1",
                        "title": "Seed biography",
                        "text": "Alan Turing developed early computer ideas.",
                        "source_type": "local_seed",
                        "metadata": {"provider": "local_seed", "content_kind": "seed", "corpus_profile": "standard"},
                    },
                    {
                        "id": "wiki-1",
                        "title": "Alan Turing / 简介",
                        "text": "Alan Turing worked on the Automatic Computing Engine.",
                        "source_type": "wikipedia",
                        "metadata": {"provider": "wikipedia", "content_kind": "wikipedia", "corpus_profile": "standard"},
                    },
                ],
            )
            write_jsonl(
                output / "facts.jsonl",
                [
                    {
                        "claim_id": "claim-1",
                        "subject": "Alan Turing",
                        "subject_id": "ent_turing",
                        "relation": "developed",
                        "object": "ACE",
                        "object_id": "ent_ace",
                        "confidence": 0.91,
                        "source_docs": ["seed-1"],
                        "support_count": 1,
                        "provenance": [{"evidence_span": "Alan Turing developed ACE."}],
                        "qualifiers": [],
                    }
                ],
            )
            write_jsonl(output / "derived_facts.jsonl", [])
            write_jsonl(output / "derived_entities.jsonl", [])
            write_jsonl(output / "sameas_candidates.jsonl", [])
            write_jsonl(output / "conflicts.jsonl", [])
            write_jsonl(
                output / "mentions.jsonl",
                [
                    {
                        "mention_id": "m-1",
                        "text": "Alan Turing",
                        "source_doc": "seed-1",
                        "expected_type": "Person",
                        "resolved_node_id": "ent_turing",
                    }
                ],
            )
            write_jsonl(output / "unresolved_mentions.jsonl", [])
            write_jsonl(output / "taxonomy_proposals.jsonl", [])
            (output / "report.md").write_text("# Report\n\nSummary", encoding="utf-8")
            write_demo_artifacts(output, metrics={"relation_coverage": {"details": [], "question_count": 0}})

            service = DemoWorkbenchService(output, static_root=static_root)
            demo_payload = service.demo_payload()
            review_payload = service.review_payload()
            graph_payload = service.graph_snapshot_payload()
            report_payload = service.report_payload()

        self.assertEqual(demo_payload["output_dir_label"], "demo-out")
        self.assertEqual(demo_payload["corpus_summary"]["doc_count"], 2)
        self.assertEqual(demo_payload["corpus_summary"]["profile"], "standard")
        self.assertEqual(review_payload["summary"]["review_link_count"], 1)
        self.assertIn("problem_buckets", review_payload)
        self.assertEqual(graph_payload["summary"]["node_count"], 4)
        self.assertEqual(graph_payload["summary"]["edge_count"], 2)
        self.assertEqual(graph_payload["summary"]["source_doc_node_count"], 2)
        self.assertEqual(graph_payload["summary"]["evidence_edge_count"], 1)
        self.assertEqual(graph_payload["focus"]["default_center_name"], "Alan Turing")
        self.assertEqual(report_payload["preset_queries"][0]["id"], "biography")


if __name__ == "__main__":
    unittest.main()
