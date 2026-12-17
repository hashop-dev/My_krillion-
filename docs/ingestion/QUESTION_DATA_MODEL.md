# Rocket — Intermediate Question Data Model & Schema Mapping (D1)

**Milestone:** Phase 4 — D1 (Data Ingestion Architecture & Source Selection)

---

## 1. Intermediate Staging Format (`StagingQuestionRecord`)

The staging pipeline uses a strict Pydantic-validated JSON structure before any record is imported into PostgreSQL.

### 1.1 Example `StagingQuestionRecord` JSON

```json
{
  "external_question_id": "wd-q937-nobel-1921",
  "question_text": "Which physicist won the 1921 Nobel Prize in Physics for discovering the law of the photoelectric effect?",
  "locale": "en",
  "topic_category": "science",
  "difficulty": 2,
  "canonical_answer": "Albert Einstein",
  "approved_aliases": [
    {
      "alias_text": "Einstein",
      "normalized_alias": "einstein",
      "alias_type": "surname",
      "locale": "en",
      "source_external_id": "wikidata:Q937"
    },
    {
      "alias_text": "A. Einstein",
      "normalized_alias": "a. einstein",
      "alias_type": "abbreviated_name",
      "locale": "en",
      "source_external_id": "wikidata:Q937"
    }
  ],
  "entity_identifier": "Q937",
  "entity_type": "person",
  "external_ids": {
    "wikidata_qid": "Q937"
  },
  "evidence": "Wikidata Q937 P166 (award received: Nobel Prize in Physics, P585=1921, P6200=photoelectric effect); cross-checked with NobelPrize.org.",
  "sources": [
    {
      "source_name": "Wikidata",
      "source_url": "https://www.wikidata.org/wiki/Q937",
      "dataset_version": "2026-12-15",
      "license_id": "CC0-1.0",
      "attribution": "Wikidata contributors (CC0 1.0 Public Domain)",
      "checksum": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    }
  ],
  "collection_timestamp": "2026-12-17T10:00:00Z",
  "processing_version": "d2-norm-1.0.0",
  "content_hash": "8f434346648f6b96df89dda901c5176b10a6d83961dd3c1ac88b59b2dc327aa4",
  "semantic_fingerprint": "person|nobel_prize_physics|1921|photoelectric_effect",
  "validation_status": "passed",
  "validation_errors": [],
  "editorial_approval_status": "approved",
  "reviewed_by": "editor-001",
  "reviewed_at": "2026-12-17T11:30:00Z",
  "rarity": {
    "score_version_mode": "unlimited",
    "score_version_number": 1,
    "tier_code": "PLANKTON",
    "points": 10,
    "rationale": "Household-name physicist strongly associated with relativity and the 1921 Nobel Prize.",
    "source_kind": "editorial"
  },
  "import_batch_id": "batch-2026-12-17-001"
}
```

---

## 2. Mapping to Implemented Rocket PostgreSQL Schema

All mappings below are verified against Migrations `0002` and `0003` (authoritative). No schema changes are proposed or required.

| Staging Field | Target Table | Target Column | Transformation / Notes |
|---|---|---|---|
| `sources[].source_name` | `data_sources` | `name` | Upserted/resolved per `(name, dataset_version)`. |
| `sources[].source_url` | `data_sources` | `source_url` | Persistent entity/dataset URI. |
| `sources[].dataset_version` | `data_sources` | `dataset_version` | Date or semantic version of dump/snapshot. |
| `sources[].license_id` | `data_sources` | `license_id` | e.g., `CC0-1.0`, `CC-BY-4.0`, `Princeton-WordNet`. |
| `sources[].attribution` | `data_sources` | `attribution` | Full required legal attribution / copyright notice. |
| `collection_timestamp` | `data_sources` | `retrieved_at` | UTC `timestamptz`. |
| `sources[].checksum` | `data_sources` | `checksum` | SHA-256 of raw snapshot. |
| *(generated)* | `questions` | `question_id` | UUIDv4 generated on import; `status` starts `'draft'`, `current_revision` set on approval. |
| *(generated)* | `question_revisions` | `revision` | Starts at `1`; increments for future edits. |
| `question_text` | `question_revisions` | `prompt` | Original prompt text. |
| `topic_category` | `question_revisions` | `category` | Normalized topic slug. |
| `difficulty` | `question_revisions` | `difficulty` | `smallint` (1–5). |
| `semantic_fingerprint` | `question_revisions` | `semantic_fingerprint` | Canonical topic/relation key for deduplication. |
| `locale` | `question_revisions` | `locale` | Default `'en'`. |
| `content_hash` | `question_revisions` | `content_hash` | SHA-256 over normalized `(prompt, category, locale, canonical_answer)`. |
| `entity_type` | `entities` | `entity_type` | e.g., `person`, `country`, `species`, `film`. |
| `canonical_answer` | `entities` | `canonical_label` | Display & canonical answer label. |
| `locale` | `entities` | `locale` | Enforced unique `(locale, entity_type, canonical_label)` where `status = 'active'`. |
| `external_ids` | `entities` | `external_ids` | `jsonb` (e.g., `{"wikidata_qid": "Q937"}`). |
| `approved_aliases[].alias_text` | `accepted_aliases` | `alias_text` | Human-readable alias. |
| `approved_aliases[].normalized_alias` | `accepted_aliases` | `normalized_alias` | Computed with Rocket's NFKC + trim + collapse-whitespace + lowercase pipeline. |
| `approved_aliases[].alias_type` | `accepted_aliases` | `alias_type` | e.g., `surname`, `acronym`, `binomial`, `common_name`. |
| `sources[0]` | `accepted_aliases` | `source_id` | FK to `data_sources.source_id`. |
| `evidence` | `question_answers` | `evidence` | Verifiable factual justification bound to `(question_id, question_revision, entity_id)`. |
| `rarity.score_version_mode` + `number` | `score_versions` | `score_version_id` | Resolved to an existing `draft`/`active` `score_versions` row. |
| `rarity.tier_code` | `rarity_scores` | `tier_code` | Tier identifier matching `score_versions.tier_config`. |
| `rarity.points` | `rarity_scores` | `points` | Non-negative `integer`. |
| `rarity.rationale` | `rarity_scores` | `rationale` | Editorial or snapshot rationale. |
| `rarity.source_kind` | `rarity_scores` | `source_kind` | `'editorial'` or `'crowd_snapshot'`. |

