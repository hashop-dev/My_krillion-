# Answer Validation

## Method

On 2026-12-17, six answer submissions were made through the public Krillion interface after the user approved a bounded live-site check. The submissions used anonymous sessions. Five were entered in one session; the sixth repeated the first answer in a fresh anonymous Chromium profile. The test notes below paraphrase prompt categories rather than copying the prompt set.

## Controlled observations

| Check | Prompt category (paraphrased) | Submitted answer | Observed result | Confidence |
|---|---|---|---|---|
| Ordinary valid answer | Film containing aliens, with a popularity threshold | Avatar | Accepted as Plankton, 10 points. | High |
| Less-familiar valid answer | Naturally pink item | Rose quartz | Accepted as Rare, 60 points. | High |
| Incorrect answer | City or town beginning with a specified letter | Narnia | UI reported “Check your spelling.” The response was not accepted; when the timer expired it showed “Nothing landed” and added 0 points. | High for rejection; medium for exact reason |
| Case variation | Common item that gets shorter with use | pEnCiL | Accepted; the result displayed “Pencil” as Plankton, 10 points. | High for acceptance; medium for whether title-casing is a display-only transform |
| Plausible alternate term | One-word drink ending in a specified letter | Kopi | Accepted as Rare, 60 points. This shows that this term is accepted for this prompt; it does not establish a general alias resolver. | High for acceptance; low for mechanism |
| Repeat | Same first prompt on a second fresh anonymous session | Avatar | The same first prompt appeared again and the answer again scored Plankton, 10 points. | High for this one repeated prompt |

The first five prompts were part of a seven-prompt daily round. The repeat check used a separate, empty browser profile. The evidence supports repeatability of the first daily prompt and this answer's tier on the test date; it does not prove that every prompt is shared or that every answer's score is fixed.

## What the client code adds

Static inspection found a client request to POST /api/submit with the raw answer, date, prompt ID, player ID, run ID, and a correction-preview flag. The browser showed a 200 response for a controlled submission. The interface includes an answer-corrections setting, enabled by default; its description says corrections can be previewed before scoring. This research did not trigger a correction preview or test the setting in its off state.

## Conclusions and unknowns

- Mixed capitalization was accepted in one clear case. This is consistent with case-insensitive comparison or normalization, but one sample does not reveal the full normalization rules.
- A rejected answer receives no points when the prompt expires. The UI's “Check your spelling” message does not establish that the server uses a spelling dictionary; it may be a general retry message.
- An alternate lexical term was accepted, but there was no paired canonical answer on the same prompt. It could be a known alias, an accepted entity name, or broader semantic validation.
- No exact-match database, accepted-alias list, typo threshold, semantic model, or moderation path was recovered.
- Untested cases include accents, punctuation, spacing, alternate scripts, plurals, misspellings, duplicate submissions, corrected-answer previews, and the remaining four score tiers.

The six entries are controlled examples only. No proprietary question list or answer database was copied into the repository.
