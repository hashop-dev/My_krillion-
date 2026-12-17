import { useState } from 'react';
import { Calendar, ChevronDown, ChevronUp, Compass, Flame, History, Loader2, Sparkles } from 'lucide-react';
import type { DailyChallengeResponse, GameMode, HistoryItemDto } from '../api/types';
import type { FeedbackState } from '../state/useRocketGame';
import { scoreToAltitudeMeters } from '../utils/altitude';

interface LandingHeroProps {
  isBusy: boolean;
  feedback: FeedbackState | null;
  dailyPreview: DailyChallengeResponse | null;
  dailyUnavailableReason: string | null;
  history: HistoryItemDto[];
  onStartMode: (mode: GameMode) => void;
}

export function LandingHero({
  isBusy,
  feedback,
  dailyPreview,
  dailyUnavailableReason,
  history,
  onStartMode
}: LandingHeroProps) {
  const [showDailyPrompts, setShowDailyPrompts] = useState(false);
  return (
    <div className="illustrated-card flex flex-col justify-between rounded-3xl p-6 sm:p-8">
      <div>
        {/* Brand Emblem */}
        <div className="mb-4 inline-flex items-center gap-2 rounded-full border-2 border-[#14243B] bg-[#F4B942] px-3.5 py-1 text-xs font-extrabold uppercase tracking-wider text-[#14243B]">
          <Flame className="h-3.5 w-3.5 fill-[#E84D28] text-[#14243B]" />
          <span>7 Stages · 30s Per Launch</span>
        </div>

        <h1 className="font-display text-4xl font-bold tracking-tight text-[#14243B] sm:text-5xl">
          ROCKET
        </h1>
        <p className="mt-2 text-base font-medium leading-relaxed text-[#3A506B] sm:text-lg">
          Your knowledge is the fuel. Answer seven open-ended trivia prompts to launch your rocket
          higher into the sky — the rarer your answer, the stronger the burn.
        </p>

        {/* Flight Briefing Highlights */}
        <div className="mt-6 grid grid-cols-3 gap-2.5">
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9] p-3 text-center">
            <div className="font-mono text-lg font-bold text-[#14243B]">7</div>
            <div className="text-xs font-semibold text-[#3A506B]">Questions</div>
          </div>
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9] p-3 text-center">
            <div className="font-mono text-lg font-bold text-[#E84D28]">30s</div>
            <div className="text-xs font-semibold text-[#3A506B]">Per Stage</div>
          </div>
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9] p-3 text-center">
            <div className="font-mono text-lg font-bold text-[#3F7A41]">Rarity</div>
            <div className="text-xs font-semibold text-[#3A506B]">Boosts Thrust</div>
          </div>
        </div>

        {/* Error banner if launch failed */}
        {feedback?.kind === 'error' ? (
          <div
            role="alert"
            className="mt-5 rounded-2xl border-2 border-[#14243B] bg-[#FDE8E4] px-4 py-3 text-sm font-semibold text-[#9E2A14]"
          >
            {feedback.message}
          </div>
        ) : null}
      </div>

      {/* Primary Mode Actions */}
      <div className="mt-7 flex flex-col gap-3.5">
        <button
          type="button"
          disabled={isBusy}
          onClick={() => onStartMode('unlimited')}
          className="illustrated-btn-primary flex w-full cursor-pointer items-center justify-between rounded-2xl px-5 py-4 text-left disabled:cursor-not-allowed disabled:opacity-60"
        >
          <div className="flex items-center gap-3.5">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl border-2 border-[#14243B] bg-[#FFF9F0] text-[#E84D28]">
              {isBusy ? <Loader2 className="h-5 w-5 animate-spin" /> : <Compass className="h-5 w-5" />}
            </span>
            <div>
              <div className="font-display text-xl font-bold leading-tight">Play Unlimited</div>
              <div className="text-xs font-medium text-[#FFF9F0]/90">
                Seven fresh, globally unique questions every launch
              </div>
            </div>
          </div>
          <Sparkles className="h-5 w-5 shrink-0 opacity-90" />
        </button>

        <button
          type="button"
          disabled={isBusy}
          onClick={() => onStartMode('daily')}
          className="illustrated-btn-secondary flex w-full cursor-pointer items-center justify-between rounded-2xl px-5 py-4 text-left disabled:cursor-not-allowed disabled:opacity-60"
        >
          <div className="flex items-center gap-3.5">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl border-2 border-[#14243B] bg-[#F4B942] text-[#14243B]">
              <Calendar className="h-5 w-5" />
            </span>
            <div>
              <div className="font-display text-xl font-bold leading-tight text-[#14243B]">
                Daily Challenge
              </div>
              <div className="text-xs font-medium text-[#3A506B]">
                {dailyPreview
                  ? `Shared UTC puzzle · ${dailyPreview.puzzle_date}`
                  : dailyUnavailableReason ?? 'Shared seven-stage daily launch'}
              </div>
            </div>
          </div>
          <span className="rounded-full border-2 border-[#14243B] bg-[#FFF9F0] px-2.5 py-0.5 font-mono text-xs font-bold text-[#14243B]">
            UTC
          </span>
        </button>

        {/* Optional read-only preview of today's 7 published Daily prompts (no timer started) */}
        {dailyPreview && dailyPreview.items.length > 0 ? (
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#F5ECD9]/70 px-4 py-3">
            <button
              type="button"
              onClick={() => setShowDailyPrompts((v) => !v)}
              className="flex w-full cursor-pointer items-center justify-between text-xs font-extrabold uppercase tracking-wider text-[#14243B]"
            >
              <span>Preview Today’s {dailyPreview.items.length} Daily Prompts</span>
              {showDailyPrompts ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>
            {showDailyPrompts ? (
              <ol className="mt-2.5 space-y-1.5 border-t border-[#14243B]/20 pt-2.5 text-xs font-medium text-[#14243B]">
                {dailyPreview.items.map((item) => (
                  <li key={item.question_id} className="flex items-start gap-2">
                    <span className="font-mono font-bold text-[#E84D28]">{item.position}.</span>
                    <span>{item.prompt}</span>
                  </li>
                ))}
              </ol>
            ) : null}
          </div>
        ) : null}

        {/* Recent Flight History (from GET /api/v1/history) */}
        {history.length > 0 ? (
          <div className="rounded-2xl border-2 border-[#14243B] bg-[#FFF9F0] px-4 py-3">
            <div className="mb-2 flex items-center gap-1.5 text-xs font-extrabold uppercase tracking-wider text-[#3A506B]">
              <History className="h-3.5 w-3.5" />
              <span>Recent Flights</span>
            </div>
            <ul className="space-y-1.5">
              {history.slice(0, 4).map((item) => (
                <li
                  key={item.session_id}
                  className="flex items-center justify-between rounded-xl border border-[#14243B]/20 bg-[#F5ECD9]/50 px-3 py-1.5 text-xs"
                >
                  <div className="flex items-center gap-2">
                    <span className="rounded-md border border-[#14243B] bg-[#FFF9F0] px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase text-[#14243B]">
                      {item.mode === 'daily' ? `Daily ${item.puzzle_date ?? ''}` : 'Unlimited'}
                    </span>
                    <span className="font-semibold capitalize text-[#3A506B]">{item.status}</span>
                  </div>
                  <div className="font-mono font-bold text-[#14243B]">
                    {item.final_score} pts · {scoreToAltitudeMeters(item.final_score).toLocaleString()} m
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}
