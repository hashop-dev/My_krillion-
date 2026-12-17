export type ThrustIntensity = 'idle' | 'wobble' | 'gentle' | 'strong' | 'super';

/**
 * Converts backend-awarded score points into display altitude in metres.
 * 10 points = 100 m (consistent with Rocket's 10m-per-point visual altitude scale).
 */
export function scoreToAltitudeMeters(score: number): number {
  return Math.max(0, Math.round(score) * 10);
}

/**
 * Maps accumulated score (0..700+) to a normalized vertical progress 0..1
 * for smoothly panning the atmospheric skyscape from launchpad to upper orbit.
 */
export function scoreToFlightProgress(score: number): number {
  const clamped = Math.max(0, Math.min(score, 650));
  return clamped / 650;
}

/**
 * Maps a single accepted answer's backend-awarded points to a rocket burn intensity.
 * Incorrect / zero-point answers never produce upward thrust.
 */
export function pointsToThrustIntensity(pointsAwarded: number, outcome: 'correct' | 'incorrect' | 'late' | 'idle'): ThrustIntensity {
  if (outcome === 'incorrect' || outcome === 'late') {
    return 'wobble';
  }
  if (outcome !== 'correct' || pointsAwarded <= 0) {
    return 'idle';
  }
  if (pointsAwarded >= 66) {
    return 'super';
  }
  if (pointsAwarded >= 26) {
    return 'strong';
  }
  return 'gentle';
}

export function getAtmosphericZoneLabel(altitudeMeters: number): string {
  if (altitudeMeters <= 0) return 'Launchpad · 0 m';
  if (altitudeMeters < 1000) return 'Troposphere · Meadow Skies';
  if (altitudeMeters < 2500) return 'Cloud Deck · High Ascent';
  if (altitudeMeters < 4500) return 'Stratosphere · Cobalt Horizon';
  return 'Kármán Line · Edge of Space';
}
