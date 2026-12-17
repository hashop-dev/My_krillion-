# Rocket — Entity Resolution, Content Quality & Rarity Curation (D1)

**Milestone:** Phase 4 — D1 (Data Ingestion Architecture & Source Selection)

---

## 1. Entity Resolution & Deduplication Strategy

### 1.1 Stable External Identity & Disambiguation
- **Primary External Anchor:** Wikidata QIDs (`external_ids.wikidata_qid`) and GBIF Taxon Keys (`external_ids.gbif_taxon_key`) serve as canonical external identifiers, indexed via `entities_external_ids_gin_idx` (GIN index on `entities.external_ids`).
- **Resolution Order:**
  1. Exact lookup on `entities.external_ids @> '{"wikidata_qid": "Q..."}'` (or `gbif_taxon_key`).
  2. Fallback lookup on active `(locale, entity_type, canonical_label)` matching `entities_active_canonical_uidx`.
  3. If an incoming label matches an existing entity with a **different** `entity_type` or conflicting QID (e.g., `"Mercury"` as planet `Q308` vs. chemical element `Q925`), mark `resolution_status = 'ambiguous_needs_review'` and **never** auto-merge.

### 1.2 Distinguishing Duplicate Categories
| Category | Definition | Pipeline Handling |
|---|---|---|
| **Duplicate Entities** | Same real-world concept imported twice (e.g., `Q937` already in `entities`). | Reuse existing `entity_id`; merge new verified `external_ids` only if non-conflicting. |
| **Duplicate Answers** | Same `(question_id, question_revision, entity_id)` or colliding `normalized_alias` on `(entity_id, locale)`. | Blocked by `question_answers_question_rev_entity_key` and `accepted_aliases_entity_locale_norm_key`; deduplicated in Stage 8. |
| **Duplicate Questions** | Exact or near-identical prompt asking the same fact (`content_hash` match or high `rapidfuzz` + `semantic_fingerprint` match). | Exact `content_hash` matches are rejected in Stage 5; near-duplicates (`>= 0.85` token-set ratio) are flagged for editorial review. |
| **Different Questions About the Same Entity** | Distinct, non-overlapping trivia prompts sharing an answer entity (e.g., one question on Albert Einstein's 1921 Nobel Prize, another on his 1905 *Annus Mirabilis* papers). | **Allowed and encouraged** — `question_answers` is many-to-one with `entities`, and `semantic_fingerprint` distinguishes the two facts. |

### 1.3 Answer Normalization Alignment
Stage 8 (`normalized_alias`) **must** use Rocket's exact approved normalization pipeline (`server/src/services/validation.service.ts` / `API_CONTRACT.md`):
1. Validate UTF-8.
2. Apply Unicode NFKC normalization.
3. Trim leading and trailing whitespace.
4. Collapse repeated internal whitespace to single ASCII spaces.
5. Lowercase (case-insensitive comparison).
6. Enforce `1 <= code_points <= 200`.

**Prohibited:** Aggressive punctuation stripping, accent removal, stemming, or fuzzy runtime matching. Any legitimate punctuation/spelling variant (e.g., `"St. Louis"` vs `"Saint Louis"`) must be added explicitly as an approved `accepted_aliases` row.

### 1.4 Conflicting Factual Records
When Wikidata claims conflict with GBIF or Wikipedia cross-checks (e.g., disputed birth year, outdated capital, or taxonomic reclassification), Stage 3/4 marks the candidate `conflicting_source_claim` and routes it to human editorial resolution. Conflicting facts must never be auto-published.

---

## 2. Question Quality & Originality Standards

Every candidate question entering Stage 11 (Editorial Review) must satisfy seven strict criteria:
1. **Single Defensible Canonical Answer:** The prompt points cleanly to one primary canonical entity (or a bounded, explicitly verified set in `question_answers`) without subjective opinion.
2. **Factually Verifiable:** Backed by at least one structured source claim (`evidence` field) and cross-checked against a secondary reference where appropriate.
3. **Zero Ambiguity:** No underspecified constraints (e.g., *"What is the largest city?"* without specifying country/metric/era).
4. **Temporal Stability:** Avoid rapidly changing facts (e.g., *"Who is the current..."* or *"What is the highest-grossing..."*) unless explicitly anchored to a date/year in the prompt (e.g., *"As of 2025..."*).
5. **Original Expression (Copyright Compliance):** Prompts must be freshly authored/templated from structured facts—**never** copied or closely paraphrased from Wikipedia prose or proprietary trivia banks.
6. **Complete Provenance:** Linked to a `data_sources` row with `source_url`, `dataset_version`, `license_id`, and `attribution`.
7. **Meaningful Difficulty & Rarity:** Assigned an independent `difficulty` (1–5) and `rarity_scores` tier.

### Multi-Source Support
A single question may combine structured Wikidata claims (`Q`-ID, property/value) with GBIF taxonomic verification and a human Wikipedia factual cross-check. Primary attribution is recorded in `data_sources`, and `question_answers.evidence` summarizes the multi-source verification trail.

---

## 3. Rarity Curation Workflow

### 3.1 Difficulty vs. Rarity
- **Question Difficulty (`question_revisions.difficulty`, 1–5):** Measures how hard it is to recall *any* valid answer to the prompt (e.g., obscure 18th-century treaty vs. basic world geography).
- **Answer Rarity (`rarity_scores.tier_code`, `points`):** Measures how *uncommon* a specific valid answer is among players who know the topic (e.g., for *"Name a noble gas"*, `"Helium"`/`"Neon"` are common/low-rarity, whereas `"Oganesson"` or `"Krypton"` may be rarer).
- **Correctness != Rarity:** Correctness is binary (`question_answers` + `accepted_aliases`). Rarity only determines points once correctness is established.

### 3.2 Initial Manual Curation & Versioning
- All initial ingestion batches assign `source_kind = 'editorial'` under a target `draft` `score_versions` row (`mode = 'unlimited'` or `'daily'`).
- Editors select a `tier_code` defined in `score_versions.tier_config` and record a concise `rationale` in `rarity_scores`.
- **Daily Puzzle Freezing:** Before a `daily_puzzles` row transitions to `'published'`, its pinned `score_version_id` must be `'active'` or `'frozen'` (`guard_score_versions_update` and `guard_rarity_scores_write` in Migration `0005` prevent retroactive score edits once active/frozen).
- **Future Crowd-Based Rarity:** When sufficient anonymized `submissions` accumulate in production, an offline analytics job can compute empirical answer frequencies over a defined window with a minimum sample threshold, generating a **new** `score_versions` (`version_number + 1`) with `source_kind = 'crowd_snapshot'`—never mutating live or historical score versions in place.
