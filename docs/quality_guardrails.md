# Quality Guardrails

This repository now follows a `career-kg` style quality gate: run the full stagewise pipeline, then fail fast if core artifacts or evaluation metrics regress.

## Command

```bash
bash scripts/run_quality_gate.sh --out-dir outputs_quality_gate
```

## What The Script Does

The script runs:

1. `python3 -m unittest discover -s tests -v`
2. `python3 -m turing_kg.cli build-taxonomy`
3. `python3 -m turing_kg.cli extract`
4. `python3 -m turing_kg.cli validate`
5. `python3 -m turing_kg.cli link`
6. `python3 -m turing_kg.cli fuse`
7. `python3 -m turing_kg.cli bundle`
8. `python3 scripts/pipeline_guardrails.py`

## Required Artifacts

The guardrail script checks for these compiled outputs:

- `taxonomy_report.json`
- `raw_extractions.jsonl`
- `mentions.jsonl`
- `unresolved_mentions.jsonl`
- `candidate_facts.jsonl`
- `linked_facts.jsonl`
- `entities.jsonl`
- `facts.jsonl`
- `derived_facts.jsonl`
- `sameas_candidates.jsonl`
- `conflicts.jsonl`
- `evaluation.json`
- `relation_coverage.json`
- `demo_bundle.json`
- `frontend_config.json`
- `report.md`
- `graph.cypher`

## Thresholds

Current numeric thresholds in `scripts/pipeline_guardrails.py`:

| Metric | Threshold |
| --- | ---: |
| `triple_precision.precision` | `>= 0.90` |
| `mention_detection.f1` | `>= 0.65` |
| `entity_linking_topk.topk_hit_rate` | `>= 0.95` |
| `sameas_quality.f1` | `>= 0.95` |
| `nil_linking_quality.nil_f1` | `>= 0.95` |
| `information_retention.retention_rate` | `>= 0.95` |
| `relation_coverage.after_derivation_ratio` | `= 1.00` |

## Baseline Used For The Thresholds

The thresholds were set against the repository baseline measured on April 25, 2026 with `data/source_docs.jsonl`:

| Metric | Baseline |
| --- | ---: |
| `triple_precision.precision` | `1.0000` |
| `mention_detection.f1` | `0.7059` |
| `entity_linking_topk.topk_hit_rate` | `1.0000` |
| `sameas_quality.f1` | `1.0000` |
| `nil_linking_quality.nil_f1` | `1.0000` |
| `information_retention.retention_rate` | `1.0000` |
| `relation_coverage.after_derivation_ratio` | `1.0000` |

`mention_detection.f1` is intentionally given more slack than the others because the pipeline keeps unresolved mentions on purpose for reviewability.
