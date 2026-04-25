# Repository Guidelines

## Project Structure & Module Organization
`turing_kg/` contains the Python package and the end-to-end pipeline. Core stages are split into focused subpackages: `taxonomy/`, `extraction/`, `validation/`, `entity_linking/`, `fusion/`, and `agents/`. The CLI entry point lives in `turing_kg/cli.py`. Keep schema and runtime settings in `configs/`, source documents and local seed entities in `data/`, and prompt templates in `prompts/`. Treat `outputs/` and `outputs_agentic/` as generated artifacts; regenerate them instead of hand-editing. Neo4j helpers live in `scripts/`, with viewer assets under `visualization/neovis/`.

## Build, Test, and Development Commands
`python3 -m pip install -e .` installs the package in editable mode and exposes the `turing-kg` command.

`python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs` runs the full pipeline and refreshes JSONL, report, and Cypher outputs.

`python3 -m turing_kg.cli evaluate --output-dir outputs` recomputes metrics for an existing run.

`bash scripts/neo4j_import.sh outputs/graph.cypher` imports the graph into Neo4j, and `bash scripts/neo4j_smoke_test.sh` verifies the imported graph.

`docker compose -f docker-compose.neo4j.yml --profile visualization up -d neovis` starts the Neovis viewer for local inspection.

## Coding Style & Naming Conventions
Target Python 3.10+ and match the existing style: four-space indentation, type hints, `from __future__ import annotations`, and `dataclass` models where they simplify structured data. Use `snake_case` for modules, functions, variables, and CLI flags; use `PascalCase` for classes. Prefer configuration-driven changes in `configs/*.yml` over hard-coded schema or taxonomy values. No formatter or linter is configured, so keep imports grouped `stdlib` / third-party / local and preserve the file’s existing style.

## Testing Guidelines
Automated checks live in `tests/`. Run `python3 -m unittest discover -s tests -v` before submitting changes. Validate pipeline behavior by running the affected CLI stage or the full `run` command, then inspect regenerated artifacts in `outputs/`. For evaluation changes, rerun `python3 -m turing_kg.cli evaluate --output-dir outputs`. For Neo4j or visualization work, include `bash scripts/neo4j_smoke_test.sh` in your check. Place new tests in `tests/test_<module>.py`.

## Commit & Pull Request Guidelines
Recent commits use short imperative subjects and sometimes a scope prefix, for example `Build(deps): bump uvicorn ...`. Follow the same pattern: concise subject line first, optional scope when it clarifies impact. Pull requests should describe pipeline behavior changes, list modified config or data files, and note whether generated outputs or docs were refreshed. Include screenshots only for changes under `visualization/`. Never commit real credentials; use `configs/neo4j.env.example` and `TURING_KG_*` environment variables for local overrides.
