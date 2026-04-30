from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable

from turing_kg.config import SchemaManager
from turing_kg.io_utils import normalize_name, read_text
from turing_kg.llm import BaseLLMClient, LLMUnavailable, NoopLLMClient
from turing_kg.models import FactCandidate, Mention, SourceDoc, TaxonomyNode
from turing_kg.taxonomy.index import TaxonomyIndex


DATE_RE = re.compile(r"\b(\d{4}(?:-\d{2}(?:-\d{2})?)?)\b")
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]?")
ORG_RE = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9.'&-]*\s+){0,6}(?:University|College|School|Laboratory|Institute|Archive|Society|Agency|Department)\b(?:,\s*[A-Z][A-Za-z0-9.'&-]+)?"
)
PERSON_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}\b")
SYSTEM_RE = re.compile(r"\b(?:[A-Z][A-Za-z0-9.'&-]*\s+){0,4}(?:Engine|Machine|System|Bombe)\b(?:\s+[A-Z0-9]+)?|\b[A-Z]{2,}\b")
QUOTED_RE = re.compile(r"[\"“](?P<text>[^\"”]{2,120})[\"”]")
NAME_TOKEN_RE = re.compile(r"^[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?$")
WORKED_AT_CAPTURE_RE = re.compile(
    r"\bworked (?:at|for)\s+(?:the\s+)?(?P<value>[A-Z][A-Za-z0-9.'&()-]*(?:[\s,]+[A-Z][A-Za-z0-9.'&()-]*){0,6})"
    r"(?=(?:\s+(?:from|between|during|while|where|which|who|that|on|for|to|as|in|and)\b|[.;]|$))",
    re.IGNORECASE,
)
JOINED_ORG_CAPTURE_RE = re.compile(
    r"\bjoined\s+(?:the\s+)?(?P<value>[A-Z][A-Za-z0-9.'&()-]*(?:[\s,]+[A-Z][A-Za-z0-9.'&()-]*){0,8})"
    r"(?=(?:\s+(?:from|between|during|while|where|which|who|that|on|for|to|as|in|with|and|when)\b|[.;]|$))",
    re.IGNORECASE,
)
EXPLICIT_LOCATION_ASSERTION_RE = re.compile(r"\b(?:is|was)\s+located in\b|\bbased in\b", re.IGNORECASE)
ROMAN_NUMERAL_RE = re.compile(r"^[IVXLCDM]{1,6}$")
NON_PERSON_HINTS = {
    "archive",
    "award",
    "college",
    "computing",
    "cypher",
    "engine",
    "game",
    "institute",
    "intelligence",
    "laboratory",
    "machine",
    "numbers",
    "park",
    "school",
    "science",
    "system",
    "university",
    "war",
}
PERSON_BLACKLIST_TOKENS = NON_PERSON_HINTS | {
    "act",
    "british",
    "code",
    "digital",
    "empire",
    "office",
    "george",
    "government",
    "king",
    "mark",
    "official",
    "post",
    "secrets",
    "the",
    "turing",
}
GENERIC_ORG_TOKENS = {
    "academy",
    "agency",
    "archive",
    "center",
    "centre",
    "college",
    "committee",
    "department",
    "division",
    "institute",
    "lab",
    "laboratory",
    "school",
    "service",
    "society",
    "university",
}
STRUCTURAL_SUBJECT_TYPES = ("Organization", "Place", "ArchiveItem")
MENTION_TRIM_CHARS = " ,.;:)"
TYPE_PREFERENCE = {
    "Person": 0,
    "Organization": 1,
    "Place": 2,
    "Event": 3,
    "Publication": 4,
    "Concept": 5,
    "MachineOrSystem": 6,
    "ArchiveItem": 7,
    "HonorOrLegacy": 8,
}


def iter_sentences(text: str) -> list[tuple[str, int, int]]:
    rows = []
    for match in SENTENCE_RE.finditer(text):
        raw_sentence = match.group(0)
        leading = len(raw_sentence) - len(raw_sentence.lstrip())
        trailing = len(raw_sentence) - len(raw_sentence.rstrip())
        sentence = raw_sentence.strip()
        if not sentence:
            continue
        start = match.start() + leading
        end = match.end() - trailing
        rows.append((sentence, start, end))
    return rows


