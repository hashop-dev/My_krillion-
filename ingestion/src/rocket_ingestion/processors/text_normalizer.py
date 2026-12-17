"""Deterministic text and identifier normalization utilities for D3."""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE_RE = re.compile(r"\s+")
_QID_RE = re.compile(r"^Q[1-9][0-9]*$")
_WORDNET_OFFSET_RE = re.compile(r"^[0-9]{8}$")


def validate_utf8_text(raw: str | bytes) -> str:
    """Validates UTF-8 text and rejects invalid surrogate code points."""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="strict")
    else:
        text = raw
    # Round-trip encode to reject unpaired UTF-16 surrogates
    text.encode("utf-8", errors="strict")
    return text


def normalize_display_label(text: str) -> str:
    """
    Normalizes display text for canonical presentation:
    UTF-8 validation -> Unicode NFKC -> trim -> collapse internal whitespace.
    Preserves original casing, punctuation, and accents.
    """
    valid = validate_utf8_text(text)
    nfkc = unicodedata.normalize("NFKC", valid)
    return _WHITESPACE_RE.sub(" ", nfkc).strip()


def normalize_comparison_key(text: str, locale: str = "en") -> str:
    """
    Normalizes text for deterministic comparison & lookup:
    UTF-8 validation -> Unicode NFKC -> trim -> collapse internal whitespace -> locale-aware lowercase.
    Preserves punctuation and accents without aggressive stripping.
    """
    display = normalize_display_label(text)
    if locale.lower().startswith(("tr", "az")):
        return display.replace("I", "ı").replace("İ", "i").lower()
    return display.lower()


def normalize_answer_alias_candidate(text: str, locale: str = "en") -> str:
    """
    Exact alignment with Rocket's approved answer-validation normalization
    (NFKC, trim, collapse internal whitespace, lowercase, 1..200 code points).
    """
    normalized = normalize_comparison_key(text, locale=locale)
    if not normalized or len(normalized) > 200:
        raise ValueError(
            f"Normalized answer alias must be 1..200 Unicode code points (got {len(normalized)})"
        )
    return normalized


def normalize_source_identifier(source: str, identifier: str) -> str:
    """Normalizes external source identifiers (e.g. Wikidata URIs/lowercase qids -> 'Q937')."""
    cleaned = normalize_display_label(identifier)
    if source == "wikidata":
        if "/" in cleaned:
            cleaned = cleaned.rsplit("/", 1)[-1]
        cleaned = cleaned.upper()
        if not _QID_RE.match(cleaned):
            raise ValueError(f"Invalid Wikidata QID: {identifier!r}")
        return cleaned
    if source == "wordnet":
        if ":" in cleaned:
            pos, offset = cleaned.split(":", 1)
            pos_clean = pos.lower()
            if pos_clean not in ("n", "v", "a", "s", "r") or not _WORDNET_OFFSET_RE.match(offset):
                raise ValueError(f"Invalid WordNet synset identifier: {identifier!r}")
            return f"{pos_clean}:{offset}"
        if not _WORDNET_OFFSET_RE.match(cleaned):
            raise ValueError(f"Invalid WordNet offset: {identifier!r}")
        return cleaned
    return cleaned
