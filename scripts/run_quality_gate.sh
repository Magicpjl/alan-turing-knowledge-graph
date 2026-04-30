#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

OUT_DIR="${OUT_DIR:-outputs_quality_gate}"
INPUT_PATH="${INPUT_PATH:-data/source_docs.jsonl}"
RUN_TESTS="${RUN_TESTS:-1}"
EXTERNAL_ENRICHMENT="${EXTERNAL_ENRICHMENT:-0}"
REFRESH_REMOTE="${REFRESH_REMOTE:-0}"
AGENTIC_REVIEW="${AGENTIC_REVIEW:-0}"

print_help() {
  cat <<'EOF'
Usage: bash scripts/run_quality_gate.sh [options]

Options:
  --out-dir DIR            Output directory. Default: outputs_quality_gate
  --input PATH             Input JSONL. Default: data/source_docs.jsonl
  --skip-tests             Skip unittest execution.
  --external-enrichment    Enable remote entity enrichment.
  --refresh-remote         Refresh remote source caches.
  --agentic-review         Enable agentic review.
  --help                   Show this help.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      OUT_DIR="$2"
      shift 2
      ;;
    --input)
      INPUT_PATH="$2"
      shift 2
      ;;
    --skip-tests)
      RUN_TESTS=0
      shift
      ;;
    --external-enrichment)
      EXTERNAL_ENRICHMENT=1
      shift
      ;;
    --refresh-remote)
      REFRESH_REMOTE=1
      shift
      ;;
    --agentic-review)
      AGENTIC_REVIEW=1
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

COMMON_ARGS=(
  --output-dir "$OUT_DIR"
)

if [[ "$EXTERNAL_ENRICHMENT" == "1" ]]; then
  COMMON_ARGS+=(--external-enrichment)
fi
if [[ "$REFRESH_REMOTE" == "1" ]]; then
  COMMON_ARGS+=(--refresh-remote)
fi
if [[ "$AGENTIC_REVIEW" == "1" ]]; then
  COMMON_ARGS+=(--agentic-review)
fi

if [[ "$RUN_TESTS" == "1" ]]; then
  python3 -m unittest discover -s tests -v
fi

python3 -m turing_kg.cli build-taxonomy "${COMMON_ARGS[@]}"
python3 -m turing_kg.cli extract --input "$INPUT_PATH" "${COMMON_ARGS[@]}"
python3 -m turing_kg.cli validate "${COMMON_ARGS[@]}"
python3 -m turing_kg.cli link "${COMMON_ARGS[@]}"
python3 -m turing_kg.cli fuse "${COMMON_ARGS[@]}"
python3 -m turing_kg.cli bundle "${COMMON_ARGS[@]}"
python3 scripts/pipeline_guardrails.py --output-dir "$OUT_DIR"
