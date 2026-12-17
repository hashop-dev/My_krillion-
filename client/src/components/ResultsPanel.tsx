import { CheckCircle2, Clock, Home, RotateCcw, Trophy, XCircle } from 'lucide-react';
import type { CompletionOutcome, GameMode } from '../api/types';
import { getAtmosphericZoneLabel, scoreToAltitudeMeters } from '../utils/altitude';

interface ResultsPanelProps {
  mode: GameMode | null;
  puzzleDate: string | null;
  finalScore: number;
  outcomes: CompletionOutcome[];
  incorrectAttempts: number;
  isBusy: boolean;
  onPlayAgain: (mode: GameMode) => void;
  onReturnHome: () => void;
}

export function ResultsPanel({
  mode,
  puzzleDate,
  finalScore,
  outcomes,
  incorrectAttempts,
  isBusy,
  onPlayAgain,
  onReturnHome
}: ResultsPanelProps) {
  const correctCount = outcomes.filter((o) => o.outcome === 'correct').length;
  const timeoutCount = outcomes.filter((o) => o.outcome === 'timed_out').length;
  const altitudeMeters = scoreToAltitudeMeters(finalScore);
  const zoneLabel = getAtmosphericZoneLabel(altitudeMeters);

  return (
    <div className="illustrated-card flex flex-col justify-between rounded-3xl p-6 sm:p-8">
      <div>
        <div className="inline-flex items-center gap-2 rounded-full border-2 border-[#14243B] bg-[#F4B942] px-3.5 py-1 text-xs font-extrabold uppercase tracking-wider text-[#14243B]">
          <Trophy className="h-3.5 w-3.5" />
          <span>
            Flight Complete · {mode === 'daily' ? `Daily ${puzzleDate ?? 'UTC'}` : 'Unlimited'}
          </span>
        </div>

        <div className="mt-4 flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="font-display text-3xl font-bold text-[#14243B] sm:text-4xl">
              {altitudeMeters.toLocaleString()} m
            </h2>
            <p className="text-sm font-semibold text-[#3A506B]">{zoneLabel}</p>
          </div>
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9] px-4 py-2 text-right">
            <div className="font-mono text-2xl font-bold text-[#E84D28]">{finalScore}</div>
            <div className="text-[11px] font-bold uppercase tracking-wider text-[#3A506B]">
              Final Score
            </div>
          </div>
        </div>

        {/* Summary Counters: Correct / Incorrect / Timeouts */}
        <div className="mt-5 grid grid-cols-3 gap-2.5">
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#E2F4E1] p-3 text-center">
            <CheckCircle2 className="mx-auto mb-1 h-4 w-4 text-[#245A26]" />
            <div className="font-mono text-xl font-bold text-[#245A26]">{correctCount}</div>
            <div className="text-xs font-bold text-[#245A26]">Correct</div>
          </div>
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#FDE8E4] p-3 text-center">
            <XCircle className="mx-auto mb-1 h-4 w-4 text-[#9E2A14]" />
            <div className="font-mono text-xl font-bold text-[#9E2A14]">{incorrectAttempts}</div>
            <div className="text-xs font-bold text-[#9E2A14]">Incorrect</div>
          </div>
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9] p-3 text-center">
            <Clock className="mx-auto mb-1 h-4 w-4 text-[#3A506B]" />
            <div className="font-mono text-xl font-bold text-[#14243B]">{timeoutCount}</div>
            <div className="text-xs font-bold text-[#3A506B]">Timeouts</div>
          </div>
        </div>

        {/* 7-Stage Flight Log */}
        <div className="mt-5 rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9]/60 p-4">
          <div className="mb-2.5 text-xs font-extrabold uppercase tracking-wider text-[#3A506B]">
            Stage-by-Stage Telemetry
          </div>
          <div className="grid grid-cols-7 gap-1.5">
            {outcomes.map((item) => {
              const isCorrect = item.outcome === 'correct';
              return (
                <div
                  key={item.position}
                  className={`flex flex-col items-center rounded-xl border-2 border-[#14243B] px-1 py-2 text-center ${
                    isCorrect ? 'bg-[#E2F4E1]' : 'bg-[#FFF9F0]'
                  }`}
                >
                  <span className="font-mono text-[10px] font-bold text-[#3A506B]">
                    Q{item.position}
                  </span>
                  <span
                    className={`mt-1 font-mono text-xs font-bold ${
                      isCorrect ? 'text-[#245A26]' : 'text-[#9E2A14]'
                    }`}
                  >
                    {isCorrect ? `+${item.score_awarded}` : '0'}
                  </span>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Actions */}
      <div className="mt-6 flex flex-col gap-3 sm:flex-row">
        <button
          type="button"
          disabled={isBusy}
          onClick={() => onPlayAgain(mode ?? 'unlimited')}
          className="illustrated-btn-primary flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-2xl px-5 py-3.5 font-display text-lg font-bold disabled:opacity-60"
        >
          <RotateCcw className="h-5 w-5" />
          <span>{mode === 'daily' ? 'Fly Daily Again' : 'Launch Unlimited'}</span>
        </button>
        <button
          type="button"
          disabled={isBusy}
          onClick={onReturnHome}
          className="illustrated-btn-secondary flex cursor-pointer items-center justify-center gap-2 rounded-2xl px-5 py-3.5 font-display text-lg font-bold disabled:opacity-60"
        >
          <Home className="h-5 w-5" />
          <span>Launchpad</span>
        </button>
      </div>
    </div>
  );
}
