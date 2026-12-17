# Rocket — Fact Extraction, Question Generation & Answer Validation (D4-A)

**Milestone:** Phase 4 — D4-A (Fact Extraction, Question Generation & Answer Validation)

---

## 1. Workflow Overview

D4-A transforms resolved `NormalizedEntityRecord`s from `ingestion/staging/normalized/<run_id>/entities/` into original, evidence-backed `QuestionCandidate`s without performing rarity scoring or production database imports.

1. **Fact Extraction ([fact_extractor.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/fact_extractor.py)):**
   - Applies a strict property allowlist (`P36` capital, `P246` chemical symbol, `P1086` atomic number, `P2146` orbital period, `P106` occupation, `P1552` has_property, `P297` ISO 3166-1 alpha-2).
   - Unsupported properties or empty values emit `unsupported_fact` review items instead of silently failing.
   - WordNet `NormalizedLexicalRecord`s are never treated as real-world entity facts.
2. **Evidence Provenance ([evidence.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/models/evidence.py)):**
   - Every `ExtractedFact` and `QuestionCandidate` carries one or more immutable `EvidenceRecord`s (`evidence_id`, `source`, `source_record_id`, `external_id`, `property_id`, `supporting_value`, `source_uri`, `collection_run_id`, `retrieved_at`, `license_id`).
3. **Question Generation ([question_generator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/question_generator.py)):**
   - Decoupled `QuestionGenerator` interface with `TemplateQuestionGenerator` (deterministic, zero LLM dependency).
   - Generates original phrasing, computes SHA-256 `content_hash`, binds `CanonicalAnswer`, and initializes `editorial_status = "pending_review"`.
4. **Ambiguity Detection ([ambiguity_detector.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/ambiguity_detector.py)) & Validation ([answer_validator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/answer_validator.py)):**
   - Checks canonical answer presence, evidence support, subject/answer mapping, multi-answer ambiguity, temporal qualifiers (`point_in_time`), superlative qualifiers (`criterion`), approved licenses (`CC0-1.0`, `CC-BY-4.0`, `Princeton-WordNet-3.1`), and prompt originality vs. source descriptions.
   - Never auto-approves `editorial_status`.
5. **Duplicate Question Detection ([question_deduplicator.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/processors/question_deduplicator.py)):**
   - Flags exact normalized prompt duplicates, `content_hash` duplicates, and `(fact_id, template_id)` duplicates while keeping distinct questions about the same entity intact.
6. **Review Queue ([question_store.py](file:///c:/Users/harsh/Desktop/My_krillion-/ingestion/src/rocket_ingestion/storage/question_store.py)):**
   - Writes `staging/review/<run_id>/question_review.jsonl` covering all 8 categories: `unsupported_fact`, `ambiguous_question`, `missing_evidence`, `invalid_answer_mapping`, `licensing_issue`, `duplicate_question`, `temporal_fact`, and `editorial_review_required`.
