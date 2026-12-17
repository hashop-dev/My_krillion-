# Reverse Engineering Report

## Scope

This report covers Phase 0 only: public-site observation, selected first-party browser code, a bounded six-submission validation check approved by the user, and an independent design recommendation for Rocket. No proprietary question set, answer bank, or artwork was copied. No Rocket game code was implemented.

## 1. Krillion architecture overview

The landing page displays seven prompts, a 25-second timer per prompt, a cumulative score, a depth meter, and animated creature artwork. First-party assets load from Next.js paths; response headers include Next.js and Vercel markers. This strongly suggests a Next.js/Vercel web app, although original source and deployment configuration were unavailable.

The client fetches the daily puzzle, collects a text answer, and posts it to a first-party API. The result screen shows a tier and score. Client code also references completion receipts, answer-correction settings, feedback, announcements, packs, party play, account progress, purchases, and unlock flows. See FRONTEND_ARCHITECTURE.md and NETWORK_BEHAVIOUR.md.

## 2. Question selection findings

- The public landing page showed dive number 155 on 2026-12-17 and described seven prompts per daily dive.
- A daily-puzzle request to GET /api/today returned 200.
- The first prompt was the same when repeated in a fresh anonymous browser profile on the same date. This supports a shared daily first prompt, but it does not prove that all users receive an identical full set.
- The client code reads the returned puzzle date and prompt IDs. The exact date seed, selection algorithm, shuffle, archive policy, and no-repeat window were not established.
- The full daily payload was not analyzed or reproduced in these reports. No proprietary prompt list was copied.

## 3. Answer database findings

The frontend submits answers to POST /api/submit; the route returned 200 during a controlled replay. The static request builder includes the prompt ID and raw answer. No complete answer-key or accepted-alias database was recovered. The actual validation data and matching implementation appear to be server-side or otherwise outside the selected client files.

A separate client preference controls whether proposed spelling corrections are previewed before scoring. That proves a correction-preview interface exists, not how the correction candidates are produced.

## 4. Answer validation findings

Six submissions covered an ordinary valid answer, a less-familiar valid answer, an incorrect answer, mixed capitalization, a plausible alternate term, and a repeat in a fresh session. Observed results were:

- Avatar: Plankton, 10 points.
- Rose quartz: Rare, 60 points.
- Narnia for a constrained city prompt: not accepted; the timer ended with 0 points.
- pEnCiL: accepted and displayed as Pencil, Plankton, 10 points.
- Kopi for a constrained drink prompt: Rare, 60 points.
- Repeating Avatar on the same first prompt in a fresh anonymous profile again produced Plankton, 10 points.

These observations support case-insensitive acceptance for one sample and repeatability of one prompt/result on one date. They do not establish a general synonym/alias system or its matching algorithm. Full categories, confidence, and limitations are in ANSWER_VALIDATION.md.

## 5. Rarity engine findings

The UI exposes six score values: 10, 15, 30, 60, 85, and 100 points. The first-party client defines those tier IDs and values. Sample scores also corresponded to depth increments of 100 metres per 10 points.

Client code includes answer-count and other-player-count helpers plus a 45-second refresh constant. No direct evidence linked those counts to tier assignment. The same Avatar answer received the same tier in the repeat, but one pair is insufficient to rule out dynamic scoring. The exact formula, data window, thresholds, manual overrides, and any model use are unknown. See RARITY_ENGINE.md.

## 6. Session and scoring findings

The public experience states seven prompts and 25 seconds per prompt. A timer countdown and text field were visible. An accepted answer displayed an additive tier score; an unaccepted response scored zero when the timer expired. The user's session stayed anonymous and required no sign-in.

Static client code sends date, prompt ID, player ID, run ID, answer, and correction-preview state to the submit route. Completion code references one receipt per prompt and a final score. We did not complete the full seven-prompt round, inspect server receipt enforcement, or determine whether player IDs persist across browsers.

## 7. Observable API architecture

Observed page-load traffic included GET /api/today and GET /api/announcements/current, both 200. The controlled repeat generated POST /api/submit, 200. Static bundle references also include POST /api/today/complete, /api/feedback, /api/suggest, /api/announcements/vote, and routes for party, packs, progress, purchases, restore, and unlock. Only the routes explicitly listed as observed have been confirmed over the network.

Many third-party ad and analytics requests accompanied page loads. The capture was incomplete and too noisy to describe the full request graph or attribute every failure. Request and response bodies were disabled for the controlled replay.

## 8. Investigation limitations

- The Git remote was empty, so there was no application code to inspect.
- The browser capture retained 14 of 16 first-party scripts; two exceeded the body-size cap. A broad multi-file analysis exceeded the REA result-size limit, so the analysis was narrowed.
- Selected JavaScript was parsed as inert source. Static paths and helper names do not prove runtime execution or server behavior.
- We did not inspect the full daily API body, answer database, backend source, database, model calls, admin tools, or internal documentation.
- The live tests cover six answer submissions and a single repeated prompt/result. No complete game, alternate date, second device, correction preview, typo matrix, or non-English input was tested.

## 9. Confidence

| Finding | Confidence |
|---|---|
| Seven prompts and 25 seconds per prompt are shown in the live product | High |
| Six displayed tier values and tested score outcomes | High |
| GET /api/today, GET /api/announcements/current, and POST /api/submit returned 200 in the observed captures | High |
| Next.js/Vercel implementation | Medium-high; inferred from shipped paths and headers |
| Identical full daily question set for all users | Low; only the first prompt was repeated |
| Case-insensitive matching | Medium; one mixed-case case was accepted |
| General alias or semantic matching | Low; one alternate term was accepted without a paired control |
| Exact rarity formula and use of player frequency | Unknown |

## 10. Recommendations for Rocket

1. Keep the prompt and answer bank independent. Use public data sources with recorded provenance, and write original prompts and feedback.
2. Make correctness and rarity separate server-side decisions. Store canonical entities, approved aliases, answer evidence, and review status.
3. Pin each daily set to a version so scores and historical results remain reproducible.
4. Keep the scoring curve configurable and use Rocket's own names and values.
5. Use aggregate player frequency only after a minimum response threshold; define the time window and freeze the scoring version per puzzle.
6. Treat model output as a candidate for review, not an unquestioned answer key.
7. Keep session validation and idempotent submission receipts on the server.
8. See ROCKET_TECHNICAL_SPECIFICATION.md for a proposed independent design and dataset notes.

