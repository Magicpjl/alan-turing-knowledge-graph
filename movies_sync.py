#!/usr/bin/env python

# Copyright (c) "Neo4j"
# Neo4j Sweden AB [https://neo4j.com]
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import logging
import os
from json import dumps
from textwrap import dedent
from typing import Any, cast

import neo4j
from flask import Flask, Response, request
from neo4j import GraphDatabase, basic_auth
from typing_extensions import LiteralString

app = Flask(__name__, static_url_path="/static/")

url = os.getenv("NEO4J_URI", "bolt://localhost:7687")
username = os.getenv("NEO4J_USER") or os.getenv("NEO4J_USERNAME", "neo4j")
password = os.getenv("NEO4J_PASSWORD", "password")
database = os.getenv("NEO4J_DATABASE", "neo4j")

port = int(os.getenv("PORT", 8080))

driver = GraphDatabase.driver(url, auth=basic_auth(username, password))


def query(q: LiteralString) -> LiteralString:
    # this is a safe transform:
    # no way for cypher injection by trimming whitespace
    # hence, we can safely cast to LiteralString
    return cast(LiteralString, dedent(q).strip())


@app.route("/")
def get_index():
    return app.send_static_file("index.html")


def first_label(node: Any) -> str:
    return sorted(node.labels)[0].lower() if node.labels else "entity"


def entity_summary(node: Any) -> str:
    parts = []
    for key in ("description", "full_name", "type", "field", "period"):
        value = node.get(key)
        if value:
            parts.append(str(value))
    born = node.get("born")
    died = node.get("died")
    if born is not None or died is not None:
        if born is not None and died is not None:
            parts.append(f"{born}-{died}")
        elif born is not None:
            parts.append(f"Born {born}")
        else:
            parts.append(f"Died {died}")
    return " | ".join(parts)


def serialize_entity(node: Any) -> dict[str, Any]:
    return {
        "name": node.get("name", node.element_id),
        "labels": sorted(node.labels),
        "summary": entity_summary(node),
    }


@app.route("/graph")
def get_graph():
    records, _, _ = driver.execute_query(
        query("""
            MATCH (t:Person {name: 'Alan Turing'})-[rel]-(related)
            RETURN t AS source, rel, related AS target
            LIMIT $limit
        """),
        database_=database,
        routing_="r",
        limit=max(1, min(int(request.args.get("limit", 25)), 100)),
    )
    nodes = []
    rels = []
    node_indexes = {}

    def add_node(node: Any) -> int:
        index = node_indexes.get(node.element_id)
        if index is None:
            index = len(nodes)
            node_indexes[node.element_id] = index
            nodes.append({
                "title": node.get("name", node.element_id),
                "label": first_label(node),
            })
        return index

    for record in records:
        source = add_node(record["source"])
        target = add_node(record["target"])
        rels.append({
            "source": source,
            "target": target,
            "type": record["rel"].type,
        })
    return Response(
        dumps({"nodes": nodes, "links": rels}),
        mimetype="application/json",
    )


@app.route("/search")
def get_search():
    try:
        q = request.args["q"]
    except KeyError:
        return []
    else:
        records, _, _ = driver.execute_query(
            query("""
                MATCH (entity)
                WHERE entity.name IS NOT NULL
                  AND toLower(entity.name) CONTAINS toLower($name)
                RETURN entity
                ORDER BY entity.name
                LIMIT 10
            """),
            name=q,
            database_=database,
            routing_="r",
        )
        return Response(
            dumps([serialize_entity(record["entity"]) for record in records]),
            mimetype="application/json",
        )


@app.route("/entity/<path:name>")
@app.route("/movie/<path:name>")
def get_entity(name):
    result = driver.execute_query(
        query("""
            MATCH (entity {name: $name})
            OPTIONAL MATCH (entity)-[rel]-(related)
            WITH entity, rel, related
            ORDER BY type(rel), related.name
            RETURN entity,
                   COLLECT(
                       CASE
                           WHEN related IS NULL THEN NULL
                           ELSE {
                               name: related.name,
                               labels: labels(related),
                               relation: type(rel),
                               direction: CASE
                                   WHEN startNode(rel) = entity
                                   THEN 'outgoing'
                                   ELSE 'incoming'
                               END,
                               summary: coalesce(
                                   related.description,
                                   related.full_name,
                                   related.field,
                                   related.type,
                                   related.period,
                                   ''
                               )
                           }
                       END
                   ) AS connections
            LIMIT 1
        """),
        name=name,
        database_=database,
        routing_="r",
        result_transformer_=neo4j.Result.single,
    )
    if not result:
        return Response(
            dumps({"error": "Entity not found. Import data/turing.cypher first."}),
            status=404,
            mimetype="application/json",
        )

    connections = [item for item in result["connections"] if item is not None]
    return Response(
        dumps({
            "entity": serialize_entity(result["entity"]),
            "connections": connections,
        }),
        mimetype="application/json",
    )


if __name__ == "__main__":
    logging.root.setLevel(logging.INFO)
    logging.info(
        "Starting Alan Turing Knowledge Graph on port %d, database is at %s",
        port,
        url,
    )
    try:
        app.run(port=port)
    finally:
        driver.close()
