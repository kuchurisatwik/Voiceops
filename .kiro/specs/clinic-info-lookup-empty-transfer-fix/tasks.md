# Implementation Plan

This plan follows the exploratory bugfix workflow: write tests that surface the bug
**before** touching the code, capture the behavior that must be preserved, apply the
narrow fix (bind the embedding provider to the knowledge base + fail loud on dimension
mismatch), then verify the bug is gone and nothing else moved.

**Deliberately out of scope** (see design, ruled-out leads 3 and 4): this plan does NOT
change `min_score` (stays 0.05) and does NOT change the empty-result fallback string in
`lookup_clinic_info`. Both are correct for genuinely-absent content and must be preserved.

- [x] 1. Write bug condition exploration test (BEFORE implementing the fix)
  - **Property 1: Bug Condition** - Answerable Questions Return Empty on Provider/Dimension Mismatch
  - **CRITICAL**: This test MUST FAIL on unfixed code - failure confirms the bug exists
  - **DO NOT attempt to fix the test or the code when it fails**
  - **NOTE**: This test encodes the Expected Behavior - it will validate the fix when it passes after implementation
  - **GOAL**: Surface counterexamples proving that answerable questions retrieve nothing when the query and stored chunks were embedded by different-dimension providers
  - **Scoped PBT Approach**: This is a deterministic misconfiguration bug. Scope the property to concrete failing pairs: ingest chunks with the `mock` provider (96 dims), then embed the query with a stub 384-dim and 768-dim provider. Generalize across covered questions (clinic name, services, pricing) and across the mismatched dimension.
  - Set up: seed a tenant/KB-scoped set of clinic chunks embedded by `mock` (96 dims), matching the `isBugCondition` setup in the design (populated, correctly-scoped, contains the answer)
  - Property assertion (encodes Expected Behavior from design `expectedBehavior`): for all covered questions, `retrieve()` returns a NON-empty result containing a relevant chunk scoped to the caller's `organization_id` and `knowledge_base_id`
  - Deterministic counterexample cases from design "Examples": "What is the clinic name?", "What dental services do you offer?", "How much is a root canal?"
  - Also assert the masking defect directly: `cosine_similarity(vec_768, vec_96) == 0.0` (documents the silent-zero root cause; passes on unfixed code)
  - Add a matched-provider control: chunks and query both `mock` → `retrieve()` returns non-empty (proves `min_score` is not the culprit; passes on unfixed code)
  - Run test on UNFIXED code
  - **EXPECTED OUTCOME**: The mismatch property FAILS (retrieval returns `[]` for answerable questions) - this is correct, it proves the bug exists
  - Document counterexamples found (e.g. "retrieve('What is the clinic name?') returns [] when chunks are 96-dim and query is 768-dim, despite the clinic-name chunk existing")
  - Mark task complete when the test is written, run, and the failure is documented
  - _Requirements: 1.1, 1.2, 1.3, 1.4_

