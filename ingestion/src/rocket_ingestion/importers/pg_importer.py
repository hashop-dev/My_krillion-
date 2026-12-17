"""Transactional PostgreSQL importer executing strictly as `rocket_importer` (D5-B)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

import psycopg

from rocket_ingestion.importers.mapper import map_bundle_to_production_unit
from rocket_ingestion.models.curation import EditorialReviewBundle, ScoreVersionRecord
from rocket_ingestion.models.import_result import (
    ImportManifest,
    ImportUnitReport,
    MappedAnswerUnit,
    MappedEntity,
    MappedProductionUnit,
)
from rocket_ingestion.models.normalized_record import NormalizedEntityRecord


class EntityConflictError(RuntimeError):
    """Raised when incoming entity identity conflicts with an existing DB entity."""


class ScoreVersionConflictError(RuntimeError):
    """Raised when DB score_version state or tier_config conflicts with staging."""


class RocketPostgresImporter:
    """
    Imports approved D4-B `EditorialReviewBundle`s into Rocket PostgreSQL
    using parameterized SQL and the restricted `rocket_importer` role.
    """

    def import_bundles(
        self,
        *,
        conn: psycopg.Connection[tuple[object, ...]],
        collection_run_id: str,
        bundles: list[EditorialReviewBundle],
        score_version: ScoreVersionRecord,
        mode: Literal["unlimited", "daily"] = "unlimited",
        score_version_number: int = 1,
        entities_by_id: dict[str, NormalizedEntityRecord] | None = None,
        dry_run: bool = False,
        atomic_batch: bool = False,
    ) -> ImportManifest:
        started_at = datetime.now(UTC)
        batch_id = f"imp_{started_at.strftime('%Y%m%dT%H%M%SZ')}_{uuid.uuid4().hex[:8]}"
        reports: list[ImportUnitReport] = []

        # Verify active database role is strictly `rocket_importer`
        with conn.cursor() as cur:
            cur.execute("SELECT current_user::text")
            row = cur.fetchone()
            active_role = str(row[0]) if row else ""
        if active_role != "rocket_importer":
            raise PermissionError(
                f"PostgreSQL import must run as 'rocket_importer', got {active_role!r}"
            )

        # Pre-flight mapping & validation
        mapped_units: list[MappedProductionUnit] = []
        for bundle in bundles:
            unit, err_report = map_bundle_to_production_unit(
                bundle=bundle,
                score_version=score_version,
                mode=mode,
                version_number=score_version_number,
                entities_by_id=entities_by_id,
            )
            if err_report is not None:
                reports.append(err_report)
            elif unit is not None:
                mapped_units.append(unit)

        if atomic_batch and any(r.status.startswith("rejected") for r in reports):
            # In strict atomic_batch mode, pre-flight rejections abort before any DB writes
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()
            return self._build_manifest(
                batch_id=batch_id,
                collection_run_id=collection_run_id,
                dry_run=dry_run,
                atomic_batch=atomic_batch,
                started_at=started_at,
                role_used=active_role,
                score_version_name=score_version.version_name,
                mode=mode,
                total_bundles=len(bundles),
                reports=reports,
            )

        try:
            for unit in mapped_units:
                if atomic_batch:
                    unit_report = self._import_one_unit(conn, unit)
                    reports.append(unit_report)
                    if unit_report.status in ("rejected_conflict", "failed"):
                        raise RuntimeError(unit_report.reason)
                else:
                    try:
                        with conn.transaction():
                            unit_report = self._import_one_unit(conn, unit)
                            if unit_report.status in ("rejected_conflict", "failed"):
                                raise RuntimeError(unit_report.reason)
                        reports.append(unit_report)
                    except EntityConflictError as exc:
                        reports.append(
                            ImportUnitReport(
                                question_id=unit.staging_question_id,
                                status="rejected_conflict",
                                reason=str(exc),
                            )
                        )
                    except ScoreVersionConflictError as exc:
                        reports.append(
                            ImportUnitReport(
                                question_id=unit.staging_question_id,
                                status="rejected_conflict",
                                reason=str(exc),
                            )
                        )
                    except (psycopg.Error, RuntimeError, ValueError) as exc:
                        reports.append(
                            ImportUnitReport(
                                question_id=unit.staging_question_id,
                                status="failed",
                                reason=str(exc),
                            )
                        )

            if dry_run:
                conn.rollback()
            elif conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.commit()
        except (psycopg.Error, RuntimeError, ValueError) as exc:
            conn.rollback()
            # Mark any units that didn't complete cleanly if atomic_batch rolled back
            if atomic_batch:
                rolled_back: list[ImportUnitReport] = []
                for rep in reports:
                    if rep.status == "imported":
                        rolled_back.append(
                            rep.model_copy(
                                update={
                                    "status": "failed",
                                    "reason": f"Atomic batch rolled back due to: {exc}",
                                    "db_question_id": None,
                                    "db_entity_id": None,
                                    "db_mapping_id": None,
                                }
                            )
                        )
                    else:
                        rolled_back.append(rep)
                reports = rolled_back

        return self._build_manifest(
            batch_id=batch_id,
            collection_run_id=collection_run_id,
            dry_run=dry_run,
            atomic_batch=atomic_batch,
            started_at=started_at,
            role_used=active_role,
            score_version_name=score_version.version_name,
            mode=mode,
            total_bundles=len(bundles),
            reports=reports,
        )

    def _import_one_unit(
        self,
        conn: psycopg.Connection[tuple[object, ...]],
        unit: MappedProductionUnit,
    ) -> ImportUnitReport:
        with conn.cursor() as cur:
            # 1. Duplicate question check by content_hash
            cur.execute(
                "SELECT question_id::text FROM public.question_revisions WHERE content_hash = %s LIMIT 1",
                (unit.content_hash,),
            )
            dup_q = cur.fetchone()
            if dup_q is not None:
                return ImportUnitReport(
                    question_id=unit.staging_question_id,
                    status="skipped_duplicate",
                    reason=f"Question with content_hash {unit.content_hash[:12]}... already exists",
                    db_question_id=str(dup_q[0]),
                )

            # 2. Resolve or insert data_sources
            cur.execute(
                """
                SELECT source_id::text
                FROM public.data_sources
                WHERE name = %s AND dataset_version = %s AND license_id = %s
                LIMIT 1
                """,
                (unit.data_source.name, unit.data_source.dataset_version, unit.data_source.license_id),
            )
            ds_row = cur.fetchone()
            if ds_row is not None:
                source_id = str(ds_row[0])
            else:
                cur.execute(
                    """
                    INSERT INTO public.data_sources (
                        name, source_url, dataset_version, license_id, attribution, retrieved_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s)
                    RETURNING source_id::text
                    """,
                    (
                        unit.data_source.name,
                        unit.data_source.source_url,
                        unit.data_source.dataset_version,
                        unit.data_source.license_id,
                        unit.data_source.attribution,
                        unit.data_source.retrieved_at,
                    ),
                )
                source_id = str(cur.fetchone()[0])  # type: ignore[index]

            # 3. Resolve answer list (multi-answer or legacy single-answer fallback)
            answer_units: list[MappedAnswerUnit] = (
                list(unit.answers)
                if unit.answers
                else [
                    MappedAnswerUnit(
                        entity=unit.entity,
                        normalized_answer=unit.entity.canonical_label.lower(),
                        evidence=unit.evidence,
                        aliases=list(unit.aliases),
                        tier_code=unit.tier_code,
                        points=unit.points,
                        rarity_rationale=unit.rarity_rationale,
                    )
                ]
            )

            # 4. Resolve or insert draft score_version
            cur.execute(
                """
                SELECT score_version_id::text, status, tier_config
                FROM public.score_versions
                WHERE mode = %s AND version_number = %s
                LIMIT 1
                """,
                (unit.score_version_mode, unit.score_version_number),
            )
            sv_row = cur.fetchone()
            if sv_row is not None:
                score_version_id = str(sv_row[0])
                sv_status = str(sv_row[1])
                sv_cfg = sv_row[2]
                if sv_cfg != unit.tier_config:
                    raise ScoreVersionConflictError(
                        f"Existing score_version ({unit.score_version_mode}, v{unit.score_version_number}) "
                        f"tier_config differs from staging tier_config"
                    )
                if sv_status != "draft":
                    raise ScoreVersionConflictError(
                        f"Existing score_version ({unit.score_version_mode}, v{unit.score_version_number}) "
                        f"has status {sv_status!r}; cannot insert new rarity_scores into non-draft version"
                    )
            else:
                cur.execute(
                    """
                    INSERT INTO public.score_versions (mode, version_number, status, tier_config)
                    VALUES (%s, %s, 'draft', %s::jsonb)
                    RETURNING score_version_id::text
                    """,
                    (
                        unit.score_version_mode,
                        unit.score_version_number,
                        json.dumps(unit.tier_config),
                    ),
                )
                score_version_id = str(cur.fetchone()[0])  # type: ignore[index]

            # 5. Insert draft question + revision 1
            cur.execute(
                "INSERT INTO public.questions (status, current_revision) VALUES ('draft', NULL) RETURNING question_id::text"
            )
            db_question_id = str(cur.fetchone()[0])  # type: ignore[index]

            cur.execute(
                """
                INSERT INTO public.question_revisions (
                    question_id, revision, prompt, category, difficulty, locale, content_hash
                )
                VALUES (%s, 1, %s, %s, %s, %s, %s)
                """,
                (
                    db_question_id,
                    unit.prompt,
                    unit.category,
                    unit.difficulty,
                    unit.locale,
                    unit.content_hash,
                ),
            )

            # 6. Resolve entities & insert pending question_answers + accepted_aliases for every approved answer
            seen_entity_ids: set[str] = set()
            entity_ids: list[str] = []
            mapping_entries: list[tuple[str, MappedAnswerUnit]] = []
            inserted_alias_ids: list[str] = []

            for ans_unit in answer_units:
                entity_id = self._resolve_or_insert_entity(cur, ans_unit.entity)
                if entity_id in seen_entity_ids:
                    raise EntityConflictError(
                        f"Duplicate answer entity {entity_id} ({ans_unit.entity.canonical_label!r}) "
                        f"within question {unit.staging_question_id}"
                    )
                seen_entity_ids.add(entity_id)
                entity_ids.append(entity_id)

                cur.execute(
                    """
                    INSERT INTO public.question_answers (
                        question_id, question_revision, entity_id, evidence, approval_status
                    )
                    VALUES (%s, 1, %s, %s, 'pending')
                    RETURNING mapping_id::text
                    """,
                    (db_question_id, entity_id, ans_unit.evidence),
                )
                mapping_id = str(cur.fetchone()[0])  # type: ignore[index]
                mapping_entries.append((mapping_id, ans_unit))

                for alias in ans_unit.aliases:
                    cur.execute(
                        """
                        INSERT INTO public.accepted_aliases (
                            entity_id, alias_text, normalized_alias, locale, alias_type, source_id, approval_status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, 'pending')
                        ON CONFLICT (entity_id, locale, normalized_alias) DO NOTHING
                        RETURNING alias_id::text
                        """,
                        (
                            entity_id,
                            alias.alias_text,
                            alias.normalized_alias,
                            alias.locale,
                            alias.alias_type,
                            source_id,
                        ),
                    )
                    al_row = cur.fetchone()
                    if al_row is not None:
                        inserted_alias_ids.append(str(al_row[0]))

            mapping_ids = [mid for mid, _ in mapping_entries]

            # 7. Promote question, revision, all inserted answer mappings, and inserted pending aliases
            # BEFORE inserting rarity_scores (guard_question_answers_update blocks mutating approved_at afterward)
            cur.execute(
                """
                UPDATE public.question_revisions
                SET approved_at = clock_timestamp()
                WHERE question_id = %s AND revision = 1
                """,
                (db_question_id,),
            )
            cur.execute(
                """
                UPDATE public.questions
                SET status = 'approved', current_revision = 1, updated_at = clock_timestamp()
                WHERE question_id = %s
                """,
                (db_question_id,),
            )
            cur.execute(
                """
                UPDATE public.question_answers
                SET approval_status = 'approved', approved_at = clock_timestamp()
                WHERE mapping_id = ANY(%s::uuid[])
                """,
                (mapping_ids,),
            )
            if inserted_alias_ids:
                cur.execute(
                    """
                    UPDATE public.accepted_aliases
                    SET approval_status = 'approved', approved_at = clock_timestamp()
                    WHERE alias_id = ANY(%s::uuid[]) AND approval_status = 'pending'
                    """,
                    (inserted_alias_ids,),
                )

            # 8. Insert individual rarity_scores for every approved answer mapping under draft score_version
            for mapping_id, ans_unit in mapping_entries:
                cur.execute(
                    """
                    INSERT INTO public.rarity_scores (
                        mapping_id, score_version_id, tier_code, points, rationale, source_kind
                    )
                    VALUES (%s, %s, %s, %s, %s, 'editorial')
                    """,
                    (
                        mapping_id,
                        score_version_id,
                        ans_unit.tier_code,
                        ans_unit.points,
                        ans_unit.rarity_rationale,
                    ),
                )

        return ImportUnitReport(
            question_id=unit.staging_question_id,
            status="imported",
            reason="Imported and promoted atomically as rocket_importer",
            db_question_id=db_question_id,
            db_entity_id=entity_ids[0],
            db_mapping_id=mapping_ids[0],
            db_score_version_id=score_version_id,
            details={
                "answer_count": len(mapping_ids),
                "mapping_ids": mapping_ids,
                "entity_ids": entity_ids,
            },
        )

    @staticmethod
    def _resolve_or_insert_entity(
        cur: psycopg.Cursor[tuple[object, ...]],
        entity: MappedEntity,
    ) -> str:
        qid = entity.external_ids.get("wikidata_qid")
        if qid:
            cur.execute(
                """
                SELECT entity_id::text, entity_type, canonical_label, locale
                FROM public.entities
                WHERE status = 'active'
                  AND external_ids @> %s::jsonb
                LIMIT 1
                """,
                (json.dumps({"wikidata_qid": qid}),),
            )
            row = cur.fetchone()
            if row is not None:
                ent_id, ent_type, canon, loc = str(row[0]), str(row[1]), str(row[2]), str(row[3])
                if (
                    ent_type != entity.entity_type
                    or loc != entity.locale
                    or canon.lower() != entity.canonical_label.lower()
                ):
                    raise EntityConflictError(
                        f"Existing entity {ent_id} for {qid} conflicts with incoming "
                        f"({entity.entity_type}, {entity.canonical_label}, {entity.locale})"
                    )
                return ent_id

        cur.execute(
            """
            SELECT entity_id::text, external_ids
            FROM public.entities
            WHERE status = 'active'
              AND locale = %s
              AND entity_type = %s
              AND canonical_label = %s
            LIMIT 1
            """,
            (entity.locale, entity.entity_type, entity.canonical_label),
        )
        label_row = cur.fetchone()
        if label_row is not None:
            ent_id = str(label_row[0])
            existing_ext = label_row[1] if isinstance(label_row[1], dict) else {}
            existing_qid = existing_ext.get("wikidata_qid")
            if qid and existing_qid and existing_qid != qid:
                raise EntityConflictError(
                    f"Existing entity {ent_id} ({entity.canonical_label}) has conflicting QID {existing_qid} vs {qid}"
                )
            return ent_id

        cur.execute(
            """
            INSERT INTO public.entities (entity_type, canonical_label, locale, external_ids, status)
            VALUES (%s, %s, %s, %s::jsonb, 'active')
            RETURNING entity_id::text
            """,
            (
                entity.entity_type,
                entity.canonical_label,
                entity.locale,
                json.dumps(entity.external_ids),
            ),
        )
        return str(cur.fetchone()[0])  # type: ignore[index]

    @staticmethod
    def _build_manifest(
        *,
        batch_id: str,
        collection_run_id: str,
        dry_run: bool,
        atomic_batch: bool,
        started_at: datetime,
        role_used: str,
        score_version_name: str,
        mode: Literal["unlimited", "daily"],
        total_bundles: int,
        reports: list[ImportUnitReport],
    ) -> ImportManifest:
        return ImportManifest(
            import_batch_id=batch_id,
            collection_run_id=collection_run_id,
            dry_run=dry_run,
            atomic_batch=atomic_batch,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            role_used=role_used,
            score_version_name=score_version_name,
            mode=mode,
            total_bundles=total_bundles,
            imported_count=sum(1 for r in reports if r.status == "imported"),
            skipped_duplicate_count=sum(1 for r in reports if r.status == "skipped_duplicate"),
            rejected_count=sum(1 for r in reports if r.status.startswith("rejected")),
            failed_count=sum(1 for r in reports if r.status == "failed"),
            unit_reports=reports,
        )
