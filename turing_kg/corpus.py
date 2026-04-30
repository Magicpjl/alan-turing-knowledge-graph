from __future__ import annotations

import json
import html as html_lib
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import re
import subprocess
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse

import requests

try:  # pragma: no cover - dependency availability is covered by import-time validation.
    from pypdf import PdfReader
except Exception:  # pragma: no cover - dependency availability is covered by import-time validation.
    PdfReader = None  # type: ignore[assignment]

from turing_kg.io_utils import ensure_dir, load_yaml, normalize_name, read_json, read_jsonl, stable_id, write_json, write_jsonl
from turing_kg.models import SourceDoc


DEFAULT_CORPUS_PROFILE = "standard"
PROFILE_CONFIGS = {
    "standard": "configs/turing_corpus_sources.standard.yml",
    "large": "configs/turing_corpus_sources.large.yml",
}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_WIKI_HEADING_RE = re.compile(r"^=+\s*(?P<title>[^=]+?)\s*=+$")
_HTML_HEADING_RE = re.compile(r"(?is)<h([1-6])[^>]*>(.*?)</h\1>")
_ANCHOR_RE = re.compile(r'(?is)<a[^>]+href=["\'](?P<href>[^"\']+)["\'][^>]*>(?P<label>.*?)</a>')
_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>")
_COMMENT_RE = re.compile(r"(?is)<!--.*?-->")
_PDF_PAGE_BREAK_RE = re.compile(r"\n\s*\n+")
_BOILERPLATE_PREFIXES = (
    "skip to content",
    "cookie",
    "privacy preference",
    "accept all",
    "manage cookies",
    "breadcrumb",
    "share this",
    "follow us",
    "sign up",
    "newsletter",
    "all rights reserved",
)
_RELATION_HINTS = (
    "worked",
    "developed",
    "built",
    "designed",
    "studied",
    "educated",
    "joined",
    "collaborated",
    "published",
    "wrote",
    "proposed",
    "influenced",
    "inspired",
    "machine",
    "computer",
    "award",
    "archive",
    "crypt",
    "intelligence",
    "morphogenesis",
    "princeton",
    "cambridge",
    "manchester",
    "bletchley",
)
_CONTENT_KIND_BY_SOURCE_TYPE = {
    "local_seed": "seed",
    "wikipedia": "wikipedia",
    "official_page": "html",
    "archive_page": "html",
    "reference_page": "html",
}
_PROVIDER_TO_SOURCE_TYPE = {
    "wikipedia": "wikipedia",
    "official_page": "official_page",
    "archive_page": "archive_page",
    "reference_page": "reference_page",
    "official_pdf": "official_page",
    "archive_pdf": "archive_page",
    "reference_pdf": "reference_page",
}
_PROVIDER_TO_CONTENT_KIND = {
    "wikipedia": "wikipedia",
    "official_page": "html",
    "archive_page": "html",
    "reference_page": "html",
    "official_pdf": "pdf",
    "archive_pdf": "pdf",
    "reference_pdf": "pdf",
}
_REQUEST_CONNECT_TIMEOUT = 5
_REQUEST_READ_TIMEOUT = 20
_CURL_TEXT_MAX_TIME = 45
_CURL_BINARY_MAX_TIME = 45
_WIKIPEDIA_DISCOVERY_KEYWORDS = (
    "alan",
    "turing",
    "church",
    "newman",
    "welchman",
    "knox",
    "flowers",
    "tutte",
    "michie",
    "good",
    "gandy",
    "strachey",
    "shannon",
    "neumann",
    "post",
    "goedel",
    "champernowne",
    "alexander",
    "lovelace",
    "bletchley",
    "hut",
    "enigma",
    "colossus",
    "bombe",
    "ace",
    "pilot ace",
    "automatic computing engine",
    "mark 1",
    "ferranti",
    "banburismus",
    "morphogenesis",
    "computability",
    "decision problem",
    "lambda calculus",
    "turing award",
    "artificial intelligence",
    "crypt",
)
_DISCOVERY_PATH_KEYWORDS = (
    "alan",
    "turing",
    "ace",
    "pilot",
    "mark-1",
    "mark1",
    "colossus",
    "enigma",
    "bletchley",
    "hut-8",
    "hut8",
    "manchester",
    "cambridge",
    "princeton",
    "comput",
    "intelligence",
    "morphogenesis",
    "award",
    "archive",
    "paper",
    "proposal",
)
_DISCOVERY_NEGATIVE_KEYWORDS = (
    "privacy",
    "cookie",
    "contact",
    "accessibility",
    "newsletter",
    "subscribe",
    "donate",
    "book tickets",
    "shop",
    "login",
    "log in",
    "register",
    "events",
    "visit us",
    "press release",
    "search",
    "archive index",
    "taxonomy",
    "podcast",
    "chapel",
    "choir",
    "leave a legacy",
    "supporting kings",
    "quick facts",
    "references edit history",
)
_LOW_SIGNAL_DISCOVERY_LABELS = (
    "here",
    "read more",
    "click here",
    "see all",
    "quick facts related topics",
    "references edit history",
    "history",
    "search",
    "archive index",
)
_DISCOVERY_DEFAULTS = {
    "enabled": False,
    "wikipedia": {"enabled": False, "max_total": 240, "max_per_seed": 6},
    "html": {"enabled": False, "max_total": 80, "max_per_seed": 4},
    "pdf": {"enabled": False, "max_total": 24},
}


@dataclass
class CorpusPageConfig:
    provider: str
    title: str = ""
    url: str = ""
    source_type: str = "unknown"
    content_kind: str = "html"
    focus_terms: list[str] = field(default_factory=list)
    section_keywords: list[str] = field(default_factory=list)
    page_keywords: list[str] = field(default_factory=list)
    path_hints: list[str] = field(default_factory=list)
    max_snippets: int = 3
    discovered_from: str = ""

    @property
    def cache_key(self) -> str:
        return self.url or self.title

    @property
    def display_title(self) -> str:
        return self.title or self.url


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_corpus_config_path(path: str | Path | None = None, *, profile: str = DEFAULT_CORPUS_PROFILE) -> Path:
    if path:
        return Path(path)
    if profile not in PROFILE_CONFIGS:
        raise ValueError(f"Unsupported corpus profile: {profile}")
    return Path(PROFILE_CONFIGS[profile])


def load_corpus_config(
    path: str | Path | None = None,
    *,
    profile: str = DEFAULT_CORPUS_PROFILE,
) -> dict[str, Any]:
    resolved = resolve_corpus_config_path(path, profile=profile)
    config = load_yaml(resolved)
    metadata = config.setdefault("metadata", {})
    metadata.setdefault("profile", profile)
    metadata.setdefault("config_path", str(resolved))
    return config


def corpus_summary_from_docs(
    rows: list[dict[str, Any]] | list[SourceDoc],
    *,
    fallback_profile: str | None = None,
) -> dict[str, Any]:
    docs: list[SourceDoc] = []
    for row in rows:
        if isinstance(row, SourceDoc):
            docs.append(row)
        else:
            docs.append(SourceDoc.from_dict(row))

    source_counts = Counter(doc.source_type or "unknown" for doc in docs)
    content_counts = Counter(_doc_content_kind(doc) for doc in docs)
    provider_counts = Counter(_doc_provider(doc) for doc in docs)
    profile = _resolve_profile(docs, fallback_profile=fallback_profile)
    discovered_pages = {
        _doc_page_identity(doc)
        for doc in docs
        if str(doc.metadata.get("discovered_from", "")).strip()
    }
    discovered_pages.discard("")
    return {
        "profile": profile,
        "doc_count": len(docs),
        "source_type_counts": _count_rows(source_counts, key_name="source_type"),
        "content_kind_counts": _count_rows(content_counts, key_name="content_kind"),
        "provider_counts": _count_rows(provider_counts, key_name="provider"),
        "discovered_page_count": len(discovered_pages),
        "skipped_page_count": 0,
        "failure_count": 0,
        "seed_only": bool(docs) and set(source_counts.keys()) == {"local_seed"},
    }


