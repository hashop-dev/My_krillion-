import { motion, AnimatePresence } from 'framer-motion';
import type { ThrustIntensity } from '../utils/altitude';

interface RocketCharacterProps {
  intensity: ThrustIntensity;
  isAirborne: boolean;
  lastAwardedPoints?: number;
  burstKey: number;
  className?: string;
}

const FLAME_SCALE: Record<ThrustIntensity, number> = {
  idle: 0,
  wobble: 0,
  gentle: 0.72,
  strong: 1.05,
  super: 1.48
};

export function RocketCharacter({
  intensity,
  isAirborne,
  lastAwardedPoints,
  burstKey,
  className = ''
}: RocketCharacterProps) {
  const flameScale = FLAME_SCALE[intensity];
  const isBurning = flameScale > 0;

  return (
    <div className={`relative inline-flex flex-col items-center select-none ${className}`}>
      {/* Points callout badge on successful burn */}
      <AnimatePresence>
        {isBurning && lastAwardedPoints && lastAwardedPoints > 0 ? (
          <motion.div
            key={`pts-${burstKey}`}
            initial={{ opacity: 0, y: 12, scale: 0.7 }}
            animate={{ opacity: 1, y: -22, scale: 1 }}
            exit={{ opacity: 0, y: -42, scale: 0.9 }}
            transition={{ duration: 0.9, ease: 'easeOut' }}
            className="pointer-events-none absolute -top-8 z-20 rounded-full border-2 border-[#14243B] bg-[#F4B942] px-3 py-0.5 font-mono text-sm font-bold text-[#14243B] shadow-[0_3px_0_#14243B]"
          >
            +{lastAwardedPoints} pts · +{lastAwardedPoints * 10}m
          </motion.div>
        ) : null}
      </AnimatePresence>

      {/* Rocket body with Framer Motion physics */}
      <motion.div
        key={`body-${intensity === 'wobble' ? burstKey : 'steady'}`}
        animate={
          intensity === 'wobble'
            ? {
                x: [0, -8, 7, -5, 4, 0],
                rotate: [0, -3.5, 3, -2, 1.5, 0],
                y: 0
              }
            : isBurning
              ? {
                  y: [0, -10 * flameScale, -4 * flameScale, -12 * flameScale, 0],
                  x: intensity === 'super' ? [0, -1.5, 1.5, -1, 1, 0] : 0,
                  rotate: [0, -0.8, 0.8, 0]
                }
              : isAirborne
                ? {
                    y: [0, -6, 0],
                    rotate: [0, 0.8, 0, -0.8, 0]
                  }
                : {
                    y: [0, -1.5, 0],
                    rotate: 0
                  }
        }
        transition={
          intensity === 'wobble'
            ? { duration: 0.45, ease: 'easeInOut' }
            : isBurning
              ? { duration: 0.85, ease: 'easeOut' }
              : { duration: isAirborne ? 3.2 : 4.2, repeat: Infinity, ease: 'easeInOut' }
        }
        className="relative z-10"
      >
        <svg
          width="136"
          height="210"
          viewBox="0 0 136 210"
          fill="none"
          xmlns="http://www.w3.org/2000/svg"
          role="img"
          aria-label="Rocket spacecraft illustration"
          className="drop-shadow-[0_6px_0_rgba(20,36,59,0.22)]"
        >
          {/* Left Fin */}
          <path
            d="M40 124 C20 136 12 158 14 176 L41 163 Z"
            fill="#C83A18"
            stroke="#14243B"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />
          <path d="M36 133 C24 142 19 154 19 167" stroke="#F4845F" strokeWidth="2.5" strokeLinecap="round" />

          {/* Right Fin */}
          <path
            d="M96 124 C116 136 124 158 122 176 L95 163 Z"
            fill="#C83A18"
            stroke="#14243B"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />
          <path d="M100 133 C112 142 117 154 117 167" stroke="#A62B10" strokeWidth="2.5" strokeLinecap="round" />

          {/* Engine Nozzle Bell */}
          <path
            d="M52 164 L84 164 L91 182 C76 186 60 186 45 182 Z"
            fill="#4A5D75"
            stroke="#14243B"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />
          <line x1="56" y1="173" x2="80" y2="173" stroke="#8FA3BA" strokeWidth="2.5" strokeLinecap="round" />

          {/* Main Fuselage */}
          <path
            d="M68 12 C92 38 100 84 96 158 C84 166 52 166 40 158 C36 84 44 38 68 12 Z"
            fill="#E84D28"
            stroke="#14243B"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />

          {/* Warm sunlit highlight on left side of fuselage */}
          <path
            d="M66 20 C51 44 45 86 47 152 L55 154 C53 90 58 48 68 22 Z"
            fill="#F36D44"
            opacity="0.7"
          />

          {/* Cream Nose Band */}
          <path
            d="M51 48 C61 44 75 44 85 48 L89 62 C76 58 60 58 47 62 Z"
            fill="#FFF8EC"
            stroke="#14243B"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Lower Cream Mechanical Band */}
          <path
            d="M42 134 C58 138 78 138 94 134 L95 148 C78 153 58 153 41 148 Z"
            fill="#FFF8EC"
            stroke="#14243B"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Rivets on lower mechanical band */}
          <circle cx="51" cy="142" r="2.2" fill="#14243B" />
          <circle cx="68" cy="144" r="2.2" fill="#14243B" />
          <circle cx="85" cy="142" r="2.2" fill="#14243B" />

          {/* Center Stabilizer Fin */}
          <path
            d="M68 134 L73 168 L68 175 L63 168 Z"
            fill="#F4B942"
            stroke="#14243B"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Porthole Outer Cream Frame */}
          <circle
            cx="68"
            cy="95"
            r="20"
            fill="#FFF8EC"
            stroke="#14243B"
            strokeWidth="3.5"
          />
          {/* Porthole Glass */}
          <circle
            cx="68"
            cy="95"
            r="13.5"
            fill="#1D3557"
            stroke="#14243B"
            strokeWidth="2.5"
          />
          {/* Porthole Sky Reflection */}
          <path
            d="M59 91 C60 85 66 83 72 85"
            stroke="#90E0EF"
            strokeWidth="3"
            strokeLinecap="round"
          />
          <circle cx="75" cy="90" r="2" fill="#FFF8EC" />

          {/* Nose Cone Cap */}
          <path
            d="M68 12 C75 20 80 30 83 40 C73 37 63 37 53 40 C56 30 61 20 68 12 Z"
            fill="#FFF8EC"
            stroke="#14243B"
            strokeWidth="3.2"
            strokeLinejoin="round"
          />
          {/* Nose Needle Antenna */}
          <line x1="68" y1="3" x2="68" y2="12" stroke="#14243B" strokeWidth="3.5" strokeLinecap="round" />
          <circle cx="68" cy="3" r="3" fill="#F4B942" stroke="#14243B" strokeWidth="2" />
        </svg>

        {/* Dynamic Exhaust Plume */}
        <div className="pointer-events-none -mt-5 flex flex-col items-center">
          <AnimatePresence>
            {isBurning || isAirborne ? (
              <motion.svg
                key={`flame-${intensity}`}
                width="88"
                height="110"
                viewBox="0 0 88 110"
                fill="none"
                initial={{ opacity: 0, scaleY: 0.3, scaleX: 0.6 }}
                animate={{
                  opacity: isBurning ? 1 : 0.72,
                  scaleY: isBurning ? [flameScale * 0.9, flameScale * 1.15, flameScale * 0.95] : [0.42, 0.52, 0.42],
                  scaleX: isBurning ? [0.92, 1.08, 0.95] : [0.68, 0.75, 0.68]
                }}
                exit={{ opacity: 0, scaleY: 0.2 }}
                transition={{
                  duration: isBurning ? 0.24 : 0.45,
                  repeat: Infinity,
                  ease: 'easeInOut'
                }}
                style={{ transformOrigin: '44px 0px' }}
              >
                {/* Outer Warm Orange Flame */}
                <path
                  d="M24 2 C16 32 22 68 44 104 C66 68 72 32 64 2 Z"
                  fill="#E84D28"
                  stroke="#14243B"
                  strokeWidth="3"
                  strokeLinejoin="round"
                />
                {/* Mid Golden Flame */}
                <path
                  d="M30 2 C25 26 30 52 44 82 C58 52 63 26 58 2 Z"
                  fill="#F4B942"
                />
                {/* Hot Cream Core */}
                <path
                  d="M36 2 C34 18 37 36 44 54 C51 36 54 18 52 2 Z"
                  fill="#FFF8EC"
                />
                {/* Shock diamonds for super burns */}
                {intensity === 'super' ? (
                  <>
                    <polygon points="44,58 38,68 44,78 50,68" fill="#FFF8EC" opacity="0.9" />
                    <polygon points="44,80 40,87 44,94 48,87" fill="#FFF8EC" opacity="0.8" />
                  </>
                ) : null}
              </motion.svg>
            ) : null}
          </AnimatePresence>

          {/* Soft steam puffs when idle on launchpad or puff on wobble */}
          {!isBurning && !isAirborne ? (
            <div className="flex items-center gap-4 pt-1">
              <motion.span
                animate={{ x: [-2, -16], y: [0, -6], opacity: [0.7, 0], scale: [0.6, 1.3] }}
                transition={{ duration: 2.2, repeat: Infinity, ease: 'easeOut' }}
                className="h-4 w-4 rounded-full border-2 border-[#14243B]/20 bg-[#FFF9F0]"
              />
              <motion.span
                animate={{ x: [2, 16], y: [0, -6], opacity: [0.7, 0], scale: [0.6, 1.3] }}
                transition={{ duration: 2.2, delay: 1.1, repeat: Infinity, ease: 'easeOut' }}
                className="h-4 w-4 rounded-full border-2 border-[#14243B]/20 bg-[#FFF9F0]"
              />
            </div>
          ) : null}
        </div>
      </motion.div>
    </div>
  );
}
