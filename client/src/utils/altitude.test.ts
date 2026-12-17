import { describe, expect, it } from 'vitest';
import {
  getAtmosphericZoneLabel,
  pointsToThrustIntensity,
  scoreToAltitudeMeters,
  scoreToFlightProgress,
} from './altitude';

describe('altitude and rocket thrust mapping', () => {
  it('converts backend score to non-negative altitude in metres', () => {
    expect(scoreToAltitudeMeters(0)).toBe(0);
    expect(scoreToAltitudeMeters(-25)).toBe(0);
    expect(scoreToAltitudeMeters(15)).toBe(150);
    expect(scoreToAltitudeMeters(420)).toBe(4200);
  });

  it('clamps flight progress smoothly between 0 and 1', () => {
    expect(scoreToFlightProgress(-10)).toBe(0);
    expect(scoreToFlightProgress(0)).toBe(0);
    expect(scoreToFlightProgress(325)).toBeCloseTo(0.5, 5);
    expect(scoreToFlightProgress(650)).toBe(1);
    expect(scoreToFlightProgress(900)).toBe(1);
  });

  it('never produces upward thrust for incorrect, late, or zero-point outcomes', () => {
    expect(pointsToThrustIntensity(0, 'incorrect')).toBe('wobble');
    expect(pointsToThrustIntensity(50, 'incorrect')).toBe('wobble');
    expect(pointsToThrustIntensity(0, 'late')).toBe('wobble');
    expect(pointsToThrustIntensity(0, 'correct')).toBe('idle');
    expect(pointsToThrustIntensity(20, 'idle')).toBe('idle');
  });

  it('scales upward burn intensity according to backend points awarded', () => {
    expect(pointsToThrustIntensity(10, 'correct')).toBe('gentle');
    expect(pointsToThrustIntensity(25, 'correct')).toBe('gentle');
    expect(pointsToThrustIntensity(26, 'correct')).toBe('strong');
    expect(pointsToThrustIntensity(65, 'correct')).toBe('strong');
    expect(pointsToThrustIntensity(66, 'correct')).toBe('super');
    expect(pointsToThrustIntensity(100, 'correct')).toBe('super');
  });

  it('maps altitude milestones to atmospheric zone labels', () => {
    expect(getAtmosphericZoneLabel(0)).toContain('Launchpad');
    expect(getAtmosphericZoneLabel(500)).toContain('Troposphere');
    expect(getAtmosphericZoneLabel(1800)).toContain('Cloud Deck');
    expect(getAtmosphericZoneLabel(3200)).toContain('Stratosphere');
    expect(getAtmosphericZoneLabel(5000)).toContain('Kármán Line');
  });
});
