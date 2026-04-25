from __future__ import annotations

import argparse
import random
from pathlib import Path
from typing import Any

from turing_kg.io_utils import load_yaml, normalize_name, read_jsonl, write_json


DEFAULT_GOLD_FILES = {
    "precision_labels": "triple_precision_labels.jsonl",
    "linking_gold": "linking_gold.jsonl",
    "mention_gold": "mention_gold.jsonl",
    "sameas_gold": "sameas_gold.jsonl",
    "nil_gold": "nil_gold.jsonl",
}


def triple_precision(facts: list[dict[str, Any]], labels_path: str | Path | None = None, sample_size: int = 20) -> dict[str, Any]:
    if labels_path and Path(labels_path).exists():
        labels = {row.get("claim_id") or row.get("fact_id"): bool(row.get("label")) for row in read_jsonl(labels_path)}
        labeled = [fact for fact in facts if (fact.get("claim_id") or fact.get("fact_id")) in labels]
        if not labeled:
            return {"status": "no_matching_labels", "precision": None, "labeled_count": 0}
        correct = sum(1 for fact in labeled if labels[fact.get("claim_id") or fact.get("fact_id")])
        return {"status": "computed", "precision": round(correct / len(labeled), 4), "labeled_count": len(labeled)}
    sample = facts[:]
    random.Random(7).shuffle(sample)
    return {
        "status": "needs_human_labels",
        "precision": None,
        "sample_size": min(sample_size, len(sample)),
        "sample_claim_ids": [fact.get("claim_id") or fact.get("fact_id") for fact in sample[:sample_size]],
    }


def entity_linking_topk(linked_facts: list[dict[str, Any]], gold_path: str | Path | None = None) -> dict[str, Any]:
    if gold_path and Path(gold_path).exists():
        gold_rows = read_jsonl(gold_path)
        gold = {(row["source_doc"], row["mention"]): row["entity_id"] for row in gold_rows}
        total = 0
        hits = 0
        for fact in linked_facts:
            for side in ("subject_linking", "object_linking"):
                link = fact.get(side, {})
                key = (fact["source_doc"], link.get("mention"))
                if key not in gold:
                    continue
                total += 1
                candidate_ids = [candidate["entity_id"] for candidate in link.get("top_k_candidates", [])]
                if gold[key] in candidate_ids:
                    hits += 1
        return {"status": "computed", "topk_hit_rate": round(hits / total, 4) if total else None, "labeled_mentions": total}
    total = 0
    non_empty = 0
    for fact in linked_facts:
        for side in ("subject_linking", "object_linking"):
            total += 1
            if fact.get(side, {}).get("top_k_candidates"):
                non_empty += 1
    return {"status": "proxy_no_gold", "topk_candidate_coverage": round(non_empty / total, 4) if total else None, "mentions": total}


def mention_detection(mentions: list[dict[str, Any]], gold_path: str | Path | None = None) -> dict[str, Any]:
    if gold_path and Path(gold_path).exists():
        gold_rows = read_jsonl(gold_path)
        gold = {_mention_key(row) for row in gold_rows}
        gold_docs = {row.get("source_doc", "") for row in gold_rows}
        predicted = {_mention_key(row) for row in mentions if row.get("source_doc", "") in gold_docs}
        true_pos = len(gold & predicted)
        precision = true_pos / len(predicted) if predicted else None
        recall = true_pos / len(gold) if gold else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else None
        )
        return {
            "status": "computed",
            "precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "f1": round(f1, 4) if f1 is not None else None,
            "gold_count": len(gold),
            "predicted_count": len(predicted),
            "evaluated_docs": sorted(doc for doc in gold_docs if doc),
        }
    unresolved = sum(1 for mention in mentions if mention.get("resolution_status") != "local")
    return {
        "status": "proxy_no_gold",
        "mention_count": len(mentions),
        "unresolved_mention_count": unresolved,
        "unresolved_rate": round(unresolved / len(mentions), 4) if mentions else None,
    }


