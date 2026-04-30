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
FRONTEND_DIR="${FRONTEND_DIR:-frontend}"
WORKBENCH_PORT="${WORKBENCH_PORT:-8080}"
DEMO_SERVER_PID_FILE="${DEMO_SERVER_PID_FILE:-$ROOT_DIR/.turing-kg-demo-server.pid}"
CORPUS_OUTPUT_PATH="${CORPUS_OUTPUT_PATH:-data/runtime/turing_corpus.jsonl}"
CORPUS_PROFILE="${CORPUS_PROFILE:-standard}"
REUSE_OUTPUT_DIR="${REUSE_OUTPUT_DIR:-}"

print_help() {
  cat <<'EOF'
Usage: bash scripts/run_full_stack.sh [options]

Options:
  --out-dir DIR         Output directory name. Default: outputs_<timestamp>
  --venv-dir DIR        Virtualenv directory. Default: .venv-turing-kg
  --corpus-profile NAME Remote corpus profile: standard or large. Default: standard
  --reuse-output DIR    Reuse an existing output directory and skip corpus/pipeline rebuild.
  --no-external         Disable external enrichment and remote refresh.
  --skip-tests          Skip unittest execution.
  --skip-neo4j          Skip optional Neo4j import/browser setup.
  --help                Show this help.

Environment overrides:
  OUT_DIR, VENV_DIR, FRONTEND_OUTPUT_DIR, FRONTEND_DIR, WORKBENCH_PORT, EXTERNAL_ENRICHMENT, RUN_TESTS, RUN_NEO4J, REFRESH_REMOTE, INSTALL_DEPS, CORPUS_OUTPUT_PATH, CORPUS_PROFILE, REUSE_OUTPUT_DIR
  NEO4J_HTTP_PORT, NEO4J_BOLT_PORT, NEO4J_AUTH, NEO4J_USER, NEO4J_PASSWORD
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
    --corpus-profile)
      CORPUS_PROFILE="$2"
      shift 2
      ;;
    --reuse-output)
      REUSE_OUTPUT_DIR="$2"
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

if [[ -n "$REUSE_OUTPUT_DIR" ]]; then
  OUT_DIR="$REUSE_OUTPUT_DIR"
fi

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

for module_name in ("yaml", "requests", "pypdf"):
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

ensure_node_toolchain() {
  if ! command -v node >/dev/null 2>&1; then
    echo "node is required to build the local workbench frontend." >&2
    exit 1
  fi
  if ! command -v npm >/dev/null 2>&1; then
    echo "npm is required to build the local workbench frontend." >&2
    exit 1
  fi
}

frontend_has_runtime_deps() {
  [[ -d "$FRONTEND_DIR/node_modules" ]]
}

ensure_frontend_runtime_deps() {
  if frontend_has_runtime_deps; then
    return
  fi
  if [[ "$INSTALL_DEPS" != "1" ]]; then
    echo "Missing frontend dependencies in $FRONTEND_DIR/node_modules and INSTALL_DEPS=0." >&2
    echo "Run npm --prefix $FRONTEND_DIR install manually or rerun with INSTALL_DEPS=1." >&2
    exit 1
  fi
  echo "Installing frontend dependencies in $FRONTEND_DIR..."
  npm --prefix "$FRONTEND_DIR" install
}

ensure_existing_output_dir() {
  if [[ -d "$OUT_DIR" ]]; then
    return
  fi
  echo "Output directory not found: $OUT_DIR" >&2
  exit 1
}

build_frontend_workbench() {
  echo "Building frontend workbench..."
  npm --prefix "$FRONTEND_DIR" run build
}

detect_compose() {
  if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
    return 0
  fi
  if command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
    return 0
  fi
  return 1
}

docker_daemon_available() {
  if ! command -v docker >/dev/null 2>&1; then
    return 1
  fi
  docker info >/dev/null 2>&1
}

is_wsl() {
  grep -qi microsoft /proc/version 2>/dev/null
}

