from __future__ import annotations

import argparse
import json
from pathlib import Path


REQUIRED_FILES = (
    "taxonomy_report.json",
    "raw_extractions.jsonl",
    "mentions.jsonl",
    "unresolved_mentions.jsonl",
    "candidate_facts.jsonl",
    "linked_facts.jsonl",
    "entities.jsonl",
    "facts.jsonl",
    "derived_facts.jsonl",
    "sameas_candidates.jsonl",
    "conflicts.jsonl",
    "evaluation.json",
    "relation_coverage.json",
    "demo_bundle.json",
    "frontend_config.json",
    "report.md",
    "graph.cypher",
)

NON_EMPTY_ARTIFACTS = (
    "raw_extractions.jsonl",
    "mentions.jsonl",
    "candidate_facts.jsonl",
    "linked_facts.jsonl",
    "entities.jsonl",
    "facts.jsonl",
    "evaluation.json",
    "demo_bundle.json",
    "report.md",
    "graph.cypher",
)

THRESHOLDS = (
    ("triple_precision.precision", 0.90),
    ("mention_detection.f1", 0.65),
    ("entity_linking_topk.topk_hit_rate", 0.95),
    ("sameas_quality.f1", 0.95),
    ("nil_linking_quality.nil_f1", 0.95),
    ("information_retention.retention_rate", 0.95),
)


def read_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def jsonl_count(path: Path) -> int:
    with path.open("r", encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def nested_get(payload: dict, path: str) -> object:
    current: object = payload
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def relation_coverage_ratio(metrics: dict) -> float | None:
    coverage = metrics.get("relation_coverage", {})
    question_count = int(coverage.get("question_count", 0) or 0)
    answerable_after = int(coverage.get("answerable_after_derivation", 0) or 0)
    if question_count <= 0:
        return None
    return answerable_after / question_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate Turing KG stage outputs and regression thresholds.")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--allow-proxy-metrics", action="store_true")
    args = parser.parse_args(argv)

    output_dir = Path(args.output_dir)
    failures: list[str] = []
    passes: list[str] = []

    for relative_path in REQUIRED_FILES:
        artifact = output_dir / relative_path
        if not artifact.exists():
            failures.append(f"missing artifact: {relative_path}")

    for relative_path in NON_EMPTY_ARTIFACTS:
        artifact = output_dir / relative_path
        if not artifact.exists():
            continue
        if artifact.suffix == ".jsonl":
            if jsonl_count(artifact) == 0:
                failures.append(f"empty artifact: {relative_path}")
        elif artifact.stat().st_size == 0:
            failures.append(f"empty artifact: {relative_path}")

    evaluation_path = output_dir / "evaluation.json"
    if not evaluation_path.exists():
        failures.append("missing artifact: evaluation.json")
    else:
        metrics = read_json(evaluation_path)
        for metric_path, minimum in THRESHOLDS:
            root_metric = metric_path.split(".", 1)[0]
            metric_block = metrics.get(root_metric, {})
            status = metric_block.get("status")
            value = nested_get(metrics, metric_path)
            if status and status != "computed" and not args.allow_proxy_metrics:
                failures.append(f"{metric_path} status is {status}, expected computed")
                continue
            if value is None:
                failures.append(f"{metric_path} is missing")
                continue
            numeric_value = float(value)
            if numeric_value < minimum:
                failures.append(f"{metric_path}={numeric_value:.4f} < {minimum:.4f}")
            else:
                passes.append(f"{metric_path}={numeric_value:.4f} >= {minimum:.4f}")

        coverage_ratio = relation_coverage_ratio(metrics)
        if coverage_ratio is None:
            failures.append("relation_coverage.after_derivation_ratio is missing")
        elif coverage_ratio < 1.0:
            failures.append(f"relation_coverage.after_derivation_ratio={coverage_ratio:.4f} < 1.0000")
        else:
            passes.append(f"relation_coverage.after_derivation_ratio={coverage_ratio:.4f} >= 1.0000")

    for line in passes:
        print(f"PASS {line}")
    for line in failures:
        print(f"FAIL {line}")

    if failures:
        print(f"Guardrails failed for {output_dir}")
        return 1

    print(f"Guardrails passed for {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
