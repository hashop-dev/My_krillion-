import { useCallback, useEffect, useRef, useState } from 'react';
import { RocketApiError, rocketApi } from '../api/client';
import type {
  CompletionOutcome,
  DailyChallengeResponse,
  GameMode,
  HistoryItemDto,
  PublicQuestionDto
} from '../api/types';
import { clearStoredIdentity, ensurePlayerIdentity, loadStoredIdentity } from './identity';
import { pointsToThrustIntensity, type ThrustIntensity } from '../utils/altitude';

const ACTIVE_SESSION_KEY = 'rocket.active_session_id.v1';

function saveActiveSessionId(sessionId: string | null): void {
  try {
    if (sessionId) {
      window.localStorage.setItem(ACTIVE_SESSION_KEY, sessionId);
    } else {
      window.localStorage.removeItem(ACTIVE_SESSION_KEY);
    }
  } catch {
    // Ignore storage quota errors
  }
}

function loadActiveSessionId(): string | null {
  try {
    return window.localStorage.getItem(ACTIVE_SESSION_KEY);
  } catch {
    return null;
  }
}

export type GameScreen = 'landing' | 'playing' | 'question_resolved' | 'completed';

export interface FeedbackState {
  kind: 'info' | 'correct' | 'incorrect' | 'late' | 'error';
  message: string;
  pointsAwarded?: number;
}

export interface RocketGameState {
  screen: GameScreen;
  mode: GameMode | null;
  sessionId: string | null;
  puzzleDate: string | null;
  position: number;
  totalQuestions: number;
  score: number;
  currentQuestion: PublicQuestionDto | null;
  deadlineAt: string | null;
  remainingSeconds: number;
  isBusy: boolean;
  feedback: FeedbackState | null;
  outcomes: CompletionOutcome[];
  incorrectAttempts: number;
  thrustIntensity: ThrustIntensity;
  lastAwardedPoints: number;
  burstKey: number;
  dailyPreview: DailyChallengeResponse | null;
  dailyUnavailableReason: string | null;
  history: HistoryItemDto[];
}

