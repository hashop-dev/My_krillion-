# Rarity Engine Investigation

## Observed score bands

The live result interface lists six tiers and fixed point values:

| Tier | Points |
|---|---:|
| Plankton | 10 |
| Too Clever | 15 |
| Schooler | 30 |
| Rare | 60 |
| Deep Cut | 85 |
| One in a Krillion | 100 |

In the tested run, the interface awarded 10 points for Avatar and the mixed-case answer pEnCiL, and 60 points for Rose quartz and Kopi. The visible depth rose by 100 metres per 10 points in these examples (10 points → 100 m; 60 points → 600 m). The accumulated total was consistent with adding the displayed point values. This confirms those sample outcomes, not the complete score implementation.

The interface's tier descriptions frame Plankton as the answer many people blurt out and Rare as a genuinely uncommon answer. Those labels describe the product's intended meaning; they do not expose the formula.

## Static observations and competing explanations

A first-party bundle defines the six tier identifiers and point values. Another first-party bundle contains helpers named answerCount and otherPlayerCount, a 45-second popularity refresh constant, and a start-date constant. This is evidence that the client has some popularity/count display logic. The research did not establish that these counts determine the tier returned by /api/submit.

| Hypothesis | Supporting evidence | Missing or contrary evidence |
|---|---|---|
| Curated or precomputed answer-to-tier mapping | Tier IDs and points are enumerated in client code; the repeated Avatar answer received the same tier in a second anonymous session. | No server-side answer table or tier-assignment code was inspected; a single repeat cannot prove fixed assignment. |
| Dynamic player-frequency scoring | Popularity/count helpers and a refresh interval appear in a first-party bundle. | No captured count response or direct link between a live count and a score. The score did not visibly change in the one repeat, but the sample is too small to rule out dynamic scoring. |
| Editorial overrides or rarity labels | Tier copy is editorial in tone, and all six tiers are presented as named bands. | No editorial interface, override table, or maintainer documentation was observed. |
| Model-assisted semantic validation or rarity | A server-facing answer endpoint returns a score that is not computed from the visible client code. | No model request, model output, prompt, or model provider was observed. |

## Finding

The score bands and point values are observed with high confidence. The underlying assignment formula is unknown. It could combine a curated answer map, player frequency, outside popularity signals, semantic classification, or manual adjustments. No exact proprietary formula was recovered.

For Rocket, keep correctness and rarity as separate decisions. Start with a versioned, curated rarity band per accepted answer and prompt. If crowd rarity is desired, derive it from Rocket's own normalized submissions with a minimum sample threshold and a defined time window, then freeze the daily score version. Do not let low-volume live counts move an answer's score unpredictably, and use Rocket's own tier names and scoring curve.