- [x] 2. Write preservation property tests (BEFORE implementing the fix)
  - **Property 2: Preservation** - Non-Buggy Inputs Behave Exactly as Before
  - **IMPORTANT**: Follow observation-first methodology - run the UNFIXED code first, record the actual outputs, then assert them
  - Property-based testing is used here because preservation is a universal claim ("for all inputs where `isBugCondition` is false, `retrieve_fixed == retrieve_original`"); generating many cases across providers/queries/scoping gives a strong no-regression guarantee
  - Observe on UNFIXED code and capture as property tests:
    - **Genuinely-absent topic** (Req 3.2): with matched providers, a query about a topic not in the KB returns `[]` - record and assert this stays `[]`
    - **Matched-provider equivalence**: with ingest and retrieval both `mock`, `retrieve()` returns a specific chunk set - assert the fixed code returns the identical set
    - **Tenant/KB scoping** (Req 3.4): a query for org A never returns org B / other-KB chunks - assert scoping is unchanged
    - **Non-knowledge utterance** (Req 3.5): `is_knowledge_query("okay")` / `is_knowledge_query("yes please")` is false, so the search endpoint returns `{"chunks": []}` without running retrieval - assert unchanged
    - **No knowledge base configured** (Req 3.3): the no-KB path still reports no KB configured and offers to transfer
    - **Explicit human request** (Req 3.1): a caller asking for a person still routes to transfer (worker-level behavior unchanged by this control-plane fix)
    - **Backend failure** (Req 3.6): when the search backend genuinely errors/raises, the caller-facing path still degrades gracefully (take a message / transfer)
  - Run tests on UNFIXED code
  - **EXPECTED OUTCOME**: Tests PASS (this confirms the baseline behavior that must be preserved)
  - Mark task complete when tests are written, run, and passing on unfixed code
  - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [x] 3. Fix for empty knowledge lookup caused by embedding provider/dimension mismatch

  - [x] 3.1 Add stable provider names, a reconstruct-by-name helper, and a typed mismatch error in `embeddings.py`
    - Add a stable `name` identifier to each provider: `MockEmbedding` -> `"mock"`, `LocalEmbedding` -> `"local"`, `GeminiEmbedding` -> `"gemini"`
    - Add `provider_from_name(name: str) -> EmbeddingProvider` that returns the provider matching a recorded name, mirroring `default_embedding_provider()` (including the Gemini API-key requirement); this is how retrieval rebuilds the exact provider that embedded the stored chunks
    - Define `EmbeddingDimensionMismatch(ValueError)` for retrieval to raise on a residual stored-vs-query dimension mismatch
    - Do NOT alter `cosine_similarity`'s numeric contract for equal-length vectors
    - _Bug_Condition: isBugCondition(input) where queryDim != storedDim from provider drift (design)_
    - _Expected_Behavior: expectedBehavior(result) - query rebuilt via provider_from_name matches stored chunks (design)_
    - _Preservation: cosine_similarity numeric contract for equal-length vectors unchanged (design Preservation Requirements)_
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 3.2 Add nullable `embed_provider` / `embed_dim` columns to `KnowledgeBase` in `models.py` + Alembic migration
    - Add `embed_provider: str | None` and `embed_dim: int | None` to the `KnowledgeBase` model
    - Nullable so existing (legacy) knowledge bases keep working via the default-provider fallback
    - Add migration `apps/api/alembic/versions/0012_kb_embed_provider.py` with `down_revision = "0011_document_category"`, following the existing additive/nullable migration pattern (no data migration needed)
    - _Bug_Condition: no recorded provider means retrieve() cannot reconstruct the ingest-time embedder (design root cause 1)_
    - _Expected_Behavior: KB persists the provider that embedded its chunks so retrieval can match it (design)_
    - _Preservation: nullable columns keep legacy KBs on the default-provider fallback (design)_
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 3.3 Record the provider name and dimension on the KnowledgeBase at ingest time in `ingest.py`
    - When `ingest_document` embeds a document's chunks with `default_embedding_provider()`, persist that provider's `name` and the vector dimension onto the `KnowledgeBase` (`embed_provider`, `embed_dim`)
    - A KB is embedded by one provider: set on first ingest and verify consistency on subsequent ingests
    - This is the source of truth that eliminates ingest/retrieve drift
    - _Bug_Condition: isBugCondition requires that nothing records the ingest-time provider (design root cause 1)_
    - _Expected_Behavior: stored chunks are tagged with their embedding provider/dim (design)_
    - _Preservation: chunking, scoping, and stored-embedding format are otherwise unchanged (design)_
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 3.4 Embed the query with the KB's recorded provider and fail loud on residual mismatch in `retrieve.py`
    - When the KB has a recorded `embed_provider`, build the query embedder with `provider_from_name(...)` instead of the ambient `default_embedding_provider()` - this is the core behavioral fix that makes the query vector match the stored chunk vectors regardless of `VOICEOPS_EMBED_PROVIDER`
    - Fall back to `default_embedding_provider()` only when no provider is recorded (legacy KBs)
    - Before scoring, compare query vector length to stored chunk vector length; on mismatch raise `EmbeddingDimensionMismatch` (logged with KB id and both dimensions) instead of letting `cosine_similarity` silently return `0.0`
    - Do NOT change `min_score` (stays 0.05); do NOT change tenant/KB scoping or the `is_knowledge_query` gate
    - _Bug_Condition: isBugCondition(input) - gated AND hasRelevant AND dimMismatch AND retrieve(input) == [] (design)_
    - _Expected_Behavior: result IS NOT EMPTY AND EXISTS relevant chunk AND ALL chunks org/KB-scoped (design expectedBehavior)_
    - _Preservation: min_score, scoping, and the knowledge-query gate unchanged; raised error is caught by the worker's existing handler keeping the call alive (design, Req 3.6)_
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.4, 3.6_

  - [x] 3.5 Verify bug condition exploration test now passes
    - **Property 1: Expected Behavior** - Answerable Questions Retrieve Matching Content
    - **IMPORTANT**: Re-run the SAME test from task 1 - do NOT write a new test
    - The test from task 1 encodes the expected behavior; when it passes it confirms the fix (fix checking: for all bug-condition inputs, the fixed `retrieve` returns the matching content)
    - Run the bug condition exploration test from task 1 against the FIXED code
    - **EXPECTED OUTCOME**: Test PASSES (confirms the bug is fixed - answerable questions now retrieve relevant, correctly-scoped chunks)
    - _Requirements: 2.1, 2.2, 2.3, 2.4_

  - [x] 3.6 Verify preservation tests still pass
    - **Property 2: Preservation** - Non-Buggy Inputs Behave Exactly as Before
    - **IMPORTANT**: Re-run the SAME tests from task 2 - do NOT write new tests
    - Run the preservation property tests from task 2 against the FIXED code
    - **EXPECTED OUTCOME**: Tests PASS (confirms no regressions across transfer, deflection, scoping, gating, and error-handling paths)
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6_