port_in_use() {
  local port="$1"
  if command -v ss >/dev/null 2>&1; then
    ss -ltn "( sport = :$port )" 2>/dev/null | tail -n +2 | grep -q .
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

stop_previous_demo_server() {
  local pid
  if [[ ! -f "$DEMO_SERVER_PID_FILE" ]]; then
    return
  fi
  pid="$(cat "$DEMO_SERVER_PID_FILE" 2>/dev/null || true)"
  if [[ -n "$pid" ]] && kill -0 "$pid" >/dev/null 2>&1; then
    kill "$pid" >/dev/null 2>&1 || true
    for _ in $(seq 1 25); do
      if ! kill -0 "$pid" >/dev/null 2>&1; then
        break
      fi
      sleep 0.2
    done
  fi
  rm -f "$DEMO_SERVER_PID_FILE"
}

wait_for_demo_server() {
  local health_url="$1"
  DEMO_HEALTH_URL="$health_url" python - <<'PY'
import os
import sys
import time

import requests

url = os.environ["DEMO_HEALTH_URL"]
deadline = time.time() + 20
last_error = None
session = requests.Session()
session.trust_env = False
while time.time() < deadline:
    try:
        response = session.get(url, timeout=1.5)
        if response.ok:
            sys.exit(0)
    except Exception as exc:  # pragma: no cover - shell helper
        last_error = exc
    time.sleep(0.4)
print(f"Timed out waiting for {url}. Last error: {last_error}", file=sys.stderr)
sys.exit(1)
PY
}

start_demo_server() {
  local default_port="$WORKBENCH_PORT"
  local log_path="$OUT_DIR/workbench_server.log"
  local static_root_path

  static_root_path="$(to_host_abs_path "$FRONTEND_DIR/dist")"

  stop_previous_demo_server
  WORKBENCH_PORT="$(first_free_port "$default_port")"
  if [[ "$WORKBENCH_PORT" != "$default_port" ]]; then
    echo "Port $default_port is busy; using workbench port $WORKBENCH_PORT instead."
  fi

  python -m turing_kg.cli serve-demo \
    --output-dir "$OUT_DIR" \
    --host 127.0.0.1 \
    --port "$WORKBENCH_PORT" \
    --static-root "$static_root_path" \
    >"$log_path" 2>&1 &
  DEMO_SERVER_PID=$!
  echo "$DEMO_SERVER_PID" >"$DEMO_SERVER_PID_FILE"

  if ! wait_for_demo_server "http://127.0.0.1:${WORKBENCH_PORT}/health"; then
    echo "Demo workbench failed to start. Server log:" >&2
    cat "$log_path" >&2 || true
    exit 1
  fi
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
ensure_node_toolchain

if [[ "$RUN_TESTS" == "1" ]]; then
  python -m unittest discover -s tests -v
fi

if [[ -n "$REUSE_OUTPUT_DIR" ]]; then
  ensure_existing_output_dir
  echo "Reusing existing KG outputs from $OUT_DIR"
  python -m turing_kg.cli bundle --output-dir "$OUT_DIR"
else
  PIPELINE_INPUT="data/source_docs.jsonl"

  if [[ "$EXTERNAL_ENRICHMENT" == "1" ]]; then
    echo "Refreshing Turing remote corpus..."
    python -m turing_kg.cli refresh-turing-corpus --profile "$CORPUS_PROFILE" --output "$CORPUS_OUTPUT_PATH" --merge-seed
    PIPELINE_INPUT="$CORPUS_OUTPUT_PATH"
  else
    echo "Running in local seed-only mode."
  fi

  RUN_ARGS=(
    -m turing_kg.cli run
    --input "$PIPELINE_INPUT"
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
fi

FRONTEND_OUTPUT_DIR="$(to_host_abs_path "$FRONTEND_OUTPUT_DIR")"
export FRONTEND_OUTPUT_DIR
NEO4J_SKIP_REASON=""
neo4j_http_port="${NEO4J_HTTP_PORT:-7474}"
neo4j_bolt_port="${NEO4J_BOLT_PORT:-7687}"
workbench_http_port="$WORKBENCH_PORT"

if [[ "$RUN_NEO4J" == "1" ]]; then
  if ! detect_compose; then
    NEO4J_SKIP_REASON="Docker Compose is not installed."
  elif ! docker_daemon_available; then
    NEO4J_SKIP_REASON="Cannot connect to the Docker daemon."
  else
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

      actual_http="$(first_free_port "$default_http")"
      actual_bolt="$(first_free_port "$default_bolt")"

      if [[ "$actual_http" != "$default_http" ]]; then
        echo "Port $default_http is busy; using Neo4j HTTP port $actual_http instead."
      fi
      if [[ "$actual_bolt" != "$default_bolt" ]]; then
        echo "Port $default_bolt is busy; using Neo4j Bolt port $actual_bolt instead."
      fi

      export NEO4J_HTTP_PORT="$actual_http"
      export NEO4J_BOLT_PORT="$actual_bolt"
    fi

    bash scripts/neo4j_import.sh "$OUT_DIR/graph.cypher"
    bash scripts/neo4j_smoke_test.sh

    neo4j_http_port="$(mapped_port turing-kg-neo4j 7474/tcp)"
    neo4j_bolt_port="$(mapped_port turing-kg-neo4j 7687/tcp)"
  fi
fi

export FRONTEND_NEO4J_BROWSER_URL="http://localhost:${neo4j_http_port:-${NEO4J_HTTP_PORT:-7474}}"
export FRONTEND_NEO4J_BOLT_URL="bolt://localhost:${neo4j_bolt_port:-${NEO4J_BOLT_PORT:-7687}}"
write_frontend_config "$OUT_DIR/frontend_config.json"
ensure_frontend_runtime_deps
build_frontend_workbench
start_demo_server
workbench_http_port="$WORKBENCH_PORT"

echo
echo "Run finished."
echo "Output dir: $OUT_DIR"
echo "Virtualenv: $VENV_DIR"
echo "Workbench:    http://localhost:${workbench_http_port}"
if [[ -n "$REUSE_OUTPUT_DIR" ]]; then
  echo "KG source:      reused existing output"
elif [[ "$EXTERNAL_ENRICHMENT" == "1" ]]; then
  echo "Corpus profile: ${CORPUS_PROFILE}"
else
  echo "Corpus profile: seed_only"
fi

if [[ -n "$NEO4J_SKIP_REASON" ]]; then
  echo "Neo4j browser: skipped (${NEO4J_SKIP_REASON})"
  echo "The workbench is still available because it reads local JSON snapshots instead of Neo4j."
  if is_wsl; then
    echo "WSL hint: start Docker Desktop on Windows and enable WSL integration for this distro, then open a new shell and rerun."
  fi
elif [[ "$RUN_NEO4J" == "1" ]]; then
  echo "Neo4j Browser: http://localhost:${neo4j_http_port:-${NEO4J_HTTP_PORT:-7474}}"
  echo "Neo4j Bolt:    bolt://localhost:${neo4j_bolt_port:-${NEO4J_BOLT_PORT:-7687}}"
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
  "$OUT_DIR/review_snapshot.json" \
  "$OUT_DIR/graph_snapshot.json" \
  "$OUT_DIR/frontend_config.json" \
  "$OUT_DIR/graph.cypher"
