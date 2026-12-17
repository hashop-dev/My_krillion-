# Rocket — Editorial Approval & Content Readiness Workflow (D5-C1)

**Milestone:** Phase 4 — D5-C1 (Editorial Approval and Content Readiness)

---

## 1. Seven-Stage Content Lifecycle

Rocket's ingestion and editorial pipeline explicitly distinguishes seven stages:
1. **Collected (`staging/raw/`):** Immutable raw source snapshots with `manifest.json` and license metadata.
2. **Normalized (`staging/normalized/`):** UTF-8 / NFKC normalized entities and isolated WordNet lexical records.
3. **Validated (`staging/questions/`):** Evidence-backed `QuestionCandidate`s passing deterministic factual, ambiguity, and duplicate checks (`validation_status == "validated"`).
4. **Editorially Reviewed (`staging/curation/`):** `EditorialReviewBundle`s with at least one recorded human decision (`approve`, `reject`, or `request_changes`).
5. **Approved:** Bundles with explicit `editorial_status == "approved"` and auditable `decision_history`.
6. **Imported (`public.questions`, etc.):** Approved bundles persisted into PostgreSQL as `rocket_importer`.
7. **Publishable:** Approved bundles with zero readiness blockers (ready for future D5-C2/C3 activation & daily puzzle publication).

---

## 2. Explicit Approval Rules & Readiness Criteria

Implemented in [editorial_reviewer.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/editorial_reviewer.py) and [readiness_checker.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/readiness_checker.py):
- **Explicit Decisions:** Only `approve`, `reject`, or `request_changes` with non-empty `reviewer_id` and `rationale` are accepted. Rejected validation candidates cannot be approved.
- **No Auto-Approval:** Neither generation, validation, nor readiness checking ever sets `editorial_status = "approved"`.
- **Readiness Blockers:** A bundle is blocked from `publishable` status if any of the following apply:
  - `VALIDATION_NOT_PASSED` (duplicate, ambiguous, temporal, or rejected)
  - `NOT_EDITORIALLY_APPROVED`
  - `MISSING_EVIDENCE` or `LICENSING_ISSUE`
  - `INVALID_CANONICAL_ANSWER`
  - `UNAPPROVED_ALIASES_PENDING`
  - `MISSING_DIFFICULTY`
  - `MISSING_RARITY` or `UNKNOWN_RARITY_TIER`

---

## 3. CLI Usage

```bash
# Record explicit editorial decision
uv run python -m rocket_ingestion.cli review-decision \
  --run-id <run_id> --candidate-id <qid> --decision approve --reviewer-id ed-1 --rationale "Verified"

# Generate 7-stage readiness report
uv run python -m rocket_ingestion.cli readiness-report --run-id <run_id> --score-version v1

# Inspect approved & publishable questions
uv run python -m rocket_ingestion.cli list-approved --run-id <run_id> --score-version v1
```
