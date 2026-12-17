export type GameMode = 'unlimited' | 'daily';

export interface ApiErrorPayload {
  code: string;
  message: string;
  request_id?: string;
  details?: Record<string, unknown>;
}

export interface AnonymousPlayerResponse {
  player_id: string;
  player_credential: string;
  created_at: string;
  privacy_version: string;
}

export interface PublicQuestionDto {
  question_id: string;
  revision: number;
  prompt: string;
  category: string;
  position: number;
}

export interface SessionCreateResponse {
  session_id: string;
  mode: GameMode;
  puzzle_date?: string;
  daily_puzzle_id?: string;
  status: 'active' | 'completed' | 'abandoned';
  position: number;
  total_questions: number;
  score: number;
  score_version: number;
  server_time: string;
  deadline_at: string;
  current_question: PublicQuestionDto;
}

export interface CompletionOutcome {
  position: number;
  outcome: 'correct' | 'timed_out';
  score_awarded: number;
  score_total: number;
}

export interface CurrentSessionResponse {
  session_id: string;
  mode: GameMode;
  status: 'active' | 'completed' | 'abandoned';
  position: number;
  total_questions: number;
  score: number;
  server_time: string;
  current_question?: PublicQuestionDto;
  question_state?: 'pending' | 'active' | 'correct' | 'timed_out';
  deadline_at?: string | null;
  retry_allowed: boolean;
  completed_at?: string;
  final_score?: number;
  score_version?: number;
  outcomes?: CompletionOutcome[];
}

export interface SubmissionResponse {
  submission_id: string;
  outcome: 'incorrect' | 'correct' | 'late';
  retry_allowed: boolean;
  score_awarded: number;
  score_total: number;
  question_state: 'active' | 'correct' | 'timed_out';
  deadline_at: string | null;
  server_time: string;
  message: string;
  status: 'active' | 'completed';
  completed_at?: string;
  final_score?: number;
  score_version?: number;
  outcomes?: CompletionOutcome[];
}

export interface AdvanceResponse {
  session_id: string;
  status: 'active' | 'completed';
  position: number;
  total_questions: number;
  score: number;
  server_time: string;
  current_question?: PublicQuestionDto;
  deadline_at?: string | null;
  completed_at?: string;
  final_score?: number;
  score_version?: number;
  outcomes?: CompletionOutcome[];
}

export interface DailyChallengeResponse {
  puzzle_date: string;
  status: 'published';
  rules_version: string;
  total_questions: number;
  timer_seconds: number;
  items: PublicQuestionDto[];
  score_version_label?: string;
}

export interface HistoryItemDto {
  session_id: string;
  mode: GameMode;
  status: 'active' | 'completed' | 'abandoned';
  started_at: string;
  completed_at: string | null;
  final_score: number;
  question_count: number;
  puzzle_date?: string;
}

export interface HistoryResponse {
  items: HistoryItemDto[];
  next_cursor: string | null;
}
