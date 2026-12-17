# Rocket Technical Specification

## 1. Goal and boundary

Build an original daily open-answer trivia game using Rocket's own prompts, assets, tier names, and answer data. Use the Krillion investigation only to understand observable interaction patterns. Do not copy its question database, answer bank, illustrations, text, source code, or branding.

The handoff sets Rocket's answer timer to 30 seconds. Keep that value configurable; Krillion displayed 25 seconds during this investigation. Do not start Phase 1 implementation until the user approves it.

## 2. Proposed stack

- Frontend: React and Vite, Tailwind CSS, Framer Motion; add Three.js/React Three Fiber only when a small visual prototype proves it is needed.
- API: Node.js and Express REST endpoints.
- Data: Supabase PostgreSQL. Keep content and scoring relational; use pgvector only as an optional candidate-search aid.
- Data pipeline: Python ingestion and review tools for public reference data, deduplication, alias suggestions, and rarity enrichment.
- Hosting: Vercel for frontend, Render for API workers, Supabase Cloud for database. Keep secrets and answer keys server-side.

## 3. Core data model

| Entity | Recommended fields |
|---|---|
| Questions | id, prompt, category, difficulty, semantic fingerprint, approval status, author, version, created_at |
| Entities / Answers | id, canonical label, entity type, reference IDs, approval status |
| Accepted aliases | id, answer_id, alias text, normalized form, language, alias type, source, review status |
| Question-answer map | question_id, answer_id, validity evidence, rarity band, score version, editor note |
| Daily puzzle | puzzle_id, puzzle_date_utc, question-set version, status, published_at |
| Puzzle prompts | puzzle_id, position, question_id; unique puzzle_id + position and puzzle_id + question_id |
| Sessions | session_id, puzzle_id, pseudonymous player ID, start time, last activity, completion status |
| Submissions | session_id, prompt position, raw answer, normalized answer, validation status, matched entity, score, receipt, submitted_at |
| Reservations | question_id, scope ID, reservation time, uniqueness scope, release time |
| Rarity observations | question_id, answer_id, observation window, unique answer count, total eligible submissions, sample threshold, tier version |
| Source provenance | source ID, dataset version, license ID, attribution text, retrieved_at, source URL |

Use reservations to prevent accidental duplicate question assignment within the declared schedule or pack. Do not globally lock a daily question after the first player sees it; if every player should receive the same puzzle, the published daily set is shared read-only content.

## 4. Daily puzzle selection

- Select and publish one reviewed seven-question set for each UTC date.
- Store the exact question IDs, order, and content version in a daily-puzzle record. Never rebuild historical sets from the current question pool.
- If generation is automated, use a deterministic seeded selector over approved content, with category and difficulty constraints. Persist its output before the day begins.
- Enforce a no-repeat window against previously published puzzle sets, not against individual player sessions.
- Keep archival access read-only and separate from current-game submission routes.

## 5. Answer validation pipeline

1. Normalize with Unicode NFKC, case-folding, trimming, and whitespace/punctuation rules that preserve meaning. Version these rules.
2. Try exact normalized canonical match.
3. Try only approved aliases, redirects, and inflection variants linked to the canonical entity. Record provenance for every alias.
4. If an answer is plausible but ambiguous, return a review/uncertain status or use a model to suggest a candidate for human review. Do not silently accept an unsupported semantic match.
5. Where a user-facing correction is safe, show the corrected candidate before scoring. Keep raw and corrected answer strings separately for auditing.
6. If no accepted match exists, allow a retry while the timer remains; score zero when time expires. Rate-limit retries and make each final submission idempotent.
7. Build a reviewed validation matrix before release: canonical, approved alias, case/punctuation variant, plausible near-match, misspelling, incorrect answer, and ambiguous candidate.

Use PostgreSQL exact indexes and a small alias table first. pgvector may retrieve candidate entities for review, but vector similarity must not be the final correctness decision.

