from __future__ import annotations

from pathlib import Path
from typing import Any

from turing_kg.agents import ArchiveReaderAgent, EvidenceCheckerAgent, LinkReviewAgent, SameAsReviewAgent
from turing_kg.config import SchemaManager, load_taxonomy_config
from turing_kg.corpus import corpus_summary_from_docs
from turing_kg.demo import write_demo_artifacts
from turing_kg.entity_linking import CandidateGenerator, CollectiveLinker, LLMReranker
from turing_kg.entity_linking.external_resolver import ExternalEntityResolver
from turing_kg.evaluate import evaluate_outputs
from turing_kg.exporter import export_cypher, export_entities, export_facts, write_report
from turing_kg.extraction import ConstrainedExtractor
from turing_kg.fusion import ConflictResolver, Corroborator, DerivedFactBuilder, SameAsMatcher
from turing_kg.io_utils import ensure_dir, read_json, read_jsonl, write_json, write_jsonl
from turing_kg.llm import llm_from_env
from turing_kg.models import FactCandidate, SourceDoc
from turing_kg.taxonomy import TaxonomyIndex, build_taxonomy
from turing_kg.validation import OntologyValidator


def read_source_docs(path: str | Path) -> list[SourceDoc]:
    return [SourceDoc.from_dict(row) for row in read_jsonl(path)]


