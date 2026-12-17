import type { PoolClient } from 'pg';

export interface ExistingSubmissionRow {
  submission_id: string;
  request_hash: string;
  response_snapshot: Record<string, unknown>;
}

export async function findSubmissionByIdempotencyKey(
  client: PoolClient,
  params: { sessionQuestionId: string; idempotencyKey: string }
): Promise<ExistingSubmissionRow | null> {
  const result = await client.query<ExistingSubmissionRow>(
    `SELECT submission_id, request_hash, response_snapshot
     FROM public.submissions
     WHERE session_question_id = $1
       AND idempotency_key = $2`,
    [params.sessionQuestionId, params.idempotencyKey]
  );

  return result.rows[0] ?? null;
}

export async function insertSubmission(
  client: PoolClient,
  params: {
    submissionId: string;
    sessionQuestionId: string;
    idempotencyKey: string;
    requestHash: string;
    rawAnswer: string;
    normalizedAnswer: string;
    outcome: 'incorrect' | 'correct' | 'late';
    matchedMappingId: string | null;
    pointsAwarded: number;
    receivedAt: Date;
    responseSnapshot: Record<string, unknown>;
  }
): Promise<void> {
  await client.query(
    `INSERT INTO public.submissions (
       submission_id,
       session_question_id,
       idempotency_key,
       request_hash,
       raw_answer,
       normalized_answer,
       outcome,
       matched_mapping_id,
       points_awarded,
       received_at,
       response_snapshot
     )
     VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb)`,
    [
      params.submissionId,
      params.sessionQuestionId,
      params.idempotencyKey,
      params.requestHash,
      params.rawAnswer,
      params.normalizedAnswer,
      params.outcome,
      params.matchedMappingId,
      params.pointsAwarded,
      params.receivedAt,
      JSON.stringify(params.responseSnapshot)
    ]
  );
}
