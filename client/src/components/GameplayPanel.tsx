import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ArrowRight, CheckCircle2, Clock, Flame, Loader2, Send, XCircle } from 'lucide-react';
import type { GameMode, PublicQuestionDto } from '../api/types';
import type { FeedbackState, GameScreen } from '../state/useRocketGame';
import { scoreToAltitudeMeters } from '../utils/altitude';

interface GameplayPanelProps {
  screen: GameScreen;
  mode: GameMode | null;
  puzzleDate: string | null;
  position: number;
  totalQuestions: number;
  score: number;
  currentQuestion: PublicQuestionDto | null;
  remainingSeconds: number;
  isBusy: boolean;
  feedback: FeedbackState | null;
  onSubmitAnswer: (answer: string) => Promise<boolean>;
  onAdvance: () => Promise<void>;
  onAbort: () => void;
}

export function GameplayPanel({
  screen,
  mode,
  puzzleDate,
  position,
  totalQuestions,
  score,
  currentQuestion,
  remainingSeconds,
  isBusy,
  feedback,
  onSubmitAnswer,
  onAdvance,
  onAbort
}: GameplayPanelProps) {
  const [answer, setAnswer] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  // Clear and focus input whenever a new question stage becomes active
  useEffect(() => {
    setAnswer('');
    if (screen === 'playing') {
      inputRef.current?.focus();
    }
  }, [position, screen]);

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!answer.trim() || isBusy || screen !== 'playing') return;
    const accepted = await onSubmitAnswer(answer);
    if (!accepted) {
      setAnswer('');
      inputRef.current?.focus();
    }
  };

  const timerPct = Math.max(0, Math.min(100, (remainingSeconds / 30) * 100));
  const isUrgent = screen === 'playing' && remainingSeconds <= 7;
  const altitudeMeters = scoreToAltitudeMeters(score);

  return (
    <div className="illustrated-card flex flex-col justify-between rounded-3xl p-6 sm:p-8">
      <div>
        {/* Top Instrumentation Row */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="rounded-full border-2 border-[#14243B] bg-[#F5ECD9] px-3 py-1 font-mono text-xs font-bold uppercase text-[#14243B]">
              {mode === 'daily' ? `Daily · ${puzzleDate ?? 'UTC'}` : 'Unlimited'}
            </span>
            <span className="rounded-full border-2 border-[#14243B] bg-[#FFF9F0] px-3 py-1 font-mono text-xs font-bold text-[#14243B]">
              Question {position} / {totalQuestions}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5 rounded-full border-2 border-[#14243B] bg-[#F4B942] px-3.5 py-1 font-mono text-sm font-bold text-[#14243B]">
              <Flame className="h-4 w-4 fill-[#E84D28] text-[#14243B]" />
              <span>{score} pts</span>
            </div>
            <button
              type="button"
              onClick={onAbort}
              className="cursor-pointer rounded-full border-2 border-[#14243B]/30 px-2.5 py-1 text-xs font-bold text-[#3A506B] hover:border-[#14243B] hover:text-[#14243B]"
            >
              Exit
            </button>
          </div>
        </div>

        {/* 7-Stage Progress Dots */}
        <div className="mt-4 flex items-center gap-1.5" aria-label={`Stage ${position} of ${totalQuestions}`}>
          {Array.from({ length: totalQuestions }, (_, idx) => {
            const stageNum = idx + 1;
            const isDone = stageNum < position;
            const isCurrent = stageNum === position;
            return (
              <div
                key={stageNum}
                className={`h-2.5 flex-1 rounded-full border border-[#14243B] transition-colors ${
                  isDone
                    ? 'bg-[#5B9A59]'
                    : isCurrent
                      ? 'bg-[#E84D28]'
                      : 'bg-[#F5ECD9]'
                }`}
              />
            );
          })}
        </div>

        {/* Server-Authoritative Visual Countdown Bar */}
        <div className="mt-5">
          <div className="mb-1.5 flex items-center justify-between text-xs font-bold">
            <span className="inline-flex items-center gap-1.5 text-[#3A506B]">
              <Clock className={`h-4 w-4 ${isUrgent ? 'text-[#E84D28]' : 'text-[#14243B]'}`} />
              <span>Stage Countdown</span>
            </span>
            <span
              className={`font-mono text-sm font-bold ${
                isUrgent ? 'text-[#E84D28]' : 'text-[#14243B]'
              }`}
            >
              {Math.ceil(remainingSeconds)}s
            </span>
          </div>
          <div className="h-3.5 w-full overflow-hidden rounded-full border-2 border-[#14243B] bg-[#F5ECD9]">
            <div
              className={`h-full transition-[width] duration-100 ease-linear ${
                isUrgent ? 'bg-[#E84D28]' : 'bg-[#5B9A59]'
              }`}
              style={{ width: `${timerPct}%` }}
            />
          </div>
        </div>

        {/* Question Prompt Card */}
        <div className="mt-6 rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9]/75 p-5">
          {currentQuestion?.category ? (
            <div className="mb-2 inline-block rounded-lg border border-[#14243B] bg-[#FFF9F0] px-2.5 py-0.5 text-xs font-bold uppercase tracking-wide text-[#3A506B]">
              {currentQuestion.category}
            </div>
          ) : null}
          <h2 className="font-display text-2xl font-bold leading-snug text-[#14243B] sm:text-[26px]">
            {currentQuestion?.prompt ?? 'Preparing next stage…'}
          </h2>
          <p className="mt-2 font-mono text-xs font-semibold text-[#3A506B]">
            Current Altitude: {altitudeMeters.toLocaleString()} m
          </p>
        </div>

        {/* Feedback Banner */}
        {feedback ? (
          <div
            role="status"
            className={`mt-4 flex items-center gap-2.5 rounded-2xl border-2 border-[#14243B] px-4 py-3 text-sm font-bold ${
              feedback.kind === 'correct'
                ? 'bg-[#E2F4E1] text-[#245A26]'
                : feedback.kind === 'incorrect' || feedback.kind === 'late' || feedback.kind === 'error'
                  ? 'bg-[#FDE8E4] text-[#9E2A14]'
                  : 'bg-[#F5ECD9] text-[#14243B]'
            }`}
          >
            {feedback.kind === 'correct' ? (
              <CheckCircle2 className="h-5 w-5 shrink-0" />
            ) : (
              <XCircle className="h-5 w-5 shrink-0" />
            )}
            <span>{feedback.message}</span>
          </div>
        ) : null}
      </div>

      {/* Answer Input or Advance Control */}
      <div className="mt-6">
        {screen === 'playing' ? (
          <form onSubmit={handleSubmit} className="flex flex-col gap-3 sm:flex-row">
            <label htmlFor="rocket-answer-input" className="sr-only">
              Your answer
            </label>
            <input
              ref={inputRef}
              id="rocket-answer-input"
              type="text"
              value={answer}
              onChange={(e) => setAnswer(e.target.value)}
              maxLength={200}
              disabled={isBusy}
              autoComplete="off"
              placeholder="Type your answer and press Enter…"
              className="w-full flex-1 rounded-2xl border-[2.5px] border-[#14243B] bg-[#FFF9F0] px-4 py-3.5 text-base font-semibold text-[#14243B] placeholder:text-[#3A506B]/60 focus:outline-none focus:ring-4 focus:ring-[#F4B942]/60 disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={isBusy || answer.trim().length === 0}
              className="illustrated-btn-primary inline-flex cursor-pointer items-center justify-center gap-2 rounded-2xl px-6 py-3.5 font-display text-lg font-bold disabled:cursor-not-allowed disabled:opacity-55"
            >
              {isBusy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Send className="h-5 w-5" />}
              <span>Launch</span>
            </button>
          </form>
        ) : (
          <button
            type="button"
            disabled={isBusy}
            onClick={() => void onAdvance()}
            className="illustrated-btn-primary flex w-full cursor-pointer items-center justify-center gap-2.5 rounded-2xl px-6 py-4 font-display text-xl font-bold disabled:cursor-not-allowed disabled:opacity-60"
          >
            {isBusy ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <>
                <span>{position < totalQuestions ? `Next Stage (${position + 1} / ${totalQuestions})` : 'View Flight Debrief'}</span>
                <ArrowRight className="h-5 w-5" />
              </>
            )}
          </button>
        )}
      </div>
    </div>
  );
}
