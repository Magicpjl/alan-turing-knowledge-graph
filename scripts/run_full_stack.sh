#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VENV_DIR="${VENV_DIR:-.venv-turing-kg}"
OUT_DIR="${OUT_DIR:-outputs_$(date +%Y%m%d_%H%M%S)}"
FRONTEND_OUTPUT_DIR="${FRONTEND_OUTPUT_DIR:-}"
EXTERNAL_ENRICHMENT="${EXTERNAL_ENRICHMENT:-1}"
RUN_TESTS="${RUN_TESTS:-1}"
RUN_NEO4J="${RUN_NEO4J:-1}"
REFRESH_REMOTE="${REFRESH_REMOTE:-1}"
INSTALL_DEPS="${INSTALL_DEPS:-1}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.neo4j.yml}"

print_help() {
  cat <<'EOF'
Usage: bash scripts/run_full_stack.sh [options]

Options:
  --out-dir DIR         Output directory name. Default: outputs_<timestamp>
  --venv-dir DIR        Virtualenv directory. Default: .venv-turing-kg
  --no-external         Disable external enrichment and remote refresh.
  --skip-tests          Skip unittest execution.
  --skip-neo4j          Skip Neo4j import and dashboard startup.
  --help                Show this help.

Environment overrides:
  OUT_DIR, VENV_DIR, FRONTEND_OUTPUT_DIR, EXTERNAL_ENRICHMENT, RUN_TESTS, RUN_NEO4J, REFRESH_REMOTE, INSTALL_DEPS
  NEO4J_HTTP_PORT, NEO4J_BOLT_PORT, NEOVIS_PORT, NEO4J_AUTH, NEO4J_USER, NEO4J_PASSWORD
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      OUT_DIR="$2"
      shift 2
      ;;
    --venv-dir)
      VENV_DIR="$2"
      shift 2
      ;;
    --no-external)
      EXTERNAL_ENRICHMENT=0
      REFRESH_REMOTE=0
      shift
      ;;
    --skip-tests)
      RUN_TESTS=0
      shift
      ;;
    --skip-neo4j)
      RUN_NEO4J=0
      shift
      ;;
    --help)
      print_help
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      print_help >&2
      exit 1
      ;;
  esac
done

if [[ -z "$FRONTEND_OUTPUT_DIR" ]]; then
  FRONTEND_OUTPUT_DIR="$OUT_DIR"
fi

