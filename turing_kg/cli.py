from __future__ import annotations

import argparse
from pathlib import Path

from turing_kg.config import SchemaManager
from turing_kg.corpus import DEFAULT_CORPUS_PROFILE, refresh_turing_corpus
from turing_kg.demo import write_demo_artifacts
from turing_kg.demo_server import serve_demo
from turing_kg.evaluate import evaluate_outputs
from turing_kg.io_utils import load_yaml, read_jsonl, write_jsonl
from turing_kg.models import FactCandidate
from turing_kg.ontology import OntologyBootstrapper
from turing_kg.pipeline import TuringKGPipeline, load_taxonomy_from_outputs, read_source_docs


def add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--schema", default="configs/schema.yml")
    parser.add_argument("--relation-constraints", default="configs/relation_constraints.yml")
    parser.add_argument("--taxonomy-config", default="configs/turing_taxonomy.yml")
    parser.add_argument("--seed", default="data/local_seed_entities.yml")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--refresh-remote", action="store_true")
    parser.add_argument("--agentic-review", action="store_true")
    parser.add_argument("--external-enrichment", action="store_true")
    parser.add_argument("--nil-threshold", type=float, default=0.65)
    parser.add_argument("--review-threshold", type=float, default=0.8)


def pipeline_from_args(args: argparse.Namespace) -> TuringKGPipeline:
    return TuringKGPipeline(
        schema_path=args.schema,
        relation_constraints_path=args.relation_constraints,
        taxonomy_config_path=args.taxonomy_config,
        seed_path=args.seed,
        output_dir=args.output_dir,
        refresh_remote=args.refresh_remote,
        agentic_review=args.agentic_review,
        top_k=args.top_k,
        external_enrichment=args.external_enrichment,
        nil_threshold=args.nil_threshold,
        review_threshold=args.review_threshold,
    )


def cmd_init_configs(args: argparse.Namespace) -> None:
    schema = SchemaManager.from_files(args.schema, args.relation_constraints)
    cq = load_yaml(args.competency_questions)
    seed_topics = cq.get("metadata", {}).get("seed_topics", [])
    bootstrapper = OntologyBootstrapper(schema, competency_path=args.competency_questions)
    questions = bootstrapper.generate_competency_questions(seed_topics)
    candidates = bootstrapper.infer_schema_candidates(questions)
    print({"question_count": len(questions), "schema_candidates": candidates})


