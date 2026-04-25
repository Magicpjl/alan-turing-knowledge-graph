from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .io_utils import load_yaml


@dataclass
class SchemaManager:
    schema: dict[str, Any]
    relation_constraints: dict[str, Any]

    @classmethod
    def from_files(
        cls,
        schema_path: str | Path = "configs/schema.yml",
        relation_constraints_path: str | Path = "configs/relation_constraints.yml",
    ) -> "SchemaManager":
        return cls(load_yaml(schema_path), load_yaml(relation_constraints_path))

    @property
    def entity_types(self) -> dict[str, Any]:
        return self.schema.get("entity_types", {})

    @property
    def relations(self) -> dict[str, Any]:
        return self.schema.get("relations", {})

    def entity_type_exists(self, name: str) -> bool:
        return name in self.entity_types

    def relation_exists(self, name: str) -> bool:
        return name in self.relations

    def relation_spec(self, name: str) -> dict[str, Any]:
        return self.relations.get(name, {})

    def allowed_domain(self, relation: str) -> list[str]:
        return list(self.relation_spec(relation).get("domain", []))

    def allowed_range(self, relation: str) -> list[str]:
        return list(self.relation_spec(relation).get("range", []))

    def allowed_qualifiers(self, relation: str) -> list[str]:
        relation_qualifiers = self.relation_constraints.get("relation_qualifiers", {})
        if relation in relation_qualifiers:
            return list(relation_qualifiers[relation])
        return list(self.relation_spec(relation).get("qualifiers", []))

    def qualifier_spec(self, name: str) -> dict[str, Any]:
        return self.relation_constraints.get("qualifiers", {}).get(name, {})

    def is_single_value_relation(self, relation: str) -> bool:
        return relation in set(self.relation_constraints.get("single_value_relations", []))

    def relation_allows_types(self, relation: str, subject_type: str, object_type: str) -> bool:
        if not self.relation_exists(relation):
            return False
        return subject_type in self.allowed_domain(relation) and object_type in self.allowed_range(relation)

    def relation_names(self) -> list[str]:
        return list(self.relations.keys())

    def schema_snippet(self, relation_names: list[str] | None = None, type_names: list[str] | None = None) -> dict[str, Any]:
        relation_names = relation_names or self.relation_names()
        type_names = type_names or list(self.entity_types.keys())
        return {
            "entity_types": {
                name: self.entity_types[name]
                for name in type_names
                if name in self.entity_types
            },
            "relations": {
                name: self.relations[name]
                for name in relation_names
                if name in self.relations
            },
        }


def load_taxonomy_config(path: str | Path = "configs/turing_taxonomy.yml") -> dict[str, Any]:
    return load_yaml(path)
