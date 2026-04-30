from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turing_kg.io_utils import read_json, write_json, write_jsonl
from turing_kg.pipeline import TuringKGPipeline


ROOT = Path(__file__).resolve().parents[1]


class PipelineBundleTests(unittest.TestCase):
    def test_bundle_from_disk_generates_runtime_artifacts_after_stagewise_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "stagewise-out"
            output_dir.mkdir(parents=True, exist_ok=True)

            write_json(output_dir / "taxonomy_report.json", {"node_count": 29, "alias_count": 80, "sources": [{"source": "local_seed", "count": 29}]})
            write_jsonl(output_dir / "raw_extractions.jsonl", [{"fact_id": "raw-1"}, {"fact_id": "raw-2"}])
            write_jsonl(output_dir / "candidate_facts.jsonl", [{"fact_id": "cand-1"}])
            write_jsonl(output_dir / "rejected_facts.jsonl", [{"fact_id": "rej-1"}])
            write_jsonl(output_dir / "sameas_candidates.jsonl", [{"sameas_id": "sameas-1", "status": "accepted_auto"}])
            write_jsonl(output_dir / "conflicts.jsonl", [{"claim_id": "claim-conflict"}])
            write_jsonl(output_dir / "taxonomy_proposals.jsonl", [{"proposal_id": "proposal-1"}])
            write_jsonl(
                output_dir / "source_docs.jsonl",
                [
                    {
                        "id": "seed-doc-001",
                        "title": "Seed biography",
                        "text": "Alan Turing worked on the Automatic Computing Engine.",
                        "source_type": "local_seed",
                    }
                ],
            )
            write_jsonl(
                output_dir / "entities.jsonl",
                [
                    {
                        "entity_id": "ent_turing",
                        "canonical_name": "Alan Turing",
                        "type": "Person",
                        "aliases": ["Alan Turing"],
                        "source_ids": {},
                        "mention_count": 1,
                    },
                    {
                        "entity_id": "ent_ace",
                        "canonical_name": "Automatic Computing Engine",
                        "type": "MachineOrSystem",
                        "aliases": ["Automatic Computing Engine", "ACE"],
                        "source_ids": {},
                        "mention_count": 1,
                    },
                ],
            )
            write_jsonl(
                output_dir / "facts.jsonl",
                [
                    {
                        "claim_id": "claim-1",
                        "subject": "Alan Turing",
                        "relation": "developed",
                        "object": "Automatic Computing Engine",
                        "subject_id": "ent_turing",
                        "object_id": "ent_ace",
                        "confidence": 0.91,
                        "source_based_confidence": 0.91,
                        "support_count": 1,
                        "qualifiers": [],
                        "provenance": [],
                    }
                ],
            )
            write_jsonl(output_dir / "derived_facts.jsonl", [])
            metrics = {"triple_precision": {"status": "computed", "precision": 1.0}, "relation_coverage": {"details": []}}

            pipeline = TuringKGPipeline(
                schema_path=ROOT / "configs/schema.yml",
                relation_constraints_path=ROOT / "configs/relation_constraints.yml",
                taxonomy_config_path=ROOT / "configs/turing_taxonomy.yml",
                seed_path=ROOT / "data/local_seed_entities.yml",
                output_dir=output_dir,
            )
            summary = pipeline.bundle_from_disk(metrics=metrics)

            report_text = (output_dir / "report.md").read_text(encoding="utf-8")
            cypher_text = (output_dir / "graph.cypher").read_text(encoding="utf-8")
            demo_bundle = read_json(output_dir / "demo_bundle.json", default={})
            graph_snapshot = read_json(output_dir / "graph_snapshot.json", default={})
            review_snapshot = read_json(output_dir / "review_snapshot.json", default={})

        self.assertEqual(summary["raw_count"], 2)
        self.assertEqual(summary["rejected_count"], 1)
        self.assertEqual(summary["taxonomy_proposal_count"], 1)
        self.assertIn("Alan Turing KG Report", report_text)
        self.assertIn("MERGE (e:Entity:Person", cypher_text)
        self.assertEqual(demo_bundle["pipeline_summary"]["fused_facts"], 1)
        self.assertEqual(demo_bundle["corpus_summary"]["doc_count"], 1)
        self.assertTrue(demo_bundle["corpus_summary"]["seed_only"])
        self.assertEqual(graph_snapshot["summary"]["edge_count"], 1)
        self.assertEqual(graph_snapshot["focus"]["default_mode"], "turing_focus")
        self.assertEqual(review_snapshot["summary"]["linked_fact_count"], 0)


if __name__ == "__main__":
    unittest.main()
