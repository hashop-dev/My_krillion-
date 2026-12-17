# Rocket — Wikidata Property Allowlist & Set-Aggregation Strategy (Phase B)

All structured facts extracted for Rocket trivia use **Wikidata (`CC0-1.0`)** under an explicit property allowlist in [fact_extractor.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/fact_extractor.py). Unsupported properties are routed to the `unsupported_fact` review queue and never silently converted into questions.

---

## 1. Curated Property Allowlist

| Property Key | Wikidata PID | Meaning | Validation Requirements | Entity-Resolution Requirements | Known Ambiguity & Mitigation |
|---|---|---|---|---|---|
| `instance_of` | `P31` | Class membership (e.g., noble gas, planet, flightless bird) | Non-empty class label; verified `CC0-1.0` evidence | Subject must have stable `wikidata_qid` and canonical English label | Over-broad classes (e.g., "object"); restricted to bounded trivia sets via `SetQuestionSpec` |
| `subclass_of` | `P279` | Taxonomic or conceptual subclass | Non-empty superclass label; verified `CC0-1.0` evidence | Subject must have stable `wikidata_qid` | Deep hierarchies can include obscure intermediate clades; only explicitly scoped sets are generated |
| `parent_astronomical_body` | `P397` | Primary body orbited by a natural satellite | Validated astronomical body label (e.g., Jupiter, Saturn) | Moon entity resolved by `wikidata_qid`; aliases (e.g., `Jupiter II`) bound to same entity | Temporary/irregular numbered moons; editorial review curates named moons |
| `author` | `P50` | Author of a literary work (e.g., Shakespeare plays) | Non-empty author label; verified work entity | Work resolved by `wikidata_qid`; common subtitle variants handled via approved aliases | Disputed attributions excluded during editorial review |
| `creator` | `P170` | Creator of an artwork or invention | Non-empty creator label; verified work entity | Artwork resolved by `wikidata_qid` | Workshop/attributed works excluded unless consensus attribution |
| `discoverer_or_inventor` | `P61` | Discoverer of an element/phenomenon or inventor | Non-empty person/team label | Entity resolved by `wikidata_qid` | Co-discoverers require multi-answer or explicit editorial scoping |
| `shares_border_with` | `P47` | Sovereign land-border neighbor | Non-empty sovereign state label | Country resolved by `wikidata_qid`; maritime-only borders excluded | Disputed territories excluded; only sovereign states included |
| `parent_taxon` | `P171` | Immediate or scoped parent biological taxon (e.g., genus *Panthera*) | Validated biological taxon | Taxon resolved by `wikidata_qid` (optional `gbif_taxon_key` cross-check) | Common name vs. binomial name handled via canonical label + approved aliases |
| `endemic_to` | `P183` | Geographic region to which a species is native/endemic | Non-empty geographic region | Species resolved by `wikidata_qid` | Introduced ranges excluded; native/endemic only |
| `inception` | `P571` | Year/date of creation or founding | Normalized year/date quantity | Subject resolved by `wikidata_qid` | Approximate ancient dates require explicit qualifier/editorial review |

*(Existing allowlisted properties `P36`, `P246`, `P1086`, `P2146`, `P106`, `P1552`, `P297` remain unchanged.)*

---

## 2. Set-Aggregation Generation (`SetAggregationQuestionGenerator`)

[question_generator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/question_generator.py) implements `SetAggregationQuestionGenerator`:

- Groups verified `ExtractedFact` records sharing `(predicate_id, object_value)` under an explicit `SetQuestionSpec` (`inclusion_criterion`, `min_answers >= 3`).
- Emits one open-ended multi-answer `QuestionCandidate` with per-answer `CanonicalAnswer`, `evidence_ids`, `source_references`, and `compute_multi_answer_content_hash`.
- Refuses to emit a set if fewer than `min_answers` verified entities exist.
- Never auto-approves `editorial_status`; every answer and question must pass explicit editorial approval and per-answer rarity curation before PostgreSQL import.