to_host_abs_path() {
  local path="$1"
  case "$path" in
    /*)
      printf '%s\n' "$path"
      ;;
    ./*)
      printf '%s\n' "$ROOT_DIR/${path#./}"
      ;;
    *)
      printf '%s\n' "$ROOT_DIR/$path"
      ;;
  esac
}

ensure_python() {
  if ! command -v python3 >/dev/null 2>&1; then
    echo "python3 is required." >&2
    exit 1
  fi
}

python_has_runtime_deps() {
  python - <<'PY' >/dev/null 2>&1
import importlib
import sys

for module_name in ("yaml", "requests"):
    try:
        importlib.import_module(module_name)
    except Exception:
        sys.exit(1)
sys.exit(0)
PY
}

ensure_runtime_deps() {
  if python_has_runtime_deps; then
    return
  fi
  if [[ "$INSTALL_DEPS" != "1" ]]; then
    echo "Missing Python runtime dependencies in $VENV_DIR and INSTALL_DEPS=0." >&2
    echo "Install requirements manually or rerun with INSTALL_DEPS=1." >&2
    exit 1
  fi
  echo "Installing Python runtime dependencies from requirements.txt..."
  if ! python -m pip install -r requirements.txt; then
    echo "Failed to install Python runtime dependencies." >&2
    echo "If you are offline, preinstall requirements into $VENV_DIR and rerun." >&2
    exit 1
  fi
}

ensure_compose() {
  if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
  else
    echo "Docker Compose is required for Neo4j/Neovis." >&2
    exit 1
  fi
}

port_in_use() {
  local port="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -ltn "( sport = :$port )" | tail -n +2 | grep -q .
    return
  fi
  if command -v lsof >/dev/null 2>&1; then
    lsof -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
    return
  fi
  return 1
}

first_free_port() {
  local port="$1"
  while port_in_use "$port"; do
    port=$((port + 1))
  done
  echo "$port"
}

compose_service_running() {
  local service="$1"
  local container_id
  container_id="$("${COMPOSE[@]}" -f "$COMPOSE_FILE" ps -q "$service" 2>/dev/null || true)"
  if [[ -z "$container_id" ]]; then
    return 1
  fi
  [[ "$(docker inspect -f '{{.State.Running}}' "$container_id" 2>/dev/null || true)" == "true" ]]
}

mapped_port() {
  local container="$1"
  local port_spec="$2"
  docker port "$container" "$port_spec" 2>/dev/null | head -n 1 | awk -F: '{print $NF}'
}

write_frontend_config() {
  local config_path="$1"
  FRONTEND_CONFIG_PATH="$config_path" python - <<'PY'
import json
import os
from pathlib import Path

path = Path(os.environ["FRONTEND_CONFIG_PATH"])
neo4j_browser_url = os.environ.get("FRONTEND_NEO4J_BROWSER_URL", "http://localhost:7474")
neo4j_bolt_url = os.environ.get("FRONTEND_NEO4J_BOLT_URL", "bolt://localhost:7687")
output_dir_label = path.parent.name or os.environ.get("FRONTEND_OUTPUT_DIR", "outputs")

config = {
    "output_dir_label": output_dir_label,
    "generated_by": "scripts/run_full_stack.sh",
    "neo4j": {
        "browser_url": neo4j_browser_url,
        "bolt_url": neo4j_bolt_url,
        "user": os.environ.get("NEO4J_USER", "neo4j"),
        "password": os.environ.get("NEO4J_PASSWORD", "turing-kg-pass"),
    },
}

path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY
}

ensure_python

if [[ ! -d "$VENV_DIR" ]]; then
  python3 -m venv "$VENV_DIR"
fi

# shellcheck disable=SC1090
. "$VENV_DIR/bin/activate"

ensure_runtime_deps

if [[ "$RUN_TESTS" == "1" ]]; then
  python -m unittest discover -s tests -v
fi

RUN_ARGS=(
  -m turing_kg.cli run
  --input data/source_docs.jsonl
  --output-dir "$OUT_DIR"
)

if [[ "$EXTERNAL_ENRICHMENT" == "1" ]]; then
  RUN_ARGS+=(--external-enrichment)
fi
if [[ "$REFRESH_REMOTE" == "1" ]]; then
  RUN_ARGS+=(--refresh-remote)
fi

python "${RUN_ARGS[@]}"
python -m turing_kg.cli evaluate --output-dir "$OUT_DIR"

FRONTEND_OUTPUT_DIR="$(to_host_abs_path "$FRONTEND_OUTPUT_DIR")"
export FRONTEND_OUTPUT_DIR

if [[ "$RUN_NEO4J" == "1" ]]; then
  ensure_compose

  if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    . ./.env
    set +a
  else
    set -a
    # shellcheck disable=SC1091
    . ./configs/neo4j.env.example
    set +a
  fi

  auth_value="${NEO4J_AUTH:-neo4j/turing-kg-pass}"
  export NEO4J_USER="${NEO4J_USER:-${auth_value%%/*}}"
  export NEO4J_PASSWORD="${NEO4J_PASSWORD:-${auth_value#*/}}"

  if ! compose_service_running neo4j; then
    default_http="${NEO4J_HTTP_PORT:-7474}"
    default_bolt="${NEO4J_BOLT_PORT:-7687}"
    default_neovis="${NEOVIS_PORT:-8080}"

    actual_http="$(first_free_port "$default_http")"
    actual_bolt="$(first_free_port "$default_bolt")"
    actual_neovis="$(first_free_port "$default_neovis")"

    if [[ "$actual_http" != "$default_http" ]]; then
      echo "Port $default_http is busy; using Neo4j HTTP port $actual_http instead."
    fi
    if [[ "$actual_bolt" != "$default_bolt" ]]; then
      echo "Port $default_bolt is busy; using Neo4j Bolt port $actual_bolt instead."
    fi
    if [[ "$actual_neovis" != "$default_neovis" ]]; then
      echo "Port $default_neovis is busy; using Neovis port $actual_neovis instead."
    fi

    export NEO4J_HTTP_PORT="$actual_http"
    export NEO4J_BOLT_PORT="$actual_bolt"
    export NEOVIS_PORT="$actual_neovis"
  fi

  bash scripts/neo4j_import.sh "$OUT_DIR/graph.cypher"
  "${COMPOSE[@]}" -f "$COMPOSE_FILE" --profile visualization up -d neovis
  bash scripts/neo4j_smoke_test.sh

  neo4j_http_port="$(mapped_port turing-kg-neo4j 7474/tcp)"
  neo4j_bolt_port="$(mapped_port turing-kg-neo4j 7687/tcp)"
  neovis_http_port="$(mapped_port turing-kg-neovis 80/tcp)"
else
  neo4j_http_port="${NEO4J_HTTP_PORT:-7474}"
  neo4j_bolt_port="${NEO4J_BOLT_PORT:-7687}"
  neovis_http_port="${NEOVIS_PORT:-8080}"
fi

export FRONTEND_NEO4J_BROWSER_URL="http://localhost:${neo4j_http_port:-${NEO4J_HTTP_PORT:-7474}}"
export FRONTEND_NEO4J_BOLT_URL="bolt://localhost:${neo4j_bolt_port:-${NEO4J_BOLT_PORT:-7687}}"
write_frontend_config "$OUT_DIR/frontend_config.json"

echo
echo "Run finished."
echo "Output dir: $OUT_DIR"
echo "Virtualenv: $VENV_DIR"

if [[ "$RUN_NEO4J" == "1" ]]; then
  echo "Neo4j Browser: http://localhost:${neo4j_http_port:-${NEO4J_HTTP_PORT:-7474}}"
  echo "Neo4j Bolt:    bolt://localhost:${neo4j_bolt_port:-${NEO4J_BOLT_PORT:-7687}}"
  echo "Neovis:        http://localhost:${neovis_http_port:-${NEOVIS_PORT:-8080}}"
  echo "Neo4j user:    ${NEO4J_USER}"
  echo "Neo4j pass:    ${NEO4J_PASSWORD}"
fi

echo
echo "Key files:"
ls -1 \
  "$OUT_DIR/mentions.jsonl" \
  "$OUT_DIR/unresolved_mentions.jsonl" \
  "$OUT_DIR/linked_facts.jsonl" \
  "$OUT_DIR/entities.jsonl" \
  "$OUT_DIR/taxonomy_proposals.jsonl" \
  "$OUT_DIR/facts.jsonl" \
  "$OUT_DIR/derived_facts.jsonl" \
  "$OUT_DIR/report.md" \
  "$OUT_DIR/evaluation.json" \
  "$OUT_DIR/demo_bundle.json" \
  "$OUT_DIR/frontend_config.json" \
  "$OUT_DIR/graph.cypher"