---

## 3. Staging-Only Fields (Never Imported to Production)

The following fields exist solely for pipeline observability, quality gating, and auditability in `staging/` and must **not** be written to production tables:

- `external_question_id` (staging correlation key; production uses `questions.question_id` UUID).
- `processing_version` (pipeline code version).
- `validation_status`, `validation_errors`, `validated_at` (pre-import gate metadata).
- `editorial_approval_status`, `reviewed_by`, `reviewed_at` (mapped only via production `approved_at` / `approval_status` upon promotion).
- `import_batch_id` (stored in staging/import audit logs, not in gameplay tables).
- Raw source payloads, intermediate SPARQL bindings, Wikipedia cross-check URLs/notes, and `rapidfuzz` similarity scores.

---

## 4. Schema Discrepancies Observed Between Phase 0/1 Docs and Implemented Migrations

Inspecting `DATABASE_SCHEMA.md` against Migrations `0002`–`0005` confirms the implemented migrations are consistent with the approved design, with two important operational details to keep aligned in D2+:
1. **Strict `rocket_api` Read-Only Content Privileges:** Migration `0005` grants `rocket_api` only `SELECT` on all 10 content/scoring/daily-puzzle tables (`data_sources` through `puzzle_questions`). The ingestion pipeline therefore cannot reuse `rocket_api` and requires a separate `rocket_importer` role.
2. **Trigger-Enforced Immutability on `approved_at`:** Migration `0005` (`guard_question_revisions_update`, `guard_score_versions_update`, `guard_rarity_scores_write`, `guard_daily_puzzles_update`) locks rows immediately once `approved_at` is set or `status` moves past `'draft'`. Importers must insert all content in `'draft'`/`'pending'` state first or promote atomically in the exact dependency order.

---

## 5. Multi-Answer Open-Ended Questions (Phase A Extension)

Rocket's production PostgreSQL schema (`question_answers` + `rarity_scores`) natively allows **one question revision to map to multiple valid canonical answers**, each with its own independent rarity score. Phase A extends the staging models backward-compatibly to match this capability:

- **`QuestionCandidate.accepted_answers: list[CanonicalAnswer]`:** Holds one or more independently valid answers. Legacy single-answer candidates populate `canonical_answer` alone and automatically synchronize `accepted_answers = [canonical_answer]`. Duplicate normalized answers within one question are rejected at model validation.
- **Per-Answer Provenance & Status:** Each `CanonicalAnswer` retains its own `entity_id` / `source_identifier`, `display_label`, `evidence_ids`, `source_references`, and `editorial_status`.
- **`EditorialReviewBundle.answer_reviews: list[AnswerReviewEntry]`:** Each answer has its own explicit `editorial_status` (`pending_review | approved | rejected`), `RarityAssignment` (independent of question difficulty), approved/rejected/pending `AliasCandidate`s, and `decision_history`.
- **Alias Identity & Score Preservation:** Every approved alias is bound to its answer's `entities.entity_id`, so at runtime (`findApprovedAnswerCandidates`) all approved aliases resolve to the same `question_answers.mapping_id` and therefore earn the exact same `rarity_scores.points`.
- **Deterministic Content Hashing (`compute_multi_answer_content_hash`):** For a single answer, produces the identical SHA-256 hash as `compute_question_content_hash`; for multiple answers, hashes the sorted set of normalized approved answers alongside `(locale, category, normalized_question)`.