def _discovery_settings(config: dict[str, Any], *, profile: str) -> dict[str, Any]:
    settings = {
        "enabled": False,
        "wikipedia": dict(_DISCOVERY_DEFAULTS["wikipedia"]),
        "html": dict(_DISCOVERY_DEFAULTS["html"]),
        "pdf": dict(_DISCOVERY_DEFAULTS["pdf"]),
    }
    metadata = dict(config.get("metadata", {}))
    configured = dict(metadata.get("discovery", {}))
    if profile == "large":
        settings["enabled"] = True
        settings["wikipedia"]["enabled"] = True
        settings["html"]["enabled"] = True
        settings["pdf"]["enabled"] = True
    settings["enabled"] = bool(configured.get("enabled", settings["enabled"]))
    for key in ("wikipedia", "html", "pdf"):
        section = dict(configured.get(key, {}))
        settings[key].update({k: v for k, v in section.items() if v is not None})
        if settings["enabled"]:
            settings[key]["enabled"] = bool(section.get("enabled", settings[key].get("enabled", False)))
    return settings


def refresh_turing_corpus(
    *,
    output_path: str | Path,
    config_path: str | Path | None = None,
    profile: str = DEFAULT_CORPUS_PROFILE,
    merge_seed: bool = False,
    seed_path: str | Path = "data/source_docs.jsonl",
    cache_dir: str | Path | None = None,
) -> dict[str, Any]:
    config = load_corpus_config(config_path, profile=profile)
    resolved_profile = str(config.get("metadata", {}).get("profile") or profile)
    discovery = _discovery_settings(config, profile=resolved_profile)
    snippet_budget = _snippet_budget_settings(config, profile=resolved_profile)
    allowed_domains = {
        str(domain).strip().casefold()
        for domain in list(config.get("metadata", {}).get("allowed_domains", []))
        if str(domain).strip()
    }

    output = Path(output_path)
    cache_root = Path(cache_dir) if cache_dir else output.parent / "corpus_cache"
    ensure_dir(cache_root)

    session = requests.Session()
    session.headers.update({"User-Agent": "turing-kg/0.1"})
    session.trust_env = False

    remote_docs: list[SourceDoc] = []
    failures: list[dict[str, Any]] = []
    discovered_page_count = 0

    wikipedia_api = str(config.get("wikipedia", {}).get("api", "https://en.wikipedia.org/w/api.php"))
    wikipedia_pages = [_parse_page_config("wikipedia", row) for row in list(config.get("wikipedia", {}).get("pages", []))]
    if discovery["enabled"] and discovery["wikipedia"].get("enabled"):
        discovered_pages, discovery_failures = _discover_wikipedia_pages(
            wikipedia_pages,
            api=wikipedia_api,
            cache_root=cache_root,
            session=session,
            allowed_domains=allowed_domains,
            settings=discovery["wikipedia"],
        )
        discovered_page_count += len(discovered_pages)
        failures.extend(discovery_failures)
        wikipedia_pages = _merge_page_configs(wikipedia_pages, discovered_pages)
    wikipedia_pages = _apply_snippet_budget(wikipedia_pages, settings=snippet_budget)

    docs, page_failures = _refresh_wikipedia_docs(
        wikipedia_pages,
        api=wikipedia_api,
        cache_root=cache_root,
        session=session,
        allowed_domains=allowed_domains,
    )
    remote_docs.extend(docs)
    failures.extend(page_failures)

    html_page_configs: dict[str, list[CorpusPageConfig]] = {}
    pdf_page_configs: dict[str, list[CorpusPageConfig]] = {}
    for provider_key, provider_name in (
        ("official_pages", "official_page"),
        ("archive_pages", "archive_page"),
        ("reference_pages", "reference_page"),
    ):
        explicit_pages = [_parse_page_config(provider_name, row) for row in list(config.get(provider_key, []))]
        html_page_configs[provider_name] = _apply_snippet_budget(explicit_pages, settings=snippet_budget)
    for provider_key, provider_name in (
        ("official_pdfs", "official_pdf"),
        ("archive_pdfs", "archive_pdf"),
        ("reference_pdfs", "reference_pdf"),
    ):
        explicit_pages = [_parse_page_config(provider_name, row) for row in list(config.get(provider_key, []))]
        pdf_page_configs[provider_name] = _apply_snippet_budget(explicit_pages, settings=snippet_budget)

    if discovery["enabled"] and discovery["html"].get("enabled"):
        discovered_html_pages, discovered_pdf_pages, discovery_failures = _discover_html_pages(
            html_page_configs,
            cache_root=cache_root,
            session=session,
            allowed_domains=allowed_domains,
            settings=discovery,
        )
        discovered_page_count += sum(len(rows) for rows in discovered_html_pages.values())
        discovered_page_count += sum(len(rows) for rows in discovered_pdf_pages.values())
        failures.extend(discovery_failures)
        for provider_name, rows in discovered_html_pages.items():
            html_page_configs[provider_name] = _apply_snippet_budget(
                _merge_page_configs(html_page_configs.get(provider_name, []), rows),
                settings=snippet_budget,
            )
        for provider_name, rows in discovered_pdf_pages.items():
            pdf_page_configs[provider_name] = _apply_snippet_budget(
                _merge_page_configs(pdf_page_configs.get(provider_name, []), rows),
                settings=snippet_budget,
            )

    for provider_name in ("official_page", "archive_page", "reference_page"):
        docs, page_failures = _refresh_html_docs(
            html_page_configs.get(provider_name, []),
            provider=provider_name,
            cache_root=cache_root,
            session=session,
            allowed_domains=allowed_domains,
        )
        remote_docs.extend(docs)
        failures.extend(page_failures)

    for provider_name in ("official_pdf", "archive_pdf", "reference_pdf"):
        docs, page_failures = _refresh_pdf_docs(
            pdf_page_configs.get(provider_name, []),
            provider=provider_name,
            cache_root=cache_root,
            session=session,
            allowed_domains=allowed_domains,
        )
        remote_docs.extend(docs)
        failures.extend(page_failures)

    merged_docs: list[SourceDoc] = []
    if merge_seed:
        merged_docs.extend(_annotate_source_doc(SourceDoc.from_dict(row), profile=resolved_profile) for row in read_jsonl(seed_path))
    merged_docs.extend(_annotate_source_doc(doc, profile=resolved_profile) for doc in remote_docs)
    merged_docs = _dedupe_docs(merged_docs)

    write_jsonl(output, merged_docs)
    summary = corpus_summary_from_docs(merged_docs, fallback_profile=resolved_profile)
    summary.update(
        {
            "output_path": str(output),
            "remote_doc_count": len(remote_docs),
            "discovered_page_count": discovered_page_count,
            "skipped_page_count": sum(1 for row in failures if row.get("status") == "skipped"),
            "failure_count": len(failures),
            "failures": failures,
            "allowed_domains": sorted(allowed_domains),
            "generated_at": _now_iso(),
        }
    )
    write_json(output.with_suffix(".summary.json"), summary)
    return summary


def _snippet_budget_settings(config: dict[str, Any], *, profile: str) -> dict[str, int]:
    metadata = dict(config.get("metadata", {}))
    default_multiplier = 3 if profile == "large" else 1
    multiplier = max(1, int(metadata.get("snippet_multiplier", default_multiplier) or default_multiplier))
    default_cap = 12 if profile == "large" else 8
    cap = max(1, int(metadata.get("max_snippets_cap", default_cap) or default_cap))
    return {"multiplier": multiplier, "cap": cap}


