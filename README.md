# Alan Turing Knowledge Graph

This repository contains a modular Alan Turing thematic knowledge graph pipeline:

1. ontology/schema and competency questions
2. taxonomy construction with alias and vector indexes
3. PreRAG-guided constrained extraction
4. ontology validation and lightweight grounding
5. entity linking and collective disambiguation
6. provenance-preserving fusion
7. derived fact materialization for `has_time`, `has_role`, `influenced_by`, and `same_as`
8. optional agentic review for difficult low-confidence cases
9. evaluation, graph export, and defense dashboard generation

The default pipeline is deterministic and reproducible. LLM calls are optional: set the relevant environment variables or plug in a client in `turing_kg/llm.py`. Without an LLM, the system still enforces schema, taxonomy, provenance, confidence, and candidate retention.

## Quick Start

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
```

Useful outputs:

- `outputs/entities.jsonl`
- `outputs/facts.jsonl`
- `outputs/derived_facts.jsonl`
- `outputs/candidate_facts.jsonl`
- `outputs/evaluation.json`
- `outputs/relation_coverage.json`
- `outputs/demo_bundle.json`
- `outputs/frontend_config.json`
- `outputs/graph.cypher`
- `outputs/report.md`

The optional agentic review path is off by default:

```bash
python3 -m turing_kg.cli run --agentic-review
```

## Defense Dashboard

The recommended defense/demo path is the one-shot script:

```bash
bash scripts/run_full_stack.sh
```

The script will:

- create or reuse `.venv-turing-kg`
- reuse installed Python dependencies when present, and only install `requirements.txt` when needed
- run tests
- generate KG outputs
- write `demo_bundle.json` and `frontend_config.json`
- import `graph.cypher` into Neo4j
- start the dashboard container
- print the actual Neo4j and dashboard URLs after automatic port conflict avoidance

The dashboard is served from:

```text
http://localhost:8080
```

If `8080` is busy, the script prints the replacement port. The page still renders metrics, CQ coverage, fact samples, and error analysis even when Neo4j is not reachable; the graph area will just show a connection error.

If you already have a prepared virtualenv or need to run offline, the script can reuse it directly. Set `INSTALL_DEPS=0` to skip dependency installation and point `VENV_DIR` at an environment that already contains `PyYAML` and `requests`.

## Neo4j and Visualization

Generate the KG outputs and import the Cypher export into Neo4j:

```bash
python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs
bash scripts/neo4j_import.sh outputs/graph.cypher
```

Open Neo4j Browser:

```text
http://localhost:7474
```

Run the dashboard container:

```bash
docker compose -f docker-compose.neo4j.yml --profile visualization up -d neovis
```

Open:

```text
http://localhost:8080
```

The dashboard reads:

- `outputs/demo_bundle.json`
- `outputs/frontend_config.json`

The default Neo4j credentials are in `configs/neo4j.env.example` and can be overridden with environment variables.
