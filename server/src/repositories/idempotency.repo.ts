import type { PoolClient } from 'pg';

export type IdempotencyOperation =
  | 'unlimited_session_create'
  | 'daily_session_create'
  | 'session_advance';

export type IdempotencyClaimAction = 'CLAIMED' | 'REPLAY' | 'REUSED' | 'EXPIRED';

export interface IdempotencyClaimResult {
  action: IdempotencyClaimAction;
  idempotency_record_id: string;
  response_status: number | null;
  response_snapshot: Record<string, unknown> | null;
  resource_id: string | null;
}

export async function claimIdempotencyKey(
  client: PoolClient,
  params: {
    playerId: string;
    operation: IdempotencyOperation;
    idempotencyKey: string;
    requestHash: string;
    ttlHours: number;
  }
): Promise<IdempotencyClaimResult> {
  const result = await client.query<IdempotencyClaimResult>(
    `SELECT action, idempotency_record_id, response_status, response_snapshot, resource_id
     FROM public.claim_idempotency_key($1, $2, $3, $4, make_interval(hours => $5))`,
    [params.playerId, params.operation, params.idempotencyKey, params.requestHash, params.ttlHours]
  );

  const row = result.rows[0];
  if (!row) {
    throw new Error('claim_idempotency_key returned no rows');
  }
  return row;
}

export async function completeIdempotencyKey(
  client: PoolClient,
  params: {
    recordId: string;
    responseStatus: number;
    responseSnapshot: Record<string, unknown>;
    resourceId: string | null;
  }
): Promise<void> {
  await client.query(
    `SELECT public.complete_idempotency_key($1, $2, $3::jsonb, $4)`,
    [params.recordId, params.responseStatus, JSON.stringify(params.responseSnapshot), params.resourceId]
  );
}
