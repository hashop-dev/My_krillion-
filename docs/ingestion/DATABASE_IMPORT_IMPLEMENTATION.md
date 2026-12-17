# Rocket — Database Import Implementation (D5-B)

**Milestone:** Phase 4 — D5-B (Production-Compatible Mapping & Import Engine)

---

## 1. Import Lifecycle & Role Security

[pg_importer.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/importers/pg_importer.py) executes strictly under the `rocket_importer` PostgreSQL role (configured via `IMPORTER_DATABASE_URL`). At the start of `import_bundles()`, `RocketPostgresImporter` verifies `SELECT current_user::text == 'rocket_importer'` and refuses `rocket_api`, `postgres`, `service_role`, or `supabase_admin`.

- **No Daily Puzzle Publication:** `daily_puzzles` and `puzzle_questions` are excluded in D5-B.
- **No Unapproved Content:** Only `EditorialReviewBundle`s with `editorial_status == "approved"` and `validation_status == "validated"` are eligible.

---

## 2. Mapping Strategy ([mapper.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/importers/mapper.py))

| Staging Source | PostgreSQL Table & Columns | Notes |
|---|---|---|
| `source_references[0]` | `data_sources (name, source_url, dataset_version, license_id, attribution, retrieved_at)` | Resolved/inserted per `(name, dataset_version, license_id)`. Note: current schema cannot independently associate multiple `source_references` rows with one question. |
| `canonical_answer` + `NormalizedEntityRecord` | `entities (entity_type, canonical_label, locale, external_ids, status)` | Resolved by `wikidata_qid` or `(locale, entity_type, canonical_label)`; conflicts raise `rejected_conflict`. |
| `question_text`, `category`, `difficulty`, `locale`, `content_hash` | `questions`, `question_revisions` | Inserted as `draft`, promoted atomically to `approved` + `current_revision = 1`. |
| `evidence[]` | `question_answers (question_id, question_revision, entity_id, evidence, approval_status)` | All evidence records deterministically sorted & serialized as JSON into `evidence`; promoted to `approved`. |
| `accepted_aliases[]` | `accepted_aliases (entity_id, alias_text, normalized_alias, locale, alias_type, source_id, approval_status)` | Only `review_status == 'approved'` aliases are mapped; `RETURNING alias_id` scopes promotion strictly to newly inserted aliases. |
| `ScoreVersionRecord` + `rarity` | `score_versions`, `rarity_scores` | Enforces exact `tier_config` match and `draft` status; never guesses tiers or points. |

---

## 3. Transaction Boundaries, Idempotency & Failure Handling

- **Duplicate Reruns:** `question_revisions.content_hash` is checked before insertion; existing questions return `skipped_duplicate`.
- **Per-Unit Savepoints (`atomic_batch=False`):** Each unit runs in its own `SAVEPOINT`, isolating conflicts or constraint failures without corrupting valid units.
- **All-or-Nothing (`atomic_batch=True`):** Any pre-flight rejection or runtime error rolls back the entire batch transaction.
- **Dry Run (`--dry-run`):** Executes pre-flight mapping and DB checks, then issues `ROLLBACK` before returning `ImportManifest`.
- **Reports:** Writes `ingestion/staging/imports/<run_id>/<import_batch_id>.json`.

---

## 4. Operational Usage

```bash
uv run python -m rocket_ingestion.cli import-db \
  --run-id <run_id> \
  --score-version <version_name> \
  --mode unlimited \
  --version-number 1 \
  --dry-run
```
