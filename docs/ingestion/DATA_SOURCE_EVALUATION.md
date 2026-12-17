# Rocket — Data Source Evaluation & Initial Source Strategy (D1)

**Milestone:** Phase 4 — D1 (Data Ingestion Architecture & Source Selection)  
**Status:** Proposed for Approval (Documentation Only)

---

## 1. Evaluation Criteria

Every candidate data source for Rocket is evaluated against ten operational and legal dimensions:

1. **Information Provided** — Domain coverage, factual depth, and entity/alias richness.
2. **Structure** — Structured knowledge graph / relational / Darwin Core vs. unstructured prose.
3. **Access Mechanisms** — Official REST/SPARQL APIs and bulk downloadable dumps.
4. **Licensing & Attribution** — Exact license terms, share-alike obligations, and required notices.
5. **Commercial-Use Considerations** — Whether commercial gameplay and monetization are permitted without share-alike contamination.
6. **Access Limitations & Usage Policies** — Rate limits, `User-Agent` mandates, concurrency caps, and fair-use rules.
7. **Freshness & Update Frequency** — Cadence of updates and stability of identifiers.
8. **Reliability & Known Limitations** — Vandalism, incomplete coverage, taxonomic churn, or ambiguity.
9. **Suitability for Original Trivia** — Ability to support original, single-answerable, verifiable prompts.
10. **Automated Collection Appropriateness** — Whether scripted batch/API ingestion is compliant and sustainable.

---

## 2. Candidate Source Evaluations

### 2.1 Wikidata

| Dimension | Assessment |
|---|---|
| **Information Provided** | Multilingual knowledge graph of entities (`Q`-items), properties (`P`-claims), qualifiers, references, labels, descriptions, and `also known as` aliases across geography, science, history, culture, biology, sports, and arts. |
| **Structure** | **Structured** (RDF triples, JSON entity documents, SPARQL query results). |
| **APIs / Datasets** | Wikidata Query Service (WDQS) SPARQL endpoint (`https://query.wikidata.org/sparql`), MediaWiki Action API / Wikidata REST API (`wbgetentities`), and full JSON/RDF dumps (`dumps.wikimedia.org`). |
| **Licensing & Attribution** | All structured data in the main namespace is dedicated to the public domain under **CC0 1.0 Universal (CC0 1.0)**. Attribution is not legally mandated by CC0, though Rocket records source provenance in `data_sources` as an engineering and editorial best practice. |
| **Commercial Use** | **Fully permitted** with zero share-alike or non-commercial restrictions. |
| **Access Limitations & Usage Policies** | Wikimedia's mandatory **User-Agent Policy** requires a descriptive header (`RocketIngestion/1.0 (<url>; mailto:<contact>)`). Default library user-agents or browser spoofing result in throttling (`403`/`429`) or IP blocks. WDQS enforces ~4 qps, max 5 concurrent queries, 60s query timeout, and ~60s SPARQL processing budget per minute. Batch `VALUES` clauses and/or bulk JSON dumps are strongly preferred over per-entity polling. |
| **Freshness** | Real-time community edits on live APIs; weekly full JSON dumps. |
| **Reliability & Limitations** | High coverage and stable `Q`-IDs (with redirect support when items merge), but susceptible to occasional vandalism, missing qualifiers (e.g., temporal bounds on officeholders/records), and inconsistent alias completeness (many aliases are informal or overly broad). |
| **Trivia Suitability** | **High.** Ideal backbone for factual claims, canonical entities (`external_ids.wikidata_qid`), and candidate aliases, provided prompts are authored/templated originally and facts are verified. |
| **Automated Collection** | **Appropriate**, using rate-limited batched SPARQL queries or periodic dump processing with a compliant `User-Agent`. |

---

### 2.2 Wikipedia