def _apply_snippet_budget(
    pages: list[CorpusPageConfig],
    *,
    settings: dict[str, int],
) -> list[CorpusPageConfig]:
    multiplier = max(1, int(settings.get("multiplier", 1) or 1))
    cap = max(1, int(settings.get("cap", 8) or 8))
    if multiplier == 1:
        return pages

    scaled: list[CorpusPageConfig] = []
    for page in pages:
        scaled.append(
            CorpusPageConfig(
                provider=page.provider,
                title=page.title,
                url=page.url,
                source_type=page.source_type,
                content_kind=page.content_kind,
                focus_terms=page.focus_terms[:],
                section_keywords=page.section_keywords[:],
                page_keywords=page.page_keywords[:],
                path_hints=page.path_hints[:],
                max_snippets=min(cap, max(1, page.max_snippets * multiplier)),
                discovered_from=page.discovered_from,
            )
        )
    return scaled


def _refresh_wikipedia_docs(
    rows: list[Any],
    *,
    api: str,
    cache_root: Path,
    session: requests.Session,
    allowed_domains: set[str],
) -> tuple[list[SourceDoc], list[dict[str, Any]]]:
    _validate_whitelisted_url(api, allowed_domains)
    pages = [_parse_page_config("wikipedia", row) for row in rows]
    docs: list[SourceDoc] = []
    failures: list[dict[str, Any]] = []
    for page in pages:
        if not page.title:
            continue
        try:
            payload = _load_or_fetch_wikipedia_page(
                page.title,
                api=api,
                cache_root=cache_root,
                session=session,
                include_discovery_fields=False,
            )
        except Exception as exc:
            failures.append(_page_failure(page, reason=str(exc), status="failed"))
            continue
        built = _build_wikipedia_docs(page, payload)
        if not built:
            failures.append(_page_failure(page, reason="filtered_or_empty", status="skipped"))
            continue
        docs.extend(built)
    return docs, failures


def _refresh_html_docs(
    rows: list[Any],
    *,
    provider: str,
    cache_root: Path,
    session: requests.Session,
    allowed_domains: set[str],
) -> tuple[list[SourceDoc], list[dict[str, Any]]]:
    pages = [_parse_page_config(provider, row) for row in rows]
    docs: list[SourceDoc] = []
    failures: list[dict[str, Any]] = []
    for page in pages:
        if not page.url:
            continue
        try:
            _validate_whitelisted_url(page.url, allowed_domains)
            payload = _load_or_fetch_html_page(page, cache_root=cache_root, session=session)
        except Exception as exc:
            failures.append(_page_failure(page, reason=str(exc), status="failed"))
            continue
        built = _build_html_docs(page, payload)
        if not built:
            failures.append(_page_failure(page, reason="filtered_or_empty", status="skipped"))
            continue
        docs.extend(built)
    return docs, failures


def _refresh_pdf_docs(
    rows: list[Any],
    *,
    provider: str,
    cache_root: Path,
    session: requests.Session,
    allowed_domains: set[str],
) -> tuple[list[SourceDoc], list[dict[str, Any]]]:
    pages = [_parse_page_config(provider, row) for row in rows]
    docs: list[SourceDoc] = []
    failures: list[dict[str, Any]] = []
    for page in pages:
        if not page.url:
            continue
        try:
            _validate_whitelisted_url(page.url, allowed_domains)
            payload = _load_or_fetch_pdf_page(page, cache_root=cache_root, session=session)
        except Exception as exc:
            failures.append(_page_failure(page, reason=str(exc), status="failed"))
            continue
        built = _build_pdf_docs(page, payload)
        if not built:
            failures.append(_page_failure(page, reason="filtered_or_empty", status="skipped"))
            continue
        docs.extend(built)
    return docs, failures


