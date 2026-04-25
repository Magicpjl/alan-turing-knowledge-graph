#!/usr/bin/env bash
set -euo pipefail

COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.neo4j.yml}"
NEO4J_USER="${NEO4J_USER:-neo4j}"
NEO4J_PASSWORD="${NEO4J_PASSWORD:-turing-kg-pass}"
NEO4J_DATABASE="${NEO4J_DATABASE:-neo4j}"

if docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
else
  echo "Docker Compose is required." >&2
  exit 1
fi

"${COMPOSE[@]}" -f "$COMPOSE_FILE" exec -T neo4j cypher-shell \
  -u "$NEO4J_USER" -p "$NEO4J_PASSWORD" -d "$NEO4J_DATABASE" \
  "MATCH (e:Entity) WITH count(e) AS entities MATCH ()-[r]->() WHERE NOT type(r) IN ['FACT_SUBJECT', 'FACT_OBJECT', 'SUPPORTED_BY'] RETURN entities, count(r) AS graph_relationships;"
