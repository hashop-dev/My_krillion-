# Rocket — Answer Alias Curation, Difficulty & Manual Rarity (D4-B)

**Milestone:** Phase 4 — D4-B (Answer Alias Curation, Difficulty Classification & Rarity Scoring)

---

## 1. Separation of Correctness, Difficulty, and Rarity

Rocket strictly separates three independent dimensions:
1. **Correctness (Binary):** Determined by `CanonicalAnswer` + approved `accepted_aliases` normalized with Rocket's exact runtime pipeline (UTF-8, NFKC, trim, collapse whitespace, lowercase, 1–200 code points, zero fuzzy matching).
2. **Difficulty (`easy` | `medium` | `hard`):** Measures recall complexity and prerequisite knowledge ([difficulty_classifier.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/difficulty_classifier.py)). Never uses rarity as a proxy.
3. **Rarity (`RarityAssignment` under `ScoreVersionRecord`):** Measures how uncommon a valid answer is expected to be among players ([rarity_curator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/rarity_curator.py)).

---

## 2. Alias Candidate Generation & Classification

[alias_curator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/alias_curator.py) generates conservative candidates from resolved entity alternative labels, deterministic rules (`USA`, `St.`/`Saint`), WordNet lexical synsets (review-only), and manual editorial additions. Every candidate is classified into:
- `exact_equivalent`
- `abbreviation`
- `spelling_variant`
- `transliteration`
- `contextual_equivalent`
- `ambiguous`
- `related_but_not_equivalent` (default for WordNet synset lemmas)
- `invalid`

No generated alias is ever auto-approved (`review_status = "pending_review"`).

---

## 3. Score Versions, Manual Rarity & Editorial Review

- **Score Versions:** `ScoreVersionRecord` supports `draft` → `approved` → `retired`. Approved score versions are immutable; changing a rarity assignment requires creating a new `draft` score version.
- **Unresolved Tier Handling:** Because Rocket's final production tier names/thresholds are configured via `score_versions.tier_config` rather than hardcoded in D4-B, any assignment referencing an empty `tier_config` or unknown `tier_code` is explicitly marked `unresolved` rather than guessed.
- **Editorial Review:** `EditorialReviewBundle` ([editorial_reviewer.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/editorial_reviewer.py)) packages the prompt, canonical answer, evidence, aliases, difficulty, rarity, provenance, and validation results for explicit `approve`, `reject`, or `request_changes` decisions with audit history.
- **Content Quality Reports:** [quality_reporter.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/quality_reporter.py) reports counts, distributions, missing aliases, duplicates, license exclusions, and low-quality/overrepresentation warnings without auto-approving any item.
