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
from turing_kg.models import FactCandidate, SourceDoc, TaxonomyNode
from turing_kg.taxonomy.index import TaxonomyIndex
from turing_kg.taxonomy.sources import LocalSeedSource
from turing_kg.validation import OntologyValidator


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

    def test_rule_extractor_filters_noisy_heuristic_person_and_org_mentions(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-005a",
            title="Noisy heuristic mentions doc",
            text=(
                "Government Code influenced Manchester Mark during wartime. "
                "The Turing Digital preserved papers for the British Empire. "
                "Alan Turing later lectured at The University."
            ),
        )

        _, context = extractor.extract_document(doc)
        unresolved = {
            (row["text"], row["expected_type"], row["detected_by"])
            for row in context["unresolved_mentions"]
        }

        self.assertNotIn(("Government Code", "Person", "heuristic_person"), unresolved)
        self.assertNotIn(("Manchester Mark", "Person", "heuristic_person"), unresolved)
        self.assertNotIn(("The Turing Digital", "Person", "heuristic_person"), unresolved)
        self.assertNotIn(("British Empire", "Person", "heuristic_person"), unresolved)
        self.assertNotIn(("The University", "Organization", "heuristic_organization"), unresolved)

    def test_rule_extractor_prefers_person_type_for_archive_mentions_alan_turing(self) -> None:
        taxonomy = TaxonomyIndex(
            [
                *self.taxonomy.nodes,
                TaxonomyNode(
                    canonical_name="Alan Turing",
                    aliases=["Alan Turing"],
                    type="ArchiveItem",
                    parent_path=["Alan Turing KG", "Archive Items", "Synthetic"],
                    description="Synthetic archive record used for regression testing.",
                    source_ids={"local_seed": "local:synthetic_archive_alan_turing"},
                    node_id="ent_archive_alan_turing",
                ),
            ]
        )
        extractor = ConstrainedExtractor(self.schema, taxonomy)
        doc = SourceDoc(
            id="test-doc-005b",
            title="Archive mention doc",
            text="Turing Digital Archive mentions Alan Turing and documents the Automatic Computing Engine.",
        )

        facts, context = extractor.extract_document(doc)
        mention_pairs = {(row["text"], row["expected_type"]) for row in context["mentions"]}

        self.assertIn(("Alan Turing", "Person"), mention_pairs)
        self.assertNotIn(("Alan Turing", "ArchiveItem"), mention_pairs)
        self.assertTrue(
            any(
                fact.relation == "mentions"
                and fact.subject == "Turing Digital Archive"
                and fact.object == "Alan Turing"
                and fact.object_type == "Person"
                for fact in facts
            )
        )

    def test_rule_extractor_requires_explicit_located_in_assertions(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-005c",
            title="Location assertion doc",
            text=(
                "Alan Turing was educated at Sherborne School. "
                "Alan Turing studied at King's College, Cambridge. "
                "The University of Manchester is located in Manchester."
            ),
        )

        facts, _ = extractor.extract_document(doc)
        located_in_facts = [
            (fact.subject, fact.object)
            for fact in facts
            if fact.relation == "located_in"
        ]

        self.assertIn(("University of Manchester", "Manchester"), located_in_facts)
        self.assertNotIn(("Sherborne School", "Sherborne"), located_in_facts)
        self.assertFalse(
            any(subject in {"King's College, Cambridge", "King's College"} for subject, _ in located_in_facts)
        )

    def test_rule_extractor_uses_page_title_subject_for_named_after_and_collaboration(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        named_after_doc = SourceDoc(
            id="test-doc-005d",
            title="Alan Turing Institute / 简介",
            text="It is named after Alan Turing, the British mathematician and computing pioneer.",
            metadata={"page_title": "Alan Turing Institute"},
        )
        collaboration_doc = SourceDoc(
            id="test-doc-005e",
            title="I. J. Good / 补充 1",
            text="was a British mathematician who worked as a cryptologist at Bletchley Park with Alan Turing.",
            metadata={"page_title": "I. J. Good"},
        )

        named_after_facts, _ = extractor.extract_document(named_after_doc)
        collaboration_facts, _ = extractor.extract_document(collaboration_doc)

        self.assertTrue(
            any(
                fact.relation == "related_to"
                and fact.subject == "Alan Turing Institute"
                and fact.object == "Alan Turing"
                for fact in named_after_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "collaborated_with"
                and fact.subject == "Alan Turing"
                and fact.object == "I. J. Good"
                for fact in collaboration_facts
            )
        )

    def test_rule_extractor_extracts_written_by_joined_and_developed_concept_patterns(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        authored_doc = SourceDoc(
            id="test-doc-005f",
            title="The Chemical Basis of Morphogenesis / 简介",
            text='"The Chemical Basis of Morphogenesis" is an article that the English mathematician Alan Turing wrote in 1952.',
            metadata={"page_title": "The Chemical Basis of Morphogenesis"},
        )
        joined_doc = SourceDoc(
            id="test-doc-005g",
            title="Alan Turing / 补充 1",
            text="In 1948, Turing joined Max Newman's Computing Machine Laboratory at the University of Manchester.",
            metadata={"page_title": "Alan Turing"},
        )
        developed_doc = SourceDoc(
            id="test-doc-005h",
            title="Banburismus / 简介",
            text="Banburismus was a cryptanalytic process developed by Alan Turing at Bletchley Park in Britain during the Second World War.",
            metadata={"page_title": "Banburismus"},
        )
        noise_doc = SourceDoc(
            id="test-doc-005h-noise",
            title="Noise control doc",
            text=(
                "Alan Turing developed the Automatic Computing Engine at the National Physical Laboratory from 1945 to 1947. "
                "Turing joined Kilburn and Williams to work on Baby's successor, the Manchester Mark I."
            ),
            metadata={"page_title": "Alan Turing"},
        )

        authored_facts, _ = extractor.extract_document(authored_doc)
        joined_facts, _ = extractor.extract_document(joined_doc)
        developed_facts, _ = extractor.extract_document(developed_doc)
        noise_facts, _ = extractor.extract_document(noise_doc)

        self.assertTrue(
            any(
                fact.relation == "authored"
                and fact.subject == "Alan Turing"
                and fact.object == "The Chemical Basis of Morphogenesis"
                for fact in authored_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "worked_at"
                and fact.subject == "Alan Turing"
                and fact.object == "Max Newman's Computing Machine Laboratory"
                for fact in joined_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "developed"
                and fact.subject == "Alan Turing"
                and fact.object == "Banburismus"
                and fact.object_type == "Concept"
                for fact in developed_facts
            )
        )
        self.assertFalse(any(fact.object == "II" for fact in developed_facts))
        self.assertFalse(any(fact.relation == "developed" and fact.object == "computer science" for fact in noise_facts))
        self.assertFalse(any(fact.relation == "worked_at" and fact.object == "Kilburn" for fact in noise_facts))

    def test_rule_extractor_extracts_enigma_as_machine_work_target(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        doc = SourceDoc(
            id="test-doc-005i",
            title="Enigma work doc",
            text="Turing is often credited as a key contributor to the Allied cryptanalysis of the Enigma cipher during World War II.",
            metadata={"page_title": "Alan Turing"},
        )

        facts, _ = extractor.extract_document(doc)

        self.assertTrue(
            any(
                fact.relation == "worked_on"
                and fact.subject == "Alan Turing"
                and fact.object == "Enigma machine"
                for fact in facts
            )
        )

    def test_validator_uses_page_title_context_for_page_subject_and_partner(self) -> None:
        validator = OntologyValidator(self.schema, self.taxonomy)
        collaboration_evidence = "was a British mathematician who worked as a cryptologist at Bletchley Park with Alan Turing."
        collaboration_doc = SourceDoc(
            id="test-doc-005j",
            title="I. J. Good / 补充 1",
            text=collaboration_evidence,
            metadata={"page_title": "I. J. Good"},
        )
        named_after_evidence = "It is named after Alan Turing, the British mathematician and computing pioneer."
        named_after_doc = SourceDoc(
            id="test-doc-005k",
            title="Alan Turing Institute / 简介",
            text=named_after_evidence,
            metadata={"page_title": "Alan Turing Institute"},
        )

        collaboration_fact = FactCandidate(
            subject="Alan Turing",
            relation="collaborated_with",
            object="I. J. Good",
            qualifiers=[{"name": "place", "value": "Bletchley"}],
            subject_type="Person",
            object_type="Person",
            evidence_span=collaboration_evidence,
            source_doc=collaboration_doc.id,
            confidence=0.78,
            provenance=[collaboration_doc.provenance(collaboration_evidence)],
            subject_surface="Alan Turing",
            object_surface="I. J. Good",
        )
        named_after_fact = FactCandidate(
            subject="Alan Turing Institute",
            relation="related_to",
            object="Alan Turing",
            qualifiers=[],
            subject_type="Organization",
            object_type="Person",
            evidence_span=named_after_evidence,
            source_doc=named_after_doc.id,
            confidence=0.82,
            provenance=[named_after_doc.provenance(named_after_evidence)],
            subject_surface="Alan Turing Institute",
            object_surface="Alan Turing",
        )

        collaboration_ok, collaboration_validation = validator.validate(collaboration_fact)
        named_after_ok, named_after_validation = validator.validate(named_after_fact)

        self.assertTrue(collaboration_ok, collaboration_validation)
        self.assertTrue(named_after_ok, named_after_validation)

    def test_validator_accepts_founder_of_ai_as_influence_grounding(self) -> None:
        validator = OntologyValidator(self.schema, self.taxonomy)
        evidence = (
            "Turing is often credited as being the founder of theoretical computer science and artificial intelligence, "
            "and a key contributor to the Allied cryptanalysis of the Enigma cipher during World War II."
        )
        doc = SourceDoc(
            id="test-doc-005j-ai",
            title="Turing Award / 补充 1",
            text=evidence,
            metadata={"page_title": "Turing Award"},
        )
        fact = FactCandidate(
            subject="Alan Turing",
            relation="influenced",
            object="artificial intelligence",
            qualifiers=[],
            subject_type="Person",
            object_type="Concept",
            evidence_span=evidence,
            source_doc=doc.id,
            confidence=0.76,
            provenance=[doc.provenance(evidence)],
            subject_surface="Turing",
            object_surface="artificial intelligence",
        )

        ok, validation = validator.validate(fact)

        self.assertTrue(ok, validation)

    def test_rule_extractor_extracts_hut8_turing_test_and_page_person_links(self) -> None:
        extractor = ConstrainedExtractor(self.schema, self.taxonomy)
        hut_doc = SourceDoc(
            id="test-doc-005l",
            title="Hut 8 / 简介",
            text="Hut 8 was a section in the Government Code and Cypher School at Bletchley Park tasked with solving German naval Enigma messages. The section was led initially by Alan Turing.",
            metadata={"page_title": "Hut 8"},
        )
        max_newman_doc = SourceDoc(
            id="test-doc-005m",
            title="Max Newman / Computing Machine Laboratory",
            text="After the Automatic Computing Engine suffered delays and set backs, Turing accepted Newman's offer and joined the Computer Machine Laboratory in May 1948 as deputy director.",
            metadata={"page_title": "Max Newman"},
        )
        welchman_doc = SourceDoc(
            id="test-doc-005n",
            title="Gordon Welchman / Bletchley Park",
            text="Welchman was one of four early recruits to Bletchley, the others being Alan Turing, Hugh Alexander and Stuart Milner-Barry.",
            metadata={"page_title": "Gordon Welchman"},
        )
        flowers_doc = SourceDoc(
            id="test-doc-005o",
            title="Colossus computer / Design and construction",
            text="He was recommended to Max Newman by Alan Turing, who had been impressed by his work on the Bombes.",
            metadata={"page_title": "Tommy Flowers"},
        )
        colossus_doc = SourceDoc(
            id="test-doc-005o-colossus",
            title="Colossus computer / Design and construction",
            text=(
                "Tommy Flowers MBE was a senior electrical engineer. "
                "Prior to his work on Colossus, he had been involved with GC&CS at Bletchley Park from February 1941 "
                "in an attempt to improve the Bombes that were used in the cryptanalysis of the German Enigma cipher machine. "
                "He was recommended to Max Newman by Alan Turing, who had been impressed by his work on the Bombes."
            ),
            metadata={"page_title": "Colossus computer"},
        )
        colossus_design_doc = SourceDoc(
            id="test-doc-005o-design",
            title="Colossus computer / 补充 2",
            text="Colossus was designed by General Post Office (GPO) research telephone engineer Tommy Flowers based on plans developed by mathematician Max Newman at the Government Code and Cypher School at Bletchley Park.",
            metadata={"page_title": "Colossus computer"},
        )
        turing_test_doc = SourceDoc(
            id="test-doc-005p",
            title="Turing test / 简介",
            text="The Turing test, originally called the imitation game by Alan Turing in 1949, is a test of a machine's ability to exhibit intelligent behaviour equivalent to that of a human.",
            metadata={"page_title": "Turing test"},
        )
        ai_doc = SourceDoc(
            id="test-doc-005q",
            title="Turing Award / 补充 1",
            text="Turing is often credited as being the founder of theoretical computer science and artificial intelligence, and a key contributor to the Allied cryptanalysis of the Enigma cipher during World War II.",
            metadata={"page_title": "Turing Award"},
        )

        hut_facts, _ = extractor.extract_document(hut_doc)
        max_newman_facts, _ = extractor.extract_document(max_newman_doc)
        welchman_facts, _ = extractor.extract_document(welchman_doc)
        flowers_facts, _ = extractor.extract_document(flowers_doc)
        colossus_facts, _ = extractor.extract_document(colossus_doc)
        colossus_design_facts, _ = extractor.extract_document(colossus_design_doc)
        turing_test_facts, _ = extractor.extract_document(turing_test_doc)
        ai_facts, _ = extractor.extract_document(ai_doc)

        self.assertTrue(
            any(
                fact.relation == "worked_at"
                and fact.subject == "Alan Turing"
                and fact.object == "Hut 8"
                for fact in hut_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "worked_on"
                and fact.subject == "Hut 8"
                and fact.object == "Enigma machine"
                for fact in hut_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "related_to"
                and fact.subject == "Alan Turing"
                and fact.object == "Max Newman"
                for fact in max_newman_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "related_to"
                and fact.subject == "Alan Turing"
                and fact.object == "Gordon Welchman"
                for fact in welchman_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "related_to"
                and fact.subject == "Alan Turing"
                and fact.object == "Tommy Flowers"
                for fact in flowers_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "related_to"
                and fact.subject == "Alan Turing"
                and fact.object == "Tommy Flowers"
                for fact in colossus_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "worked_at"
                and fact.subject == "Tommy Flowers"
                and fact.object == "Government Code and Cypher School"
                for fact in colossus_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "worked_on"
                and fact.subject == "Tommy Flowers"
                and fact.object == "Bombe"
                for fact in colossus_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "developed"
                and fact.subject == "Tommy Flowers"
                and fact.object == "Colossus computer"
                for fact in colossus_design_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "proposed"
                and fact.subject == "Alan Turing"
                and fact.object == "Turing test"
                for fact in turing_test_facts
            )
        )
        self.assertTrue(
            any(
                fact.relation == "influenced"
                and fact.subject == "Alan Turing"
                and fact.object == "artificial intelligence"
                for fact in ai_facts
            )
        )

    def test_collective_linker_compares_candidate_clusters_not_duplicate_alias_rows(self) -> None:
        enriched_taxonomy = TaxonomyIndex(
            [
                TaxonomyNode.from_dict(
                    {
                        **node.to_dict(),
                        "authority_score": 0.9 if node.source_ids.get("wikidata") == "Q230899" else node.authority_score,
                    }
                )
                for node in self.taxonomy.nodes
            ]
        )
        generator = CandidateGenerator(enriched_taxonomy, top_k=5)
        linker = CollectiveLinker(generator, LLMReranker(), top_k=5)
        fact = FactCandidate(
            subject="Alan Turing",
            relation="worked_at",
            object="The University of Manchester",
            qualifiers=[],
            subject_type="Person",
            object_type="Organization",
            evidence_span="Alan Turing worked at the University of Manchester.",
            source_doc="test-doc-005d",
            confidence=0.86,
            subject_surface="Alan Turing",
            object_surface="The University of Manchester",
        )

        linked_rows, _, _ = linker.link_facts([fact])
        object_link = linked_rows[0]["object_linking"]

        self.assertEqual(object_link["link_status"], "linked")
        self.assertEqual(object_link["final_link"]["source_ids"].get("wikidata"), "Q230899")
        self.assertTrue(
            {"University of Manchester", "Manchester University"}.issubset(
                {candidate["canonical_name"] for candidate in object_link["top_k_candidates"]}
            )
        )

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
