# Rocket — Score-Version Approval & Activation Workflow (D5-C2)

**Milestone:** Phase 4 — D5-C2 (Score-Version Approval and Activation)

---

## 1. Approval vs. Activation

Rocket separates **staging editorial approval** from **PostgreSQL activation**:
1. **Staging Approval (`ScoreVersionRecord`: `draft` → `approved`):** Validates non-empty `tier_config`, case-insensitive tier-code uniqueness, non-negative integer points, and rarity assignment completeness/consistency across approved bundles, recording `approved_by` and `approved_at`. Approved versions are immutable; repeated approval requests are rejected.
2. **Database Activation (`public.score_versions`: `draft` → `active`):** Executed strictly by `rocket_importer` (`activate_score_version_in_db`), verifying `ScoreVersionRecord.status == "approved"`, matching DB `tier_config`, `status == "draft"`, and `>= 1` `rarity_scores` row. Once `active` (or `frozen`), Migration `0005` (`guard_score_versions_update`, `guard_rarity_scores_write`) enforces database-level immutability.

---

## 2. CLI Usage

```bash
uv run python -m rocket_ingestion.cli inspect-score-version --name v1
uv run python -m rocket_ingestion.cli validate-score-version --name v1 --run-id <run_id>
uv run python -m rocket_ingestion.cli approve-score-version --name v1 --reviewer-id lead-1 --run-id <run_id>
uv run python -m rocket_ingestion.cli activate-score-version --name v1 --mode unlimited --version-number 1
```