def cmd_build_taxonomy(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    _, report = pipeline.build_taxonomy()
    print(report)


def cmd_extract(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    taxonomy = load_taxonomy_from_outputs(args.output_dir)
    docs = read_source_docs(args.input)
    raw_facts, _ = pipeline.extract(docs, taxonomy)
    print(
        {
            "raw_extractions": len(raw_facts),
            "output": str(Path(args.output_dir) / "raw_extractions.jsonl"),
            "mentions": str(Path(args.output_dir) / "mentions.jsonl"),
            "unresolved_mentions": str(Path(args.output_dir) / "unresolved_mentions.jsonl"),
        }
    )


def cmd_validate(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    taxonomy = load_taxonomy_from_outputs(args.output_dir)
    raw_facts = [FactCandidate.from_dict(row) for row in read_jsonl(Path(args.output_dir) / "raw_extractions.jsonl")]
    valid, rejected = pipeline.validate(raw_facts, taxonomy)
    print({"candidate_facts": len(valid), "rejected_facts": len(rejected)})


def cmd_link(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    taxonomy = load_taxonomy_from_outputs(args.output_dir)
    candidate_facts = [FactCandidate.from_dict(row) for row in read_jsonl(Path(args.output_dir) / "candidate_facts.jsonl")]
    linked, entities, proposals = pipeline.link(candidate_facts, taxonomy)
    print({"linked_facts": len(linked), "entities": len(entities), "taxonomy_proposals": len(proposals)})


def cmd_fuse(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    linked = read_jsonl(Path(args.output_dir) / "linked_facts.jsonl")
    entities = read_jsonl(Path(args.output_dir) / "entities.jsonl")
    fused, entities, derived, artifacts = pipeline.fuse(linked, entities)
    write_jsonl(Path(args.output_dir) / "facts.jsonl", fused)
    write_jsonl(Path(args.output_dir) / "derived_facts.jsonl", derived)
    write_jsonl(Path(args.output_dir) / "entities.jsonl", entities)
    print(
        {
            "fused_facts": len(fused),
            "derived_facts": len(derived),
            "sameas_candidates": len(artifacts["sameas_candidates"]),
            "conflicts": len(artifacts["conflicts"]),
        }
    )


def cmd_bundle(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    print(pipeline.bundle_from_disk())


def cmd_evaluate(args: argparse.Namespace) -> None:
    metrics = evaluate_outputs(
        args.output_dir,
        precision_labels=args.precision_labels,
        linking_gold=args.linking_gold,
        mention_gold=args.mention_gold,
        sameas_gold=args.sameas_gold,
        nil_gold=args.nil_gold,
        cq_path=args.cq_path,
    )
    write_demo_artifacts(args.output_dir, metrics=metrics)
    print(metrics)


def cmd_run(args: argparse.Namespace) -> None:
    pipeline = pipeline_from_args(args)
    result = pipeline.run(args.input)
    print(result)


def cmd_refresh_turing_corpus(args: argparse.Namespace) -> None:
    summary = refresh_turing_corpus(
        output_path=args.output,
        config_path=args.config,
        profile=args.profile,
        merge_seed=args.merge_seed,
        seed_path=args.seed_input,
    )
    print(summary)


def cmd_serve_demo(args: argparse.Namespace) -> None:
    serve_demo(
        host=args.host,
        port=args.port,
        output_dir=args.output_dir,
        static_root=args.static_root,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Alan Turing ontology-constrained KG pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init-configs", help="Run ontology bootstrap checks without overwriting reviewed configs")
    add_common_args(init_parser)
    init_parser.add_argument("--competency-questions", default="configs/competency_questions.yml")
    init_parser.set_defaults(func=cmd_init_configs)

    build_parser_ = subparsers.add_parser("build-taxonomy", help="Build TuringTaxonomy+ indexes")
    add_common_args(build_parser_)
    build_parser_.set_defaults(func=cmd_build_taxonomy)

    extract_parser = subparsers.add_parser("extract", help="Run PreRAG constrained extraction")
    add_common_args(extract_parser)
    extract_parser.add_argument("--input", default="data/source_docs.jsonl")
    extract_parser.set_defaults(func=cmd_extract)

    validate_parser = subparsers.add_parser("validate", help="Validate raw extractions against ontology")
    add_common_args(validate_parser)
    validate_parser.set_defaults(func=cmd_validate)

    link_parser = subparsers.add_parser("link", help="Link entities with candidate generation, reranking, and collective context")
    add_common_args(link_parser)
    link_parser.set_defaults(func=cmd_link)

    fuse_parser = subparsers.add_parser("fuse", help="Fuse linked facts and preserve conflicts/provenance")
    add_common_args(fuse_parser)
    fuse_parser.set_defaults(func=cmd_fuse)

    bundle_parser = subparsers.add_parser("bundle", help="Build graph/report/demo artifacts from existing stage outputs")
    add_common_args(bundle_parser)
    bundle_parser.set_defaults(func=cmd_bundle)

    eval_parser = subparsers.add_parser("evaluate", help="Evaluate KG outputs")
    eval_parser.add_argument("--output-dir", default="outputs")
    eval_parser.add_argument("--precision-labels")
    eval_parser.add_argument("--linking-gold")
    eval_parser.add_argument("--mention-gold")
    eval_parser.add_argument("--sameas-gold")
    eval_parser.add_argument("--nil-gold")
    eval_parser.add_argument("--cq-path", default="configs/competency_questions.yml")
    eval_parser.set_defaults(func=cmd_evaluate)

    run_parser = subparsers.add_parser("run", help="Run full KG pipeline")
    add_common_args(run_parser)
    run_parser.add_argument("--input", default="data/source_docs.jsonl")
    run_parser.set_defaults(func=cmd_run)

    refresh_corpus_parser = subparsers.add_parser("refresh-turing-corpus", help="Fetch and cache whitelisted Turing corpus snippets")
    refresh_corpus_parser.add_argument("--output", default="data/runtime/turing_corpus.jsonl")
    refresh_corpus_parser.add_argument("--config")
    refresh_corpus_parser.add_argument("--profile", choices=["standard", "large"], default=DEFAULT_CORPUS_PROFILE)
    refresh_corpus_parser.add_argument("--seed-input", default="data/source_docs.jsonl")
    refresh_corpus_parser.add_argument("--merge-seed", action="store_true")
    refresh_corpus_parser.set_defaults(func=cmd_refresh_turing_corpus)

    serve_parser = subparsers.add_parser("serve-demo", help="Serve the demo workbench and read-only API")
    serve_parser.add_argument("--output-dir", default="outputs")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8080)
    serve_parser.add_argument("--static-root")
    serve_parser.set_defaults(func=cmd_serve_demo)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
