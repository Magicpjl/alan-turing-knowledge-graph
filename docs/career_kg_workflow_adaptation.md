# Career KG Workflow Adaptation

This document transfers the working habits from `career-kg` into the Alan Turing KG repository. The goal is not to copy the career recommender itself. The goal is to reuse the stronger engineering process around it: layered data ownership, explicit stage outputs, reproducible compilation, and numeric quality gates.

## What Gets Reused

From `career-kg`, the main process ideas worth carrying over are:

- keep editable sources separate from runtime artifacts
- make stage outputs explicit instead of hiding everything behind one command
- validate every stage with a repeatable script
- treat demo artifacts as compiled outputs, not hand-written files
- use numeric gates so regressions fail early

## Stage Mapping

| `career-kg` workflow | Alan Turing KG equivalent | Current files |
| --- | --- | --- |
| source authoring | schema, taxonomy seeds, prompts, and normalized corpus inputs | `configs/*.yml`, `data/local_seed_entities.yml`, `data/source_docs.jsonl`, `prompts/*` |
| raw zone | immutable upstream snapshots before normalization | `data/raw/` |
| staging normalization | normalized documents, mentions, unresolved spans, and PreRAG context | `data/staging/` plus `outputs*/mentions.jsonl`, `outputs*/unresolved_mentions.jsonl`, `outputs*/prerag_context.jsonl` |
| canonical/entity layer | candidate facts, linked entities, sameAs review queue, fused facts, derived facts | `outputs*/candidate_facts.jsonl`, `outputs*/linked_facts.jsonl`, `outputs*/entities.jsonl`, `outputs*/sameas_candidates.jsonl`, `outputs*/facts.jsonl`, `outputs*/derived_facts.jsonl` |
| runtime compile | Cypher export, report, demo bundle, frontend config | `outputs*/graph.cypher`, `outputs*/report.md`, `outputs*/demo_bundle.json`, `outputs*/frontend_config.json` |
| benchmark and validation | gold-backed evaluation and guardrail thresholds | `turing_kg/evaluate.py`, `data/gold/*`, `scripts/pipeline_guardrails.py` |

## Recommended Daily Workflow

For normal development, use the explicit stage-by-stage path:

```bash
bash scripts/run_quality_gate.sh --out-dir outputs_quality_gate
```

That script runs:

1. unit tests
2. taxonomy build
3. constrained extraction
4. ontology validation
5. entity linking
6. fusion and derivation
7. runtime bundling
8. threshold checks over `evaluation.json`

If you only want the one-shot path for a quick smoke test, keep using:

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
```

## New Bundle Stage

`career-kg` makes the runtime graph and demo artifacts a first-class compiled layer. The Turing KG repository now mirrors that idea with:

```bash
python3 -m turing_kg.cli bundle --output-dir outputs_stagewise
```

`bundle` is intended for stagewise workflows. It reads the already-produced intermediate files and materializes:

- `graph.cypher`
- `report.md`
- `demo_bundle.json`
- `frontend_config.json`
- `evaluation.json`
- `relation_coverage.json`

This keeps `run` available while making the stagewise path fully closed-loop.

## Data Ownership Rules

- Put immutable external captures in `data/raw/`.
- Put normalized text, section splits, and mention candidates in `data/staging/`.
- Keep durable fact candidates and reviewable graph records in `data/canonical/` when they should outlive a single run.
- Reserve `data/runtime/` for versioned compiled corpora that may feed multiple experiments.
- Treat `outputs*/` as rebuildable run artifacts.

Today the code still reads `data/source_docs.jsonl` and `data/local_seed_entities.yml` directly. The new `data/raw/`, `data/staging/`, `data/canonical/`, and `data/runtime/` directories are the process scaffold for future growth so new sources do not get dumped straight into runtime files.

## Practical Difference From Before

Before this adaptation, the repository had a solid extraction pipeline but a weaker operating model around it. After the adaptation:

- there is an explicit stagewise close-out step
- there is a documented layered data layout
- there is one command for numeric regression checks
- there is a clearer separation between editable inputs and compiled demo/runtime outputs