| Dimension | Assessment |
|---|---|
| **Information Provided** | Encyclopedic articles, infobox summaries, disambiguation pages, pageview statistics (useful as an auxiliary popularity signal), and inline citations to primary sources. |
| **Structure** | **Primarily unstructured** prose (wikitext/HTML), with semi-structured infoboxes and disambiguation links. |
| **APIs / Datasets** | MediaWiki Action API, Wikimedia REST API (`/api/rest_v1/page/summary/{title}`), Wikimedia Pageviews API, and XML/HTML dumps. |
| **Licensing & Attribution** | Article text is licensed under **CC BY-SA 4.0 International** (and dual-licensed GFDL for older text). Requires creator attribution ("Wikipedia contributors"), source link, indication of changes, and **ShareAlike** (derivative creative text must also be licensed under CC BY-SA 4.0). |
| **Commercial Use** | Permitted, **subject to ShareAlike** if copyrighted prose is copied or closely adapted. **Critical Copyright Boundary:** Raw **facts** (dates, measurements, names, classifications) are not copyrightable and may be used freely after independent synthesis; **prose/creative expression** is protected by CC BY-SA 4.0. |
| **Access Limitations & Usage Policies** | Wikimedia `User-Agent` Policy applies strictly. Wikimedia REST API and Action API impose polite rate limits (typically <=200 req/s for REST with proper User-Agent, much lower for unauthenticated Action API; bulk scraping of HTML pages is discouraged in favor of dumps/APIs). |
| **Freshness** | Continuous real-time edits; bi-weekly/monthly dumps. |
| **Reliability & Limitations** | Strong for mainstream topics and disambiguation, but community-edited prose can contain uncited claims or recentism. Infoboxes vary across templates. |
| **Trivia Suitability** | **Factual cross-checking and disambiguation only.** Must **never** copy or paraphrase article sentences closely into Rocket `question_revisions.prompt` to avoid CC BY-SA 4.0 ShareAlike obligations on Rocket's proprietary question bank. |
| **Automated Collection** | **Limited.** Appropriate for automated disambiguation checks, URL/citation verification, and optional pageview popularity signals—**not** for automated text-to-question scraping. |

---

### 2.3 Princeton WordNet (3.0 / 3.1)

| Dimension | Assessment |
|---|---|
| **Information Provided** | English lexical database organizing nouns, verbs, adjectives, and adverbs into **synsets** (synonym sets), definitions (glosses), hypernyms/hyponyms, and meronyms. |
| **Structure** | **Structured** lexical relational database. |
| **APIs / Datasets** | Official downloadable database packages from Princeton University (`wordnet.princeton.edu`), accessible locally via Python (`nltk.corpus.wordnet` or `wn` / `wordnet` packages) without runtime network calls. |
| **Licensing & Attribution** | **Princeton WordNet License** (permissive BSD-like). Allows use, copying, modification, and distribution for **any purpose (including commercial) without fee or royalty**, subject to: (1) retaining the Princeton copyright notice and license/disclaimer text on all copies, (2) citing WordNet in documentation/tools, (3) accepting the `"AS IS"` warranty disclaimer, and (4) **not** using "Princeton" or "Princeton University" in advertising/publicity without written permission (`WordNet®` is a registered trademark). |
| **Commercial Use** | **Permitted** free of charge when copyright notice, disclaimer, citation, and non-endorsement rules are respected. |
| **Access Limitations & Usage Policies** | Local dataset distribution; zero API rate limits once downloaded. |
| **Freshness** | **Static** (WordNet 3.0 / 3.1). Does not track modern proper nouns, recent pop culture, or current events. |
| **Reliability & Limitations** | Gold-standard English lexical taxonomy for common nouns and general concepts, but lacks proper-noun coverage (people, films, modern cities) and includes archaic or rare sense synonyms that would be too broad if imported blindly as trivia aliases. |
| **Trivia Suitability** | **Supporting lexical resource.** Excellent for identifying candidate synonyms/spelling variants for common-noun answers and checking hypernym/hyponym ambiguity during editorial review; not a standalone factual trivia source. |
| **Automated Collection** | **Appropriate** as a versioned local dataset snapshot (`data_sources` entry pinning `dataset_version = '3.1'` and full license/attribution text). |

---

### 2.4 GBIF (Global Biodiversity Information Facility)

