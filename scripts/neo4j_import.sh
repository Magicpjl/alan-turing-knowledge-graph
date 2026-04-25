#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.neo4j.yml}"
CYPHER_FILE="${1:-outputs/graph.cypher}"
NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-turing-kg-pass}"
NEO4J_DATABASE="${NEO4J_DATABASE:-neo4j}"

if [[ ! -f "$CYPHER_FILE" ]]; then
  echo "Missing Cypher file: $CYPHER_FILE" >&2
  echo "Run: python3 -m turing_kg.cli run --input data/source_docs.jsonl --output-dir outputs" >&2
  exit 1
fi

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  echo "Docker Compose is required." >&2
  exit 1
fi

"${COMPOSE[@]}" -f "$COMPOSE_FILE" up -d neo4j

echo "Waiting for Neo4j..."
for _ in $(seq 1 60); do
  if "${COMPOSE[@]}" -f "$COMPOSE_FILE" exec -T neo4j cypher-shell \
    -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" -d "$NEO4J_DATABASE" "RETURN 1;" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done

"${COMPOSE[@]}" -f "$COMPOSE_FILE" exec -T neo4j cypher-shell \
  -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" -d "$NEO4J_DATABASE" "RETURN 1;" >/dev/null

"${COMPOSE[@]}" -f "$COMPOSE_FILE" cp "$CYPHER_FILE" neo4j:/tmp/turing-kg.cypher
"${COMPOSE[@]}" -f "$COMPOSE_FILE" exec -T neo4j cypher-shell \
  -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" -d "$NEO4J_DATABASE" -f /tmp/turing-kg.cypher

echo "Imported $CYPHER_FILE into Neo4j database '$NEO4J_DATABASE'."
echo "Neo4j Browser: http://localhost:${NEO4J_HTTP_PORT:-7474}"