class TuringKGPipeline:
    def __init__(
        self,
        *,
        schema_path: str | Path = "configs/schema.yml",
        relation_constraints_path: str | Path = "configs/relation_constraints.yml",
        taxonomy_config_path: str | Path = "configs/turing_taxonomy.yml",
        seed_path: str | Path = "data/local_seed_entities.yml",
        output_dir: str | Path = "outputs",
        refresh_remote: bool = False,
        agentic_review: bool = False,
        top_k: int = 8,
        external_enrichment: bool = False,
        nil_threshold: float = 0.65,
        review_threshold: float = 0.8,
    ) -> None:
        self.schema_path = Path(schema_path)
        self.relation_constraints_path = Path(relation_constraints_path)
        self.taxonomy_config_path = Path(taxonomy_config_path)
        self.seed_path = Path(seed_path)
        self.output_dir = Path(output_dir)
        self.refresh_remote = refresh_remote
        self.agentic_review = agentic_review
        self.top_k = top_k
        self.external_enrichment = external_enrichment
        self.nil_threshold = nil_threshold
        self.review_threshold = review_threshold
        ensure_dir(self.output_dir)
        self.schema = SchemaManager.from_files(self.schema_path, self.relation_constraints_path)

    def build_taxonomy(
        self,
        *,
        runtime_source_docs: list[SourceDoc] | None = None,
        enable_runtime_nodes: bool = False,
    ) -> tuple[TaxonomyIndex, dict[str, Any]]:
        return build_taxonomy(
            self.taxonomy_config_path,
            self.seed_path,
            self.output_dir,
            refresh_remote=self.refresh_remote,
            runtime_source_docs=runtime_source_docs,
            enable_runtime_nodes=enable_runtime_nodes,
        )

    def extract(self, docs: list[SourceDoc], taxonomy: TaxonomyIndex) -> tuple[list[FactCandidate], list[dict[str, Any]]]:
        extractor = ConstrainedExtractor(self.schema, taxonomy, llm_client=llm_from_env("TURING_KG_EXTRACTOR_LLM"))
        raw_facts: list[FactCandidate] = []
        prerag_contexts: list[dict[str, Any]] = []
        mentions: list[dict[str, Any]] = []
        unresolved_mentions: list[dict[str, Any]] = []
        for doc in docs:
            facts, context = extractor.extract_document(doc, top_k=self.top_k)
            raw_facts.extend(facts)
            prerag_contexts.append(context)
            mentions.extend(context.get("mentions", []))
            unresolved_mentions.extend(context.get("unresolved_mentions", []))
        write_jsonl(self.output_dir / "prerag_context.jsonl", prerag_contexts)
        write_jsonl(self.output_dir / "mentions.jsonl", mentions)
        write_jsonl(self.output_dir / "unresolved_mentions.jsonl", unresolved_mentions)
        write_jsonl(self.output_dir / "raw_extractions.jsonl", [fact.to_dict() for fact in raw_facts])
        return raw_facts, prerag_contexts

    def validate(self, raw_facts: list[FactCandidate], taxonomy: TaxonomyIndex) -> tuple[list[FactCandidate], list[dict[str, Any]]]:
        validator = OntologyValidator(self.schema, taxonomy, grounding_client=llm_from_env("TURING_KG_GROUNDING_LLM"))
        valid_facts, rejected_facts = validator.validate_many(raw_facts)
        write_jsonl(self.output_dir / "candidate_facts.jsonl", [fact.to_dict() for fact in valid_facts])
        write_jsonl(self.output_dir / "rejected_facts.jsonl", rejected_facts)
        return valid_facts, rejected_facts

    def maybe_agentic_review(self, candidate_facts: list[FactCandidate], sameas_candidates: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        review_path = self.output_dir / "agentic_reviews.jsonl"
        reviews: list[dict[str, Any]] = read_jsonl(review_path)
        if not self.agentic_review:
            write_jsonl(review_path, reviews)
            return reviews
        archive_agent = ArchiveReaderAgent()
        evidence_agent = EvidenceCheckerAgent()
        sameas_agent = SameAsReviewAgent()
        for fact in candidate_facts:
            if fact.confidence < 0.75:
                row = fact.to_dict()
                reviews.append({"fact_id": fact.fact_id, "reviews": [archive_agent.review(row), evidence_agent.review(row)]})
        for sameas in sameas_candidates or []:
            if sameas.get("status") == "review":
                reviews.append({"sameas_id": sameas["sameas_id"], "reviews": [sameas_agent.review(sameas)]})
        write_jsonl(review_path, reviews)
        return reviews

    def link(self, candidate_facts: list[FactCandidate], taxonomy: TaxonomyIndex) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        resolver = ExternalEntityResolver(
            self.output_dir / "cache" / "entity_lookup",
            enabled=self.external_enrichment,
            refresh=self.refresh_remote,
        )
        generator = CandidateGenerator(taxonomy, top_k=self.top_k, external_resolver=resolver)
        reranker = LLMReranker(llm_client=llm_from_env("TURING_KG_RERANKER_LLM"))
        linker = CollectiveLinker(
            generator,
            reranker,
            top_k=self.top_k,
            nil_threshold=self.nil_threshold,
            review_threshold=self.review_threshold,
        )
        linked_facts, entities, proposals = linker.link_facts(candidate_facts)
        write_jsonl(self.output_dir / "linked_facts.jsonl", linked_facts)
        write_jsonl(self.output_dir / "entity_linking.jsonl", linked_facts)
        write_jsonl(self.output_dir / "entities.jsonl", entities)
        write_jsonl(self.output_dir / "taxonomy_proposals.jsonl", proposals)
        if self.agentic_review:
            review_path = self.output_dir / "agentic_reviews.jsonl"
            reviews = read_jsonl(review_path)
            link_agent = LinkReviewAgent()
            for row in linked_facts:
                for side in ("subject_linking", "object_linking"):
                    link = row.get(side, {})
                    if link.get("link_status") == "review":
                        reviews.append(
                            {
                                "mention_id": link.get("mention_id"),
                                "source_doc": row.get("source_doc"),
                                "side": side,
                                "reviews": [link_agent.review(link)],
                            }
                        )
            write_jsonl(review_path, reviews)
        return linked_facts, entities, proposals

    def fuse(
        self,
        linked_facts: list[dict[str, Any]],
        entities: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
        sameas_candidates = SameAsMatcher().candidate_pairs(entities, linked_facts)
        self.maybe_agentic_review([], sameas_candidates)
        write_jsonl(self.output_dir / "sameas_candidates.jsonl", sameas_candidates)
        fused_facts, fusion_groups = Corroborator().corroborate(linked_facts)
        fused_facts, conflicts = ConflictResolver(self.schema).resolve(fused_facts)
        builder = DerivedFactBuilder(self.schema)
        derived_entities, derived_facts = builder.materialize(fused_facts, sameas_candidates, entities)
        merged_entities = builder.merge_entities(entities, derived_entities)
        write_jsonl(self.output_dir / "fusion_claim_groups.jsonl", fusion_groups)
        write_jsonl(self.output_dir / "conflicts.jsonl", conflicts)
        write_jsonl(self.output_dir / "derived_entities.jsonl", derived_entities)
        write_jsonl(self.output_dir / "derived_facts.jsonl", derived_facts)
        write_jsonl(self.output_dir / "entities.jsonl", merged_entities)
        return fused_facts, merged_entities, derived_facts, {
            "sameas_candidates": sameas_candidates,
            "fusion_groups": fusion_groups,
            "conflicts": conflicts,
            "derived_entities": derived_entities,
        }

    def bundle_from_disk(self, *, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
        taxonomy_report = read_json(self.output_dir / "taxonomy_report.json", default={}) or {}
        raw_facts = read_jsonl(self.output_dir / "raw_extractions.jsonl")
        candidate_facts = read_jsonl(self.output_dir / "candidate_facts.jsonl")
        rejected_facts = read_jsonl(self.output_dir / "rejected_facts.jsonl")
        entities = read_jsonl(self.output_dir / "entities.jsonl")
        fused_facts = read_jsonl(self.output_dir / "facts.jsonl")
        derived_facts = read_jsonl(self.output_dir / "derived_facts.jsonl")
        sameas_candidates = read_jsonl(self.output_dir / "sameas_candidates.jsonl")
        conflicts = read_jsonl(self.output_dir / "conflicts.jsonl")
        taxonomy_proposals = read_jsonl(self.output_dir / "taxonomy_proposals.jsonl")

        export_entities(self.output_dir / "entities.jsonl", entities)
        export_facts(self.output_dir / "facts.jsonl", fused_facts)
        export_facts(self.output_dir / "derived_facts.jsonl", derived_facts)
        export_cypher(self.output_dir / "graph.cypher", entities, [*fused_facts, *derived_facts])

        metrics = metrics or evaluate_outputs(self.output_dir)
        write_report(
            self.output_dir / "report.md",
            taxonomy_report=taxonomy_report,
            raw_count=len(raw_facts),
            valid_count=len(candidate_facts),
            rejected_count=len(rejected_facts),
            entity_count=len(entities),
            fused_count=len(fused_facts),
            derived_count=len(derived_facts),
            sameas_count=len(sameas_candidates),
            conflict_count=len(conflicts),
            metrics=metrics,
            agentic_review_enabled=self.agentic_review,
        )
        write_demo_artifacts(self.output_dir, metrics=metrics)
        return {
            "taxonomy_report": taxonomy_report,
            "raw_count": len(raw_facts),
            "valid_count": len(candidate_facts),
            "rejected_count": len(rejected_facts),
            "entity_count": len(entities),
            "fused_count": len(fused_facts),
            "derived_count": len(derived_facts),
            "taxonomy_proposal_count": len(taxonomy_proposals),
            "metrics": metrics,
        }

    def run(self, input_path: str | Path = "data/source_docs.jsonl") -> dict[str, Any]:
        docs = read_source_docs(input_path)
        write_jsonl(self.output_dir / "source_docs.jsonl", docs)
        input_summary = read_json(Path(input_path).with_suffix(".summary.json"), default=None)
        if input_summary:
            write_json(self.output_dir / "corpus_summary.json", input_summary)
        corpus_summary = input_summary or corpus_summary_from_docs(docs)
        profile = str(corpus_summary.get("profile") or "")
        taxonomy, _taxonomy_report = self.build_taxonomy(
            runtime_source_docs=docs,
            enable_runtime_nodes=profile == "large",
        )
        raw_facts, _ = self.extract(docs, taxonomy)
        candidate_facts, _rejected_facts = self.validate(raw_facts, taxonomy)
        self.maybe_agentic_review(candidate_facts)
        linked_facts, entities, _proposals = self.link(candidate_facts, taxonomy)
        fused_facts, entities, derived_facts, _fusion_artifacts = self.fuse(linked_facts, entities)
        export_entities(self.output_dir / "entities.jsonl", entities)
        export_facts(self.output_dir / "facts.jsonl", fused_facts)
        export_facts(self.output_dir / "derived_facts.jsonl", derived_facts)
        export_facts(self.output_dir / "candidate_facts.jsonl", [fact.to_dict() for fact in candidate_facts])
        metrics = evaluate_outputs(self.output_dir)
        return self.bundle_from_disk(metrics=metrics)


def load_taxonomy_from_outputs(output_dir: str | Path = "outputs") -> TaxonomyIndex:
    config = load_taxonomy_config()
    dimensions = int(config.get("index", {}).get("vector_dimensions", 256))
    return TaxonomyIndex.load(output_dir, dimensions=dimensions)
