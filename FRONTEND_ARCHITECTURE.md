# Frontend Architecture

## Observed

- The public landing page identifies itself as the Krillion Daily Dive and displays 7 prompts with 25 seconds for each.
- The screen is built around a vertical depth display, a cumulative score, a krill character, tier feedback, sound/settings controls, and navigation to the archive, packs, party, and unlimited modes.
- The result screen exposes six tier labels and their score values: Plankton 10, Too Clever 15, Schooler 30, Rare 60, Deep Cut 85, and One in a Krillion 100.
- The game uses animated depth and creature artwork. No original artwork was copied into this repository.
- Settings text describes answer corrections as a preview before scoring; turning the setting off accepts the corrected entry immediately. Static client preferences default answer corrections to on and are stored in local storage.

## Inferred from delivered assets and response headers

- First-party assets load from /_next/static/ and contain a Turbopack bundle bootstrap. The root response included Next.js and Vercel-related headers. This strongly suggests a Next.js application deployed through Vercel; the original build configuration was not available to verify.
- The UI combines server-delivered puzzle data with client-side input, countdown, animation, and score display. This is supported by the observed page and the first-party client bundle, but the exact component tree and rendering boundaries are unknown.
- The tier values and labels are represented in client code and are displayed in the result interface. The validation and rarity assignment still appear to be decided by the server-facing submission flow.

## Not established

- The original source repository, complete component graph, mobile layout behavior, accessibility coverage, and exact rendering framework versions were not available.
- No evidence established that the game uses Three.js or any other specific 3D engine. Its visual depth effect should not be treated as proof of a particular rendering library.
- The full design system, ad configuration, account model, and internal moderation tooling are unknown.

## Implications for Rocket

Keep the UI implementation independent. A React/Vite frontend remains suitable for Rocket. Build the round as an explicit state machine (landing, prompt, submitting, result, complete), keep keyboard and screen-reader input accessible, and treat the timer and score received from the API as authoritative. The original's depth metaphor is useful product context, but recreate the visual language and assets independently.
