"""Daily Challenge 7-question eligibility, deterministic selection, and publication (D5-C3)."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import UTC, date, datetime

import psycopg

from rocket_ingestion.models.curation import (
    EditorialReviewBundle,
    ScoreVersionApprovalReport,
    ScoreVersionRecord,
)
from rocket_ingestion.models.daily_puzzle import (
    DailyPuzzleAssemblyReport,
    DailyPuzzleSelectionItem,
)
from rocket_ingestion.processors.readiness_checker import evaluate_content_readiness
from rocket_ingestion.processors.score_version_manager import (
    compute_score_version_config_sha256,
)

_UTC_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_utc_puzzle_date(raw_date: str) -> date:
    """Strictly validates `YYYY-MM-DD` as a calendar UTC date without timezone shifts."""
    cleaned = raw_date.strip()
    if not _UTC_DATE_RE.match(cleaned):
        raise ValueError(f"Invalid UTC puzzle date {raw_date!r}; expected YYYY-MM-DD")
    return date.fromisoformat(cleaned)


def derive_prompt_template_fingerprint(prompt: str) -> str:
    """
    Derives a deterministic structural template fingerprint from a prompt string so
    near-identical question frames (e.g. 'What is the capital of X?') are detected
    even when `template_id` is not stored in PostgreSQL.
    """
    cleaned = re.sub(r"\s+", " ", prompt.strip().lower()).rstrip("?.!")
    for marker in (" of ", " with ", " by ", " in ", " for "):
        if marker in cleaned:
            prefix = cleaned.split(marker, 1)[0]
            if len(prefix) >= 8:
                return f"{prefix}{marker}*"
    return cleaned


def _answer_size_bucket(answer_count: int) -> str:
    if answer_count <= 1:
        return "single"
    if answer_count <= 5:
        return "small"
    if answer_count <= 8:
        return "medium"
    return "large"


def select_seven_diverse_questions(
    *,
    eligible: list[DailyPuzzleSelectionItem],
    puzzle_date: str,
) -> tuple[list[DailyPuzzleSelectionItem], str]:
    """
    Deterministically selects 7 distinct questions for `puzzle_date` while maximizing:
    1. Category diversity (preferring 7 distinct categories)
    2. Prompt-template diversity (avoiding duplicate templates)
    3. Multi-answer open-ended preference (answer_count >= 3 when available)
    4. Difficulty balance
    5. Answer-set size diversity
    6. Rarity-tier spread
    with deterministic SHA-256 tie-breaking on `(puzzle_date, content_hash)`.
    """
    selected, rationale, _relaxed = select_seven_diverse_questions_with_fallbacks(
        eligible=eligible,
        puzzle_date=puzzle_date,
    )
    return selected, rationale


def select_seven_diverse_questions_with_fallbacks(
    *,
    eligible: list[DailyPuzzleSelectionItem],
    puzzle_date: str,
) -> tuple[list[DailyPuzzleSelectionItem], str, list[str]]:
    """
    Deterministic 6-factor diversity selector with explicit controlled-fallback reporting.
    """
    if len(eligible) < 7:
        raise ValueError(
            f"Cannot assemble 7-question daily puzzle for {puzzle_date}: "
            f"only {len(eligible)} eligible question(s) available"
        )

    def tie_key(item: DailyPuzzleSelectionItem) -> str:
        return hashlib.sha256(f"{puzzle_date}:{item.content_hash}".encode()).hexdigest()

    remaining = sorted(eligible, key=tie_key)
    selected: list[DailyPuzzleSelectionItem] = []
    used_categories: Counter[str] = Counter()
    used_templates: Counter[str] = Counter()
    used_difficulties: Counter[int] = Counter()
    used_size_buckets: Counter[str] = Counter()

    for pos in range(1, 8):
        best_idx = 0
        best_score: tuple[int, int, int, int, int, int, str] | None = None
        for idx, cand in enumerate(remaining):
            tpl_fp = cand.template_fingerprint or derive_prompt_template_fingerprint(cand.prompt)
            size_bkt = _answer_size_bucket(cand.answer_count)
            multi_penalty = 0 if cand.answer_count >= 3 else 1
            # Prefer questions with richer rarity-tier spread (e.g. COMMON + UNCOMMON + RARE)
            tier_spread_penalty = -len(set(cand.rarity_tiers or [cand.rarity_tier]))
            score = (
                used_categories[cand.category],
                used_templates[tpl_fp],
                multi_penalty,
                used_difficulties[cand.difficulty],
                used_size_buckets[size_bkt],
                tier_spread_penalty,
                tie_key(cand),
            )
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx

        chosen = remaining.pop(best_idx)
        tpl_fp = chosen.template_fingerprint or derive_prompt_template_fingerprint(chosen.prompt)
        used_categories[chosen.category] += 1
        used_templates[tpl_fp] += 1
        used_difficulties[chosen.difficulty] += 1
        used_size_buckets[_answer_size_bucket(chosen.answer_count)] += 1
        selected.append(
            chosen.model_copy(
                update={
                    "position": pos,
                    "template_fingerprint": tpl_fp,
                }
            )
        )

    relaxed: list[str] = []
    if len(used_categories) < 7:
        relaxed.append(
            f"category_diversity_relaxed: {len(used_categories)} distinct category(ies) selected across 7 questions"
        )
    if len(used_templates) < 7:
        relaxed.append(
            f"template_diversity_relaxed: {len(used_templates)} distinct prompt template(s) selected across 7 questions"
        )

    rationale = (
        f"Deterministic diversity-first selection for {puzzle_date} across "
        f"{len(used_categories)} category(ies), {len(used_templates)} template(s), "
        f"and {len(used_difficulties)} difficulty level(s)"
    )
    return selected, rationale, relaxed


def assemble_and_publish_daily_puzzle(
    *,
    conn: psycopg.Connection[tuple[object, ...]],
    puzzle_date: str,
    score_version: ScoreVersionRecord,
    approval_report: ScoreVersionApprovalReport,
    version_number: int = 1,
    rules_version: str = "v1",
    staging_bundles: list[EditorialReviewBundle] | None = None,
    dry_run: bool = False,
) -> DailyPuzzleAssemblyReport:
    """
    Verifies `rocket_importer` role, score-version integrity/activation, and DB+staging
    eligibility, selects 7 diverse questions deterministically, and publishes an immutable
    Daily Challenge (`daily_puzzles` + `puzzle_questions`) validated by Migration 0005 triggers.
    """
    target_date = parse_utc_puzzle_date(puzzle_date)
    date_str = target_date.isoformat()

    with conn.cursor() as cur:
        cur.execute("SELECT current_user::text")
        row = cur.fetchone()
        active_role = str(row[0]) if row else ""
    if active_role != "rocket_importer":
        raise PermissionError(
            f"Daily puzzle publication must run as 'rocket_importer', got {active_role!r}"
        )

    # 1. Verify ScoreVersionRecord + ScoreVersionApprovalReport integrity
    if score_version.status != "approved":
        raise ValueError(
            f"Score version {score_version.version_name!r} must be 'approved' (got {score_version.status!r})"
        )
    if not approval_report.expected_content_hashes:
        raise ValueError("Approval report lacks expected_content_hashes")
    expected_sha = compute_score_version_config_sha256(
        score_version=score_version,
        expected_content_hashes=approval_report.expected_content_hashes,
    )
    if approval_report.config_sha256 != expected_sha:
        raise ValueError("Score version approval_report config_sha256 integrity check failed")

    with conn.cursor() as cur:
        # 2. Serialize concurrent publications for the same UTC date (different dates run in parallel)
        cur.execute(
            "SELECT pg_advisory_xact_lock(hashtext('rocket_daily_puzzle_publish:' || %s))",
            (date_str,),
        )

        # 3. Check if already published for this UTC date
        cur.execute(
            """
            SELECT daily_puzzle_id::text, status, score_version_id::text, rules_version, content_hash, published_at
            FROM public.daily_puzzles
            WHERE puzzle_date = %s
            LIMIT 1
            """,
            (target_date,),
        )
        existing_dp = cur.fetchone()
        if existing_dp is not None:
            dp_id = str(existing_dp[0])
            dp_status = str(existing_dp[1])
            if dp_status == "published":
                return DailyPuzzleAssemblyReport(
                    puzzle_date=date_str,
                    daily_puzzle_id=dp_id,
                    status="already_published",
                    score_version_id=str(existing_dp[2]),
                    score_version_name=score_version.version_name,
                    rules_version=str(existing_dp[3]),
                    content_hash=str(existing_dp[4]),
                    published_at=existing_dp[5] if isinstance(existing_dp[5], datetime) else None,
                    rationale=f"Daily puzzle for {date_str} is already published",
                )

        # 3. Verify DB score_version is 'active' for mode='daily' and matches tier_config
        cur.execute(
            """
            SELECT score_version_id::text, status, tier_config
            FROM public.score_versions
            WHERE mode = 'daily' AND version_number = %s
            LIMIT 1
            """,
            (version_number,),
        )
        sv_row = cur.fetchone()
        if sv_row is None:
            raise ValueError(f"No DB score_versions row found for ('daily', v{version_number})")
        db_sv_id, db_sv_status, db_sv_cfg = str(sv_row[0]), str(sv_row[1]), sv_row[2]
        if db_sv_status != "active":
            raise ValueError(
                f"Daily score_version ('daily', v{version_number}) must be 'active', got {db_sv_status!r}"
            )
        if db_sv_cfg != score_version.tier_config:
            raise ValueError("DB daily score_version tier_config does not match approved staging config")

        # 4. Query DB for eligible approved questions with approved answers & rarity_scores
        cur.execute(
            """
            SELECT
                q.question_id::text,
                qr.revision,
                qr.content_hash,
                qr.category,
                qr.difficulty,
                qr.prompt,
                MIN(rs.tier_code) AS primary_tier,
                MIN(rs.points)::int AS min_points,
                COUNT(DISTINCT qa.mapping_id)::int AS answer_count,
                ARRAY_AGG(DISTINCT rs.tier_code ORDER BY rs.tier_code) AS rarity_tiers
            FROM public.questions q
            JOIN public.question_revisions qr
              ON qr.question_id = q.question_id
             AND qr.revision = q.current_revision
            JOIN public.question_answers qa
              ON qa.question_id = qr.question_id
             AND qa.question_revision = qr.revision
            JOIN public.rarity_scores rs
              ON rs.mapping_id = qa.mapping_id
             AND rs.score_version_id = %s
            WHERE q.status = 'approved'
              AND qr.approved_at IS NOT NULL
              AND qa.approval_status = 'approved'
              AND qr.content_hash = ANY(%s)
            GROUP BY q.question_id, qr.revision, qr.content_hash, qr.category, qr.difficulty, qr.prompt
            ORDER BY q.question_id ASC
            """,
            (db_sv_id, approval_report.expected_content_hashes),
        )
        rows = cur.fetchall()

        eligible: list[DailyPuzzleSelectionItem] = []
        seen_hashes: set[str] = set()
        for r in rows:
            chash = str(r[2])
            if chash in seen_hashes:
                continue
            seen_hashes.add(chash)
            prompt_str = str(r[5])
            raw_tiers = r[9]
            tiers_list = [str(t) for t in raw_tiers] if isinstance(raw_tiers, list) else [str(r[6])]
            eligible.append(
                DailyPuzzleSelectionItem(
                    position=1,
                    db_question_id=str(r[0]),
                    question_revision=int(str(r[1])),
                    content_hash=chash,
                    category=str(r[3]),
                    difficulty=int(str(r[4])),
                    prompt=prompt_str,
                    rarity_tier=str(r[6]),
                    points=int(str(r[7])),
                    template_fingerprint=derive_prompt_template_fingerprint(prompt_str),
                    answer_count=int(str(r[8])),
                    rarity_tiers=tiers_list,
                )
            )

        # Cross-check with D5-C1 readiness_checker if staging_bundles are supplied
        if staging_bundles is not None:
            imported_qids = {b.question_id for b in staging_bundles if b.editorial_status == "approved"}
            readiness = evaluate_content_readiness(
                collection_run_id=f"daily-{date_str}",
                bundles=staging_bundles,
                score_version=score_version,
                imported_question_ids=imported_qids,
            )
            if len(readiness.publishable_question_ids) < 7:
                return DailyPuzzleAssemblyReport(
                    puzzle_date=date_str,
                    status="rejected",
                    score_version_id=db_sv_id,
                    score_version_name=score_version.version_name,
                    rules_version=rules_version,
                    blockers=[
                        (
                            f"Only {len(readiness.publishable_question_ids)} staging-publishable question(s) "
                            f"(need 7); {len(readiness.blockers)} readiness blocker(s)"
                        )
                    ],
                    rationale="Rejected by D5-C1 readiness check",
                )

        if len(eligible) < 7:
            cat_dist = dict(Counter(e.category for e in eligible))
            diff_dist = dict(Counter(str(e.difficulty) for e in eligible))
            return DailyPuzzleAssemblyReport(
                puzzle_date=date_str,
                status="rejected",
                score_version_id=db_sv_id,
                score_version_name=score_version.version_name,
                rules_version=rules_version,
                category_distribution=cat_dist,
                difficulty_distribution=diff_dist,
                blockers=[
                    f"Insufficient eligible DB questions for {date_str}: found {len(eligible)}, need 7"
                ],
                rationale="Insufficient eligible questions",
            )

        selected, rationale, relaxed_constraints = select_seven_diverse_questions_with_fallbacks(
            eligible=eligible,
            puzzle_date=date_str,
        )
        cat_dist = dict(Counter(s.category for s in selected))
        diff_dist = dict(Counter(str(s.difficulty) for s in selected))
        rar_dist = dict(
            Counter(t for s in selected for t in (s.rarity_tiers or [s.rarity_tier]))
        )
        div_metrics = {
            "distinct_categories": len(cat_dist),
            "distinct_templates": len({s.template_fingerprint for s in selected}),
            "distinct_difficulties": len(diff_dist),
            "multi_answer_questions": sum(1 for s in selected if s.answer_count >= 3),
            "total_valid_answers": sum(s.answer_count for s in selected),
        }
        puzzle_content_hash = hashlib.sha256(
            json.dumps(
                [
                    {
                        "pos": s.position,
                        "qid": s.db_question_id,
                        "rev": s.question_revision,
                        "hash": s.content_hash,
                    }
                    for s in selected
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()

        if dry_run:
            return DailyPuzzleAssemblyReport(
                puzzle_date=date_str,
                status="preview",
                score_version_id=db_sv_id,
                score_version_name=score_version.version_name,
                rules_version=rules_version,
                content_hash=puzzle_content_hash,
                selected_questions=selected,
                category_distribution=cat_dist,
                difficulty_distribution=diff_dist,
                rarity_distribution=rar_dist,
                diversity_metrics=div_metrics,
                relaxed_constraints=relaxed_constraints,
                rationale=rationale,
            )

        # 5. Insert draft daily_puzzle + 7 puzzle_questions + publish atomically
        cur.execute(
            """
            INSERT INTO public.daily_puzzles (
                puzzle_date, mode, status, score_version_id, rules_version, content_hash
            )
            VALUES (%s, 'daily', 'draft', %s, %s, %s)
            RETURNING daily_puzzle_id::text
            """,
            (target_date, db_sv_id, rules_version, puzzle_content_hash),
        )
        daily_puzzle_id = str(cur.fetchone()[0])  # type: ignore[index]

        for item in selected:
            cur.execute(
                """
                INSERT INTO public.puzzle_questions (
                    daily_puzzle_id, position, question_id, question_revision
                )
                VALUES (%s, %s, %s, %s)
                """,
                (daily_puzzle_id, item.position, item.db_question_id, item.question_revision),
            )

        cur.execute(
            """
            UPDATE public.daily_puzzles
            SET status = 'published', published_at = clock_timestamp()
            WHERE daily_puzzle_id = %s
            RETURNING published_at
            """,
            (daily_puzzle_id,),
        )
        pub_at = cur.fetchone()[0]  # type: ignore[index]

    return DailyPuzzleAssemblyReport(
        puzzle_date=date_str,
        daily_puzzle_id=daily_puzzle_id,
        status="published",
        score_version_id=db_sv_id,
        score_version_name=score_version.version_name,
        rules_version=rules_version,
        content_hash=puzzle_content_hash,
        selected_questions=selected,
        category_distribution=cat_dist,
        difficulty_distribution=diff_dist,
        rarity_distribution=rar_dist,
        diversity_metrics=div_metrics,
        relaxed_constraints=relaxed_constraints,
        rationale=rationale,
        published_at=pub_at if isinstance(pub_at, datetime) else datetime.now(UTC),
    )


def inspect_published_daily_puzzle(
    *,
    conn: psycopg.Connection[tuple[object, ...]],
    puzzle_date: str,
) -> DailyPuzzleAssemblyReport | None:
    """Inspects a published Daily Challenge for `puzzle_date` (`YYYY-MM-DD`)."""
    target_date = parse_utc_puzzle_date(puzzle_date)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT dp.daily_puzzle_id::text, dp.status, dp.score_version_id::text,
                   sv.version_number, dp.rules_version, dp.content_hash, dp.published_at
            FROM public.daily_puzzles dp
            JOIN public.score_versions sv ON sv.score_version_id = dp.score_version_id
            WHERE dp.puzzle_date = %s
            LIMIT 1
            """,
            (target_date,),
        )
        dp_row = cur.fetchone()
        if dp_row is None:
            return None

        dp_id = str(dp_row[0])
        sv_id = str(dp_row[2])
        cur.execute(
            """
            SELECT pq.position, pq.question_id::text, pq.question_revision,
                   qr.content_hash, qr.category, qr.difficulty, qr.prompt,
                   rs.tier_code, rs.points
            FROM public.puzzle_questions pq
            JOIN public.question_revisions qr
              ON qr.question_id = pq.question_id AND qr.revision = pq.question_revision
            JOIN public.question_answers qa
              ON qa.question_id = qr.question_id AND qa.question_revision = qr.revision
             AND qa.approval_status = 'approved'
            JOIN public.rarity_scores rs
              ON rs.mapping_id = qa.mapping_id AND rs.score_version_id = %s
            WHERE pq.daily_puzzle_id = %s
            ORDER BY pq.position ASC
            """,
            (sv_id, dp_id),
        )
        items = [
            DailyPuzzleSelectionItem(
                position=int(str(r[0])),
                db_question_id=str(r[1]),
                question_revision=int(str(r[2])),
                content_hash=str(r[3]),
                category=str(r[4]),
                difficulty=int(str(r[5])),
                prompt=str(r[6]),
                rarity_tier=str(r[7]),
                points=int(str(r[8])),
            )
            for r in cur.fetchall()
        ]

    return DailyPuzzleAssemblyReport(
        puzzle_date=target_date.isoformat(),
        daily_puzzle_id=dp_id,
        status="published" if str(dp_row[1]) == "published" else "rejected",
        score_version_id=sv_id,
        score_version_name=f"v{dp_row[3]}",
        rules_version=str(dp_row[4]),
        content_hash=str(dp_row[5]),
        selected_questions=items,
        category_distribution=dict(Counter(i.category for i in items)),
        difficulty_distribution=dict(Counter(str(i.difficulty) for i in items)),
        published_at=dp_row[6] if isinstance(dp_row[6], datetime) else None,
    )