- [x] 4. Add unit tests for the new/changed knowledge functions
  - `provider_from_name` returns the correct provider and dimension for `"mock"` (96), `"local"` (384), and `"gemini"` (768), and raises clearly for `"gemini"` without an API key
  - `ingest_document` records the KB's `embed_provider` and `embed_dim` after indexing
  - `retrieve` builds the query embedder from the KB's recorded provider and returns non-empty, relevant chunks even when `VOICEOPS_EMBED_PROVIDER` is set to a *different* provider than the one that seeded the KB
  - `retrieve` raises `EmbeddingDimensionMismatch` (and logs KB id + both dimensions) when a stored chunk dimension cannot be reconciled with the query dimension
  - `cosine_similarity` still returns the correct value for equal-length vectors (numeric contract unchanged)
  - Add to `apps/api/tests/test_knowledge.py` (or a sibling test module) following existing conventions
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.4, 3.6_

- [x] 5. Add integration tests for the end-to-end lookup and preserved paths
  - **End-to-end lookup**: with the KB seeded by `mock` and the server env set to a *different* provider, the knowledge search path returns clinic content (not the deflection string) for "What is the clinic name?", so the agent answers instead of transferring
  - **Explicit transfer preserved**: a caller asking for a person still triggers `transfer_to_human` (Req 3.1)
  - **No-KB path**: with no knowledge base configured, the agent reports no KB configured and offers to transfer (Req 3.3)
  - **Backend-failure path**: when the search endpoint errors/raises, the agent gracefully offers to take a message or transfer, call stays alive (Req 3.6)
  - _Requirements: 2.1, 2.2, 2.3, 2.4, 3.1, 3.3, 3.6_

- [x] 6. Checkpoint - Ensure all tests pass
  - Run the full knowledge test suite (exploration, preservation, unit, integration)
  - Confirm the Property 1 exploration test passes (bug fixed) and the Property 2 preservation tests pass (no regressions)
  - Confirm `min_score` and the `lookup_clinic_info` fallback string are unchanged
  - Ensure all tests pass; ask the user if questions arise
