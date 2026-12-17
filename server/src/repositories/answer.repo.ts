import type { PoolClient } from 'pg';
import { normalizeAnswerText, type AnswerCandidate } from '../services/validation.service.js';

interface RawAnswerMappingRow {
  mapping_id: string;
  points: number;
  canonical_label: string;
  normalized_alias: string | null;
}

/**
 * Fetches approved answer mappings, active canonical labels, approved aliases,
 * and pinned rarity points for one specific question revision and score version.
 */
export async function findApprovedAnswerCandidates(
  client: PoolClient,
  params: {
    questionId: string;
    questionRevision: number;
    scoreVersionId: string;
    locale: string;
  }
): Promise<AnswerCandidate[]> {
  const result = await client.query<RawAnswerMappingRow>(
    `SELECT
       qa.mapping_id,
       rs.points,
       e.canonical_label,
       aa.normalized_alias
     FROM public.question_answers qa
     JOIN public.entities e
       ON e.entity_id = qa.entity_id
     JOIN public.rarity_scores rs
       ON rs.mapping_id = qa.mapping_id
      AND rs.score_version_id = $3
     LEFT JOIN public.accepted_aliases aa
       ON aa.entity_id = e.entity_id
      AND aa.locale = $4
      AND aa.approval_status = 'approved'
     WHERE qa.question_id = $1
       AND qa.question_revision = $2
       AND qa.approval_status = 'approved'
       AND e.status = 'active'`,
    [params.questionId, params.questionRevision, params.scoreVersionId, params.locale]
  );

  const byMapping = new Map<string, { points: number; forms: Set<string> }>();

  for (const row of result.rows) {
    let entry = byMapping.get(row.mapping_id);
    if (!entry) {
      entry = { points: row.points, forms: new Set<string>() };
      entry.forms.add(normalizeAnswerText(row.canonical_label));
      byMapping.set(row.mapping_id, entry);
    }
    if (row.normalized_alias !== null) {
      entry.forms.add(normalizeAnswerText(row.normalized_alias));
    }
  }

  return Array.from(byMapping.entries()).map(([mapping_id, data]) => ({
    mapping_id,
    points: data.points,
    normalized_forms: Array.from(data.forms)
  }));
}