def sameas_quality(sameas_candidates: list[dict[str, Any]], gold_path: str | Path | None = None) -> dict[str, Any]:
    if gold_path and Path(gold_path).exists():
        gold_rows = read_jsonl(gold_path)
        gold_positive = {_sameas_key(row) for row in gold_rows if row.get("label")}
        predicted = {_sameas_key(row) for row in sameas_candidates if row.get("status") == "accepted_auto"}
        true_pos = len(gold_positive & predicted)
        precision = true_pos / len(predicted) if predicted else None
        recall = true_pos / len(gold_positive) if gold_positive else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else None
        )
        return {
            "status": "computed",
            "precision": round(precision, 4) if precision is not None else None,
            "recall": round(recall, 4) if recall is not None else None,
            "f1": round(f1, 4) if f1 is not None else None,
            "predicted_auto_accept": len(predicted),
            "gold_positive": len(gold_positive),
        }
    accepted = sum(1 for row in sameas_candidates if row.get("status") == "accepted_auto")
    review = sum(1 for row in sameas_candidates if row.get("status") == "review")
    return {
        "status": "proxy_no_gold",
        "candidate_count": len(sameas_candidates),
        "accepted_auto": accepted,
        "review_count": review,
    }


def nil_linking_quality(linked_facts: list[dict[str, Any]], gold_path: str | Path | None = None) -> dict[str, Any]:
    predicted_rows = []
    for fact in linked_facts:
        for side in ("subject_linking", "object_linking"):
            link = fact.get(side, {})
            predicted_rows.append(
                {
                    "source_doc": fact["source_doc"],
                    "mention": link.get("mention"),
                    "expected_type": link.get("expected_type"),
                    "is_nil": link.get("link_status") == "nil",
                    "nil_cluster_id": link.get("nil_cluster_id"),
                }
            )
    if gold_path and Path(gold_path).exists():
        gold_rows = read_jsonl(gold_path)
        gold = {(_mention_key(row)): row for row in gold_rows}
        predicted = {(_mention_key(row)): row for row in predicted_rows}
        keys = sorted(set(gold))
        true_pos = false_pos = false_neg = 0
        cluster_matches = 0
        cluster_total = 0
        for key in keys:
            gold_is_nil = bool(gold.get(key, {}).get("is_nil"))
            pred_is_nil = bool(predicted.get(key, {}).get("is_nil"))
            if pred_is_nil and gold_is_nil:
                true_pos += 1
            elif pred_is_nil and not gold_is_nil:
                false_pos += 1
            elif gold_is_nil and not pred_is_nil:
                false_neg += 1
            if gold_is_nil and pred_is_nil and gold.get(key, {}).get("nil_cluster_id"):
                cluster_total += 1
                if gold[key].get("nil_cluster_id") == predicted.get(key, {}).get("nil_cluster_id"):
                    cluster_matches += 1
        precision = true_pos / (true_pos + false_pos) if true_pos + false_pos else None
        recall = true_pos / (true_pos + false_neg) if true_pos + false_neg else None
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision is not None and recall is not None and precision + recall
            else None
        )
        return {
            "status": "computed",
            "nil_precision": round(precision, 4) if precision is not None else None,
            "nil_recall": round(recall, 4) if recall is not None else None,
            "nil_f1": round(f1, 4) if f1 is not None else None,
            "nil_cluster_match_rate": round(cluster_matches / cluster_total, 4) if cluster_total else None,
        }
    nil_rows = [row for row in predicted_rows if row.get("is_nil")]
    clusters = {row.get("nil_cluster_id") for row in nil_rows if row.get("nil_cluster_id")}
    return {
        "status": "proxy_no_gold",
        "nil_mentions": len(nil_rows),
        "nil_cluster_count": len(clusters),
    }