export function useRocketGame() {
  const [state, setState] = useState<RocketGameState>({
    screen: 'landing',
    mode: null,
    sessionId: null,
    puzzleDate: null,
    position: 1,
    totalQuestions: 7,
    score: 0,
    currentQuestion: null,
    deadlineAt: null,
    remainingSeconds: 30,
    isBusy: false,
    feedback: null,
    outcomes: [],
    incorrectAttempts: 0,
    thrustIntensity: 'idle',
    lastAwardedPoints: 0,
    burstKey: 0,
    dailyPreview: null,
    dailyUnavailableReason: null,
    history: []
  });

  const serverClockOffsetRef = useRef<number>(0);
  const timeoutSyncInFlightRef = useRef<boolean>(false);
  const burnResetTimerRef = useRef<number | null>(null);

  const syncServerClock = useCallback((serverTimeIso: string) => {
    const serverMs = Date.parse(serverTimeIso);
    if (!Number.isNaN(serverMs)) {
      serverClockOffsetRef.current = serverMs - Date.now();
    }
  }, []);

  const triggerRocketMotion = useCallback(
    (intensity: ThrustIntensity, pointsAwarded = 0) => {
      if (burnResetTimerRef.current !== null) {
        window.clearTimeout(burnResetTimerRef.current);
      }
      setState((prev) => ({
        ...prev,
        thrustIntensity: intensity,
        lastAwardedPoints: pointsAwarded,
        burstKey: prev.burstKey + 1
      }));
      if (intensity !== 'idle') {
        burnResetTimerRef.current = window.setTimeout(() => {
          setState((prev) => ({ ...prev, thrustIntensity: 'idle' }));
        }, 1450);
      }
    },
    []
  );

  const refreshHistory = useCallback(async () => {
    const existing = loadStoredIdentity();
    if (!existing) return;
    try {
      const res = await rocketApi.getHistory(existing.player_credential, undefined, 8);
      setState((prev) => ({ ...prev, history: res.items }));
    } catch {
      // Non-fatal: history is optional telemetry
    }
  }, []);

  // Fetch public daily challenge availability on landing (read-only, never starts a timer)
  useEffect(() => {
    let active = true;
    rocketApi
      .getDailyChallenge()
      .then((daily) => {
        if (active) {
          setState((prev) => ({
            ...prev,
            dailyPreview: daily,
            dailyUnavailableReason: null
          }));
        }
      })
      .catch((err) => {
        if (!active) return;
        const msg =
          err instanceof RocketApiError && err.code === 'DAILY_CHALLENGE_UNAVAILABLE'
            ? 'Today’s Daily Challenge has not been published yet.'
            : null;
        setState((prev) => ({ ...prev, dailyUnavailableReason: msg }));
      });
    return () => {
      active = false;
    };
  }, []);

  // Recover active session from server-authoritative state on page refresh & load history
  useEffect(() => {
    let active = true;
    void refreshHistory();

    const storedSessionId = loadActiveSessionId();
    const existingIdentity = loadStoredIdentity();
    if (!storedSessionId || !existingIdentity) {
      return () => {
        active = false;
      };
    }

    rocketApi
      .getCurrentSession(existingIdentity.player_credential, storedSessionId)
      .then((current) => {
        if (!active) return;
        syncServerClock(current.server_time);

        if (current.status === 'abandoned') {
          saveActiveSessionId(null);
          return;
        }

        if (current.status === 'completed' && current.outcomes) {
          saveActiveSessionId(null);
          setState((prev) => ({
            ...prev,
            screen: 'completed',
            mode: current.mode,
            sessionId: current.session_id,
            position: current.position,
            totalQuestions: current.total_questions,
            score: current.final_score ?? current.score,
            outcomes: current.outcomes ?? [],
            deadlineAt: null,
            remainingSeconds: 0,
            feedback: null
          }));
          void refreshHistory();
          return;
        }

        const isResolved =
          current.question_state === 'correct' || current.question_state === 'timed_out';
        const serverMs = Date.parse(current.server_time);
        const deadlineMs = current.deadline_at ? Date.parse(current.deadline_at) : NaN;
        const remainingSecs =
          !isResolved && !Number.isNaN(deadlineMs) && !Number.isNaN(serverMs)
            ? Math.max(0, (deadlineMs - serverMs) / 1000)
            : 0;

        setState((prev) => ({
          ...prev,
          screen: isResolved ? 'question_resolved' : 'playing',
          mode: current.mode,
          sessionId: current.session_id,
          position: current.position,
          totalQuestions: current.total_questions,
          score: current.score,
          currentQuestion: current.current_question ?? null,
          deadlineAt: isResolved ? null : (current.deadline_at ?? null),
          remainingSeconds: remainingSecs,
          feedback:
            current.question_state === 'timed_out'
              ? { kind: 'late', message: 'Time expired on this stage. Advance to continue.' }
              : current.question_state === 'correct'
                ? { kind: 'correct', message: 'Stage cleared! Advance to the next question.' }
                : null
        }));
      })
      .catch((err) => {
        if (!active) return;
        if (err instanceof RocketApiError && (err.status === 401 || err.status === 404)) {
          saveActiveSessionId(null);
        }
      });

    return () => {
      active = false;
    };
  }, [refreshHistory, syncServerClock]);

  // Reconcile expired timer with backend when countdown reaches 0
  const syncTimeoutWithServer = useCallback(async () => {
    if (!state.sessionId || timeoutSyncInFlightRef.current) return;
    timeoutSyncInFlightRef.current = true;
    try {
      const identity = await ensurePlayerIdentity();
      const current = await rocketApi.getCurrentSession(identity.player_credential, state.sessionId);
      syncServerClock(current.server_time);

      if (current.status === 'completed' && current.outcomes) {
        saveActiveSessionId(null);
        triggerRocketMotion('wobble', 0);
        setState((prev) => ({
          ...prev,
          screen: 'completed',
          score: current.final_score ?? current.score,
          outcomes: current.outcomes ?? [],
          deadlineAt: null,
          remainingSeconds: 0,
          feedback: { kind: 'late', message: 'Time expired on the final question.' }
        }));
        void refreshHistory();
      } else if (current.question_state === 'timed_out') {
        triggerRocketMotion('wobble', 0);
        setState((prev) => ({
          ...prev,
          screen: 'question_resolved',
          score: current.score,
          deadlineAt: null,
          remainingSeconds: 0,
          feedback: {
            kind: 'late',
            message: 'Time’s up! No altitude gained on this stage.'
          }
        }));
      }
    } catch {
      // Allow manual retry / advance if transient network hiccup occurs
    } finally {
      timeoutSyncInFlightRef.current = false;
    }
  }, [state.sessionId, syncServerClock, triggerRocketMotion, refreshHistory]);

  // Client-side visual countdown synced strictly to backend deadline_at + server_time offset
  useEffect(() => {
    if (state.screen !== 'playing' || !state.deadlineAt) {
      return;
    }
    const deadlineMs = Date.parse(state.deadlineAt);
    if (Number.isNaN(deadlineMs)) return;

    const tick = () => {
      const estimatedServerNow = Date.now() + serverClockOffsetRef.current;
      const secs = Math.max(0, (deadlineMs - estimatedServerNow) / 1000);
      setState((prev) => ({ ...prev, remainingSeconds: secs }));
      if (secs <= 0) {
        void syncTimeoutWithServer();
      }
    };

    tick();
    const intervalId = window.setInterval(tick, 120);
    return () => window.clearInterval(intervalId);
  }, [state.screen, state.deadlineAt, syncTimeoutWithServer]);

  const startSession = useCallback(
    async (mode: GameMode) => {
      setState((prev) => ({ ...prev, isBusy: true, feedback: null }));
      try {
        let identity = await ensurePlayerIdentity();
        let launch;
        try {
          launch =
            mode === 'daily'
              ? await rocketApi.startDailySession(identity.player_credential)
              : await rocketApi.startUnlimitedSession(identity.player_credential);
        } catch (err) {
          // If stored credential was invalidated/revoked, initialize a fresh anonymous identity once
          if (err instanceof RocketApiError && err.status === 401) {
            clearStoredIdentity();
            identity = await ensurePlayerIdentity();
            launch =
              mode === 'daily'
                ? await rocketApi.startDailySession(identity.player_credential)
                : await rocketApi.startUnlimitedSession(identity.player_credential);
          } else {
            throw err;
          }
        }

        syncServerClock(launch.server_time);
        saveActiveSessionId(launch.session_id);
        const deadlineMs = Date.parse(launch.deadline_at);
        const serverMs = Date.parse(launch.server_time);
        const initialSecs = Math.max(0, (deadlineMs - serverMs) / 1000);

        setState((prev) => ({
          ...prev,
          screen: 'playing',
          mode: launch.mode,
          sessionId: launch.session_id,
          puzzleDate: launch.puzzle_date ?? null,
          position: launch.position,
          totalQuestions: launch.total_questions,
          score: launch.score,
          currentQuestion: launch.current_question,
          deadlineAt: launch.deadline_at,
          remainingSeconds: initialSecs,
          isBusy: false,
          feedback: null,
          outcomes: [],
          incorrectAttempts: 0,
          thrustIntensity: 'idle',
          lastAwardedPoints: 0
        }));
      } catch (err) {
        const message =
          err instanceof RocketApiError
            ? err.code === 'QUESTION_POOL_EXHAUSTED'
              ? 'The Unlimited question pool is currently empty. Try Daily Challenge or check back soon!'
              : err.code === 'DAILY_CHALLENGE_UNAVAILABLE'
                ? 'Today’s Daily Challenge is not published yet.'
                : err.message
            : 'Unable to reach Rocket launch control. Please check that the backend server is running.';
        setState((prev) => ({
          ...prev,
          isBusy: false,
          feedback: { kind: 'error', message }
        }));
      }
    },
    [syncServerClock]
  );

  const submitAnswer = useCallback(
    async (rawAnswer: string): Promise<boolean> => {
      const trimmed = rawAnswer.trim();
      if (!trimmed || !state.sessionId || state.isBusy) {
        return false;
      }

      setState((prev) => ({ ...prev, isBusy: true, feedback: null }));
      try {
        const identity = await ensurePlayerIdentity();
        const res = await rocketApi.submitAnswer(
          identity.player_credential,
          state.sessionId,
          state.position,
          trimmed
        );
        syncServerClock(res.server_time);

        if (res.outcome === 'correct') {
          const intensity = pointsToThrustIntensity(res.score_awarded, 'correct');
          triggerRocketMotion(intensity, res.score_awarded);

          if (res.status === 'completed' && res.outcomes) {
            saveActiveSessionId(null);
            setState((prev) => ({
              ...prev,
              screen: 'completed',
              score: res.final_score ?? res.score_total,
              outcomes: res.outcomes ?? [],
              deadlineAt: null,
              isBusy: false,
              feedback: {
                kind: 'correct',
                message: res.message || `Liftoff! +${res.score_awarded} points.`,
                pointsAwarded: res.score_awarded
              }
            }));
            void refreshHistory();
          } else {
            setState((prev) => ({
              ...prev,
              screen: 'question_resolved',
              score: res.score_total,
              deadlineAt: null,
              isBusy: false,
              feedback: {
                kind: 'correct',
                message: res.message || `Accepted! +${res.score_awarded} points.`,
                pointsAwarded: res.score_awarded
              }
            }));
          }
          return true;
        }

        if (res.outcome === 'incorrect') {
          triggerRocketMotion('wobble', 0);
          setState((prev) => ({
            ...prev,
            isBusy: false,
            incorrectAttempts: prev.incorrectAttempts + 1,
            feedback: {
              kind: 'incorrect',
              message: res.message || 'Not quite — try another answer while the timer is running!'
            }
          }));
          return false;
        }

        // outcome === 'late'
        triggerRocketMotion('wobble', 0);
        if (res.status === 'completed' && res.outcomes) {
          saveActiveSessionId(null);
          setState((prev) => ({
            ...prev,
            screen: 'completed',
            score: res.final_score ?? res.score_total,
            outcomes: res.outcomes ?? [],
            deadlineAt: null,
            remainingSeconds: 0,
            isBusy: false,
            feedback: { kind: 'late', message: res.message || 'Time expired on the final stage.' }
          }));
          void refreshHistory();
        } else {
          setState((prev) => ({
            ...prev,
            screen: 'question_resolved',
            score: res.score_total,
            deadlineAt: null,
            remainingSeconds: 0,
            isBusy: false,
            feedback: { kind: 'late', message: res.message || 'Time expired! Advance to the next stage.' }
          }));
        }
        return false;
      } catch (err) {
        const message =
          err instanceof RocketApiError ? err.message : 'Failed to submit answer. Please try again.';
        setState((prev) => ({
          ...prev,
          isBusy: false,
          feedback: { kind: 'error', message }
        }));
        return false;
      }
    },
    [state.sessionId, state.position, state.isBusy, syncServerClock, triggerRocketMotion, refreshHistory]
  );

  const advanceToNext = useCallback(async () => {
    if (!state.sessionId || state.isBusy) return;
    setState((prev) => ({ ...prev, isBusy: true, feedback: null }));
    try {
      const identity = await ensurePlayerIdentity();
      const res = await rocketApi.advanceSession(
        identity.player_credential,
        state.sessionId,
        state.position
      );
      syncServerClock(res.server_time);

      if (res.status === 'completed' && res.outcomes) {
        saveActiveSessionId(null);
        setState((prev) => ({
          ...prev,
          screen: 'completed',
          score: res.final_score ?? res.score,
          outcomes: res.outcomes ?? [],
          deadlineAt: null,
          isBusy: false,
          feedback: null
        }));
        void refreshHistory();
        return;
      }

      const deadlineMs = res.deadline_at ? Date.parse(res.deadline_at) : Date.now() + 30_000;
      const serverMs = Date.parse(res.server_time);
      const nextSecs = Math.max(0, (deadlineMs - serverMs) / 1000);

      setState((prev) => ({
        ...prev,
        screen: 'playing',
        position: res.position,
        score: res.score,
        currentQuestion: res.current_question ?? null,
        deadlineAt: res.deadline_at ?? null,
        remainingSeconds: nextSecs,
        isBusy: false,
        feedback: null
      }));
    } catch (err) {
      const message =
        err instanceof RocketApiError ? err.message : 'Unable to advance to the next question.';
      setState((prev) => ({
        ...prev,
        isBusy: false,
        feedback: { kind: 'error', message }
      }));
    }
  }, [state.sessionId, state.position, state.isBusy, syncServerClock, refreshHistory]);

  const returnToLanding = useCallback(() => {
    saveActiveSessionId(null);
    setState((prev) => ({
      ...prev,
      screen: 'landing',
      mode: null,
      sessionId: null,
      puzzleDate: null,
      position: 1,
      score: 0,
      currentQuestion: null,
      deadlineAt: null,
      remainingSeconds: 30,
      isBusy: false,
      feedback: null,
      outcomes: [],
      incorrectAttempts: 0,
      thrustIntensity: 'idle',
      lastAwardedPoints: 0
    }));
    void refreshHistory();
  }, [refreshHistory]);

  return {
    state,
    startSession,
    submitAnswer,
    advanceToNext,
    returnToLanding
  };
}