class RuleBasedExtractor:
    def __init__(self, schema: SchemaManager, taxonomy: TaxonomyIndex) -> None:
        self.schema = schema
        self.taxonomy = taxonomy
        self._current_doc: SourceDoc | None = None
        self._mentions: dict[str, Mention] = {}

    def extract(self, doc: SourceDoc) -> tuple[list[FactCandidate], list[Mention]]:
        self._current_doc = doc
        self._mentions = {}
        self._scan_local_mentions(doc)
        facts: list[FactCandidate] = []
        for sentence, sentence_start, _ in iter_sentences(doc.text):
            facts.extend(self._extract_biography(sentence, sentence_start))
            facts.extend(self._extract_education(sentence, sentence_start))
            facts.extend(self._extract_work_and_locations(sentence, sentence_start))
            facts.extend(self._extract_publications_and_concepts(sentence, sentence_start))
            facts.extend(self._extract_collaboration_events_systems(sentence, sentence_start))
            facts.extend(self._extract_alignment_and_source_relations(sentence, sentence_start))
            facts.extend(self._extract_legacy(sentence, sentence_start))
        return self._dedupe(facts), self._sorted_preferred_mentions(self._mentions.values())

    def scan_mentions(self, doc: SourceDoc) -> list[Mention]:
        self._current_doc = doc
        self._mentions = {}
        self._scan_local_mentions(doc)
        return self._sorted_preferred_mentions(self._mentions.values())

    def mentions_from_facts(self, doc: SourceDoc, facts: list[FactCandidate]) -> list[Mention]:
        mentions = {mention.mention_id: mention for mention in self.scan_mentions(doc)}
        for fact in facts:
            for surface, expected_type in (
                (fact.subject_surface or fact.subject, fact.subject_type),
                (fact.object_surface or fact.object, fact.object_type),
            ):
                mention = self._mention_from_surface(doc, surface, expected_type, detected_by="llm_fact_surface")
                mentions[mention.mention_id] = mention
        return self._sorted_preferred_mentions(mentions.values())

    def _dedupe(self, facts: list[FactCandidate]) -> list[FactCandidate]:
        seen: set[tuple[Any, ...]] = set()
        out: list[FactCandidate] = []
        for fact in facts:
            key = (
                normalize_name(fact.subject),
                fact.relation,
                normalize_name(fact.object),
                json.dumps(fact.qualifiers, sort_keys=True),
                fact.source_doc,
                fact.evidence_span,
            )
            if key in seen:
                continue
            seen.add(key)
            out.append(fact)
        return out

    def _scan_local_mentions(self, doc: SourceDoc) -> None:
        for sentence, sentence_start, _ in iter_sentences(doc.text):
            for expected_type in self.schema.entity_types:
                self._local_mentions(sentence, sentence_start, expected_type)

    def _node_by_mention(self, mention: str, expected_type: str | None = None) -> TaxonomyNode | None:
        matches = self.taxonomy.lookup_alias(mention, expected_type=expected_type)
        if matches:
            mention_key = normalize_name(mention)
            ranked = [self.taxonomy.get(match["node_id"]) for match in matches]
            ranked = [node for node in ranked if node]
            ranked.sort(
                key=lambda node: (
                    0 if normalize_name(node.canonical_name) == mention_key else 1,
                    -float(node.authority_score),
                    -len(node.source_ids),
                    TYPE_PREFERENCE.get(node.type, 99),
                    str(node.node_id),
                )
            )
            if ranked:
                return ranked[0]
        mention_key = normalize_name(mention)
        for node in self.taxonomy.nodes:
            if expected_type and node.type != expected_type:
                continue
            if normalize_name(node.canonical_name) == mention_key:
                return node
        return None

    def _local_mentions(self, sentence: str, sentence_start: int, expected_type: str | None = None) -> list[Mention]:
        mentions: list[Mention] = []
        for node in self.taxonomy.nodes:
            if expected_type and node.type != expected_type:
                continue
            for alias in sorted(node.aliases, key=len, reverse=True):
                pattern = r"(?<![A-Za-z0-9])" + re.escape(alias) + r"(?![A-Za-z0-9])"
                for match in re.finditer(pattern, sentence, flags=re.IGNORECASE):
                    mentions.append(
                        self._register_mention(
                            text=match.group(0),
                            absolute_start=sentence_start + match.start(),
                            absolute_end=sentence_start + match.end(),
                            expected_type=node.type,
                            sentence=sentence,
                            detected_by="taxonomy_alias",
                            node=node,
                        )
                    )
        return mentions

    def _heuristic_mentions(self, sentence: str, sentence_start: int, expected_type: str) -> list[Mention]:
        pattern = None
        if expected_type == "Organization":
            pattern = ORG_RE
        elif expected_type == "Person":
            pattern = PERSON_RE
        elif expected_type == "MachineOrSystem":
            pattern = SYSTEM_RE
        if not pattern:
            return []
        mentions: list[Mention] = []
        for match in pattern.finditer(sentence):
            text = match.group(0)
            node = self._node_by_mention(text, expected_type)
            if not node:
                typed_elsewhere = self._node_by_mention(text)
                if typed_elsewhere and typed_elsewhere.type != expected_type:
                    continue
            if expected_type == "Person" and not self._is_viable_person_text(text, sentence=sentence, node=node):
                continue
            if expected_type == "Organization" and not self._is_viable_organization_text(text, node=node):
                continue
            if expected_type == "MachineOrSystem" and not self._is_viable_machine_text(text, node=node):
                continue
            mentions.append(
                self._register_mention(
                    text=text,
                    absolute_start=sentence_start + match.start(),
                    absolute_end=sentence_start + match.end(),
                    expected_type=expected_type,
                    sentence=sentence,
                    detected_by=f"heuristic_{expected_type.casefold()}",
                    node=node,
                )
            )
        return mentions

    def _mentions_for_type(self, sentence: str, sentence_start: int, expected_type: str) -> list[Mention]:
        mentions = self._local_mentions(sentence, sentence_start, expected_type)
        mentions.extend(self._heuristic_mentions(sentence, sentence_start, expected_type))
        deduped: dict[tuple[int, int, str], Mention] = {}
        for mention in mentions:
            key = (mention.start, mention.end, mention.expected_type)
            current = deduped.get(key)
            if current is None or self._mention_preference_key(mention) > self._mention_preference_key(current):
                deduped[key] = mention
        return sorted(deduped.values(), key=lambda item: (item.start, item.end))

    def _mentions_for_types(self, sentence: str, sentence_start: int, expected_types: Iterable[str]) -> list[Mention]:
        mentions: list[Mention] = []
        for expected_type in expected_types:
            mentions.extend(self._mentions_for_type(sentence, sentence_start, expected_type))
        return self._sorted_preferred_mentions(mentions)

    def _sorted_preferred_mentions(self, mentions: Iterable[Mention]) -> list[Mention]:
        deduped: dict[tuple[int, int, str], Mention] = {}
        for mention in mentions:
            key = (mention.start, mention.end, normalize_name(mention.text))
            current = deduped.get(key)
            if current is None or self._mention_preference_key(mention) > self._mention_preference_key(current):
                deduped[key] = mention
        return sorted(deduped.values(), key=lambda item: (item.start, item.end, TYPE_PREFERENCE.get(item.expected_type, 99), item.expected_type))

    def _is_viable_person_text(self, text: str, *, sentence: str, node: TaxonomyNode | None = None) -> bool:
        if node and node.type == "Person":
            return True
        normalized = normalize_name(text)
        tokens = normalized.split()
        raw_tokens = re.findall(r"[A-Za-z]+(?:['-][A-Za-z]+)?", text)
        if not 2 <= len(tokens) <= 3 or len(raw_tokens) != len(tokens):
            return False
        if tokens[0] == "the":
            return False
        if any(token in PERSON_BLACKLIST_TOKENS for token in tokens):
            return False
        if not all(NAME_TOKEN_RE.fullmatch(token) for token in raw_tokens):
            return False
        return self._context_type_score(text, sentence, "Person") >= 1.5

    def _is_viable_organization_text(self, text: str, *, node: TaxonomyNode | None = None) -> bool:
        if node and node.type == "Organization":
            return True
        normalized = re.sub(r"^the\s+", "", normalize_name(text))
        if not normalized or normalized in GENERIC_ORG_TOKENS:
            return False
        significant = [
            token
            for token in normalized.split()
            if token not in {"a", "an", "and", "at", "for", "in", "of", "on", "the", "to"}
        ]
        if not significant:
            return False
        if len(significant) == 1 and significant[0] in GENERIC_ORG_TOKENS:
            return False
        if len(significant) == 1 and not any(token in GENERIC_ORG_TOKENS for token in significant):
            return False
        if len(significant) < 2 and not any(token in GENERIC_ORG_TOKENS for token in significant):
            return False
        return True

    def _is_viable_machine_text(self, text: str, *, node: TaxonomyNode | None = None) -> bool:
        if node and node.type == "MachineOrSystem":
            return True
        normalized = normalize_name(text)
        stripped = text.strip()
        if not normalized:
            return False
        if normalized in {"ii", "iii", "iv", "vi", "vii", "viii"}:
            return False
        if ROMAN_NUMERAL_RE.fullmatch(stripped):
            return False
        if len(normalized) <= 2 and normalized not in {"ai", "ace"}:
            return False
        return True

    def _sanitize_captured_text(self, text: str) -> str:
        value = text.strip(MENTION_TRIM_CHARS)
        value = re.sub(
            r"\s+(?:from|between|during|while|where|which|who|that|on|for|to|as|and)\b.*$",
            "",
            value,
            flags=re.IGNORECASE,
        )
        value = re.sub(r"\s*,\s*(?:where|which|who|that)\b.*$", "", value, flags=re.IGNORECASE)
        return value.strip(MENTION_TRIM_CHARS)

    def _mention_preference_key(self, mention: Mention) -> tuple[float, float, float, float, float, float]:
        node = self.taxonomy.get(mention.resolved_node_id) if mention.resolved_node_id else None
        mention_key = normalize_name(mention.text)
        exact_alias = 0.0
        authority = 0.0
        source_count = 0.0
        if node:
            if mention_key == normalize_name(node.canonical_name):
                exact_alias = 2.0
            elif any(normalize_name(alias) == mention_key for alias in node.aliases):
                exact_alias = 1.0
            authority = float(node.authority_score)
            source_count = float(len(node.source_ids))
        detected_by_score = self._detected_by_score(mention.detected_by)
        context_score = self._context_type_score(mention.text, mention.sentence, mention.expected_type)
        resolved_bonus = 1.0 if node else 0.0
        type_bias = float(100 - TYPE_PREFERENCE.get(mention.expected_type, 99))
        return (exact_alias, context_score, detected_by_score, authority, source_count, resolved_bonus + type_bias / 1000.0)

    def _detected_by_score(self, detected_by: str) -> float:
        if detected_by == "taxonomy_alias":
            return 3.0
        if detected_by.endswith("_capture"):
            return 2.5
        if detected_by == "llm_fact_surface":
            return 2.0
        if detected_by.startswith("heuristic_"):
            return 1.0
        return 1.5

    def _context_type_score(self, text: str, sentence: str, expected_type: str) -> float:
        normalized_text = normalize_name(text)
        tokens = set(normalized_text.split())
        normalized_sentence = normalize_name(sentence)
        score = 0.0

        if expected_type == "Person":
            if re.fullmatch(r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2}", text.strip()) and not tokens & NON_PERSON_HINTS:
                score += 1.5
            if any(keyword in normalized_sentence for keyword in ("born", "died", "educated", "worked", "collaborated", "authored")):
                score += 0.25
        elif expected_type == "Organization":
            if any(keyword in normalized_text for keyword in ("university", "college", "school", "laboratory", "institute", "agency", "service", "society", "department")):
                score += 1.5
            if any(
                phrase in normalized_sentence
                for phrase in (
                    f"educated at {normalized_text}",
                    f"worked at {normalized_text}",
                    f"at {normalized_text}",
                )
            ):
                score += 2.0
        elif expected_type == "Place":
            if any(keyword in normalized_text for keyword in ("park", "city", "town", "village", "cambridge", "manchester", "princeton", "london", "wilmslow")):
                score += 1.1
            if any(
                phrase in normalized_sentence
                for phrase in (
                    f"born in {normalized_text}",
                    f"died in {normalized_text}",
                    f"located in {normalized_text}",
                    f"in {normalized_text}",
                )
            ):
                score += 2.0
        elif expected_type == "Event":
            if any(keyword in normalized_text for keyword in ("war", "conference", "codebreaking", "campaign", "event")):
                score += 1.0
        elif expected_type == "Publication":
            if any(keyword in normalized_text for keyword in ("paper", "article", "essay", "book", "publication", "numbers", "intelligence", "morphogenesis")):
                score += 1.3
        elif expected_type == "Concept":
            if any(keyword in normalized_text for keyword in ("intelligence", "logic", "computability", "problem", "calculus", "morphogenesis", "science")):
                score += 1.0
        elif expected_type == "MachineOrSystem":
            if any(keyword in normalized_text for keyword in ("engine", "machine", "system", "bombe", "computer", "mark", "colossus", "ace")):
                score += 1.4
        elif expected_type == "ArchiveItem":
            if any(keyword in normalized_text for keyword in ("archive", "letter", "file", "manuscript", "papers", "collection", "item", "document")):
                score += 1.25
        elif expected_type == "HonorOrLegacy":
            if any(keyword in normalized_text for keyword in ("award", "prize", "medal", "memorial", "legacy", "honor")):
                score += 1.2

        return score

    def _register_mention(
        self,
        *,
        text: str,
        absolute_start: int,
        absolute_end: int,
        expected_type: str,
        sentence: str,
        detected_by: str,
        node: TaxonomyNode | None = None,
    ) -> Mention:
        text = text.strip(MENTION_TRIM_CHARS)
        while absolute_start < absolute_end and self._current_doc and self._current_doc.text[absolute_start] in set(MENTION_TRIM_CHARS):
            absolute_start += 1
        while absolute_end > absolute_start and self._current_doc and self._current_doc.text[absolute_end - 1] in set(MENTION_TRIM_CHARS):
            absolute_end -= 1
        mention = Mention(
            text=text,
            start=absolute_start,
            end=absolute_end,
            expected_type=expected_type,
            sentence=sentence,
            source_doc=self._current_doc.id if self._current_doc else "",
            detected_by=detected_by,
            resolved_node_id=node.node_id if node else None,
            resolution_status="local" if node else "unresolved",
            source_ids=dict(node.source_ids) if node else {},
        )
        self._mentions[mention.mention_id] = mention
        return mention

    def _mention_from_surface(self, doc: SourceDoc, surface: str, expected_type: str, *, detected_by: str) -> Mention:
        match = re.search(re.escape(surface), doc.text, flags=re.IGNORECASE)
        start = match.start() if match else 0
        end = match.end() if match else len(surface)
        sentence = next((sentence for sentence, s_start, s_end in iter_sentences(doc.text) if s_start <= start < s_end), doc.text)
        node = self._node_by_mention(surface, expected_type)
        return Mention(
            text=surface,
            start=start,
            end=end,
            expected_type=expected_type,
            sentence=sentence,
            source_doc=doc.id,
            detected_by=detected_by,
            resolved_node_id=node.node_id if node else None,
            resolution_status="local" if node else "unresolved",
            source_ids=dict(node.source_ids) if node else {},
        )

    def _capture_mentions(
        self,
        sentence: str,
        sentence_start: int,
        pattern: re.Pattern[str],
        *,
        expected_type: str,
        detected_by: str,
        group_name: str = "value",
    ) -> list[Mention]:
        mentions: list[Mention] = []
        for match in pattern.finditer(sentence):
            text = self._sanitize_captured_text(match.group(group_name))
            if not text:
                continue
            node = self._node_by_mention(text, expected_type)
            if expected_type == "Person" and not self._is_viable_person_text(text, sentence=sentence, node=node):
                continue
            if expected_type == "Organization" and not self._is_viable_organization_text(text, node=node):
                continue
            if expected_type == "MachineOrSystem" and not self._is_viable_machine_text(text, node=node):
                continue
            mentions.append(
                self._register_mention(
                    text=text,
                    absolute_start=sentence_start + match.start(group_name),
                    absolute_end=sentence_start + match.end(group_name),
                    expected_type=expected_type,
                    sentence=sentence,
                    detected_by=detected_by,
                    node=node,
                )
            )
        return mentions

    def _date_qualifier(self, sentence: str, name: str = "point_in_time") -> list[dict[str, Any]]:
        match = DATE_RE.search(sentence)
        return [{"name": name, "value": match.group(1)}] if match else []

    def _interval_qualifiers(self, sentence: str) -> list[dict[str, Any]]:
        patterns = [
            re.compile(r"\bfrom\s+(?P<start>\d{4}(?:-\d{2}(?:-\d{2})?)?)\s+to\s+(?P<end>\d{4}(?:-\d{2}(?:-\d{2})?)?)\b", re.IGNORECASE),
            re.compile(r"\bbetween\s+(?P<start>\d{4}(?:-\d{2}(?:-\d{2})?)?)\s+and\s+(?P<end>\d{4}(?:-\d{2}(?:-\d{2})?)?)\b", re.IGNORECASE),
        ]
        for pattern in patterns:
            match = pattern.search(sentence)
            if match:
                return [
                    {"name": "start_time", "value": match.group("start")},
                    {"name": "end_time", "value": match.group("end")},
                ]
        return []

    def _role_qualifiers(self, sentence: str) -> list[dict[str, Any]]:
        match = re.search(
            r"\bas\s+(?:an?\s+)?(?P<value>[A-Za-z][A-Za-z -]{1,40}?)(?:\s+(?:at|in|from|during|between|on|where)\b|[.,]|$)",
            sentence,
            flags=re.IGNORECASE,
        )
        if not match:
            return []
        value = match.group("value").strip(" ,")
        if not value or value.casefold() in {"part", "same"}:
            return []
        return [{"name": "role", "value": value}]

    def _place_qualifiers(self, places: list[Mention], *, exclude: set[str] | None = None) -> list[dict[str, Any]]:
        exclude = exclude or set()
        for place in places:
            if normalize_name(place.text) in exclude:
                continue
            return [{"name": "place", "value": place.text}]
        return []

    def _merge_qualifiers(self, *groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[tuple[str | None, str]] = set()
        qualifiers: list[dict[str, Any]] = []
        for group in groups:
            for qualifier in group or []:
                name = qualifier.get("name")
                value = str(qualifier.get("value", ""))
                key = (name, value)
                if not name or not value or key in seen:
                    continue
                seen.add(key)
                qualifiers.append({"name": name, "value": value})
        return qualifiers

    def _turing_person(self, sentence: str, sentence_start: int) -> Mention | TaxonomyNode | None:
        people = self._sorted_preferred_mentions(self._local_mentions(sentence, sentence_start, "Person"))
        for mention in people:
            node = self.taxonomy.get(mention.resolved_node_id) if mention.resolved_node_id else None
            candidate_name = node.canonical_name if node else mention.text
            if "turing" in normalize_name(candidate_name).split():
                return mention
        title_mentions_turing = bool(self._current_doc and "alan turing" in normalize_name(self._current_doc.title))
        if title_mentions_turing and re.search(r"\b(?:he|his)\b", sentence, flags=re.IGNORECASE):
            return self._node_by_mention("Alan Turing", "Person")
        return None

    def _entity_name(self, value: Mention | TaxonomyNode | str) -> str:
        if isinstance(value, Mention):
            node = self.taxonomy.get(value.resolved_node_id) if value.resolved_node_id else None
            return node.canonical_name if node else value.text
        if isinstance(value, TaxonomyNode):
            return value.canonical_name
        return str(value)

    def _context_person(self, sentence: str, sentence_start: int, *, exclude_turing: bool = True) -> Mention | None:
        if not re.search(r"\b(?:he|his|she|her)\b", sentence, flags=re.IGNORECASE):
            return None
        people = [
            mention
            for mention in self._sorted_preferred_mentions(self._mentions.values())
            if mention.expected_type == "Person" and mention.end <= sentence_start
        ]
        if exclude_turing:
            people = [
                mention
                for mention in people
                if "turing" not in normalize_name(self._entity_name(mention)).split()
            ]
        if not people:
            return None
        return max(
            people,
            key=lambda mention: (
                mention.end,
                mention.end - mention.start,
                self._mention_preference_key(mention),
            ),
        )

    def _page_entity(self, expected_types: str | Iterable[str]) -> TaxonomyNode | None:
        if isinstance(expected_types, str):
            expected_types = [expected_types]
        if not self._current_doc:
            return None
        page_title = str(self._current_doc.metadata.get("page_title", "")).strip()
        if not page_title:
            page_title = self._current_doc.title.split("/", 1)[0].strip()
        if not page_title:
            return None
        for expected_type in expected_types:
            node = self._node_by_mention(page_title, expected_type)
            if node:
                return node
        return None

    def _mention_pair_around_phrase(
        self,
        mentions: list[Mention],
        *,
        phrase_start: int,
        phrase_end: int,
        subject_types: set[str] | None = None,
        object_types: set[str] | None = None,
    ) -> tuple[Mention | None, Mention | None]:
        left = [
            mention
            for mention in mentions
            if mention.end <= phrase_start and (not subject_types or mention.expected_type in subject_types)
        ]
        right = [
            mention
            for mention in mentions
            if mention.start >= phrase_end and (not object_types or mention.expected_type in object_types)
        ]
        left_best = (
            max(
                left,
                key=lambda mention: (
                    mention.end,
                    mention.end - mention.start,
                    -TYPE_PREFERENCE.get(mention.expected_type, 99),
                ),
            )
            if left
            else None
        )
        right_best = (
            min(
                right,
                key=lambda mention: (
                    mention.start,
                    -(mention.end - mention.start),
                    TYPE_PREFERENCE.get(mention.expected_type, 99),
                ),
            )
            if right
            else None
        )
        return left_best, right_best

    def _entity_ref(self, value: Mention | TaxonomyNode | str, fallback_type: str | None) -> tuple[str, str | None, str | None, str, dict[str, str]]:
        if isinstance(value, Mention):
            if value.resolved_node_id:
                node = self.taxonomy.get(value.resolved_node_id)
                if node:
                    return node.canonical_name, node.type, value.mention_id, value.text, dict(node.source_ids)
            return value.text, value.expected_type or fallback_type, value.mention_id, value.text, dict(value.source_ids)
        if isinstance(value, TaxonomyNode):
            return value.canonical_name, value.type, None, value.canonical_name, dict(value.source_ids)
        return str(value), fallback_type, None, str(value), {}

    def _fact(
        self,
        subject: Mention | TaxonomyNode | str,
        relation: str,
        object_: Mention | TaxonomyNode | str,
        subject_type: str | None,
        object_type: str | None,
        evidence: str,
        confidence: float,
        qualifiers: list[dict[str, Any]] | None = None,
    ) -> FactCandidate | None:
        if not self._current_doc:
            return None
        subj_name, subj_type, subj_mention_id, subj_surface, _ = self._entity_ref(subject, subject_type)
        obj_name, obj_type, obj_mention_id, obj_surface, _ = self._entity_ref(object_, object_type)
        if not subj_type or not obj_type or not self.schema.relation_exists(relation):
            return None
        evidence = evidence.strip()
        if subj_name == "Alan Turing" and re.match(r"^(he|his)\b", evidence, flags=re.IGNORECASE):
            evidence = self._current_doc.text
        return FactCandidate(
            subject=subj_name,
            relation=relation,
            object=obj_name,
            qualifiers=qualifiers or [],
            subject_type=subj_type,
            object_type=obj_type,
            evidence_span=evidence,
            source_doc=self._current_doc.id,
            confidence=confidence,
            provenance=[self._current_doc.provenance(evidence)],
            subject_mention_id=subj_mention_id,
            object_mention_id=obj_mention_id,
            subject_surface=subj_surface,
            object_surface=obj_surface,
        )

    def _extract_biography(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        facts: list[FactCandidate] = []
        person = self._turing_person(sentence, sentence_start)
        if not person:
            return facts
        born_re = re.compile(r"\b(?:Alan Mathison Turing|Alan Turing|Turing|A\. M\. Turing)\b.*?\bborn in (?P<value>.+?)(?:,|\son\b|\.|$)", re.IGNORECASE)
        died_re = re.compile(r"\b(?:Alan Mathison Turing|Alan Turing|Turing|A\. M\. Turing)\b.*?\bdied in (?P<value>.+?)(?:,|\son\b|\.|$)", re.IGNORECASE)
        for mention in self._capture_mentions(sentence, sentence_start, born_re, expected_type="Place", detected_by="born_in_capture"):
            fact = self._fact(person, "born_in", mention, None, None, sentence, 0.9, self._date_qualifier(sentence))
            if fact:
                facts.append(fact)
        for mention in self._capture_mentions(sentence, sentence_start, died_re, expected_type="Place", detected_by="died_in_capture"):
            fact = self._fact(person, "died_in", mention, None, None, sentence, 0.9, self._date_qualifier(sentence))
            if fact:
                facts.append(fact)
        return facts

    def _extract_education(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        lower = sentence.casefold()
        if "educated at" not in lower and "studied at" not in lower:
            return []
        person = self._turing_person(sentence, sentence_start)
        if not person:
            return []
        orgs = self._mentions_for_type(sentence, sentence_start, "Organization")
        if not orgs:
            pattern = re.compile(r"\b(?:educated at|studied at)\s+(?P<value>[^.]+?)(?:\.|$)", re.IGNORECASE)
            orgs = self._capture_mentions(sentence, sentence_start, pattern, expected_type="Organization", detected_by="education_capture")
        facts: list[FactCandidate] = []
        for org in orgs:
            qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._role_qualifiers(sentence))
            fact = self._fact(person, "educated_at", org, None, None, sentence, 0.84, qualifiers)
            if fact:
                facts.append(fact)
        return facts

    def _extract_work_and_locations(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        lower = sentence.casefold()
        facts: list[FactCandidate] = []
        person = self._turing_person(sentence, sentence_start)
        context_person = self._context_person(sentence, sentence_start, exclude_turing=False)
        orgs = self._mentions_for_type(sentence, sentence_start, "Organization")
        places = self._mentions_for_type(sentence, sentence_start, "Place")
        systems = self._mentions_for_type(sentence, sentence_start, "MachineOrSystem")
        page_org = self._page_entity("Organization")
        hut8 = next((org for org in self._sorted_preferred_mentions(orgs) if normalize_name(org.text) == "hut 8"), None)
        if not hut8 and page_org and normalize_name(page_org.canonical_name) == "hut 8":
            hut8 = page_org

        if person and any(cue in lower for cue in ("worked at", "worked for", "joined")):
            org_candidates = list(orgs)
            if "joined" in lower:
                org_candidates.extend(
                    self._capture_mentions(
                        sentence,
                        sentence_start,
                        JOINED_ORG_CAPTURE_RE,
                        expected_type="Organization",
                        detected_by="joined_org_capture",
                    )
                )
            if ("worked at" in lower or "worked for" in lower) and not org_candidates:
                org_candidates.extend(
                    self._capture_mentions(
                        sentence,
                        sentence_start,
                        WORKED_AT_CAPTURE_RE,
                        expected_type="Organization",
                        detected_by="worked_at_capture",
                    )
                )
            for org in self._sorted_preferred_mentions(org_candidates):
                qualifiers = self._merge_qualifiers(
                    [{"name": "role", "value": "mathematician"}] if "mathematician" in lower else [],
                    self._role_qualifiers(sentence),
                    self._interval_qualifiers(sentence),
                    self._place_qualifiers(places, exclude={normalize_name(org.text)}),
                )
                fact = self._fact(person, "worked_at", org, None, None, sentence, 0.86, qualifiers)
                if fact:
                    facts.append(fact)

        if person and hut8 and any(
            cue in lower
            for cue in (
                "led initially by alan turing",
                "section known as hut 8",
                "with alan turing",
            )
        ):
            qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
            fact = self._fact(person, "worked_at", hut8, None, None, sentence, 0.82, qualifiers)
            if fact:
                facts.append(fact)

        if hut8 and "enigma" in lower and any(cue in lower for cue in ("tasked with solving", "attacked naval enigma")):
            enigma = self._node_by_mention("Enigma machine", "MachineOrSystem")
            if enigma:
                qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                fact = self._fact(hut8, "worked_on", enigma, None, None, sentence, 0.79, qualifiers)
                if fact:
                    facts.append(fact)

        if context_person and "involved with" in lower:
            org_candidates = [
                org
                for org in self._sorted_preferred_mentions(orgs)
                if normalize_name(org.text) in {"gc cs", "gc&cs", "government code and cypher school"}
            ]
            for org in org_candidates:
                qualifiers = self._merge_qualifiers(
                    self._interval_qualifiers(sentence),
                    self._place_qualifiers(places, exclude={normalize_name(org.text)}),
                )
                fact = self._fact(context_person, "worked_at", org, None, None, sentence, 0.79, qualifiers)
                if fact:
                    facts.append(fact)
            if "bombes" in lower:
                bombe = self._node_by_mention("Bombe", "MachineOrSystem")
                if bombe:
                    qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                    fact = self._fact(context_person, "worked_on", bombe, None, None, sentence, 0.77, qualifiers)
                    if fact:
                        facts.append(fact)

        if ("located in" in lower or "based in" in lower) and places:
            location_mentions = self._mentions_for_types(sentence, sentence_start, STRUCTURAL_SUBJECT_TYPES)
            for match in EXPLICIT_LOCATION_ASSERTION_RE.finditer(sentence):
                subject, place = self._mention_pair_around_phrase(
                    location_mentions,
                    phrase_start=sentence_start + match.start(),
                    phrase_end=sentence_start + match.end(),
                    subject_types=set(STRUCTURAL_SUBJECT_TYPES),
                    object_types={"Place"},
                )
                if not subject or not place:
                    continue
                if normalize_name(subject.text) == normalize_name(place.text):
                    continue
                fact = self._fact(subject, "located_in", place, None, None, sentence, 0.82, [])
                if fact:
                    facts.append(fact)

        if person and any(cue in lower for cue in ("developed", "designed")):
            concepts = self._mentions_for_type(sentence, sentence_start, "Concept")
            if not systems and "developed" in lower and "developed by" not in lower:
                pattern = re.compile(r"\bdeveloped\s+(?P<value>[^,.]+?(?:Engine|Machine|System|Bombe|Mark\s+[0-9I]+|design))", re.IGNORECASE)
                systems = self._capture_mentions(sentence, sentence_start, pattern, expected_type="MachineOrSystem", detected_by="developed_capture")
            if not systems and "designed" in lower and "designed by" not in lower:
                pattern = re.compile(r"\bdesigned\s+(?P<value>[^,.]+?(?:Engine|Machine|System|Bombe|Mark\s+[0-9I]+|ACE))", re.IGNORECASE)
                systems = self._capture_mentions(sentence, sentence_start, pattern, expected_type="MachineOrSystem", detected_by="designed_capture")
            if "developed by" in lower or "designed by" in lower:
                for match in re.finditer(r"\b(?:developed|designed)\s+by\b", sentence, flags=re.IGNORECASE):
                    phrase_start = sentence_start + match.start()
                    left_systems = [mention for mention in systems if mention.end <= phrase_start]
                    if not left_systems:
                        continue
                    system = max(left_systems, key=lambda mention: (mention.end, mention.end - mention.start))
                    qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                    fact = self._fact(person, "developed", system, None, None, sentence, 0.84, qualifiers)
                    if fact:
                        facts.append(fact)
            else:
                for system in systems:
                    qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                    fact = self._fact(person, "developed", system, None, None, sentence, 0.86, qualifiers)
                    if fact:
                        facts.append(fact)
            if "developed by alan turing" in lower or "developed by turing" in lower:
                for match in re.finditer(r"\bdeveloped\s+by\b", sentence, flags=re.IGNORECASE):
                    phrase_start = sentence_start + match.start()
                    left_concepts = [mention for mention in concepts if mention.end <= phrase_start]
                    if not left_concepts:
                        page_concept = self._page_entity("Concept")
                        if not page_concept:
                            continue
                        fact = self._fact(person, "developed", page_concept, None, None, sentence, 0.82, self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places)))
                        if fact:
                            facts.append(fact)
                        continue
                    concept = max(left_concepts, key=lambda mention: (mention.end, mention.end - mention.start))
                    qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                    fact = self._fact(person, "developed", concept, None, None, sentence, 0.82, qualifiers)
                    if fact:
                        facts.append(fact)

        if not person and "was designed by" in lower and systems:
            for match in re.finditer(r"\bwas designed by\b", sentence, flags=re.IGNORECASE):
                phrase_start = sentence_start + match.start()
                phrase_end = sentence_start + match.end()
                left_systems = [mention for mention in systems if mention.end <= phrase_start]
                right_people = [
                    mention
                    for mention in self._mentions_for_type(sentence, sentence_start, "Person")
                    if mention.start >= phrase_end and "turing" not in normalize_name(self._entity_name(mention)).split()
                ]
                if not left_systems or not right_people:
                    continue
                system = max(left_systems, key=lambda mention: (mention.end, mention.end - mention.start))
                actor = max(
                    right_people,
                    key=lambda mention: (
                        1 if mention.resolved_node_id else 0,
                        -mention.start,
                        mention.end - mention.start,
                        self._mention_preference_key(mention),
                    ),
                )
                qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                fact = self._fact(actor, "developed", system, None, None, sentence, 0.82, qualifiers)
                if fact:
                    facts.append(fact)

        if person and "worked on" in lower:
            if not systems:
                pattern = re.compile(r"\bworked on\s+(?P<value>[^,.]+?(?:Engine|Machine|System|Bombe|Mark\s+[0-9I]+))", re.IGNORECASE)
                systems = self._capture_mentions(sentence, sentence_start, pattern, expected_type="MachineOrSystem", detected_by="worked_on_capture")
            for system in systems:
                qualifiers = self._merge_qualifiers(
                    self._interval_qualifiers(sentence),
                    self._place_qualifiers(places),
                )
                fact = self._fact(person, "worked_on", system, None, None, sentence, 0.84, qualifiers)
                if fact:
                    facts.append(fact)
        if person and "enigma" in lower and any(cue in lower for cue in ("break", "breaking", "crack", "decipher", "decrypt", "cryptanalysis")):
            enigma = self._page_entity("MachineOrSystem") if self._page_entity("MachineOrSystem") and normalize_name(self._page_entity("MachineOrSystem").canonical_name) == "enigma machine" else None
            if not enigma:
                enigma = self._node_by_mention("Enigma machine", "MachineOrSystem")
            if enigma:
                qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(places))
                fact = self._fact(person, "worked_on", enigma, None, None, sentence, 0.78, qualifiers)
                if fact:
                    facts.append(fact)
        return facts

    def _extract_publications_and_concepts(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        facts: list[FactCandidate] = []
        person = self._turing_person(sentence, sentence_start)
        publications = self._mentions_for_type(sentence, sentence_start, "Publication")
        page_publication = self._page_entity("Publication")
        page_concept = self._page_entity("Concept")
        if not publications and "authored" in sentence.casefold():
            pattern = re.compile(r"\bauthored\s+(?P<value>[^,.]+?)(?:\sin\s+\d{4}|\.)", re.IGNORECASE)
            publications = self._capture_mentions(sentence, sentence_start, pattern, expected_type="Publication", detected_by="authored_capture")
        if not publications and page_publication and any(
            cue in sentence.casefold() for cue in ("written by", "alan turing wrote", " turing wrote", "authored")
        ):
            publications = [page_publication]

        concepts = self._mentions_for_type(sentence, sentence_start, "Concept")
        if not concepts and "proposed" in sentence.casefold():
            pattern = re.compile(
                r"\bproposed\s+(?:the\s+)?(?P<value>[^,.]+?(?:model|test|game|theory|concept))",
                re.IGNORECASE,
            )
            concepts = self._capture_mentions(sentence, sentence_start, pattern, expected_type="Concept", detected_by="proposed_capture")
            for quoted in QUOTED_RE.finditer(sentence):
                text = quoted.group("text")
                if any(keyword in text.casefold() for keyword in ("test", "game", "theory", "model")):
                    concepts.append(
                        self._register_mention(
                            text=text,
                            absolute_start=sentence_start + quoted.start("text"),
                            absolute_end=sentence_start + quoted.end("text"),
                            expected_type="Concept",
                            sentence=sentence,
                            detected_by="quoted_concept",
                            node=self._node_by_mention(text, "Concept"),
                        )
                    )

        if person and any(cue in sentence.casefold() for cue in ("authored", "written by", " turing wrote")):
            for publication in publications:
                fact = self._fact(person, "authored", publication, None, None, sentence, 0.88, self._date_qualifier(sentence))
                if fact:
                    facts.append(fact)
        if "proposed" in sentence.casefold() and concepts:
            subject_publication = publications[-1] if publications else None
            for concept in concepts:
                fact = self._fact(subject_publication or person, "proposed", concept, None, None, sentence, 0.8 if subject_publication else 0.74, self._date_qualifier(sentence))
                if fact:
                    facts.append(fact)
        if person and page_concept and normalize_name(page_concept.canonical_name) == "turing test" and any(
            cue in sentence.casefold()
            for cue in (
                "called the imitation game by alan turing",
                "introduced his concept of what is now known as the turing test",
                "established the turing test",
            )
        ):
            fact = self._fact(person, "proposed", page_concept, None, None, sentence, 0.82, self._date_qualifier(sentence))
            if fact:
                facts.append(fact)
        if person and any(
            cue in sentence.casefold()
            for cue in (
                "founder of theoretical computer science and artificial intelligence",
                "founder of theoretical computer science",
            )
        ):
            ai_concepts = [concept for concept in concepts if normalize_name(concept.text) == "artificial intelligence"]
            for concept in ai_concepts:
                fact = self._fact(person, "influenced", concept, None, None, sentence, 0.76, [])
                if fact:
                    facts.append(fact)
        return facts

    def _extract_collaboration_events_systems(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        facts: list[FactCandidate] = []
        lower = sentence.casefold()
        person = self._turing_person(sentence, sentence_start)
        if not person:
            return facts
        page_person = self._page_entity("Person") or self._context_person(sentence, sentence_start)
        if "during" in lower:
            events = self._mentions_for_type(sentence, sentence_start, "Event")
            for event in events:
                qualifiers = self._merge_qualifiers(self._interval_qualifiers(sentence), self._place_qualifiers(self._mentions_for_type(sentence, sentence_start, "Place")))
                fact = self._fact(person, "participated_in", event, None, None, sentence, 0.64, qualifiers)
                if fact:
                    facts.append(fact)
        if "collaborated with" in lower:
            others = [
                mention
                for mention in self._mentions_for_type(sentence, sentence_start, "Person")
                if "turing" not in normalize_name(mention.text).split()
            ]
            if not others:
                pattern = re.compile(r"\bcollaborated with\s+(?P<value>[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})", re.IGNORECASE)
                others = self._capture_mentions(sentence, sentence_start, pattern, expected_type="Person", detected_by="collaborated_with_capture")
            events = self._mentions_for_type(sentence, sentence_start, "Event")
            places = self._mentions_for_type(sentence, sentence_start, "Place")
            qualifiers = self._merge_qualifiers(
                [{"name": "project", "value": events[-1].text}] if events else [],
                self._interval_qualifiers(sentence),
                self._place_qualifiers(places),
                self._role_qualifiers(sentence),
            )
            for other in others:
                fact = self._fact(person, "collaborated_with", other, None, None, sentence, 0.86, qualifiers)
                if fact:
                    facts.append(fact)
        if any(cue in lower for cue in ("with alan turing", "with turing")) and page_person and "turing" not in normalize_name(self._entity_name(page_person)).split():
            qualifiers = self._merge_qualifiers(
                self._interval_qualifiers(sentence),
                self._place_qualifiers(self._mentions_for_type(sentence, sentence_start, "Place")),
                self._role_qualifiers(sentence),
            )
            fact = self._fact(person, "collaborated_with", page_person, None, None, sentence, 0.78, qualifiers)
            if fact:
                facts.append(fact)
        if page_person and "turing" not in normalize_name(self._entity_name(page_person)).split() and any(
            cue in lower
            for cue in (
                "others being alan turing",
                "friend of alan turing",
                "contemporary and friend of alan turing",
                "accepted newman's offer",
                "recommended to max newman by alan turing",
            )
        ):
            qualifiers = self._merge_qualifiers(
                self._interval_qualifiers(sentence),
                self._place_qualifiers(self._mentions_for_type(sentence, sentence_start, "Place")),
            )
            fact = self._fact(person, "related_to", page_person, None, None, sentence, 0.74, qualifiers)
            if fact:
                facts.append(fact)
        if "worked on" in lower:
            systems = self._mentions_for_type(sentence, sentence_start, "MachineOrSystem")
            for system in systems:
                fact = self._fact(person, "worked_on", system, None, None, sentence, 0.84, self._interval_qualifiers(sentence))
                if fact:
                    facts.append(fact)
        return facts

    def _extract_alignment_and_source_relations(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        facts: list[FactCandidate] = []
        lower = sentence.casefold()
        structural_types = (
            "Organization",
            "Place",
            "Publication",
            "Concept",
            "MachineOrSystem",
            "Event",
            "ArchiveItem",
            "HonorOrLegacy",
        )
        influence_subject_types = {"Person", "Publication", "Concept", "MachineOrSystem", "Event", "HonorOrLegacy"}
        influence_object_types = {"Person", "Publication", "Concept", "MachineOrSystem", "Event"}
        all_object_types = tuple(self.schema.entity_types.keys())

        if "part of" in lower:
            mentions = self._mentions_for_types(sentence, sentence_start, structural_types)
            for match in re.finditer(r"\b(?:is|was)\s+part of\b", sentence, flags=re.IGNORECASE):
                subject, object_ = self._mention_pair_around_phrase(
                    mentions,
                    phrase_start=sentence_start + match.start(),
                    phrase_end=sentence_start + match.end(),
                    subject_types=structural_types,
                    object_types=structural_types,
                )
                if subject and object_:
                    fact = self._fact(subject, "part_of", object_, None, None, sentence, 0.83, self._interval_qualifiers(sentence))
                    if fact:
                        facts.append(fact)

        if "influenced by" in lower:
            mentions = self._mentions_for_types(sentence, sentence_start, sorted(influence_subject_types | influence_object_types))
            for match in re.finditer(r"\binfluenced by\b", sentence, flags=re.IGNORECASE):
                subject, object_ = self._mention_pair_around_phrase(
                    mentions,
                    phrase_start=sentence_start + match.start(),
                    phrase_end=sentence_start + match.end(),
                    subject_types=influence_subject_types,
                    object_types=influence_object_types,
                )
                if subject and object_:
                    qualifiers = self._merge_qualifiers(self._date_qualifier(sentence), self._role_qualifiers(sentence))
                    fact = self._fact(subject, "influenced_by", object_, None, None, sentence, 0.82, qualifiers)
                    if fact:
                        facts.append(fact)

        if "mentions" in lower:
            subjects = self._mentions_for_types(sentence, sentence_start, ("Publication", "ArchiveItem"))
            objects = self._mentions_for_types(sentence, sentence_start, all_object_types)
            for match in re.finditer(r"\bmentions\b", sentence, flags=re.IGNORECASE):
                subject_candidates = [mention for mention in subjects if mention.end <= match.start()]
                subject = subject_candidates[-1] if subject_candidates else None
                if not subject:
                    continue
                object_candidates = [mention for mention in objects if mention.start >= match.end()]
                for object_ in object_candidates:
                    if subject.mention_id == object_.mention_id:
                        continue
                    fact = self._fact(subject, "mentions", object_, None, None, sentence, 0.79, self._date_qualifier(sentence))
                    if fact:
                        facts.append(fact)

        if "source for" in lower:
            subjects = self._mentions_for_types(sentence, sentence_start, ("Publication", "ArchiveItem", "Organization"))
            objects = self._mentions_for_types(sentence, sentence_start, all_object_types)
            for match in re.finditer(r"\b(?:is|was)\s+(?:an?\s+)?source for\b", sentence, flags=re.IGNORECASE):
                subject_candidates = [mention for mention in subjects if mention.end <= match.start()]
                subject = subject_candidates[-1] if subject_candidates else None
                if not subject:
                    continue
                object_candidates = [mention for mention in objects if mention.start >= match.end()]
                for object_ in object_candidates:
                    if subject.mention_id == object_.mention_id:
                        continue
                    fact = self._fact(subject, "source_of", object_, None, None, sentence, 0.78, self._date_qualifier(sentence))
                    if fact:
                        facts.append(fact)

        return facts

    def _extract_legacy(self, sentence: str, sentence_start: int) -> list[FactCandidate]:
        facts: list[FactCandidate] = []
        lower = sentence.casefold()
        honors = self._mentions_for_type(sentence, sentence_start, "HonorOrLegacy")
        if not honors and ("award" in lower or "law" in lower or "memorial" in lower):
            pattern = re.compile(r"\b(?:The\s+)?(?P<value>[^.]+?(?:Award|law|note|memorial))", re.IGNORECASE)
            honors = self._capture_mentions(sentence, sentence_start, pattern, expected_type="HonorOrLegacy", detected_by="legacy_capture")
        person = self._turing_person(sentence, sentence_start)
        if honors and person and ("related to" in lower or "honors" in lower):
            for honor in honors:
                fact = self._fact(honor, "related_to", person, None, None, sentence, 0.8, [])
                if fact:
                    facts.append(fact)
        if person and "named after" in lower:
            subject_entity = self._page_entity(("HonorOrLegacy", "Organization", "Publication", "ArchiveItem"))
            if subject_entity:
                fact = self._fact(subject_entity, "related_to", person, None, None, sentence, 0.82, self._date_qualifier(sentence))
                if fact:
                    facts.append(fact)
        if person and "influence on" in lower:
            concepts = self._mentions_for_type(sentence, sentence_start, "Concept")
            for concept in concepts:
                fact = self._fact(person, "influenced", concept, None, None, sentence, 0.72, [])
                if fact:
                    facts.append(fact)
        return facts


class ConstrainedExtractor:
    def __init__(
        self,
        schema: SchemaManager,
        taxonomy: TaxonomyIndex,
        prompt_path: str | Path = "prompts/constrained_extraction.md",
        llm_client: BaseLLMClient | None = None,
    ) -> None:
        self.schema = schema
        self.taxonomy = taxonomy
        self.prompt_template = read_text(prompt_path)
        self.llm_client = llm_client or NoopLLMClient()
        self.rule_based = RuleBasedExtractor(schema, taxonomy)

    def prerag(self, doc: SourceDoc, top_k: int = 10) -> dict[str, Any]:
        taxonomy_hits = self.taxonomy.query(doc.text, top_k=top_k)
        relation_hits: list[str] = []
        text = normalize_name(doc.text)
        for relation, spec in self.schema.relations.items():
            names = [relation.replace("_", " "), *spec.get("aliases", [])]
            if any(normalize_name(name) in text for name in names):
                relation_hits.append(relation)
        if not relation_hits:
            relation_hits = ["related_to"]
        type_hits = sorted({hit["type"] for hit in taxonomy_hits})
        return {
            "source_doc": doc.id,
            "taxonomy_hits": taxonomy_hits,
            "relation_hits": relation_hits,
            "schema_snippet": self.schema.schema_snippet(relation_hits, type_hits or None),
        }

    def extract_document(self, doc: SourceDoc, top_k: int = 10) -> tuple[list[FactCandidate], dict[str, Any]]:
        context = self.prerag(doc, top_k=top_k)
        if self.llm_client.available:
            try:
                facts = self._extract_with_llm(doc, context)
                if facts:
                    mentions = self.rule_based.mentions_from_facts(doc, facts)
                    context["mentions"] = [mention.to_dict() for mention in mentions]
                    context["unresolved_mentions"] = [mention.to_dict() for mention in mentions if not mention.resolved_node_id]
                    return facts, context
            except (LLMUnavailable, KeyError, ValueError, json.JSONDecodeError):
                pass
        facts, mentions = self.rule_based.extract(doc)
        context["mentions"] = [mention.to_dict() for mention in mentions]
        context["unresolved_mentions"] = [mention.to_dict() for mention in mentions if not mention.resolved_node_id]
        return facts, context

    def _extract_with_llm(self, doc: SourceDoc, context: dict[str, Any]) -> list[FactCandidate]:
        prompt = "\n\n".join(
            [
                self.prompt_template,
                "Paragraph:\n" + doc.text,
                "Taxonomy retrieval context:\n" + json.dumps(context["taxonomy_hits"], ensure_ascii=False, indent=2),
                "Schema snippet:\n" + json.dumps(context["schema_snippet"], ensure_ascii=False, indent=2),
                f"source_doc: {doc.id}",
            ]
        )
        data = self.llm_client.complete_json(prompt, temperature=0.0)
        facts = []
        for row in data.get("facts", []):
            row.setdefault("source_doc", doc.id)
            row.setdefault("provenance", [doc.provenance(row.get("evidence_span", ""))])
            row.setdefault("extraction_method", f"llm:{self.llm_client.name}")
            row.setdefault("subject_surface", row.get("subject"))
            row.setdefault("object_surface", row.get("object"))
            facts.append(FactCandidate.from_dict(row))
        return facts
