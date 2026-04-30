from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from turing_kg.models import SourceDoc, TaxonomyNode
from turing_kg.taxonomy.builder import build_runtime_taxonomy_nodes
from turing_kg.taxonomy.sources import (
    TuringDigitalArchiveSource,
    WikidataSource,
    WikipediaTaxonomySource,
)


class _MockResponse:
    def __init__(self, *, payload: dict | None = None, text: str = "") -> None:
        self._payload = payload or {}
        self.text = text

    def raise_for_status(self) -> None:
        return

    def json(self) -> dict:
        return self._payload


class TaxonomySourceTests(unittest.TestCase):
    def test_build_runtime_taxonomy_nodes_compiles_discovered_titles(self) -> None:
        seed_nodes = [
            TaxonomyNode(
                canonical_name="Alan Turing",
                aliases=["Alan Mathison Turing"],
                type="Person",
                parent_path=["Alan Turing KG", "People"],
                description="British mathematician",
            )
        ]
        docs = [
            SourceDoc(
                id="wiki-1",
                title="Joan Clarke / 简介",
                text="Joan Clarke was a British cryptanalyst who worked at Bletchley Park.",
                source_type="wikipedia",
                url="https://en.wikipedia.org/wiki/Joan_Clarke",
                metadata={"page_title": "Joan Clarke", "provider": "wikipedia", "content_kind": "wikipedia"},
            ),
            SourceDoc(
                id="official-1",
                title="Pilot ACE / 简介",
                text="Pilot ACE was an early British computer derived from Alan Turing's ACE design.",
                source_type="official_page",
                url="https://www.npl.co.uk/pilot-ace",
                metadata={"page_title": "Pilot ACE", "provider": "official_page", "content_kind": "html"},
            ),
        ]

        rows = build_runtime_taxonomy_nodes(docs, seed_nodes=seed_nodes)

        by_name = {row.canonical_name: row for row in rows}
        self.assertEqual(by_name["Joan Clarke"].type, "Person")
        self.assertEqual(by_name["Pilot ACE"].type, "MachineOrSystem")
        self.assertEqual(by_name["Pilot ACE"].entity_origin, "runtime_discovered")
        self.assertIn("wikipedia", by_name["Joan Clarke"].source_ids)

    @patch("turing_kg.taxonomy.sources.requests.get")
    def test_wikidata_source_maps_type_and_aliases(self, mock_get) -> None:
        mock_get.return_value = _MockResponse(
            payload={
                "results": {
                    "bindings": [
                        {
                            "item": {"value": "http://www.wikidata.org/entity/Q7251"},
                            "itemLabel": {"value": "Alan Turing"},
                            "itemDescription": {"value": "British mathematician"},
                            "typeLabel": {"value": "human"},
                            "altLabels": {"value": "A. M. Turing||Alan Mathison Turing"},
                        }
                    ]
                }
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            source = WikidataSource(
                endpoint="https://query.wikidata.org/sparql",
                seed_qids=["Q7251"],
                cache_dir=Path(tmpdir),
                enabled=True,
            )
            rows = source.fetch()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "Person")
        self.assertEqual(rows[0]["source_ids"]["wikidata"], "Q7251")
        self.assertIn("Alan Mathison Turing", rows[0]["aliases"])

    @patch("turing_kg.taxonomy.sources.requests.get")
    def test_wikipedia_taxonomy_source_uses_type_hints(self, mock_get) -> None:
        mock_get.return_value = _MockResponse(
            payload={
                "query": {
                    "pages": [
                        {
                            "title": "Bletchley Park",
                            "fullurl": "https://en.wikipedia.org/wiki/Bletchley_Park",
                            "extract": (
                                "Bletchley Park was the central site for British codebreakers during the Second World War. "
                                "It is now a museum."
                            ),
                        }
                    ]
                }
            }
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            source = WikipediaTaxonomySource(
                api="https://en.wikipedia.org/w/api.php",
                pages=["Bletchley Park"],
                type_hints={"bletchley park": "Place"},
                cache_dir=Path(tmpdir),
                enabled=True,
            )
            rows = source.fetch()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "Place")
        self.assertEqual(
            rows[0]["description"],
            "Bletchley Park was the central site for British codebreakers during the Second World War.",
        )
        self.assertEqual(rows[0]["source_ids"]["wikipedia"], "Bletchley_Park")

    @patch("turing_kg.taxonomy.sources.requests.get")
    def test_turing_digital_archive_source_returns_seed_items(self, mock_get) -> None:
        mock_get.return_value = _MockResponse(
            text=(
                "<html><head><title>Alan Turing Digital Archive</title></head>"
                "<body>Materials related to Alan Turing and his correspondence.</body></html>"
            )
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            source = TuringDigitalArchiveSource(
                base_url="https://turingarchive.kings.cam.ac.uk/",
                seed_items=[
                    {
                        "title": "Notebook A",
                        "path": "view/items/notebook-a",
                        "type": "ArchiveItem",
                    }
                ],
                cache_dir=Path(tmpdir),
                enabled=True,
            )
            rows = source.fetch()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["canonical_name"], "Notebook A")
        self.assertEqual(
            rows[0]["source_ids"]["turing_digital_archive"],
            "https://turingarchive.kings.cam.ac.uk/view/items/notebook-a",
        )
        self.assertIn("Materials related to Alan Turing", rows[0]["description"])


if __name__ == "__main__":
    unittest.main()