## 6. Rarity and scoring

- Keep answer correctness separate from answer rarity.
- Store a configurable score band per question-answer mapping and a score-version identifier.
- Use a Rocket-specific tier curve and names. Do not reuse Krillion's tier names, descriptive copy, exact curve, or artwork.
- For crowd-based rarity, calculate a normalized frequency only from eligible Rocket submissions, use a minimum sample threshold, and record the population, date window, and denominator.
- Prefer a scheduled rarity snapshot over live score changes. Freeze a day's score version when the puzzle is published.
- Keep manual overrides auditable with editor, reason, timestamp, and prior value.

A possible independent formula can map a smoothed answer frequency percentile to Rocket's own score bands. The formula should be selected after usability tests and published as product rules; the investigation did not recover Krillion's formula.

## 7. Session and API design

Suggested endpoints:

| Endpoint | Purpose |
|---|---|
| GET /api/daily | Return today's public prompt set and timer metadata, never answer keys |
| POST /api/sessions | Create a pseudonymous session with a server-generated run ID |
| POST /api/sessions/{id}/answers | Validate one prompt answer, enforce order and deadline, return accepted status, tier, points, and a one-use receipt |
| POST /api/sessions/{id}/complete | Close the run after all seven prompt receipts or recorded timeouts |
| GET /api/archive/{date} | Return the archived public puzzle and published results, with answer data governed by Rocket's own disclosure policy |

The server owns the start time, prompt order, expiry, correctness, rarity snapshot, total score, and completion status. Require an idempotency key per prompt. Reject submissions for an unknown run, wrong prompt, stale deadline, reused receipt, or altered score. The client should animate the returned score but never calculate the authoritative result.

Use a short-lived pseudonymous player ID unless a durable account is necessary. Keep gameplay data minimal, document retention, and aggregate rarity counts without exposing individual answers.

## 8. Independent data strategy and licensing

| Source | Useful role | Reuse notes |
|---|---|---|
| Wikidata | Entity IDs, labels, aliases, types, and relationships | Structured data is released under CC0. Record the entity ID and retrieval/version metadata. See [Wikidata licensing](https://www.wikidata.org/wiki/Wikidata:Licensing). |
| Wikipedia | Broad reference coverage and article-existence signals | Text is generally CC BY-SA 4.0 and GFDL; attribution, share-alike, and change notices may apply. Prefer article-existence or editorial signals over copying prose into prompts. See [Wikimedia reuse guidance](https://foundation.wikimedia.org/wiki/Legal:Wikimedia_Developer_App_Guidelines/en). |
| Princeton WordNet 3.0 | English synonym sets, lexical relations, and morphology | The license permits use, modification, and distribution without fee if its notice and conditions accompany copies. Review the license for Rocket's intended use. See [WordNet license](https://wordnet.princeton.edu/license-and-commercial-use). |
| GBIF | Species, taxonomy, scientific names, and occurrence data | Record-level licenses may be CC0, CC BY, or CC BY-NC. Filter out non-commercial records if Rocket may be commercial; preserve required attribution and dataset citation. See [GBIF publishing guidance](https://www.gbif.org/publishing-data) and [GBIF terms](https://www.gbif.org/terms). |

Do not assume that a source's general reputation grants rights to every field, media item, or dataset. Store license and attribution alongside imported records. Validate each dataset and individual resource before production use.

## 9. Release sequence

1. Phase 0: research reports and dataset/license review — complete.
2. Phase 1: after approval, define Rocket's game rules, content authoring workflow, scoring curve, and privacy requirements.
3. Phase 2: build API/data model and a text-only seven-prompt prototype.
4. Phase 3: add visual depth effects, archive, social sharing, and optional packs after the core loop works.
5. Before launch, review the full answer matrix, timer edge cases, replay protection, accessibility, and data licenses.

This specification is a design proposal only. No application code, database, or deployment resources were created during Phase 0.
