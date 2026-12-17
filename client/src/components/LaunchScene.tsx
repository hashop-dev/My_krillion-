import { motion } from 'framer-motion';
import {
  getAtmosphericZoneLabel,
  scoreToAltitudeMeters,
  scoreToFlightProgress,
  type ThrustIntensity
} from '../utils/altitude';
import { RocketCharacter } from './RocketCharacter';

interface LaunchSceneProps {
  score: number;
  thrustIntensity: ThrustIntensity;
  lastAwardedPoints?: number;
  burstKey: number;
  isPlayingOrComplete: boolean;
}

export function LaunchScene({
  score,
  thrustIntensity,
  lastAwardedPoints,
  burstKey,
  isPlayingOrComplete
}: LaunchSceneProps) {
  const altitudeMeters = scoreToAltitudeMeters(score);
  const progress = scoreToFlightProgress(score);
  const isAirborne = altitudeMeters > 0;
  const zoneLabel = getAtmosphericZoneLabel(altitudeMeters);

  // Smoothly pan the illustrated sky + launchpad downward as altitude rises (0% -> 100%)
  const groundOffsetPx = Math.round(progress * 440);
  const cloudParallaxPx = Math.round(progress * 260);
  const starOpacity = Math.max(0, Math.min(1, (progress - 0.52) / 0.38));

  return (
    <div className="relative h-full min-h-[340px] w-full overflow-hidden rounded-3xl border-[2.5px] border-[#14243B] shadow-[0_6px_0_#14243B]">
      {/* Multi-altitude natural sky gradient (daytime blue -> stratosphere cobalt -> upper twilight) */}
      <motion.div
        className="absolute inset-0"
        animate={{
          background:
            progress < 0.35
              ? 'linear-gradient(180deg, #5BB8E8 0%, #8FD4F4 55%, #D7F1FC 100%)'
              : progress < 0.72
                ? 'linear-gradient(180deg, #275E9C 0%, #4E9AD1 55%, #A9DEF5 100%)'
                : 'linear-gradient(180deg, #162647 0%, #24477B 55%, #5C9FD2 100%)'
        }}
        transition={{ duration: 1.1, ease: 'easeInOut' }}
      />

      {/* Subtle natural stars appearing only at high stratosphere / edge of space */}
      <motion.svg
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full"
        animate={{ opacity: starOpacity }}
        transition={{ duration: 1.0 }}
        viewBox="0 0 400 500"
        preserveAspectRatio="xMidYMid slice"
      >
        {[
          [42, 48, 2.2],
          [110, 32, 1.6],
          [184, 72, 2.5],
          [265, 44, 1.8],
          [340, 66, 2.2],
          [74, 130, 1.7],
          [318, 138, 2.0],
          [220, 120, 1.5],
          [148, 165, 2.1],
          [368, 110, 1.6]
        ].map(([cx, cy, r], idx) => (
          <circle key={idx} cx={cx} cy={cy} r={r} fill="#FFF9F0" opacity="0.88" />
        ))}
      </motion.svg>

      {/* Warm Illustrated Sun */}
      <motion.div
        aria-hidden="true"
        animate={{ y: cloudParallaxPx * 0.35, opacity: Math.max(0.25, 1 - progress * 0.8) }}
        transition={{ type: 'spring', stiffness: 45, damping: 16 }}
        className="pointer-events-none absolute right-7 top-7 h-16 w-16 rounded-full border-[2.5px] border-[#14243B] bg-[#F4B942] shadow-[0_0_0_8px_rgba(244,185,66,0.28)]"
      />

      {/* Parallax Illustrated Clouds */}
      <motion.div
        aria-hidden="true"
        animate={{ y: cloudParallaxPx }}
        transition={{ type: 'spring', stiffness: 42, damping: 15 }}
        className="pointer-events-none absolute inset-x-0 top-0 h-[620px]"
      >
        {/* Cloud 1 */}
        <svg className="absolute left-6 top-16 w-32 opacity-95" viewBox="0 0 150 64" fill="none">
          <path
            d="M28 52 H122 C134 52 142 44 142 34 C142 25 134 18 124 18 C120 9 110 4 98 6 C92 1 78 0 68 8 C58 4 44 9 40 20 C26 20 16 28 16 38 C16 46 21 52 28 52 Z"
            fill="#FFF9F0"
            stroke="#14243B"
            strokeWidth="2.5"
            strokeLinejoin="round"
          />
        </svg>

        {/* Cloud 2 */}
        <svg className="absolute right-8 top-36 w-36 opacity-90" viewBox="0 0 160 66" fill="none">
          <path
            d="M24 54 H134 C145 54 152 46 152 36 C152 27 144 20 133 21 C128 10 116 6 104 9 C95 2 80 3 72 12 C62 8 48 14 44 24 C30 23 18 31 18 41 C18 49 20 54 24 54 Z"
            fill="#FFF9F0"
            stroke="#14243B"
            strokeWidth="2.5"
            strokeLinejoin="round"
          />
        </svg>

        {/* High-altitude cloud layer visible as rocket climbs */}
        <svg className="absolute left-14 -top-24 w-40 opacity-85" viewBox="0 0 160 60" fill="none">
          <path
            d="M20 48 H140 C148 48 154 41 154 33 C154 25 147 19 138 20 C131 10 116 8 104 14 C94 6 76 7 68 18 C54 15 40 22 36 32 C24 31 16 37 16 43 C16 46 18 48 20 48 Z"
            fill="#FFF9F0"
            stroke="#14243B"
            strokeWidth="2.5"
            strokeLinejoin="round"
          />
        </svg>
      </motion.div>

      {/* Top HUD: Altitude & Atmospheric Zone */}
      <div className="relative z-20 flex items-center justify-between gap-2 p-4">
        <div className="inline-flex items-center gap-2 rounded-full border-2 border-[#14243B] bg-[#FFF9F0]/95 px-3.5 py-1.5 text-xs font-bold text-[#14243B] shadow-[0_3px_0_#14243B]">
          <span className="h-2.5 w-2.5 rounded-full bg-[#E84D28]" />
          <span>{zoneLabel}</span>
        </div>
        <div className="rounded-full border-2 border-[#14243B] bg-[#FFF9F0]/95 px-3.5 py-1.5 font-mono text-xs font-bold text-[#14243B] shadow-[0_3px_0_#14243B]">
          ALT {altitudeMeters.toLocaleString()} m
        </div>
      </div>

      {/* Central Illustrated Rocket */}
      <motion.div
        className="relative z-20 flex items-end justify-center pt-4 pb-16"
        animate={{
          y: isAirborne ? -Math.min(48, 14 + progress * 34) : 14
        }}
        transition={{ type: 'spring', stiffness: 55, damping: 14 }}
      >
        <RocketCharacter
          intensity={thrustIntensity}
          isAirborne={isAirborne}
          lastAwardedPoints={lastAwardedPoints}
          burstKey={burstKey}
          className={isPlayingOrComplete ? 'scale-95 sm:scale-100' : 'scale-100 sm:scale-110'}
        />
      </motion.div>

      {/* Rolling Green Hills, Launch Facility & Concrete Pad (descends as rocket climbs) */}
      <motion.div
        aria-hidden="true"
        animate={{ y: groundOffsetPx }}
        transition={{ type: 'spring', stiffness: 45, damping: 16 }}
        className="pointer-events-none absolute inset-x-0 bottom-0 z-10 h-44"
      >
        <svg
          viewBox="0 0 600 180"
          preserveAspectRatio="none"
          className="h-full w-full"
          fill="none"
        >
          {/* Distant Sunlit Green Hill */}
          <path
            d="M0 112 Q140 52 290 100 T600 94 L600 180 L0 180 Z"
            fill="#7DB96E"
            stroke="#14243B"
            strokeWidth="3"
          />
          {/* Foreground Meadow Hill */}
          <path
            d="M0 132 Q190 88 380 124 T600 116 L600 180 L0 180 Z"
            fill="#569454"
            stroke="#14243B"
            strokeWidth="3"
          />

          {/* Launch Control Bunker (left) */}
          <rect
            x="44"
            y="112"
            width="74"
            height="36"
            rx="6"
            fill="#F5ECD9"
            stroke="#14243B"
            strokeWidth="3"
          />
          <rect x="56" y="122" width="22" height="11" rx="2" fill="#2A6F97" stroke="#14243B" strokeWidth="2" />
          <rect x="86" y="122" width="20" height="11" rx="2" fill="#2A6F97" stroke="#14243B" strokeWidth="2" />
          {/* Telemetry Dish */}
          <line x1="68" y1="112" x2="68" y2="96" stroke="#14243B" strokeWidth="3" />
          <path d="M58 96 Q68 85 78 96 Z" fill="#FFF9F0" stroke="#14243B" strokeWidth="2.5" />

          {/* Red & Cream Steel Launch Gantry Tower (right of pad) */}
          <g stroke="#14243B" strokeWidth="2.8" strokeLinejoin="round">
            <rect x="382" y="34" width="28" height="114" fill="#FFF9F0" />
            <line x1="382" y1="56" x2="410" y2="56" />
            <line x1="382" y1="78" x2="410" y2="78" />
            <line x1="382" y1="100" x2="410" y2="100" />
            <line x1="382" y1="122" x2="410" y2="122" />
            <line x1="382" y1="34" x2="410" y2="56" stroke="#E84D28" strokeWidth="2.5" />
            <line x1="410" y1="56" x2="382" y2="78" stroke="#E84D28" strokeWidth="2.5" />
            <line x1="382" y1="78" x2="410" y2="100" stroke="#E84D28" strokeWidth="2.5" />
            <line x1="410" y1="100" x2="382" y2="122" stroke="#E84D28" strokeWidth="2.5" />
            {/* Umbilical Swing Arm */}
            <rect x="342" y="54" width="40" height="8" rx="3" fill="#E84D28" />
            {/* Gantry Beacon */}
            <circle cx="396" cy="27" r="5" fill="#F4B942" />
          </g>

          {/* Concrete Launchpad Apron & Flame Trench */}
          <path
            d="M196 146 L404 146 L422 172 L178 172 Z"
            fill="#D8D2C5"
            stroke="#14243B"
            strokeWidth="3"
            strokeLinejoin="round"
          />
          <rect
            x="252"
            y="148"
            width="96"
            height="14"
            rx="4"
            fill="#5C6B7A"
            stroke="#14243B"
            strokeWidth="2.5"
          />
          {/* Caution Stripes */}
          <rect x="206" y="156" width="26" height="8" rx="2" fill="#F4B942" stroke="#14243B" strokeWidth="2" />
          <rect x="368" y="156" width="26" height="8" rx="2" fill="#F4B942" stroke="#14243B" strokeWidth="2" />
        </svg>
      </motion.div>

      {/* Right-side Vertical Altitude Progress Track */}
      <div
        aria-label="Rocket altitude progress"
        className="absolute right-3.5 bottom-4 top-16 z-20 hidden w-3 flex-col justify-end overflow-hidden rounded-full border-2 border-[#14243B] bg-[#FFF9F0]/80 sm:flex"
      >
        <motion.div
          className="w-full rounded-full bg-[#E84D28]"
          animate={{ height: `${Math.max(4, Math.round(progress * 100))}%` }}
          transition={{ type: 'spring', stiffness: 60, damping: 16 }}
        />
      </div>
    </div>
  );
}
