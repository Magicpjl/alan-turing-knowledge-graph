from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from turing_kg.corpus import (
    CorpusPageConfig,
    _apply_snippet_budget,
    _build_wikipedia_docs,
    _build_html_docs,
    _html_discovery_score,
    _is_low_signal_wikipedia_title,
    _snippet_budget_settings,
    corpus_summary_from_docs,
    refresh_turing_corpus,
)
from turing_kg.io_utils import dump_yaml, read_json, read_jsonl, write_jsonl


def _escape_pdf_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf_bytes(page_texts: list[str]) -> bytes:
    objects: list[bytes] = []

    def add_object(body: str | bytes) -> int:
        raw = body if isinstance(body, bytes) else body.encode("latin-1")
        objects.append(raw)
        return len(objects)

    catalog_id = add_object("<< /Type /Catalog /Pages 2 0 R >>")
    assert catalog_id == 1
    add_object("<< /Type /Pages /Count 0 /Kids [] >>")  # placeholder
    font_id = add_object("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: list[int] = []
    content_ids: list[int] = []

    for page_text in page_texts:
        escaped = _escape_pdf_text(page_text)
        stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
        content_id = add_object(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        page_id = add_object(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        content_ids.append(content_id)
        page_ids.append(page_id)

    kids = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects[1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("latin-1")

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode("latin-1"))
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        (
            f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(pdf)


TEXT_PDF_BYTES = _build_pdf_bytes(
    [
        (
            "Alan Turing described the Automatic Computing Engine at the National Physical Laboratory. "
            "The proposal explains storage, control, and programming in detail."
        ),
        (
            "The later pages connect machine design to practical computing work in Britain. "
            "They also mention Manchester and the wider development of stored-program computers."
        ),
    ]
)
EMPTY_PDF_BYTES = _build_pdf_bytes(["Short note."])


class _MockResponse:
    def __init__(self, *, payload: dict | None = None, text: str | None = None, content: bytes | None = None) -> None:
        self._payload = payload
        self._text = text
        self.content = content or b""

    def raise_for_status(self) -> None:
        return

    def json(self) -> dict:
        return self._payload or {}

    @property
    def text(self) -> str:
        if self._text is not None:
            return self._text
        return self.content.decode("utf-8", errors="ignore")


def _mock_session_get(url: str, *args, **kwargs) -> _MockResponse:
    if "w/api.php" in url:
        title = str(kwargs.get("params", {}).get("titles", ""))
        if title == "Alan Turing":
            return _MockResponse(
                payload={
                    "query": {
                        "pages": [
                            {
                                "title": "Alan Turing",
                                "fullurl": "https://en.wikipedia.org/wiki/Alan_Turing",
                                "extract": (
                                    "Alan Turing was a British mathematician and computer scientist.\n\n"
                                    "== Cryptanalysis ==\n"
                                    "At Bletchley Park he worked on wartime codebreaking and cryptanalysis.\n\n"
                                    "== Computer design ==\n"
                                    "He later designed the Automatic Computing Engine and wrote about machine intelligence."
                                ),
                                "pageprops": {},
                            }
                        ]
                    }
                }
            )
        if title == "Pilot ACE":
            return _MockResponse(
                payload={
                    "query": {
                        "pages": [
                            {
                                "title": "Pilot ACE",
                                "fullurl": "https://en.wikipedia.org/wiki/Pilot_ACE",
                                "extract": "Pilot ACE may refer to multiple topics and this disambiguation page lists articles.",
                                "pageprops": {"disambiguation": ""},
                            }
                        ]
                    }
                }
            )
    if url == "https://example.org/official":
        return _MockResponse(
            text="""
            <html>
              <head><title>Official Alan Turing History</title></head>
              <body>
                <h1>Official Alan Turing History</h1>
                <p>Alan Turing worked at the National Physical Laboratory and contributed to ACE computer design.</p>
                <h2>Legacy</h2>
                <p>The page explains how his work shaped computer science and artificial intelligence.</p>
              </body>
            </html>
            """
        )
    if url == "https://example.org/archive":
        return _MockResponse(
            text="""
            <html>
              <head><title>Turing Digital Archive</title></head>
              <body>
                <h1>Turing Digital Archive</h1>
                <p>The archive preserves letters, manuscripts, and biographical material related to Alan Turing.</p>
                <h2>Collection</h2>
                <p>Researchers can trace Cambridge, Bletchley Park, and Manchester connections through the collection.</p>
              </body>
            </html>
            """
        )
    if url == "https://example.org/reference":
        return _MockResponse(
            text="""
            <html>
              <head><title>Reference Biography</title></head>
              <body>
                <h1>Reference Biography</h1>
                <p>Alan Turing published foundational work on computability and later influenced artificial intelligence.</p>
              </body>
            </html>
            """
        )
    if url == "https://example.org/official.pdf":
        return _MockResponse(content=TEXT_PDF_BYTES)
    if url == "https://example.org/empty.pdf":
        return _MockResponse(content=EMPTY_PDF_BYTES)
    raise AssertionError(f"Unexpected URL requested in test: {url}")


class CorpusRefreshTests(unittest.TestCase):
    def test_large_profile_scales_snippet_budget(self) -> None:
        settings = _snippet_budget_settings({"metadata": {"profile": "large"}}, profile="large")
        scaled = _apply_snippet_budget(
            [
                CorpusPageConfig(
                    provider="wikipedia",
                    title="Alan Turing",
                    source_type="wikipedia",
                    content_kind="wikipedia",
                    max_snippets=2,
                ),
                CorpusPageConfig(
                    provider="reference_page",
                    title="Reference Biography",
                    url="https://example.org/reference",
                    source_type="reference_page",
                    content_kind="html",
                    max_snippets=5,
                ),
            ],
            settings=settings,
        )

        self.assertEqual(settings["multiplier"], 3)
        self.assertEqual(settings["cap"], 12)
        self.assertEqual(scaled[0].max_snippets, 6)
        self.assertEqual(scaled[1].max_snippets, 12)

    def test_html_discovery_score_ignores_short_keyword_inside_unrelated_path(self) -> None:
        page = CorpusPageConfig(
            provider="official_page",
            title="NPL: Alan Turing and ACE",
            url="https://www.npl.co.uk/about-us/history/famous/alan-turing",
            source_type="official_page",
            content_kind="html",
            focus_terms=["ACE", "Alan Turing"],
            section_keywords=["History"],
            path_hints=["ace", "intelligent-machinery"],
        )

        self.assertEqual(
            _html_discovery_score(
                {
                    "url": "https://www.npl.co.uk/surface-technology",
                    "label": "Surface technology",
                },
                seed_page=page,
            ),
            0,
        )
        self.assertGreaterEqual(
            _html_discovery_score(
                {
                    "url": "https://www.npl.co.uk/getattachment/ea5c6585-0929-4713-962c-2306f8dcf1f2/turing-proposal-Alan-LR.pdf?lang=en-US",
                    "label": "ACE Proposal",
                },
                seed_page=page,
            ),
            5,
        )

    def test_build_html_docs_filters_error_pages(self) -> None:
        page = CorpusPageConfig(
            provider="reference_page",
            title="Computer History Museum: Missing Page",
            url="https://www.computerhistory.org/missing",
            source_type="reference_page",
            content_kind="html",
        )
        payload = {
            "title": "Error 404 - Search catalog - Online collections - CHM",
            "url": page.url,
            "html": "<html><head><title>Error 404 - Search catalog - Online collections - CHM</title></head><body><p>Page not found.</p></body></html>",
        }
        self.assertEqual(_build_html_docs(page, payload), [])

    def test_build_wikipedia_docs_accepts_html_fallback_payload(self) -> None:
        page = CorpusPageConfig(
            provider="wikipedia",
            title="Alan Turing",
            source_type="wikipedia",
            content_kind="wikipedia",
            focus_terms=["Bletchley Park", "Manchester"],
            section_keywords=["Cryptanalysis", "Computer design"],
            max_snippets=2,
        )
        payload = {
            "title": "Alan Turing",
            "url": "https://en.wikipedia.org/wiki/Alan_Turing",
            "html": """
            <html>
              <head><title>Alan Turing - Wikipedia</title></head>
              <body>
                <h1>Alan Turing</h1>
                <p>Alan Turing was a mathematician and computer scientist.</p>
                <h2>Cryptanalysis</h2>
                <p>At Bletchley Park he worked on wartime codebreaking.</p>
                <h2>Computer design</h2>
                <p>He later contributed to computer design and machine intelligence in Manchester.</p>
              </body>
            </html>
            """,
        }

        docs = _build_wikipedia_docs(page, payload)
        self.assertGreaterEqual(len(docs), 1)
        self.assertTrue(all(doc.source_type == "wikipedia" for doc in docs))

    def test_low_signal_wikipedia_titles_are_rejected(self) -> None:
        self.assertTrue(_is_low_signal_wikipedia_title("Princeton.edu"))
        self.assertTrue(_is_low_signal_wikipedia_title("Princeton, NJ"))
        self.assertTrue(_is_low_signal_wikipedia_title("Legacy of Alan Turing"))
        self.assertFalse(_is_low_signal_wikipedia_title("Donald Davies"))

    @patch("turing_kg.corpus.subprocess.run")
    @patch("turing_kg.corpus.requests.Session.get", side_effect=requests.ReadTimeout("timeout"))
    def test_refresh_turing_corpus_uses_curl_fallback_for_wikipedia(self, _mock_get, mock_run) -> None:
        mock_run.return_value = Mock(
            returncode=0,
            stdout=json.dumps(
                {
                    "query": {
                        "pages": [
                            {
                                "title": "Alan Turing",
                                "fullurl": "https://en.wikipedia.org/wiki/Alan_Turing",
                                "extract": (
                                    "Alan Turing was a British mathematician and computer scientist.\n\n"
                                    "== Cryptanalysis ==\n"
                                    "At Bletchley Park he worked on wartime codebreaking."
                                ),
                                "pageprops": {},
                            }
                        ]
                    }
                }
            ).encode("utf-8"),
            stderr=b"",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"
            dump_yaml(
                config_path,
                {
                    "wikipedia": {
                        "pages": [
                            {
                                "title": "Alan Turing",
                                "focus_terms": ["Bletchley Park"],
                                "section_keywords": ["Cryptanalysis"],
                                "max_snippets": 2,
                            }
                        ]
                    }
                },
            )
            summary = refresh_turing_corpus(output_path=output_path, config_path=config_path, merge_seed=False)
            rows = read_jsonl(output_path)

        self.assertGreater(summary["remote_doc_count"], 0)
        self.assertEqual(rows[0]["source_type"], "wikipedia")
        self.assertTrue(mock_run.called)

    @patch("turing_kg.corpus.subprocess.run")
    @patch("turing_kg.corpus.requests.Session.get", side_effect=requests.ReadTimeout("timeout"))
    def test_refresh_turing_corpus_uses_curl_fallback_for_html(self, _mock_get, mock_run) -> None:
        mock_run.return_value = Mock(
            returncode=0,
            stdout=b"""
            <html>
              <head><title>Official Alan Turing History</title></head>
              <body>
                <h1>Official Alan Turing History</h1>
                <p>Alan Turing worked at the National Physical Laboratory and contributed to ACE computer design.</p>
                <h2>Legacy</h2>
                <p>The page explains how his work shaped computer science and artificial intelligence.</p>
              </body>
            </html>
            """,
            stderr=b"",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"
            dump_yaml(
                config_path,
                {
                    "official_pages": [
                        {
                            "title": "Official Alan Turing History",
                            "url": "https://example.org/official",
                            "focus_terms": ["National Physical Laboratory", "ACE"],
                            "section_keywords": ["Legacy"],
                            "max_snippets": 2,
                        }
                    ]
                },
            )
            summary = refresh_turing_corpus(output_path=output_path, config_path=config_path, merge_seed=False)
            rows = read_jsonl(output_path)

        self.assertGreater(summary["remote_doc_count"], 0)
        self.assertEqual(rows[0]["source_type"], "official_page")
        self.assertTrue(mock_run.called)

    @patch("turing_kg.corpus.requests.Session.get", side_effect=_mock_session_get)
    def test_refresh_turing_corpus_merges_seed_and_multi_provider_snippets(self, _mock_get) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            seed_path = root / "seed.jsonl"
            output_path = root / "runtime" / "turing_corpus.jsonl"

            dump_yaml(
                config_path,
                {
                    "wikipedia": {
                        "pages": [
                            {
                                "title": "Alan Turing",
                                "focus_terms": ["Bletchley Park", "Automatic Computing Engine"],
                                "section_keywords": ["Cryptanalysis", "Computer design"],
                                "max_snippets": 3,
                            }
                        ]
                    },
                    "official_pages": [
                        {
                            "title": "Official Alan Turing History",
                            "url": "https://example.org/official",
                            "focus_terms": ["National Physical Laboratory", "ACE"],
                            "section_keywords": ["Legacy"],
                            "max_snippets": 2,
                        }
                    ],
                    "archive_pages": [
                        {
                            "title": "Turing Digital Archive",
                            "url": "https://example.org/archive",
                            "focus_terms": ["archive", "Manchester"],
                            "section_keywords": ["Collection"],
                            "max_snippets": 2,
                        }
                    ],
                    "reference_pages": [
                        {
                            "title": "Reference Biography",
                            "url": "https://example.org/reference",
                            "focus_terms": ["computability", "artificial intelligence"],
                            "section_keywords": ["Biography"],
                            "max_snippets": 1,
                        }
                    ],
                },
            )
            write_jsonl(
                seed_path,
                [
                    {
                        "id": "seed-doc-001",
                        "title": "Seed biography",
                        "text": "Alan Turing studied mathematics before moving into cryptanalysis.",
                        "source_type": "local_seed",
                    }
                ],
            )

            summary = refresh_turing_corpus(
                output_path=output_path,
                config_path=config_path,
                merge_seed=True,
                seed_path=seed_path,
            )
            rows = read_jsonl(output_path)
            summary_on_disk = read_json(output_path.with_suffix(".summary.json"), default={})

        self.assertGreaterEqual(summary["doc_count"], 5)
        self.assertEqual(summary["doc_count"], summary_on_disk["doc_count"])
        self.assertEqual(summary["profile"], "standard")
        self.assertFalse(summary["seed_only"])
        source_types = {row["source_type"] for row in rows}
        self.assertIn("local_seed", source_types)
        self.assertIn("wikipedia", source_types)
        self.assertIn("official_page", source_types)
        self.assertIn("archive_page", source_types)
        self.assertIn("reference_page", source_types)

    @patch("turing_kg.corpus.requests.Session.get", side_effect=_mock_session_get)
    def test_refresh_turing_corpus_filters_disambiguation_pages(self, _mock_get) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"

            dump_yaml(
                config_path,
                {
                    "wikipedia": {
                        "pages": [
                            {
                                "title": "Pilot ACE",
                                "focus_terms": ["computer"],
                                "max_snippets": 2,
                            }
                        ]
                    }
                },
            )

            summary = refresh_turing_corpus(
                output_path=output_path,
                config_path=config_path,
                merge_seed=False,
            )
            rows = read_jsonl(output_path)

        self.assertEqual(summary["remote_doc_count"], 0)
        self.assertEqual(summary["failure_count"], 1)
        self.assertEqual(summary["failures"][0]["status"], "skipped")
        self.assertEqual(rows, [])

    @patch("turing_kg.corpus.requests.Session.get", side_effect=_mock_session_get)
    def test_refresh_turing_corpus_extracts_html_and_pdf_snippets(self, _mock_get) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"

            dump_yaml(
                config_path,
                {
                    "official_pages": [
                        {
                            "title": "Official Alan Turing History",
                            "url": "https://example.org/official",
                            "focus_terms": ["ACE", "computer science"],
                            "section_keywords": ["Legacy"],
                            "max_snippets": 2,
                        }
                    ],
                    "archive_pages": [
                        {
                            "title": "Turing Digital Archive",
                            "url": "https://example.org/archive",
                            "focus_terms": ["archive", "collection"],
                            "section_keywords": ["Collection"],
                            "max_snippets": 2,
                        }
                    ],
                    "official_pdfs": [
                        {
                            "title": "ACE Proposal",
                            "url": "https://example.org/official.pdf",
                            "focus_terms": ["Automatic Computing Engine", "National Physical Laboratory"],
                            "page_keywords": ["automatic computing engine", "national physical laboratory"],
                            "max_snippets": 2,
                        }
                    ],
                },
            )

            summary = refresh_turing_corpus(
                output_path=output_path,
                config_path=config_path,
                profile="large",
                merge_seed=False,
            )
            rows = read_jsonl(output_path)

        titles = [row["title"] for row in rows]
        source_types = {row["source_type"] for row in rows}
        content_kinds = {row["metadata"]["content_kind"] for row in rows}
        providers = {row["metadata"]["provider"] for row in rows}
        self.assertEqual(summary["profile"], "large")
        self.assertIn("official_page", source_types)
        self.assertIn("archive_page", source_types)
        self.assertIn("html", content_kinds)
        self.assertIn("pdf", content_kinds)
        self.assertIn("official_pdf", providers)
        self.assertTrue(any(title.startswith("Official Alan Turing History /") for title in titles))
        self.assertTrue(any(title.startswith("Turing Digital Archive /") for title in titles))
        self.assertTrue(any(title.startswith("ACE Proposal /") for title in titles))

    @patch("turing_kg.corpus.requests.Session.get", side_effect=_mock_session_get)
    def test_refresh_turing_corpus_skips_empty_pdf_and_records_failure(self, _mock_get) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"

            dump_yaml(
                config_path,
                {
                    "official_pdfs": [
                        {
                            "title": "Empty PDF",
                            "url": "https://example.org/empty.pdf",
                            "focus_terms": ["ACE"],
                            "page_keywords": ["ace"],
                            "max_snippets": 2,
                        }
                    ]
                },
            )

            summary = refresh_turing_corpus(
                output_path=output_path,
                config_path=config_path,
                merge_seed=False,
            )

        self.assertEqual(summary["remote_doc_count"], 0)
        self.assertEqual(summary["failure_count"], 1)
        self.assertIn("no_extractable_text", summary["failures"][0]["reason"])

    def test_refresh_turing_corpus_uses_profile_mapping_and_cached_pdf_parse(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            output_path = root / "runtime" / "turing_corpus.jsonl"
            large_config = root / "large.yml"

            dump_yaml(
                large_config,
                {
                    "metadata": {"profile": "large"},
                    "official_pdfs": [
                        {
                            "title": "ACE Proposal",
                            "url": "https://example.org/official.pdf",
                            "focus_terms": ["Automatic Computing Engine"],
                            "page_keywords": ["automatic computing engine"],
                            "max_snippets": 2,
                        }
                    ],
                },
            )

            with patch.dict("turing_kg.corpus.PROFILE_CONFIGS", {"standard": str(large_config), "large": str(large_config)}, clear=True):
                with patch("turing_kg.corpus.requests.Session.get", side_effect=_mock_session_get):
                    first = refresh_turing_corpus(output_path=output_path, profile="large", merge_seed=False)
                with patch("turing_kg.corpus.requests.Session.get", side_effect=requests.RequestException("offline")):
                    second = refresh_turing_corpus(output_path=output_path, profile="large", merge_seed=False)

        self.assertGreater(first["remote_doc_count"], 0)
        self.assertGreater(second["remote_doc_count"], 0)
        self.assertEqual(second["failure_count"], 0)
        self.assertEqual(second["profile"], "large")

    @patch("turing_kg.corpus.requests.Session.get")
    def test_refresh_turing_corpus_large_discovers_extra_pages_and_pdfs(self, mock_get) -> None:
        def side_effect(url: str, *args, **kwargs):
            if "w/api.php" in url:
                title = str(kwargs.get("params", {}).get("titles", ""))
                if title == "Alan Turing":
                    return _MockResponse(
                        payload={
                            "query": {
                                "pages": [
                                    {
                                        "title": "Alan Turing",
                                        "fullurl": "https://en.wikipedia.org/wiki/Alan_Turing",
                                        "extract": "Alan Turing worked on computation and cryptanalysis.",
                                        "pageprops": {},
                                        "links": [
                                            {"title": "Joan Clarke"},
                                            {"title": "List of computer scientists"},
                                        ],
                                        "categories": [{"title": "Category:English mathematicians"}],
                                    }
                                ]
                            }
                        }
                    )
                if title == "Joan Clarke":
                    return _MockResponse(
                        payload={
                            "query": {
                                "pages": [
                                    {
                                        "title": "Joan Clarke",
                                        "fullurl": "https://en.wikipedia.org/wiki/Joan_Clarke",
                                        "extract": "Joan Clarke was a British cryptanalyst at Bletchley Park.",
                                        "pageprops": {},
                                        "links": [],
                                        "categories": [{"title": "Category:Bletchley Park people"}],
                                    }
                                ]
                            }
                        }
                    )
            if url == "https://example.org/official":
                return _MockResponse(
                    text="""
                    <html>
                      <head><title>Official Alan Turing History</title></head>
                      <body>
                        <h1>Official Alan Turing History</h1>
                        <p>Alan Turing worked on ACE.</p>
                        <a href="/deep-dive">Alan Turing deep dive</a>
                        <a href="/files/turing-proposal.pdf">ACE Proposal PDF</a>
                      </body>
                    </html>
                    """
                )
            if url == "https://example.org/deep-dive":
                return _MockResponse(
                    text="""
                    <html>
                      <head><title>Alan Turing Deep Dive</title></head>
                      <body>
                        <p>Alan Turing worked with Bletchley Park colleagues and wrote on machine intelligence.</p>
                      </body>
                    </html>
                    """
                )
            if url == "https://example.org/files/turing-proposal.pdf":
                return _MockResponse(content=TEXT_PDF_BYTES)
            raise AssertionError(f"Unexpected URL requested in discovery test: {url}")

        mock_get.side_effect = side_effect

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config_path = root / "corpus.yml"
            output_path = root / "runtime" / "turing_corpus.jsonl"

            dump_yaml(
                config_path,
                {
                    "metadata": {
                        "profile": "large",
                        "allowed_domains": ["en.wikipedia.org", "example.org"],
                    },
                    "wikipedia": {
                        "pages": [
                            {
                                "title": "Alan Turing",
                                "focus_terms": ["Bletchley Park", "Joan Clarke"],
                                "section_keywords": ["Career"],
                                "max_snippets": 2,
                            }
                        ]
                    },
                    "official_pages": [
                        {
                            "title": "Official Alan Turing History",
                            "url": "https://example.org/official",
                            "focus_terms": ["Alan Turing", "ACE"],
                            "section_keywords": ["History"],
                            "max_snippets": 2,
                        }
                    ],
                },
            )

            summary = refresh_turing_corpus(
                output_path=output_path,
                config_path=config_path,
                profile="large",
                merge_seed=False,
            )
            rows = read_jsonl(output_path)

        providers = {row["metadata"]["provider"] for row in rows}
        page_titles = {row["metadata"].get("page_title") for row in rows}
        self.assertGreaterEqual(summary["discovered_page_count"], 3)
        self.assertIn("wikipedia", providers)
        self.assertIn("official_page", providers)
        self.assertIn("official_pdf", providers)
        self.assertIn("Joan Clarke", page_titles)
        self.assertTrue(any(row["metadata"].get("discovered_from") == "Alan Turing" for row in rows))

    def test_corpus_summary_tracks_profile_content_kind_and_provider_counts(self) -> None:
        summary = corpus_summary_from_docs(
            [
                {
                    "id": "seed-1",
                    "title": "Seed",
                    "text": "Alan Turing studied mathematics.",
                    "source_type": "local_seed",
                    "metadata": {"provider": "local_seed", "content_kind": "seed", "corpus_profile": "large"},
                },
                {
                    "id": "pdf-1",
                    "title": "ACE Proposal / 简介",
                    "text": "The proposal for ACE explains design and programming.",
                    "source_type": "official_page",
                    "metadata": {
                        "provider": "official_pdf",
                        "content_kind": "pdf",
                        "corpus_profile": "large",
                        "page_title": "ACE Proposal",
                        "discovered_from": "NPL: Alan Turing and ACE",
                    },
                },
            ],
            fallback_profile="standard",
        )

        self.assertEqual(summary["profile"], "large")
        self.assertEqual(summary["doc_count"], 2)
        self.assertEqual(summary["source_type_counts"][0]["source_type"], "local_seed")
        self.assertEqual({row["content_kind"] for row in summary["content_kind_counts"]}, {"seed", "pdf"})
        self.assertEqual({row["provider"] for row in summary["provider_counts"]}, {"local_seed", "official_pdf"})
        self.assertEqual(summary["discovered_page_count"], 1)


if __name__ == "__main__":
    unittest.main()