| Dimension | Assessment |
|---|---|
| **Information Provided** | Scientific and vernacular species names, taxonomic hierarchies (kingdom through species/subspecies), species occurrence records, and dataset publisher metadata. |
| **Structure** | **Structured** (GBIF Backbone Taxonomy & Darwin Core occurrence JSON/DwC-A). |
| **APIs / Datasets** | GBIF REST API v1 (`https://api.gbif.org/v1/species/...`, `https://api.gbif.org/v1/occurrence/...`), Species API, and bulk Backbone Taxonomy / Occurrence downloads (with minted DOIs). |
| **Licensing & Attribution** | Governed by the **GBIF Data User Agreement**. Datasets and individual records carry one of three machine-readable licenses: **`CC0_1_0`**, **`CC_BY_4_0`**, or **`CC_BY_NC_4_0`**. **Dataset-level vs. Record-level:** Every dataset has a mandatory dataset-level license, **and** multi-contributor datasets (e.g., iNaturalist) attach **record-level** Darwin Core `license` URIs. Both levels must be checked! Attribution via dataset/download DOI and publishing organization is mandatory under the Data User Agreement and `CC BY 4.0`. |
| **Commercial Use** | **Mixed — requires strict filtering.** `CC0_1_0` and `CC_BY_4_0` permit commercial use (with attribution for `CC BY 4.0`). **`CC_BY_NC_4_0` prohibits commercial use** and **must be excluded** at query/ingestion time (`license=CC0_1_0&license=CC_BY_4_0` plus explicit post-fetch validation). |
| **Access Limitations & Usage Policies** | Open REST API without an API key for read queries; bulk asynchronous downloads require a free GBIF account. Automated scripts must throttle politely and avoid denial-of-service behavior. |
| **Freshness** | Regularly updated (GBIF Backbone Taxonomy refreshes periodically; occurrences update continuously). |
| **Reliability & Limitations** | Authoritative for scientific binomials and taxonomy, but vernacular/common names can overlap across regions (one common name mapping to multiple species, or vice versa). |
| **Trivia Suitability** | **Specialized supporting source.** Strong for biology, zoology, botany, and taxonomy questions and scientific/common-name alias pairing, once filtered to `CC0_1_0` / `CC_BY_4_0`. |
| **Automated Collection** | **Appropriate**, provided license filtering (`CC0_1_0` / `CC_BY_4_0` only) and DOI/publisher attribution capture are enforced automatically in Stage 1 and Stage 3. |

---

## 3. Recommended Initial Source Strategy

| Tier | Source | Role in Rocket | Required Controls |
|---|---|---|---|
| **Approved (Primary)** | **Wikidata** | Primary structured factual & entity source (`external_ids.wikidata_qid`, claims, candidate aliases). | Compliant Wikimedia `User-Agent`, rate limiting, batched SPARQL / dumps, `data_sources` provenance row. |
| **Approved (Supporting)** | **Princeton WordNet 3.1** | Common-noun synonym/lexical variant discovery and ambiguity checking. | Bundle Princeton `LICENSE` + copyright/disclaimer notice in repo & `data_sources.attribution`; editorial filtering of archaic senses. |
| **Conditionally Approved (Supporting)** | **GBIF (Species API & `CC0`/`CC BY` datasets)** | Specialized biological/taxonomic facts, scientific binomials, and vernacular aliases. | Hard filter rejecting `CC_BY_NC_4_0` at both dataset and record level; mandatory DOI/publisher attribution stored in `data_sources`. |
| **Conditionally Approved (Verification Only)** | **Wikipedia** | Factual cross-checking, disambiguation, and auxiliary pageview popularity signals. | **Zero prose copying.** Used only for factual verification and human/editorial cross-checks; never copy article sentences into `question_revisions.prompt`. |
| **Requires Further Legal / Technical Review** | Automated LLM/Wikipedia summary extraction; external popularity datasets | Potential future candidate-generation or popularity-prior aids. | Deferred; requires explicit copyright, hallucination, and terms-of-service review before any D2+ adoption. |
| **Rejected** | Proprietary trivia sites/banks (Krillion, Jeopardy archives, commercial quiz APIs), GBIF `CC_BY_NC_4_0`, unlicensed web scraping | None. | Strictly prohibited. |
