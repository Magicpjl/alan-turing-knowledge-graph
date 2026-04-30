from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from turing_kg.io_utils import normalize_name, read_json, read_jsonl, stable_id, tokenize, write_json, write_jsonl
from turing_kg.models import TaxonomyNode


class HashingVectorizer:
    def __init__(self, dimensions: int = 256) -> None:
        self.dimensions = dimensions

    def vectorize(self, text: str) -> dict[int, float]:
        vec: dict[int, float] = defaultdict(float)
        tokens = tokenize(text)
        for token in tokens:
            idx = int(stable_id("tok", token, length=8).split("_", 1)[1], 16) % self.dimensions
            vec[idx] += 1.0
        norm = math.sqrt(sum(value * value for value in vec.values()))
        if norm:
            for key in list(vec.keys()):
                vec[key] /= norm
        return dict(vec)

    @staticmethod
    def cosine(left: dict[int, float], right: dict[int, float]) -> float:
        if not left or not right:
            return 0.0
        if len(left) > len(right):
            left, right = right, left
        return sum(value * right.get(key, 0.0) for key, value in left.items())


class TaxonomyIndex:
    def __init__(self, nodes: list[TaxonomyNode] | None = None, dimensions: int = 256) -> None:
        self.nodes: list[TaxonomyNode] = nodes or []
        self.vectorizer = HashingVectorizer(dimensions)
        self.vectors: dict[str, dict[int, float]] = {}
        self.alias_index: dict[str, list[dict[str, Any]]] = {}
        if nodes:
            self.rebuild()

    def rebuild(self) -> None:
        self.vectors = {node.node_id: self.vectorizer.vectorize(node.index_text()) for node in self.nodes if node.node_id}
        alias_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for node in self.nodes:
            for alias in node.aliases:
                key = normalize_name(alias)
                if not key:
                    continue
                alias_map[key].append(
                    {
                        "node_id": node.node_id,
                        "canonical_name": node.canonical_name,
                        "type": node.type,
                        "alias": alias,
                        "score": round(0.7 + min(node.authority_score, 1.0) * 0.3, 4),
                    }
                )
        self.alias_index = dict(alias_map)

    def add_or_merge(self, node: TaxonomyNode) -> None:
        for existing in self.nodes:
            if normalize_name(existing.canonical_name) == normalize_name(node.canonical_name) and existing.type == node.type:
                existing.aliases = list(dict.fromkeys([*existing.aliases, *node.aliases]))
                existing.source_ids.update(node.source_ids)
                existing.authority_score = max(existing.authority_score, node.authority_score)
                if node.description and node.description not in existing.description:
                    existing.description = existing.description or node.description
                self.rebuild()
                return
        self.nodes.append(node)
        self.rebuild()

    def get(self, node_id: str) -> TaxonomyNode | None:
        return next((node for node in self.nodes if node.node_id == node_id), None)

    def lookup_alias(self, mention: str, expected_type: str | None = None) -> list[dict[str, Any]]:
        matches = self.alias_index.get(normalize_name(mention), [])
        if expected_type:
            matches = [match for match in matches if match["type"] == expected_type]
        return sorted(matches, key=lambda item: item["score"], reverse=True)

    def query(self, text: str, top_k: int = 8, type_filter: list[str] | None = None) -> list[dict[str, Any]]:
        query_vector = self.vectorizer.vectorize(text)
        normalized_text = f" {normalize_name(text)} "
        scored: list[dict[str, Any]] = []
        for node in self.nodes:
            if type_filter and node.type not in type_filter:
                continue
            vector_score = self.vectorizer.cosine(query_vector, self.vectors.get(node.node_id, {}))
            alias_bonus = 0.0
            for alias in node.aliases:
                alias_key = normalize_name(alias)
                if alias_key and f" {alias_key} " in normalized_text:
                    alias_bonus = max(alias_bonus, 0.35)
            authority_bonus = min(node.authority_score, 1.0) * 0.15
            score = vector_score * 0.7 + alias_bonus + authority_bonus
            if score > 0:
                scored.append(
                    {
                        "node_id": node.node_id,
                        "canonical_name": node.canonical_name,
                        "type": node.type,
                        "aliases": node.aliases,
                        "description": node.description,
                        "parent_path": node.parent_path,
                        "source_ids": node.source_ids,
                        "authority_score": round(node.authority_score, 4),
                        "entity_origin": node.entity_origin,
                        "retrieval_score": round(score, 4),
                    }
                )
        return sorted(scored, key=lambda item: item["retrieval_score"], reverse=True)[:top_k]

    def to_rows(self) -> list[dict[str, Any]]:
        return [node.to_dict() for node in self.nodes]

    def save(self, output_dir: str | Path) -> None:
        output = Path(output_dir)
        write_jsonl(output / "taxonomy_nodes.jsonl", self.to_rows())
        write_json(output / "taxonomy_alias_index.json", self.alias_index)
        vector_rows = [
            {"node_id": node_id, "vector": {str(k): v for k, v in vector.items()}}
            for node_id, vector in self.vectors.items()
        ]
        write_jsonl(output / "taxonomy_vectors.jsonl", vector_rows)

    @classmethod
    def load(cls, output_dir: str | Path, dimensions: int = 256) -> "TaxonomyIndex":
        output = Path(output_dir)
        nodes = [TaxonomyNode.from_dict(row) for row in read_jsonl(output / "taxonomy_nodes.jsonl")]
        index = cls(nodes, dimensions=dimensions)
        alias_index = read_json(output / "taxonomy_alias_index.json", default=None)
        if alias_index:
            index.alias_index = alias_index
        return index
