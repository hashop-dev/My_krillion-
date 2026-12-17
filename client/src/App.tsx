import { LaunchScene } from './components/LaunchScene';
import { LandingHero } from './components/LandingHero';
import { GameplayPanel } from './components/GameplayPanel';
import { ResultsPanel } from './components/ResultsPanel';
import { useRocketGame } from './state/useRocketGame';

export function App() {
  const { state, startSession, submitAnswer, advanceToNext, returnToLanding } = useRocketGame();

  return (
    <div className="min-h-screen bg-gradient-to-b from-[#72C4EB] via-[#A9DEF5] to-[#D7F1FC] px-4 py-5 sm:px-6 sm:py-8">
      <div className="mx-auto flex max-w-6xl flex-col gap-5">
        {/* Compact Top Header */}
        <header className="flex items-center justify-between">
          <button
            type="button"
            onClick={returnToLanding}
            className="inline-flex cursor-pointer items-center gap-2.5 rounded-full border-2 border-[#14243B] bg-[#FFF9F0] px-4 py-1.5 shadow-[0_3px_0_#14243B]"
          >
            <span className="h-3 w-3 rounded-full border border-[#14243B] bg-[#E84D28]" />
            <span className="font-display text-lg font-bold tracking-tight text-[#14243B]">
              ROCKET
            </span>
          </button>

          <div className="rounded-full border-2 border-[#14243B] bg-[#FFF9F0]/90 px-3.5 py-1.5 font-mono text-xs font-bold text-[#3A506B]">
            Trivia Launch Adventure
          </div>
        </header>

        {/* Main Responsive Two-Column Illustrated Stage */}
        <main className="grid grid-cols-1 items-stretch gap-5 lg:grid-cols-12">
          {/* Persistent Illustrated Launchpad & Ascent Scene */}
          <section className="lg:col-span-5" aria-label="Rocket launch scene">
            <LaunchScene
              score={state.score}
              thrustIntensity={state.thrustIntensity}
              lastAwardedPoints={state.lastAwardedPoints}
              burstKey={state.burstKey}
              isPlayingOrComplete={state.screen !== 'landing'}
            />
          </section>

          {/* Interactive Flight Deck (Landing / Gameplay / Results) */}
          <section className="flex flex-col lg:col-span-7">
            {state.screen === 'landing' ? (
              <LandingHero
                isBusy={state.isBusy}
                feedback={state.feedback}
                dailyPreview={state.dailyPreview}
                dailyUnavailableReason={state.dailyUnavailableReason}
                history={state.history}
                onStartMode={(mode) => void startSession(mode)}
              />
            ) : state.screen === 'completed' ? (
              <ResultsPanel
                mode={state.mode}
                puzzleDate={state.puzzleDate}
                finalScore={state.score}
                outcomes={state.outcomes}
                incorrectAttempts={state.incorrectAttempts}
                isBusy={state.isBusy}
                onPlayAgain={(mode) => void startSession(mode)}
                onReturnHome={returnToLanding}
              />
            ) : (
              <GameplayPanel
                screen={state.screen}
                mode={state.mode}
                puzzleDate={state.puzzleDate}
                position={state.position}
                totalQuestions={state.totalQuestions}
                score={state.score}
                currentQuestion={state.currentQuestion}
                remainingSeconds={state.remainingSeconds}
                isBusy={state.isBusy}
                feedback={state.feedback}
                onSubmitAnswer={submitAnswer}
                onAdvance={advanceToNext}
                onAbort={returnToLanding}
              />
            )}
          </section>
        </main>
      </div>
    </div>
  );
}

export default App;