def _merge_page_configs(*groups: list[CorpusPageConfig]) -> list[CorpusPageConfig]:
    merged: list[CorpusPageConfig] = []
    seen: set[tuple[str, str]] = set()
    for group in groups:
        for page in group:
            key = (
                page.provider,
                normalize_name(page.url or page.title),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(page)
    return merged


def _discover_wikipedia_pages(
    seed_pages: list[CorpusPageConfig],
    *,
    api: str,
    cache_root: Path,
    session: requests.Session,
    allowed_domains: set[str],
    settings: dict[str, Any],
) -> tuple[list[CorpusPageConfig], list[dict[str, Any]]]:
    discovered: list[CorpusPageConfig] = []
    failures: list[dict[str, Any]] = []
    seen_titles = {normalize_name(page.title) for page in seed_pages if page.title}
    global_terms = {
        normalize_name(term)
        for page in seed_pages
        for term in [page.title, *page.focus_terms, *page.section_keywords]
        if normalize_name(term)
    }
    global_terms.update(_WIKIPEDIA_DISCOVERY_KEYWORDS)
    max_total = max(0, int(settings.get("max_total", _DISCOVERY_DEFAULTS["wikipedia"]["max_total"]) or 0))
    max_per_seed = max(0, int(settings.get("max_per_seed", _DISCOVERY_DEFAULTS["wikipedia"]["max_per_seed"]) or 0))

    for page in seed_pages:
        if len(discovered) >= max_total:
            break
        if not page.title:
            continue
        try:
            payload = _load_or_fetch_wikipedia_page(
                page.title,
                api=api,
                cache_root=cache_root,
                session=session,
                include_discovery_fields=True,
            )
        except Exception as exc:
            failures.append(_page_failure(page, reason=f"discovery_seed_failed:{exc}", status="failed"))
            continue
        ranked: list[tuple[tuple[int, int, str], str]] = []
        for title in payload.get("links", []):
            normalized_title = normalize_name(title)
            if not normalized_title or normalized_title in seen_titles:
                continue
            if _is_disambiguation_or_listing(title, title, {}):
                continue
            if _is_low_signal_wikipedia_title(title):
                continue
            score = _wikipedia_discovery_score(
                title,
                seed_page=page,
                categories=list(payload.get("categories", [])),
                global_terms=global_terms,
            )
            if score < 3:
                continue
            ranked.append(((score, -len(normalized_title), normalized_title), title))
        ranked.sort(key=lambda item: (-item[0][0], item[0][1], item[0][2]))
        for _, title in ranked[:max_per_seed]:
            normalized_title = normalize_name(title)
            if normalized_title in seen_titles or len(discovered) >= max_total:
                continue
            seen_titles.add(normalized_title)
            discovered.append(
                CorpusPageConfig(
                    provider="wikipedia",
                    title=title,
                    source_type="wikipedia",
                    content_kind="wikipedia",
                    focus_terms=list(dict.fromkeys([*page.focus_terms, page.title, title])),
                    section_keywords=list(dict.fromkeys(page.section_keywords)),
                    max_snippets=max(2, page.max_snippets),
                    discovered_from=page.title,
                )
            )
    return discovered, failures


def _discover_html_pages(
    html_page_configs: dict[str, list[CorpusPageConfig]],
    *,
    cache_root: Path,
    session: requests.Session,
    allowed_domains: set[str],
    settings: dict[str, Any],
) -> tuple[dict[str, list[CorpusPageConfig]], dict[str, list[CorpusPageConfig]], list[dict[str, Any]]]:
    discovered_html: dict[str, list[CorpusPageConfig]] = {
        "official_page": [],
        "archive_page": [],
        "reference_page": [],
    }
    discovered_pdf: dict[str, list[CorpusPageConfig]] = {
        "official_pdf": [],
        "archive_pdf": [],
        "reference_pdf": [],
    }
    failures: list[dict[str, Any]] = []
    max_html_total = max(0, int(settings["html"].get("max_total", _DISCOVERY_DEFAULTS["html"]["max_total"]) or 0))
    max_html_per_seed = max(0, int(settings["html"].get("max_per_seed", _DISCOVERY_DEFAULTS["html"]["max_per_seed"]) or 0))
    max_pdf_total = max(0, int(settings["pdf"].get("max_total", _DISCOVERY_DEFAULTS["pdf"]["max_total"]) or 0))
    seen_urls = {
        normalize_name(page.url)
        for rows in [*html_page_configs.values()]
        for page in rows
        if page.url
    }

    html_count = 0
    pdf_count = 0
    for provider_name, pages in html_page_configs.items():
        for page in pages:
            if html_count >= max_html_total and pdf_count >= max_pdf_total:
                break
            if not page.url:
                continue
            try:
                _validate_whitelisted_url(page.url, allowed_domains)
                payload = _load_or_fetch_html_page(page, cache_root=cache_root, session=session)
            except Exception as exc:
                failures.append(_page_failure(page, reason=f"discovery_seed_failed:{exc}", status="failed"))
                continue
            anchors = _extract_discovery_links(payload.get("html", ""), base_url=page.url)
            ranked: list[tuple[tuple[int, int, str], dict[str, str]]] = []
            for anchor in anchors:
                url = anchor["url"]
                normalized_url = normalize_name(url)
                if not normalized_url or normalized_url in seen_urls:
                    continue
                try:
                    _validate_whitelisted_url(url, allowed_domains)
                except Exception:
                    continue
                if not _same_domain_family(page.url, url):
                    continue
                score = _html_discovery_score(anchor, seed_page=page)
                if score < 3:
                    continue
                ranked.append(((score, -len(anchor["label"]), normalized_url), anchor))
            ranked.sort(key=lambda item: (-item[0][0], item[0][1], item[0][2]))
            accepted = 0
            for _, anchor in ranked:
                if accepted >= max_html_per_seed:
                    break
                url = anchor["url"]
                normalized_url = normalize_name(url)
                if normalized_url in seen_urls:
                    continue
                is_pdf = url.casefold().endswith(".pdf") or ".pdf?" in url.casefold()
                target_provider = _pdf_provider_for_page_provider(provider_name) if is_pdf else provider_name
                if is_pdf and pdf_count >= max_pdf_total:
                    continue
                if not is_pdf and html_count >= max_html_total:
                    continue
                config = CorpusPageConfig(
                    provider=target_provider,
                    title=anchor["label"] or _derive_page_title_from_url(url),
                    url=url,
                    source_type=_PROVIDER_TO_SOURCE_TYPE.get(target_provider, target_provider),
                    content_kind=_PROVIDER_TO_CONTENT_KIND.get(target_provider, "html"),
                    focus_terms=list(dict.fromkeys([*page.focus_terms, page.title, anchor["label"]])),
                    section_keywords=list(dict.fromkeys(page.section_keywords)),
                    page_keywords=list(dict.fromkeys([*page.page_keywords, anchor["label"]])),
                    path_hints=list(dict.fromkeys([*page.path_hints, *page.focus_terms])),
                    max_snippets=max(2, page.max_snippets if is_pdf else page.max_snippets),
                    discovered_from=page.display_title,
                )
                if is_pdf:
                    discovered_pdf[target_provider].append(config)
                    pdf_count += 1
                else:
                    discovered_html[target_provider].append(config)
                    html_count += 1
                seen_urls.add(normalized_url)
                accepted += 1
    return discovered_html, discovered_pdf, failures


def _wikipedia_discovery_score(
    title: str,
    *,
    seed_page: CorpusPageConfig,
    categories: list[str],
    global_terms: set[str],
) -> int:
    normalized_title = normalize_name(title)
    score = 0
    if any(keyword in normalized_title for keyword in _WIKIPEDIA_DISCOVERY_KEYWORDS):
        score += 4
    if any(_term_matches(normalized_title, term) for term in global_terms if term):
        score += 3
    if any(
        _term_matches(normalized_title, term)
        for term in map(normalize_name, seed_page.focus_terms + seed_page.section_keywords)
        if term
    ):
        score += 2
    if any("turing" in normalize_name(category) or "comput" in normalize_name(category) or "crypt" in normalize_name(category) for category in categories):
        score += 1
    if re.match(r"^[A-Z][A-Za-z.'-]+(?: [A-Z][A-Za-z.'-]+){1,3}$", title):
        score += 1
    if re.search(r"\b(19|20)\d{2}\b", title):
        score -= 2
    return score


def _is_low_signal_wikipedia_title(title: str) -> bool:
    normalized_title = normalize_name(title)
    raw_title = str(title).casefold()
    if not normalized_title:
        return True
    if any(marker in raw_title for marker in (".edu", ".org", ".com")):
        return True
    if normalized_title.startswith(
        (
            "legacy of ",
            "history of ",
            "list of ",
            "timeline of ",
            "outline of ",
        )
    ):
        return True
    if any(
        phrase in normalized_title
        for phrase in (
            "symposium",
            "celebration",
            "conference",
            "software and technology",
        )
    ):
        return True
    if re.search(r",\s*[A-Z]{2}\b", title):
        return True
    return False


def _term_matches(haystack: str, term: str) -> bool:
    normalized_haystack = f" {normalize_name(haystack)} "
    normalized_term = normalize_name(term)
    if not normalized_term:
        return False
    if len(normalized_term) <= 4 and " " not in normalized_term:
        return f" {normalized_term} " in normalized_haystack
    return normalized_term in normalized_haystack


def _anchor_discovery_text(anchor: dict[str, str]) -> str:
    url = str(anchor.get("url", "")).strip()
    label = str(anchor.get("label", "")).strip()
    parsed = urlparse(url)
    path = unquote(parsed.path or "").replace("/", " ")
    query = unquote(parsed.query or "").replace("&", " ")
    tail = path.rsplit(" ", 1)[-1] if path else ""
    return normalize_name(" ".join(part for part in (label, path, tail, query) if part))


def _is_low_signal_discovery_anchor(anchor: dict[str, str]) -> bool:
    label = normalize_name(str(anchor.get("label", "")))
    url_text = normalize_name(unquote(str(anchor.get("url", ""))))
    if any(label == keyword or label.startswith(f"{keyword} ") for keyword in _LOW_SIGNAL_DISCOVERY_LABELS):
        return True
    if any(
        phrase in url_text
        for phrase in (
            "taxonomy term",
            "search",
            "archive index",
            "images videos",
            "additional info",
            "newsroom media library",
            "contact media relations",
        )
    ):
        return True
    return False


def _html_discovery_score(anchor: dict[str, str], *, seed_page: CorpusPageConfig) -> int:
    haystack = _anchor_discovery_text(anchor)
    raw_url = str(anchor.get("url", "")).strip().casefold()
    if not haystack:
        return 0
    if _is_low_signal_discovery_anchor(anchor):
        return 0
    if any(_term_matches(haystack, keyword) for keyword in _DISCOVERY_NEGATIVE_KEYWORDS):
        return 0
    score = 0
    focused_match = any(
        _term_matches(haystack, term)
        for term in map(
            normalize_name,
            [*seed_page.focus_terms, *seed_page.section_keywords, *seed_page.page_keywords, *seed_page.path_hints, seed_page.title],
        )
        if term
    )
    if raw_url.endswith(".pdf") or ".pdf?" in raw_url:
        score += 2
    if any(_term_matches(haystack, keyword) for keyword in _DISCOVERY_PATH_KEYWORDS):
        score += 3
    if focused_match:
        score += 3
    if any(
        _term_matches(haystack, term)
        for term in map(normalize_name, [seed_page.title, *seed_page.focus_terms, *seed_page.page_keywords])
        if term
    ):
        score += 1
    if not focused_match and not (raw_url.endswith(".pdf") or ".pdf?" in raw_url):
        return 0
    return score


def _extract_discovery_links(html: str, *, base_url: str) -> list[dict[str, str]]:
    anchors: list[dict[str, str]] = []
    for match in _ANCHOR_RE.finditer(html):
        href = str(match.group("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        label = _strip_html(match.group("label") or "").strip()
        url = urljoin(base_url, href)
        anchors.append({"url": url, "label": label})
    return anchors


def _same_domain_family(left: str, right: str) -> bool:
    left_host = (urlparse(left).hostname or "").casefold()
    right_host = (urlparse(right).hostname or "").casefold()
    if not left_host or not right_host:
        return False
    if left_host == right_host:
        return True
    return left_host.endswith(f".{right_host}") or right_host.endswith(f".{left_host}")


def _pdf_provider_for_page_provider(provider_name: str) -> str:
    return {
        "official_page": "official_pdf",
        "archive_page": "archive_pdf",
        "reference_page": "reference_pdf",
    }.get(provider_name, "reference_pdf")


def _derive_page_title_from_url(url: str) -> str:
    path = urlparse(url).path.rsplit("/", 1)[-1]
    path = re.sub(r"\.pdf$", "", path, flags=re.IGNORECASE)
    path = re.sub(r"[-_]+", " ", path).strip()
    if not path:
        return url
    return re.sub(r"\s+", " ", path).strip().title()


def _parse_page_config(provider: str, row: Any) -> CorpusPageConfig:
    if isinstance(row, CorpusPageConfig):
        return row
    if isinstance(row, str):
        return CorpusPageConfig(
            provider=provider,
            title=row if provider == "wikipedia" else "",
            url=row if provider != "wikipedia" else "",
            source_type=_PROVIDER_TO_SOURCE_TYPE.get(provider, provider),
            content_kind=_PROVIDER_TO_CONTENT_KIND.get(provider, "html"),
        )
    return CorpusPageConfig(
        provider=provider,
        title=str(row.get("title", "")).strip(),
        url=str(row.get("url", "")).strip(),
        source_type=_PROVIDER_TO_SOURCE_TYPE.get(provider, provider),
        content_kind=_PROVIDER_TO_CONTENT_KIND.get(provider, "html"),
        focus_terms=[str(term).strip() for term in list(row.get("focus_terms", [])) if str(term).strip()],
        section_keywords=[str(term).strip() for term in list(row.get("section_keywords", [])) if str(term).strip()],
        page_keywords=[str(term).strip() for term in list(row.get("page_keywords", [])) if str(term).strip()],
        path_hints=[str(term).strip() for term in list(row.get("path_hints", [])) if str(term).strip()],
        max_snippets=max(1, int(row.get("max_snippets", 3) or 3)),
        discovered_from=str(row.get("discovered_from", "")).strip(),
    )


def _wikipedia_page_url(title: str) -> str:
    slug = quote(title.replace(" ", "_"), safe="():,")
    return f"https://en.wikipedia.org/wiki/{slug}"


def _load_or_fetch_wikipedia_page(
    title: str,
    *,
    api: str,
    cache_root: Path,
    session: requests.Session,
    include_discovery_fields: bool,
) -> dict[str, Any]:
    cache_key = f"{title}|{'discovery' if include_discovery_fields else 'docs'}"
    raw_cache_path = _cache_path(cache_root, "raw", "wikipedia", cache_key, ".json")
    html_raw_cache_path = _cache_path(cache_root, "raw", "wikipedia_html", cache_key, ".html")
    parsed_cache_path = _cache_path(cache_root, "parsed", "wikipedia", cache_key, ".json")
    legacy_raw_cache_path = _cache_path(cache_root, "raw", "wikipedia", title, ".json")
    legacy_parsed_cache_path = _cache_path(cache_root, "parsed", "wikipedia", title, ".json")
    cached = read_json(parsed_cache_path, default=None)
    if cached:
        return cached
    raw_cached = read_json(raw_cache_path, default=None)
    if raw_cached:
        parsed_payload = _parse_wikipedia_payload(title, raw_cached)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    if html_raw_cache_path.exists():
        return _load_or_fetch_wikipedia_html_page(
            title,
            cache_root=cache_root,
            raw_cache_path=html_raw_cache_path,
            parsed_cache_path=parsed_cache_path,
            session=session,
        )
    legacy_cached = read_json(legacy_parsed_cache_path, default=None)
    if legacy_cached:
        write_json(parsed_cache_path, legacy_cached)
        return legacy_cached
    legacy_raw_cached = read_json(legacy_raw_cache_path, default=None)
    if legacy_raw_cached:
        parsed_payload = _parse_wikipedia_payload(title, legacy_raw_cached)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    try:
        raw_payload = _fetch_wikipedia_page(
            title,
            api=api,
            session=session,
            include_discovery_fields=include_discovery_fields,
        )
        write_json(raw_cache_path, raw_payload)
        parsed_payload = _parse_wikipedia_payload(title, raw_payload)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    except Exception as exc:
        if not include_discovery_fields:
            try:
                html_payload = _load_or_fetch_wikipedia_html_page(
                    title,
                    cache_root=cache_root,
                    raw_cache_path=html_raw_cache_path,
                    parsed_cache_path=parsed_cache_path,
                    session=session,
                )
                return html_payload
            except Exception:
                pass
        raise exc


def _fetch_wikipedia_page(
    title: str,
    *,
    api: str,
    session: requests.Session,
    include_discovery_fields: bool,
) -> dict[str, Any]:
    params = {
        "action": "query",
        "prop": "extracts|info|pageprops",
        "redirects": 1,
        "titles": title,
        "explaintext": 1,
        "inprop": "url",
        "ppprop": "disambiguation",
        "format": "json",
        "formatversion": 2,
    }
    if include_discovery_fields:
        params.update(
            {
                "prop": "extracts|info|pageprops|links|categories",
                "pllimit": "max",
                "plnamespace": 0,
                "cllimit": "max",
                "clshow": "!hidden",
            }
        )
    try:
        response = session.get(
            api,
            params=params,
            timeout=(_REQUEST_CONNECT_TIMEOUT, _REQUEST_READ_TIMEOUT),
        )
        response.raise_for_status()
        return response.json()
    except requests.RequestException:
        payload = _curl_fetch_text(_prepare_url(api, params), max_time=_CURL_TEXT_MAX_TIME)
        return json.loads(payload.decode("utf-8"))


def _parse_wikipedia_payload(title: str, payload: dict[str, Any]) -> dict[str, Any]:
    pages = payload.get("query", {}).get("pages", [])
    page = next((row for row in pages if not row.get("missing")), None)
    if not page:
        raise requests.RequestException(f"Wikipedia page not found for {title}")
    return {
        "title": page.get("title", title),
        "url": page.get("fullurl") or f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
        "extract": page.get("extract", ""),
        "pageprops": page.get("pageprops", {}),
        "links": [str(row.get("title", "")).strip() for row in list(page.get("links", [])) if str(row.get("title", "")).strip()],
        "categories": [str(row.get("title", "")).strip() for row in list(page.get("categories", [])) if str(row.get("title", "")).strip()],
        "retrieved_at": _now_iso(),
    }


def _load_or_fetch_wikipedia_html_page(
    title: str,
    *,
    cache_root: Path,
    raw_cache_path: Path,
    parsed_cache_path: Path,
    session: requests.Session,
) -> dict[str, Any]:
    if raw_cache_path.exists():
        html = raw_cache_path.read_text(encoding="utf-8")
        parsed_payload = _parse_wikipedia_html_payload(title, html)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    html = _fetch_wikipedia_html_page(title, session=session)
    raw_cache_path.write_text(html, encoding="utf-8")
    parsed_payload = _parse_wikipedia_html_payload(title, html)
    write_json(parsed_cache_path, parsed_payload)
    return parsed_payload


def _fetch_wikipedia_html_page(title: str, *, session: requests.Session) -> str:
    url = _wikipedia_page_url(title)
    try:
        response = session.get(url, timeout=(_REQUEST_CONNECT_TIMEOUT, _REQUEST_READ_TIMEOUT))
        response.raise_for_status()
        return response.text
    except requests.RequestException:
        return _curl_fetch_text(url, max_time=_CURL_TEXT_MAX_TIME).decode("utf-8", errors="replace")


def _parse_wikipedia_html_payload(title: str, html: str) -> dict[str, Any]:
    page_url = _wikipedia_page_url(title)
    page_title = _extract_html_title(html, fallback=title)
    page_title = re.sub(r"\s*-\s*Wikipedia.*$", "", page_title).strip() or title
    return {
        "title": page_title,
        "url": page_url,
        "html": html,
        "pageprops": {},
        "links": [],
        "categories": [],
        "retrieved_at": _now_iso(),
    }


def _load_or_fetch_html_page(
    page: CorpusPageConfig,
    *,
    cache_root: Path,
    session: requests.Session,
) -> dict[str, Any]:
    raw_cache_path = _cache_path(cache_root, "raw", page.provider, page.cache_key, ".html")
    parsed_cache_path = _cache_path(cache_root, "parsed", page.provider, page.cache_key, ".json")
    cached = read_json(parsed_cache_path, default=None)
    if cached:
        return cached
    if raw_cache_path.exists():
        html = raw_cache_path.read_text(encoding="utf-8")
        parsed_payload = _parse_html_payload(page, html)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    try:
        html = _fetch_html(page, session=session)
        raw_cache_path.write_text(html, encoding="utf-8")
        parsed_payload = _parse_html_payload(page, html)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    except Exception:
        raise


def _fetch_html(page: CorpusPageConfig, *, session: requests.Session) -> str:
    try:
        response = session.get(page.url, timeout=(_REQUEST_CONNECT_TIMEOUT, _REQUEST_READ_TIMEOUT))
        response.raise_for_status()
        return response.text
    except requests.RequestException:
        return _curl_fetch_text(page.url, max_time=_CURL_TEXT_MAX_TIME).decode("utf-8", errors="replace")


def _parse_html_payload(page: CorpusPageConfig, html: str) -> dict[str, Any]:
    return {
        "title": _extract_html_title(html, fallback=page.display_title),
        "url": page.url,
        "html": html,
        "retrieved_at": _now_iso(),
    }


def _load_or_fetch_pdf_page(
    page: CorpusPageConfig,
    *,
    cache_root: Path,
    session: requests.Session,
) -> dict[str, Any]:
    raw_cache_path = _cache_path(cache_root, "raw", page.provider, page.cache_key, ".pdf")
    parsed_cache_path = _cache_path(cache_root, "parsed", page.provider, page.cache_key, ".json")
    cached = read_json(parsed_cache_path, default=None)
    if cached:
        return cached
    if raw_cache_path.exists():
        parsed_payload = _parse_pdf_payload(page, raw_cache_path.read_bytes())
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    try:
        pdf_bytes = _fetch_pdf_bytes(page, session=session)
        raw_cache_path.write_bytes(pdf_bytes)
        parsed_payload = _parse_pdf_payload(page, pdf_bytes)
        write_json(parsed_cache_path, parsed_payload)
        return parsed_payload
    except Exception:
        raise


def _fetch_pdf_bytes(page: CorpusPageConfig, *, session: requests.Session) -> bytes:
    try:
        response = session.get(page.url, timeout=(_REQUEST_CONNECT_TIMEOUT, _REQUEST_READ_TIMEOUT))
        response.raise_for_status()
        return response.content
    except requests.RequestException:
        return _curl_fetch_binary(page.url, max_time=_CURL_BINARY_MAX_TIME)


def _parse_pdf_payload(page: CorpusPageConfig, pdf_bytes: bytes) -> dict[str, Any]:
    if PdfReader is None:
        raise RuntimeError("pypdf is not installed")

    reader = PdfReader(BytesIO(pdf_bytes))
    pages: list[dict[str, Any]] = []
    for index, pdf_page in enumerate(reader.pages, start=1):
        text = " ".join((pdf_page.extract_text() or "").split())
        if len(text) < 80:
            continue
        pages.append(
            {
                "page_number": index,
                "page_label": f"第 {index} 页",
                "text": text,
            }
        )
    if not pages:
        raise ValueError("no_extractable_text")

    title = str(getattr(getattr(reader, "metadata", None), "title", "") or page.display_title)
    return {
        "title": title,
        "url": page.url,
        "pages": pages,
        "retrieved_at": _now_iso(),
    }


def _build_wikipedia_docs(page: CorpusPageConfig, payload: dict[str, Any]) -> list[SourceDoc]:
    title = str(payload.get("title") or page.title)
    url = str(payload.get("url") or _wikipedia_page_url(title))
    retrieved_at = str(payload.get("retrieved_at") or _now_iso())
    html = str(payload.get("html", "")).strip()
    extract = str(payload.get("extract", ""))
    if html:
        plain_text = _plain_text_from_html(html)
        if _is_disambiguation_or_listing(title, plain_text, payload.get("pageprops", {})) or _looks_like_error_page(title, plain_text):
            return []
        sections = _extract_html_sections(html)
    else:
        if _is_disambiguation_or_listing(title, extract, payload.get("pageprops", {})):
            return []
        sections = _extract_wikipedia_sections(extract)
    snippets = _select_snippets(
        sections,
        focus_terms=page.focus_terms,
        section_keywords=page.section_keywords,
        limit=page.max_snippets,
        include_lead=True,
    )
    return _docs_from_snippets(
        source_type=page.source_type,
        title=title,
        url=url,
        retrieved_at=retrieved_at,
        snippets=snippets,
        metadata={
            "page_title": title,
            "provider": page.provider,
            "content_kind": page.content_kind,
            "discovered_from": page.discovered_from,
        },
    )


def _build_html_docs(page: CorpusPageConfig, payload: dict[str, Any]) -> list[SourceDoc]:
    title = str(payload.get("title") or page.display_title)
    url = str(payload.get("url") or page.url)
    html = str(payload.get("html", ""))
    retrieved_at = str(payload.get("retrieved_at") or _now_iso())
    plain_text = _plain_text_from_html(html)
    if _is_disambiguation_or_listing(title, plain_text, {}) or _looks_like_error_page(title, plain_text):
        return []
    sections = _extract_html_sections(html)
    snippets = _select_snippets(
        sections,
        focus_terms=page.focus_terms,
        section_keywords=page.section_keywords,
        limit=page.max_snippets,
        include_lead=True,
    )
    return _docs_from_snippets(
        source_type=page.source_type,
        title=title,
        url=url,
        retrieved_at=retrieved_at,
        snippets=snippets,
        metadata={
            "page_title": title,
            "provider": page.provider,
            "content_kind": page.content_kind,
            "discovered_from": page.discovered_from,
        },
    )


def _build_pdf_docs(page: CorpusPageConfig, payload: dict[str, Any]) -> list[SourceDoc]:
    title = str(payload.get("title") or page.display_title)
    url = str(payload.get("url") or page.url)
    pages = list(payload.get("pages", []))
    retrieved_at = str(payload.get("retrieved_at") or _now_iso())
    snippets = _select_pdf_snippets(
        pages,
        focus_terms=page.focus_terms,
        page_keywords=page.page_keywords or page.section_keywords,
        limit=page.max_snippets,
    )
    return _docs_from_snippets(
        source_type=page.source_type,
        title=title,
        url=url,
        retrieved_at=retrieved_at,
        snippets=snippets,
        metadata={
            "page_title": title,
            "provider": page.provider,
            "content_kind": page.content_kind,
            "discovered_from": page.discovered_from,
        },
    )


def _extract_wikipedia_sections(extract: str) -> list[dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_heading = "Overview"
    current_paragraphs: list[str] = []
    for raw in extract.splitlines():
        line = " ".join(raw.strip().split())
        if not line:
            continue
        heading_match = _WIKI_HEADING_RE.match(line)
        if heading_match:
            if current_paragraphs:
                sections.append({"heading": current_heading, "paragraphs": current_paragraphs[:]})
            current_heading = heading_match.group("title").strip() or "Overview"
            current_paragraphs = []
            continue
        if len(line) < 24 and not line.endswith("."):
            continue
        current_paragraphs.append(line)
    if current_paragraphs:
        sections.append({"heading": current_heading, "paragraphs": current_paragraphs[:]})
    return sections


def _extract_html_sections(html: str) -> list[dict[str, Any]]:
    cleaned = _COMMENT_RE.sub(" ", html)
    cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
    cleaned = _HTML_HEADING_RE.sub(lambda match: f"\n[[HEADING:{_strip_html(match.group(2))}]]\n", cleaned)
    for tag in ("</p>", "</li>", "</div>", "</section>", "</article>", "<br>", "<br/>", "<br />"):
        cleaned = cleaned.replace(tag, "\n")
    text = html_lib.unescape(_HTML_TAG_RE.sub(" ", cleaned))
    sections: list[dict[str, Any]] = []
    current_heading = "Overview"
    current_paragraphs: list[str] = []
    for raw in text.splitlines():
        line = " ".join(raw.strip().split())
        if not line:
            continue
        if line.startswith("[[HEADING:") and line.endswith("]]"):
            if current_paragraphs:
                sections.append({"heading": current_heading, "paragraphs": current_paragraphs[:]})
            current_heading = line[len("[[HEADING:") : -2].strip() or "Overview"
            current_paragraphs = []
            continue
        if _looks_like_boilerplate(line):
            continue
        if len(line) < 40 and not line.endswith("."):
            continue
        current_paragraphs.append(line)
    if current_paragraphs:
        sections.append({"heading": current_heading, "paragraphs": current_paragraphs[:]})
    return sections


def _select_snippets(
    sections: list[dict[str, Any]],
    *,
    focus_terms: list[str],
    section_keywords: list[str],
    limit: int,
    include_lead: bool,
) -> list[dict[str, Any]]:
    if not sections:
        return []

    normalized_focus = [normalize_name(term) for term in focus_terms if normalize_name(term)]
    normalized_section_keywords = [normalize_name(term) for term in section_keywords if normalize_name(term)]
    selected: list[dict[str, Any]] = []

    if include_lead:
        lead_section = sections[0]
        lead_paragraph = next((paragraph for paragraph in lead_section.get("paragraphs", []) if paragraph), "")
        lead_text = _truncate_paragraph(lead_paragraph)
        if lead_text:
            selected.append(
                {
                    "kind": "lead",
                    "heading": str(lead_section.get("heading") or "Overview"),
                    "text": lead_text,
                }
            )

    ranked: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    running_index = 0
    for section in sections:
        heading = str(section.get("heading") or "Overview")
        heading_key = normalize_name(heading)
        for paragraph in list(section.get("paragraphs", [])):
            for chunk in _paragraph_chunks(paragraph):
                normalized_snippet = normalize_name(chunk)
                focus_hits = sum(1 for term in normalized_focus if term and term in normalized_snippet)
                section_hits = sum(1 for term in normalized_section_keywords if term and (term in heading_key or term in normalized_snippet))
                relation_density = _relation_density(chunk)
                position_bias = max(0, 24 - running_index)
                ranked.append(
                    (
                        (focus_hits, section_hits, relation_density, position_bias),
                        {
                            "kind": "focus",
                            "heading": heading,
                            "text": chunk,
                        },
                    )
                )
                running_index += 1

    ranked.sort(
        key=lambda item: (
            -item[0][0],
            -item[0][1],
            -item[0][2],
            -item[0][3],
            item[1]["heading"],
            item[1]["text"],
        )
    )

    seen: set[str] = {normalize_name(row["text"]) for row in selected}
    for score, row in ranked:
        if len(selected) >= limit:
            break
        if selected and row["text"] == selected[0]["text"]:
            continue
        if normalized_focus and score[0] == 0 and score[1] == 0 and len(selected) > 0:
            continue
        key = normalize_name(row["text"])
        if not key or key in seen:
            continue
        seen.add(key)
        selected.append(row)

    if len(selected) < limit:
        for _, row in ranked:
            if len(selected) >= limit:
                break
            key = normalize_name(row["text"])
            if not key or key in seen:
                continue
            seen.add(key)
            selected.append(row)

    finalized: list[dict[str, Any]] = []
    for index, row in enumerate(selected):
        finalized.append(
            {
                **row,
                "kind": "lead" if include_lead and index == 0 else f"focus_{index}",
            }
        )
    return finalized[:limit]


def _select_pdf_snippets(
    pages: list[dict[str, Any]],
    *,
    focus_terms: list[str],
    page_keywords: list[str],
    limit: int,
) -> list[dict[str, Any]]:
    normalized_focus = [normalize_name(term) for term in focus_terms if normalize_name(term)]
    normalized_keywords = [normalize_name(term) for term in page_keywords if normalize_name(term)]
    ranked: list[tuple[tuple[int, int, int, int], dict[str, Any]]] = []
    for position, page in enumerate(pages):
        page_number = int(page.get("page_number", position + 1) or position + 1)
        page_label = str(page.get("page_label") or f"第 {page_number} 页")
        page_text = str(page.get("text", "")).strip()
        if len(page_text) < 80:
            continue
        normalized_label = normalize_name(page_label)
        for chunk in _paragraph_chunks(page_text, max_sentences=2, max_chars=560):
            normalized_snippet = normalize_name(chunk)
            focus_hits = sum(1 for term in normalized_focus if term and term in normalized_snippet)
            keyword_hits = sum(1 for term in normalized_keywords if term and (term in normalized_snippet or term in normalized_label))
            relation_density = _relation_density(chunk)
            position_bias = max(0, 32 - page_number)
            ranked.append(
                (
                    (focus_hits, keyword_hits, relation_density, position_bias),
                    {
                        "kind": f"page_{page_number}",
                        "heading": page_label,
                        "text": chunk,
                        "page_number": page_number,
                        "page_label": page_label,
                    },
                )
            )

    ranked.sort(
        key=lambda item: (
            -item[0][0],
            -item[0][1],
            -item[0][2],
            -item[0][3],
            item[1]["page_number"],
            item[1]["text"],
        )
    )

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for score, row in ranked:
        if len(selected) >= limit:
            break
        if normalized_focus and score[0] == 0 and score[1] == 0:
            continue
        key = normalize_name(row["text"])
        if not key or key in seen:
            continue
        seen.add(key)
        selected.append(row)

    if len(selected) < limit:
        for _, row in ranked:
            if len(selected) >= limit:
                break
            key = normalize_name(row["text"])
            if not key or key in seen:
                continue
            seen.add(key)
            selected.append(row)
    return selected[:limit]


def _truncate_paragraph(text: str, *, max_sentences: int = 3, max_chars: int = 540) -> str:
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return ""
    sentences = [sentence.strip() for sentence in _SENTENCE_SPLIT_RE.split(cleaned) if sentence.strip()]
    if not sentences:
        return cleaned[:max_chars].strip()

    selected: list[str] = []
    char_count = 0
    for sentence in sentences:
        prospective = char_count + len(sentence) + (1 if selected else 0)
        if selected and prospective > max_chars:
            break
        selected.append(sentence)
        char_count = prospective
        if len(selected) >= max_sentences:
            break
    return " ".join(selected).strip()


def _paragraph_chunks(text: str, *, max_sentences: int = 2, max_chars: int = 360) -> list[str]:
    cleaned = " ".join(text.strip().split())
    if not cleaned:
        return []
    sentences = [sentence.strip() for sentence in _SENTENCE_SPLIT_RE.split(cleaned) if sentence.strip()]
    if not sentences:
        truncated = cleaned[:max_chars].strip()
        return [truncated] if truncated else []

    chunks: list[str] = []
    current: list[str] = []
    current_chars = 0
    for sentence in sentences:
        prospective = current_chars + len(sentence) + (1 if current else 0)
        if current and (len(current) >= max_sentences or prospective > max_chars):
            chunk = " ".join(current).strip()
            if chunk:
                chunks.append(chunk)
            current = [sentence]
            current_chars = len(sentence)
            continue
        current.append(sentence)
        current_chars = prospective
    if current:
        chunk = " ".join(current).strip()
        if chunk:
            chunks.append(chunk)
    return chunks or [_truncate_paragraph(cleaned, max_sentences=max_sentences, max_chars=max_chars)]


def _docs_from_snippets(
    *,
    source_type: str,
    title: str,
    url: str,
    retrieved_at: str,
    snippets: list[dict[str, Any]],
    metadata: dict[str, Any],
) -> list[SourceDoc]:
    docs: list[SourceDoc] = []
    for index, snippet in enumerate(snippets):
        snippet_kind = str(snippet.get("kind", "lead"))
        heading = str(snippet.get("heading", ""))
        label = _snippet_label(index, heading)
        snippet_metadata = {
            **metadata,
            "heading": heading,
            "snippet_kind": snippet_kind,
        }
        if "page_number" in snippet:
            snippet_metadata["page_number"] = int(snippet["page_number"])
        if "page_label" in snippet:
            snippet_metadata["page_label"] = str(snippet["page_label"])
        docs.append(
            SourceDoc(
                id=stable_id(
                    "source_doc",
                    source_type,
                    url or title,
                    snippet_kind,
                    snippet_metadata.get("page_number"),
                    snippet.get("text", ""),
                ),
                title=f"{title} / {label}",
                text=str(snippet.get("text", "")),
                source_type=source_type,
                url=url,
                retrieved_at=retrieved_at,
                metadata=snippet_metadata,
            )
        )
    return docs


def _snippet_label(index: int, heading: str) -> str:
    if index == 0:
        return "简介"
    normalized_heading = normalize_name(heading)
    if heading and normalized_heading not in {"overview", "lead"}:
        return heading
    return f"补充 {index}"


def _dedupe_docs(docs: list[SourceDoc]) -> list[SourceDoc]:
    deduped: list[SourceDoc] = []
    seen: set[tuple[str, str, str]] = set()
    for doc in docs:
        key = (doc.source_type, normalize_name(doc.title), normalize_name(doc.text))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(doc)
    return deduped


def _annotate_source_doc(doc: SourceDoc, *, profile: str) -> SourceDoc:
    metadata = dict(doc.metadata)
    metadata.setdefault("corpus_profile", profile)
    metadata.setdefault("provider", _doc_provider(doc))
    metadata.setdefault("content_kind", _doc_content_kind(doc))
    return SourceDoc(
        id=doc.id,
        title=doc.title,
        text=doc.text,
        source_type=doc.source_type,
        url=doc.url,
        retrieved_at=doc.retrieved_at,
        metadata=metadata,
    )


def _resolve_profile(docs: list[SourceDoc], *, fallback_profile: str | None = None) -> str:
    profile_counts = Counter(
        str(doc.metadata.get("corpus_profile")).strip()
        for doc in docs
        if str(doc.metadata.get("corpus_profile", "")).strip()
    )
    if profile_counts:
        return sorted(profile_counts.items(), key=lambda item: (-item[1], item[0]))[0][0]
    if docs and {doc.source_type for doc in docs} == {"local_seed"}:
        return "seed_only"
    return fallback_profile or "unknown"


def _doc_content_kind(doc: SourceDoc) -> str:
    return str(doc.metadata.get("content_kind") or _CONTENT_KIND_BY_SOURCE_TYPE.get(doc.source_type, "html"))


def _doc_provider(doc: SourceDoc) -> str:
    return str(doc.metadata.get("provider") or doc.source_type or "unknown")


def _doc_page_identity(doc: SourceDoc) -> str:
    page_title = str(doc.metadata.get("page_title") or "").strip()
    if page_title:
        return f"{_doc_provider(doc)}|{normalize_name(page_title)}"
    if doc.url:
        return f"{_doc_provider(doc)}|{normalize_name(doc.url)}"
    return ""


def _count_rows(counter: Counter[str], *, key_name: str) -> list[dict[str, Any]]:
    return [
        {key_name: key, "count": count}
        for key, count in sorted(counter.items(), key=lambda item: (-item[1], item[0]))
    ]


def _page_failure(page: CorpusPageConfig, *, reason: str, status: str) -> dict[str, Any]:
    return {
        "provider": page.provider,
        "source_type": page.source_type,
        "content_kind": page.content_kind,
        "title": page.display_title,
        "url": page.url,
        "status": status,
        "reason": reason,
        "discovered_from": page.discovered_from,
    }


def _cache_path(cache_root: Path, layer: str, provider: str, cache_key: str, suffix: str) -> Path:
    return ensure_dir(cache_root / layer / provider) / f"{stable_id('page', cache_key, length=16)}{suffix}"


def _validate_whitelisted_url(url: str, allowed_domains: set[str]) -> None:
    if not allowed_domains:
        return
    hostname = (urlparse(url).hostname or "").casefold()
    if not hostname:
        raise ValueError(f"missing hostname for {url}")
    if any(hostname == domain or hostname.endswith(f".{domain}") for domain in allowed_domains):
        return
    raise ValueError(f"domain_not_allowed:{hostname}")


def _prepare_url(url: str, params: dict[str, Any]) -> str:
    request = requests.Request("GET", url, params=params)
    prepared = request.prepare()
    if not prepared.url:
        raise ValueError(f"failed_to_prepare_url:{url}")
    return prepared.url


def _curl_fetch_text(url: str, *, max_time: int) -> bytes:
    return _curl_fetch(url, max_time=max_time)


def _curl_fetch_binary(url: str, *, max_time: int) -> bytes:
    return _curl_fetch(url, max_time=max_time)


def _curl_fetch(url: str, *, max_time: int) -> bytes:
    result = subprocess.run(
        [
            "curl",
            "--fail",
            "--silent",
            "--show-error",
            "--location",
            "--ipv4",
            "--compressed",
            "--noproxy",
            "*",
            "--connect-timeout",
            str(_REQUEST_CONNECT_TIMEOUT),
            "--max-time",
            str(max_time),
            "--user-agent",
            "turing-kg/0.1",
            url,
        ],
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise requests.RequestException(stderr or f"curl_exit_{result.returncode}")
    return result.stdout


def _strip_html(value: str) -> str:
    return " ".join(html_lib.unescape(_HTML_TAG_RE.sub(" ", value)).split())


def _extract_html_title(html: str, *, fallback: str) -> str:
    match = _TITLE_RE.search(html)
    if not match:
        return fallback
    title = _strip_html(match.group(1)).strip()
    return title or fallback


def _plain_text_from_html(html: str) -> str:
    cleaned = _COMMENT_RE.sub(" ", html)
    cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
    return " ".join(_strip_html(cleaned).split())


def _looks_like_boilerplate(text: str) -> bool:
    normalized = normalize_name(text)
    if not normalized:
        return True
    return normalized.startswith(_BOILERPLATE_PREFIXES)


def _relation_density(text: str) -> int:
    normalized = normalize_name(text)
    return sum(1 for hint in _RELATION_HINTS if hint in normalized)


def _looks_like_error_page(title: str, text: str) -> bool:
    normalized_title = normalize_name(title)
    normalized_text = normalize_name(text[:400])
    return normalized_title.startswith(("error 404", "404", "not found")) or any(
        phrase in normalized_text
        for phrase in (
            "page not found",
            "the page you requested could not be found",
            "error 404",
            "no results found",
        )
    )


def _is_disambiguation_or_listing(title: str, text: str, pageprops: dict[str, Any]) -> bool:
    normalized_title = normalize_name(title)
    normalized_text = normalize_name(text[:320])
    if pageprops and "disambiguation" in pageprops:
        return True
    if "disambiguation" in normalized_title:
        return True
    if normalized_title.startswith(("list of ", "index of ", "outline of ", "category ")):
        return True
    if any(
        phrase in normalized_text
        for phrase in (
            "may refer to",
            "may also refer to",
            "can refer to",
            "this is a list of",
            "the following is a list of",
            "disambiguation page",
        )
    ):
        return True
    return False


def parse_archive_title(html: str, *, fallback: str = "Turing Digital Archive") -> str:
    return _extract_html_title(html, fallback=fallback)
