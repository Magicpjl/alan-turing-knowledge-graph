from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from turing_kg.config import SchemaManager
from turing_kg.evaluate import mention_detection, relation_coverage
from turing_kg.entity_linking import CandidateGenerator, CollectiveLinker, LLMReranker
from turing_kg.extraction import ConstrainedExtractor
from turing_kg.fusion import DerivedFactBuilder, SameAsMatcher
from turing_kg.io_utils import stable_id
from turing_kg.models import FactCandidate, SourceDoc
from turing_kg.taxonomy.index import TaxonomyIndex
from turing_kg.taxonomy.sources import LocalSeedSource


ROOT = Path(__file__).resolve().parents[1]


class FakeResolver:
    def lookup(self, mention: str, *, expected_type: str | None = None, limit: int = 6) -> list[dict]:
        if mention != "Lambda University":
            return []
        return [
            {
                "entity_id": stable_id("remote", "wikidata", "Q999999"),
                "canonical_name": "Lambda University",
                "type": expected_type or "Organization",
                "aliases": ["Lambda University"],
                "description": "fictional university research organization",
                "source_ids": {"wikidata": "Q999999"},
                "authority_score": 0.88,
                "candidate_sources": ["wikidata"],
                "entity_origin": "remote",
            }
        ]


class PipelineEnhancementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = SchemaManager.from_files(ROOT / "configs/schema.yml", ROOT / "configs/relation_constraints.yml")
        cls.taxonomy = TaxonomyIndex(LocalSeedSource(ROOT / "data/local_seed_entities.yml").load())

    def test_rule_extractor_keeps_unresolved_mentions(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-001",
            title="Unresolved mention doc",
            text="Alan Turing was educated at Redwood Institute. Alan Turing died in Little Barton on 1954-06-07.",
        )
        facts, context = extractor.extract_document(doc)

        self.assertTrue(any(fact.relation == "educated_at" and fact.object == "Redwood Institute" for fact in facts))
        self.assertTrue(any(fact.relation == "died_in" and fact.object == "Little Barton" for fact in facts))
        unresolved = {(row["text"], row["expected_type"]) for row in context["unresolved_mentions"]}
        self.assertIn(("Redwood Institute", "Organization"), unresolved)
        self.assertIn(("Little Barton", "Place"), unresolved)

    def test_remote_links_generate_taxonomy_proposals(self) -> None:
        generator = CandidateGenerator(self.taxonomy, top_k=5, external_resolver=FakeResolver())
        linker = CollectiveLinker(generator, LLMReranker(), top_k=5)
        fact = FactCandidate(
            subject="Alan Turing",
            relation="worked_at",
            object="Lambda University",
            qualifiers=[],
            subject_type="Person",
            object_type="Organization",
            evidence_span="Alan Turing worked at Lambda University.",
            source_doc="test-doc-002",
            confidence=0.82,
            subject_surface="Alan Turing",
            object_surface="Lambda University",
        )

        linked_rows, entities, proposals = linker.link_facts([fact])
        object_link = linked_rows[0]["object_linking"]

        self.assertEqual(object_link["link_status"], "linked")
        self.assertEqual(object_link["final_link"]["entity_origin"], "remote")
        self.assertTrue(any(entity["entity_origin"] == "remote" for entity in entities))
        self.assertTrue(any(proposal["canonical_name"] == "Lambda University" for proposal in proposals))

    def test_nil_links_create_nil_cluster_entities(self) -> None:
        generator = CandidateGenerator(self.taxonomy, top_k=5)
        linker = CollectiveLinker(generator, LLMReranker(), top_k=5)
        fact = FactCandidate(
            subject="Alan Turing",
            relation="worked_at",
            object="Zeta Research Centre",
            qualifiers=[],
            subject_type="Person",
            object_type="Organization",
            evidence_span="Alan Turing worked at Zeta Research Centre.",
            source_doc="test-doc-003",
            confidence=0.82,
            subject_surface="Alan Turing",
            object_surface="Zeta Research Centre",
        )

        linked_rows, entities, proposals = linker.link_facts([fact])
        object_link = linked_rows[0]["object_linking"]
        nil_entity = next(entity for entity in entities if entity["entity_id"] == object_link["nil_cluster_id"])

        self.assertEqual(object_link["link_status"], "nil")
        self.assertTrue(object_link["nil_cluster_id"])
        self.assertEqual(nil_entity["entity_origin"], "nil_cluster")
        self.assertEqual(nil_entity["resolution_status"], "nil")
        self.assertEqual(proposals, [])

    def test_rule_extractor_extracts_part_of_and_developed(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-004",
            title="Alignment and development doc",
            text=(
                "Bletchley Park codebreaking was part of the Second World War. "
                "Alan Turing developed the Automatic Computing Engine at the National Physical Laboratory from 1945 to 1947."
            ),
        )

        facts, _ = extractor.extract_document(doc)

        self.assertTrue(
            any(
                fact.relation == "part_of"
                and fact.subject == "Bletchley Park codebreaking"
                and fact.object == "Second World War"
                for fact in facts
            )
        )
        developed = [fact for fact in facts if fact.relation == "developed" and fact.object == "Automatic Computing Engine"]
        self.assertTrue(developed)
        self.assertIn({"name": "start_time", "value": "1945"}, developed[0].qualifiers)
        self.assertIn({"name": "end_time", "value": "1947"}, developed[0].qualifiers)

    def test_rule_extractor_avoids_false_person_mentions_for_known_non_person_entities(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-005",
            title="Known non-person entities doc",
            text="Alan Turing developed the Automatic Computing Engine at the National Physical Laboratory.",
        )

        _, context = extractor.extract_document(doc)
        person_mentions = {
            row["text"]
            for row in context["mentions"]
            if row["expected_type"] == "Person" and row["resolution_status"] != "local"
        }

        self.assertNotIn("Automatic Computing Engine", person_mentions)
        self.assertNotIn("National Physical Laboratory", person_mentions)

    def test_derived_builder_materializes_role_time_inverse_and_sameas(self) -> None:
        builder = DerivedFactBuilder(self.schema)
        fused_facts = [
            {
                "claim_id": "claim-work",
                "fact_id": "claim-work",
                "subject": "Alan Turing",
                "relation": "worked_at",
                "object": "University of Manchester",
                "qualifiers": [
                    {"name": "role", "value": "reader"},
                    {"name": "start_time", "value": "1948"},
                    {"name": "end_time", "value": "1951"},
                ],
                "subject_type": "Person",
                "object_type": "Organization",
                "subject_id": "ent_turing",
                "object_id": "ent_uom",
                "confidence": 0.91,
                "source_based_confidence": 0.91,
                "support_count": 1,
                "source_docs": ["doc-work"],
                "provenance": [],
                "alternative_claims": [],
                "conflict_status": "not_single_value",
            },
            {
                "claim_id": "claim-influence",
                "fact_id": "claim-influence",
                "subject": "Alan Turing",
                "relation": "influenced",
                "object": "computer science",
                "qualifiers": [],
                "subject_type": "Person",
                "object_type": "Concept",
                "subject_id": "ent_turing",
                "object_id": "ent_cs",
                "confidence": 0.87,
                "source_based_confidence": 0.87,
                "support_count": 1,
                "source_docs": ["doc-influence"],
                "provenance": [],
                "alternative_claims": [],
                "conflict_status": "not_single_value",
            },
        ]
        entities = [
            {"entity_id": "ent_turing", "canonical_name": "Alan Turing", "type": "Person", "aliases": ["Alan Turing"], "source_ids": {}, "mention_count": 1},
            {"entity_id": "ent_uom", "canonical_name": "University of Manchester", "type": "Organization", "aliases": ["University of Manchester"], "source_ids": {}, "mention_count": 1},
            {"entity_id": "ent_uom_alias", "canonical_name": "Manchester University", "type": "Organization", "aliases": ["Manchester University"], "source_ids": {}, "mention_count": 1},
            {"entity_id": "ent_cs", "canonical_name": "computer science", "type": "Concept", "aliases": ["computer science"], "source_ids": {}, "mention_count": 1},
            {"entity_id": "ent_other", "canonical_name": "Other Organization", "type": "Organization", "aliases": ["Other Organization"], "source_ids": {}, "mention_count": 1},
        ]
        sameas_candidates = [
            {
                "sameas_id": "sameas-accepted",
                "left_entity_id": "ent_uom_alias",
                "right_entity_id": "ent_uom",
                "score": 0.97,
                "status": "accepted_auto",
            },
            {
                "sameas_id": "sameas-review",
                "left_entity_id": "ent_other",
                "right_entity_id": "ent_uom",
                "score": 0.88,
                "status": "review",
            },
        ]

        derived_entities, derived_facts = builder.materialize(fused_facts, sameas_candidates, entities)
        relations = {(fact["relation"], fact["subject"], fact["object"]) for fact in derived_facts}

        self.assertIn(("has_role", "Alan Turing", "reader"), relations)
        self.assertIn(("has_time", "Alan Turing", "1948"), relations)
        self.assertIn(("has_time", "Alan Turing", "1951"), relations)
        self.assertIn(("influenced_by", "computer science", "Alan Turing"), relations)
        self.assertIn(("same_as", "Manchester University", "University of Manchester"), relations)
        self.assertFalse(any(fact["object"] == "Other Organization" or fact["subject"] == "Other Organization" for fact in derived_facts))
        self.assertEqual(sorted(entity["canonical_name"] for entity in derived_entities), ["1948", "1951", "reader"])

    def test_entities_preserve_taxonomy_aliases_for_sameas_matching(self) -> None:
        generator = CandidateGenerator(self.taxonomy, top_k=5)
        linker = CollectiveLinker(generator, LLMReranker(), top_k=5)
        linked_rows = [
            {
                "fact_id": "fact-1",
                "source_doc": "doc-1",
                "subject": "Manchester University",
                "subject_id": "ent_left",
                "subject_type": "Organization",
                "subject_surface": "Manchester University",
                "subject_linking": {
                    "mention": "Manchester University",
                    "mention_id": "mention-left",
                    "confidence": 0.89,
                    "link_status": "linked",
                    "final_link": {
                        "entity_id": "ent_left",
                        "canonical_name": "Manchester University",
                        "type": "Organization",
                        "aliases": ["Manchester University", "University of Manchester"],
                        "source_ids": {"wikidata": "Q230899"},
                        "entity_origin": "seed",
                    },
                },
                "object": "Manchester",
                "object_id": "ent_place",
                "object_type": "Place",
                "object_surface": "Manchester",
                "object_linking": {
                    "mention": "Manchester",
                    "mention_id": "mention-place-1",
                    "confidence": 0.88,
                    "link_status": "linked",
                    "final_link": {
                        "entity_id": "ent_place",
                        "canonical_name": "Manchester",
                        "type": "Place",
                        "aliases": ["Manchester"],
                        "source_ids": {"wikidata": "Q18125"},
                        "entity_origin": "seed",
                    },
                },
                "relation": "located_in",
            },
            {
                "fact_id": "fact-2",
                "source_doc": "doc-2",
                "subject": "University of Manchester",
                "subject_id": "ent_right",
                "subject_type": "Organization",
                "subject_surface": "University of Manchester",
                "subject_linking": {
                    "mention": "University of Manchester",
                    "mention_id": "mention-right",
                    "confidence": 0.89,
                    "link_status": "linked",
                    "final_link": {
                        "entity_id": "ent_right",
                        "canonical_name": "University of Manchester",
                        "type": "Organization",
                        "aliases": ["University of Manchester", "Manchester"],
                        "source_ids": {"wikidata": "Q230899"},
                        "entity_origin": "seed",
                    },
                },
                "object": "Manchester",
                "object_id": "ent_place",
                "object_type": "Place",
                "object_surface": "Manchester",
                "object_linking": {
                    "mention": "Manchester",
                    "mention_id": "mention-place-2",
                    "confidence": 0.88,
                    "link_status": "linked",
                    "final_link": {
                        "entity_id": "ent_place",
                        "canonical_name": "Manchester",
                        "type": "Place",
                        "aliases": ["Manchester"],
                        "source_ids": {"wikidata": "Q18125"},
                        "entity_origin": "seed",
                    },
                },
                "relation": "located_in",
            },
        ]

        entities = linker._entities_from_linked(linked_rows)
        left = next(entity for entity in entities if entity["entity_id"] == "ent_left")
        self.assertIn("University of Manchester", left["aliases"])

        sameas = SameAsMatcher().candidate_pairs(entities, linked_rows)
        self.assertEqual(len(sameas), 1)
        self.assertEqual(sameas[0]["status"], "accepted_auto")
        self.assertIn("alias_overlap", sameas[0]["reasons"])

    def test_relation_coverage_counts_full_question_coverage(self) -> None:
        cq_text = """
questions:
  - id: CQA
    implied_relations: [worked_at, has_role]
  - id: CQB
    implied_relations: [influenced, influenced_by]
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cq_path = Path(tmpdir) / "cq.yml"
            cq_path.write_text(cq_text.strip() + "\n", encoding="utf-8")
            fused = [
                {"relation": "worked_at", "qualifiers": [], "provenance": [], "subject_id": "s1", "object_id": "o1"},
                {"relation": "influenced", "qualifiers": [], "provenance": [], "subject_id": "s2", "object_id": "o2"},
            ]
            derived = [
                {"relation": "has_role", "subject_id": "s1", "object_id": "role1"},
                {"relation": "influenced_by", "subject_id": "o2", "object_id": "s2"},
            ]

            coverage = relation_coverage(fused, derived, cq_path)

        self.assertEqual(coverage["fully_covered_before_derivation"], 0)
        self.assertEqual(coverage["fully_covered_after_derivation"], 2)
        details = {row["id"]: row for row in coverage["details"]}
        self.assertFalse(details["CQA"]["fully_covered_before_derivation"])
        self.assertTrue(details["CQA"]["fully_covered_after_derivation"])
        self.assertEqual(details["CQB"]["coverage_ratio_before_derivation"], 0.5)
        self.assertEqual(details["CQB"]["coverage_ratio_after_derivation"], 1.0)

    def test_mention_detection_uses_only_gold_covered_docs(self) -> None:
        mentions = [
            {"source_doc": "doc-a", "text": "Alan Turing", "expected_type": "Person", "start": 0, "end": 11},
            {"source_doc": "doc-a", "text": "Maida Vale", "expected_type": "Place", "start": 20, "end": 30},
            {"source_doc": "doc-b", "text": "Noise Mention", "expected_type": "Person", "start": 0, "end": 12},
        ]
        gold_text = """
{"source_doc":"doc-a","text":"Alan Turing","expected_type":"Person","start":0,"end":11}
{"source_doc":"doc-a","text":"Maida Vale","expected_type":"Place","start":20,"end":30}
"""
        with tempfile.TemporaryDirectory() as tmpdir:
            gold_path = Path(tmpdir) / "mention_gold.jsonl"
            gold_path.write_text(gold_text.strip() + "\n", encoding="utf-8")
            metrics = mention_detection(mentions, gold_path)

        self.assertEqual(metrics["status"], "computed")
        self.assertEqual(metrics["precision"], 1.0)
        self.assertEqual(metrics["recall"], 1.0)
        self.assertEqual(metrics["evaluated_docs"], ["doc-a"])


if __name__ == "__main__":
    unittest.main()