def graph_compactness(candidate_facts: list[dict[str, Any]], fused_facts: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_count = len(candidate_facts)
    fused_count = len(fused_facts)
    dedup_ratio = 1.0 - (fused_count / candidate_count) if candidate_count else 0.0
    return {"candidate_facts": candidate_count, "fused_facts": fused_count, "dedup_ratio": round(dedup_ratio, 4)}


def information_retention(candidate_facts: list[dict[str, Any]], fused_facts: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_ids = {fact.get("fact_id") for fact in candidate_facts}
    retained_ids = set()
    for fact in fused_facts:
        retained_ids.update(fact.get("candidate_fact_ids", []))
    retained = len(candidate_ids & retained_ids)
    return {
        "candidate_fact_count": len(candidate_ids),
        "retained_candidate_fact_count": retained,
        "retention_rate": round(retained / len(candidate_ids), 4) if candidate_ids else None,
    }


def link_status_distribution(linked_facts: list[dict[str, Any]]) -> dict[str, Any]:
    totals = {"linked": 0, "review": 0, "nil": 0}
    by_type: dict[str, dict[str, int]] = {}
    for fact in linked_facts:
        for side in ("subject_linking", "object_linking"):
            link = fact.get(side, {})
            status = link.get("link_status", "review")
            expected_type = link.get("expected_type", "unknown")
            if status not in totals:
                totals[status] = 0
            totals[status] += 1
            bucket = by_type.setdefault(expected_type, {"linked": 0, "review": 0, "nil": 0})
            if status not in bucket:
                bucket[status] = 0
            bucket[status] += 1
    return {"status_counts": totals, "by_type": by_type}


def unresolved_mentions_by_type(mentions: list[dict[str, Any]]) -> dict[str, Any]:
    unresolved = [mention for mention in mentions if mention.get("resolution_status") != "local"]
    by_type: dict[str, int] = {}
    for mention in unresolved:
        expected_type = mention.get("expected_type", "unknown")
        by_type[expected_type] = by_type.get(expected_type, 0) + 1
    return {
        "unresolved_mention_count": len(unresolved),
        "by_type": by_type,
    }


def relation_coverage(
    fused_facts: list[dict[str, Any]],
    derived_facts: list[dict[str, Any]],
    cq_path: str | Path = "configs/competency_questions.yml",
) -> dict[str, Any]:
    cq = load_yaml(cq_path)
    questions = cq.get("questions", [])
    relation_sets = _available_relation_sets(fused_facts, derived_facts)
    before_rows = _coverage_rows(questions, relation_sets["available_before_derivation"])
    after_rows = _coverage_rows(questions, relation_sets["available_after_derivation"])
    rows = []
    for before, after in zip(before_rows, after_rows):
        rows.append(
            {
                "id": before["id"],
                "coverage_ratio_before_derivation": before["coverage_ratio"],
                "covered_before_derivation": before["covered_relations"],
                "missing_before_derivation": before["missing_relations"],
                "fully_covered_before_derivation": before["fully_covered"],
                "coverage_ratio_after_derivation": after["coverage_ratio"],
                "covered_after_derivation": after["covered_relations"],
                "missing_after_derivation": after["missing_relations"],
                "fully_covered_after_derivation": after["fully_covered"],
            }
        )
    answerable_before = sum(1 for row in before_rows if row["answerable_proxy"])
    answerable_after = sum(1 for row in after_rows if row["answerable_proxy"])
    return {
        "explicit_relations": sorted(relation_sets["explicit_relations"]),
        "derived_relations": sorted(relation_sets["derived_relations"]),
        "inferred_relations": sorted(relation_sets["inferred_relations"]),
        "available_before_derivation": sorted(relation_sets["available_before_derivation"]),
        "available_after_derivation": sorted(relation_sets["available_after_derivation"]),
        "answerable_before_derivation": answerable_before,
        "answerable_after_derivation": answerable_after,
        "fully_covered_before_derivation": answerable_before,
        "fully_covered_after_derivation": answerable_after,
        "question_count": len(rows),
        "details": rows,
    }


def kg_only_question_answering(
    fused_facts: list[dict[str, Any]],
    derived_facts: list[dict[str, Any]] | None = None,
    cq_path: str | Path = "configs/competency_questions.yml",
) -> dict[str, Any]:
    cq = load_yaml(cq_path)
    questions = cq.get("questions", [])
    relation_sets = _available_relation_sets(fused_facts, derived_facts or [])
    rows = _coverage_rows(questions, relation_sets["available_after_derivation"])
    answerable = sum(1 for row in rows if row["answerable_proxy"])
    return {
        "question_count": len(rows),
        "answerable_proxy_count": answerable,
        "answerable_proxy_rate": round(answerable / len(rows), 4) if rows else None,
        "details": rows,
    }


def _resolve_gold_path(path: str | Path | None, key: str) -> str | Path | None:
    if path:
        return path
    candidate = Path("data/gold") / DEFAULT_GOLD_FILES[key]
    return candidate if candidate.exists() else None


def _available_relation_sets(
    fused_facts: list[dict[str, Any]],
    derived_facts: list[dict[str, Any]],
) -> dict[str, set[str]]:
    explicit_relations = {fact["relation"] for fact in fused_facts}
    derived_relations = {fact["relation"] for fact in derived_facts}
    inferred_relations: set[str] = set()
    if any(any(q.get("name") in {"point_in_time", "start_time", "end_time"} for q in fact.get("qualifiers", [])) for fact in fused_facts):
        inferred_relations.add("has_time")
    if any(fact.get("provenance") for fact in fused_facts):
        inferred_relations.update({"source_of", "mentions"})
    available_before_derivation = explicit_relations | inferred_relations
    available_after_derivation = available_before_derivation | derived_relations
    return {
        "explicit_relations": explicit_relations,
        "derived_relations": derived_relations,
        "inferred_relations": inferred_relations,
        "available_before_derivation": available_before_derivation,
        "available_after_derivation": available_after_derivation,
    }


def _coverage_rows(questions: list[dict[str, Any]], available_relations: set[str]) -> list[dict[str, Any]]:
    rows = []
    for question in questions:
        required = set(question.get("implied_relations", []))
        covered = sorted(required & available_relations)
        missing = sorted(required - available_relations)
        coverage_ratio = round(len(covered) / len(required), 4) if required else 1.0
        fully_covered = not missing
        rows.append(
            {
                "id": question["id"],
                "answerable_proxy": fully_covered,
                "fully_covered": fully_covered,
                "coverage_ratio": coverage_ratio,
                "covered_relations": covered,
                "missing_relations": missing,
            }
        )
    return rows


def _mention_key(row: dict[str, Any]) -> tuple[str, str, str, int | None, int | None]:
    return (
        row.get("source_doc", ""),
        normalize_name(row.get("mention") or row.get("text", "")),
        row.get("expected_type", ""),
        int(row["start"]) if row.get("start") is not None else None,
        int(row["end"]) if row.get("end") is not None else None,
    )


def _sameas_key(row: dict[str, Any]) -> tuple[str, str]:
    left = row.get("left_entity_id")
    right = row.get("right_entity_id")
    return tuple(sorted((left, right)))


def evaluate_outputs(
    output_dir: str | Path = "outputs",
    *,
    precision_labels: str | Path | None = None,
    linking_gold: str | Path | None = None,
    mention_gold: str | Path | None = None,
    sameas_gold: str | Path | None = None,
    nil_gold: str | Path | None = None,
    cq_path: str | Path = "configs/competency_questions.yml",
) -> dict[str, Any]:
    output = Path(output_dir)
    precision_labels = _resolve_gold_path(precision_labels, "precision_labels")
    linking_gold = _resolve_gold_path(linking_gold, "linking_gold")
    mention_gold = _resolve_gold_path(mention_gold, "mention_gold")
    sameas_gold = _resolve_gold_path(sameas_gold, "sameas_gold")
    nil_gold = _resolve_gold_path(nil_gold, "nil_gold")
    mentions = read_jsonl(output / "mentions.jsonl")
    candidate_facts = read_jsonl(output / "candidate_facts.jsonl")
    linked_facts = read_jsonl(output / "linked_facts.jsonl")
    fused_facts = read_jsonl(output / "facts.jsonl")
    derived_facts = read_jsonl(output / "derived_facts.jsonl")
    sameas_candidates = read_jsonl(output / "sameas_candidates.jsonl")
    metrics = {
        "triple_precision": triple_precision(fused_facts, precision_labels),
        "mention_detection": mention_detection(mentions, mention_gold),
        "unresolved_mentions_by_type": unresolved_mentions_by_type(mentions),
        "entity_linking_topk": entity_linking_topk(linked_facts, linking_gold),
        "link_status_distribution": link_status_distribution(linked_facts),
        "sameas_quality": sameas_quality(sameas_candidates, sameas_gold),
        "nil_linking_quality": nil_linking_quality(linked_facts, nil_gold),
        "graph_compactness": graph_compactness(candidate_facts, fused_facts),
        "information_retention": information_retention(candidate_facts, fused_facts),
        "relation_coverage": relation_coverage(fused_facts, derived_facts, cq_path),
        "kg_only_question_answering": kg_only_question_answering(fused_facts, derived_facts, cq_path),
    }
    write_json(output / "evaluation.json", metrics)
    write_json(output / "relation_coverage.json", metrics["relation_coverage"])
    return metrics


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Evaluate Alan Turing KG outputs.")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--precision-labels")
    parser.add_argument("--linking-gold")
    parser.add_argument("--mention-gold")
    parser.add_argument("--sameas-gold")
    parser.add_argument("--nil-gold")
    parser.add_argument("--cq-path", default="configs/competency_questions.yml")
    args = parser.parse_args(argv)
    metrics = evaluate_outputs(
        args.output_dir,
        precision_labels=args.precision_labels,
        linking_gold=args.linking_gold,
        mention_gold=args.mention_gold,
        sameas_gold=args.sameas_gold,
        nil_gold=args.nil_gold,
        cq_path=args.cq_path,
    )
    print(metrics)


if __name__ == "__main__":
    main()
