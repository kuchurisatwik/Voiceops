# Clinic Info Lookup Empty Transfer Fix — Bugfix Design

## Overview

The voice receptionist transfers callers to a human when they ask routine questions
the clinic knowledge base can actually answer (clinic name, services, hours, prices,
insurance, location, policies). The requirements document established the required
behavior; this design pins down the confirmed cause and the targeted fix.

**What actually happens (confirmed by code trace):** the knowledge lookup returns an
empty result set — with no exception — and the runtime tool `lookup_clinic_info` turns
that empty result into the instruction *"No specific information found. Offer to take a
message or transfer to a human,"* which the LLM obediently follows by calling
`transfer_to_human`.

**Why the lookup is empty (root cause):** the stored knowledge chunks and the caller's
query are embedded by two *independently selected* embedding providers. When those two
providers differ, their vectors have different lengths (mock = 96 dims, local = 384,
gemini = 768). `cosine_similarity` silently returns `0.0` for every length mismatch, so
every chunk scores `0.0`, every chunk falls below the `min_score` gate, and retrieval
returns `[]`. A configuration mismatch is therefore indistinguishable from "the knowledge
base has no relevant content."

**Fix strategy (two parts):**
1. **Bind the embedding provider to the knowledge base** so retrieval always embeds the
   query with the *same* provider that embedded the stored chunks — regardless of the
   ambient environment the server happens to boot with. This restores non-empty, relevant
   results so the agent answers instead of transferring.
2. **Fail loud on dimension mismatch** instead of silently scoring `0.0`, so this class of
   misconfiguration surfaces as a clear, logged diagnostic rather than a phantom
   "no content found."

The fix is deliberately narrow: it does **not** loosen the relevance threshold, and it does
**not** change the empty-result fallback behavior (both are correct for genuinely-absent
content and must be preserved).

## Glossary

- **Bug_Condition (C)**: The condition that triggers the bug — a knowledge-style question is
  asked against a populated, correctly-scoped knowledge base that contains the answer, yet
  `retrieve()` returns zero chunks because the query and the stored chunks were embedded by
  different providers/dimensions.
- **Property (P)**: The desired behavior — retrieval returns the matching, tenant/KB-scoped
  chunks (non-empty) so the agent answers from the knowledge base instead of transferring.
- **Preservation**: Existing behavior that must not change — explicit transfer requests,
  genuinely-absent-topic deflection, the no-KB response, tenant/KB scoping, the
  non-knowledge-utterance gate, and graceful handling of a failing search backend.
- **Embedding provider**: A component that turns text into a fixed-length vector. VoiceOps
  has three (`mock` = 96 dims, `local` = 384 dims, `gemini` = 768 dims), selected by the
  `VOICEOPS_EMBED_PROVIDER` environment variable via `default_embedding_provider()`.
- **`lookup_clinic_info`**: The runtime tool in `apps/runtime/voiceops_runtime/worker.py`
  that answers clinic questions by calling the control plane's knowledge search. On an
  empty result it returns a deflection instruction.
- **`RagClient.search`**: The runtime client in `apps/runtime/voiceops_runtime/rag_client.py`
  that HMAC-signs and POSTs the query to `/internal/knowledge/search`, returning chunk
  contents.
- **`internal_knowledge_search`**: The signed endpoint in `apps/api/app/routers/events.py`
  that gates on `is_knowledge_query`, then calls `retrieve()`.
- **`retrieve`**: The function in `apps/api/app/knowledge/retrieve.py` that embeds the query,
  scores every tenant/KB-scoped chunk with `cosine_similarity`, drops anything below
  `min_score` (0.05), and returns the top-k.
- **`ingest_document`**: The function in `apps/api/app/knowledge/ingest.py` that chunks a
  document and stores each chunk's embedding as JSON.
- **`cosine_similarity`**: The function in `apps/api/app/knowledge/embeddings.py` that
  returns `0.0` when the two vectors have different lengths — the silent behavior at the
  heart of this bug.

## Bug Details

### Bug Condition

The bug manifests when a caller asks a knowledge-style question that the configured knowledge
base can answer, but the chunks in that knowledge base were embedded by a *different*
embedding provider than the one used to embed the query at retrieval time. The provider is
chosen independently at ingest time and at retrieval time (both read
`VOICEOPS_EMBED_PROVIDER` from the ambient environment, with **no binding between the two**),
so any drift between the process that seeded the knowledge base and the process that serves
retrieval produces vectors of different lengths. `cosine_similarity` returns `0.0` for every
mismatched pair, every score falls below `min_score`, and `retrieve()` returns an empty list.

**Formal Specification:**
```
FUNCTION isBugCondition(input)
  INPUT: input = { query, organization_id, knowledge_base_id }
  OUTPUT: boolean

  // The query is a knowledge-style question that retrieval will actually run for.
  LET gated        = is_knowledge_query(input.query)

  // The KB is populated and contains at least one chunk relevant to the query.
  LET chunks        = chunks_scoped_to(input.organization_id, input.knowledge_base_id)
  LET hasRelevant   = EXISTS chunk IN chunks WHERE isRelevant(chunk, input.query)

  // Query and stored chunks were embedded by different providers/dimensions.
  LET queryDim      = length(default_embedding_provider().embed(input.query))
  LET storedDim     = length(embedding_of(any chunk IN chunks))
  LET dimMismatch   = (queryDim != storedDim)

  // Under the current code, the mismatch collapses every score to 0.0 < min_score,
  // so retrieval returns nothing even though the answer exists.
  RETURN gated
         AND hasRelevant
         AND dimMismatch
         AND retrieve(input) == []          // empty result despite an answerable question
END FUNCTION
```

**Property (expected behavior for buggy inputs):**
```
FUNCTION expectedBehavior(result, input)
  INPUT: result = the chunks returned by retrieve(input)
         input  = { query, organization_id, knowledge_base_id }
  OUTPUT: boolean

  RETURN result IS NOT EMPTY                               // an answer is returned
         AND EXISTS chunk IN result                        // and it is relevant
               WHERE isRelevant(chunk, input.query)
         AND ALL chunk IN result:                          // and it stays tenant/KB-scoped
               chunk.organization_id == input.organization_id
               AND chunk.knowledge_base_id == input.knowledge_base_id
END FUNCTION
```

### Examples

- **Clinic name** — KB seeded with the `mock` provider (96 dims); server booted with
  `VOICEOPS_EMBED_PROVIDER=gemini` (768 dims). Caller: "What is the clinic name?"
  Expected: agent answers "Apex Dental Clinic." Actual: `retrieve()` returns `[]`,
  `lookup_clinic_info` returns the deflection string, agent transfers.
- **Services** — same mismatch. Caller: "What dental services do you offer?" The Services
  chunk exists and is relevant, but every score is `0.0`, so the agent transfers instead of
  listing services.
- **Pricing** — same mismatch. Caller: "How much is a root canal?" The Pricing chunk exists;
  retrieval returns empty; agent deflects.
- **Control (not the bug)** — KB and server *both* use `mock`. Caller: "What is the clinic
  name?" Keyword overlap ("clinic") scores above `min_score`, retrieval returns the chunk,
  and the agent answers. This confirms `min_score` is not the culprit when providers match.

## Expected Behavior

### Preservation Requirements

**Unchanged Behaviors:**
- Explicit human requests still transfer: when the caller asks for a person, the agent still
  calls `transfer_to_human` (Requirement 3.1).
- Genuinely-absent topics still deflect: when the KB truly has no relevant content, retrieval
  still returns empty and `lookup_clinic_info` still offers to take a message or transfer
  (Requirement 3.2). The `min_score` threshold and the empty-result fallback string are
  unchanged.
- The no-knowledge-base response is unchanged: with no KB configured, the agent still says no
  knowledge base is configured and offers to transfer (Requirement 3.3).
- Tenant/KB scoping is unchanged: retrieval remains hard-filtered to the caller's
  `organization_id` and `knowledge_base_id`; no cross-tenant content leaks (Requirement 3.4).
- The relevance gate is unchanged: non-knowledge utterances ("okay", "yes please") still skip
  retrieval via `is_knowledge_query` (Requirement 3.5).
- Backend failures are still handled gracefully: if the search backend genuinely fails or is
  unreachable, the agent keeps the call alive by offering to take a message or transfer
  (Requirement 3.6).

**Scope:**
All inputs that do NOT satisfy the bug condition must be completely unaffected by this fix.
This includes:
- Callers who explicitly ask for a human.
- Questions about topics genuinely not in the knowledge base.
- Calls where no knowledge base is configured.
- Non-knowledge utterances that never trigger retrieval.
- Any request whose query and stored chunks are already embedded by the same provider.

**Note:** The expected *correct* behavior for buggy inputs (return the matching content so the
agent answers) is defined in the Correctness Properties section as Property 1. This section
focuses on what must NOT change.

## Hypothesized Root Cause

The requirements phase flagged several leads. Each was investigated against the actual code;
the results are below. The primary cause is **confirmed**, not merely hypothesized.

### Confirmed primary cause: embedding provider / dimension mismatch, silently swallowed

Two independent defects combine:

1. **No binding between the ingest-time and retrieve-time embedding provider.**
   - `ingest_document` (`apps/api/app/knowledge/ingest.py`) embeds each chunk with
     `default_embedding_provider()`, which reads `VOICEOPS_EMBED_PROVIDER` from the
     environment *at ingest time*.
   - `retrieve` (`apps/api/app/knowledge/retrieve.py`) embeds the query with
     `default_embedding_provider()`, which reads `VOICEOPS_EMBED_PROVIDER` from the
     environment *at retrieval time*.
   - Nothing records which provider embedded the stored chunks, and nothing forces the two
     to agree. The seed script's own docstring warns about exactly this:
     *the server must use the same `VOICEOPS_EMBED_PROVIDER` or RAG scores are 0 and lookup
     returns nothing.* There is no `apps/api/.env`, and `VOICEOPS_EMBED_PROVIDER` is not an
     `APP_`-prefixed setting, so the provider is governed entirely by the ambient shell — the
     easiest possible thing to get out of sync between the seed run and the server run.

2. **`cosine_similarity` masks the mismatch.** It returns `0.0` when `len(a) != len(b)`
   instead of raising. So a 96-dim stored chunk scored against a 768-dim query silently
   yields `0.0` for every chunk. `retrieve` then drops everything below `min_score` (0.05)
   and returns `[]`. A configuration error is thereby rendered identical to "no relevant
   content found."

**Full failure chain:** `worker.lookup_clinic_info` → `RagClient.search` →
`POST /internal/knowledge/search` → `retrieve()` embeds query with provider B → scores stored
chunks (provider A) → `cosine_similarity` returns `0.0` on every dimension mismatch → all
scores `< min_score` → `retrieve` returns `[]` → endpoint returns `{"chunks": []}` →
`RagClient.search` returns `[]` → `lookup_clinic_info` sees `not chunks` → returns
*"No specific information found. Offer to take a message or transfer to a human"* → the LLM
transfers.

### Leads investigated and ruled out as the primary cause

3. **Is `min_score = 0.05` too aggressive?** No. When providers match (both `mock`), the
   keyword-overlap cosine score for covered questions (e.g. "clinic", "services", "price")
   comfortably exceeds 0.05, and retrieval returns content. The threshold only produces empty
   results here because *every* score is exactly `0.0` from the dimension mismatch — a value
   no threshold above 0 would rescue. Lowering `min_score` would not fix the mismatch and
   would risk returning irrelevant chunks for genuinely-absent topics, breaking Requirement
   3.2. **Leave `min_score` unchanged.**

4. **Is the empty-result fallback in `lookup_clinic_info` too aggressive?** No. The fallback
   ("offer to take a message or transfer") is the *correct* behavior when content is genuinely
   absent (Requirement 3.2). The problem is that the empty result is *wrong*, not that the
   reaction to a true empty result is wrong. Softening the fallback without fixing retrieval
   would push the LLM to invent clinic facts — a worse outcome. **Preserve the fallback
   semantics.**

5. **Is the knowledge base actually populated?** Yes. `seed_demo_clinic.py` ingests six
   keyword-rich clinic documents (hours/location, services, pricing, insurance, policies,
   doctors) into retrievable chunks, and the live run logged `kb=yes`. An empty KB is not the
   cause.

## Correctness Properties

Property 1: Bug Condition — Answerable questions retrieve matching content

_For any_ input where the bug condition holds (`isBugCondition` returns true) — a
knowledge-style question asked against a populated, correctly-scoped knowledge base that
contains the answer — the fixed retrieval SHALL embed the query with the same provider that
embedded the stored chunks and SHALL return the matching, tenant/KB-scoped chunks (a non-empty
result), so the agent answers from the knowledge base instead of transferring.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4**

Property 2: Preservation — Non-buggy inputs behave exactly as before

_For any_ input where the bug condition does NOT hold (`isBugCondition` returns false) —
explicit human requests, genuinely-absent topics, no knowledge base configured, non-knowledge
utterances, cross-tenant/KB scoping, a genuinely failing search backend, or any request whose
query and stored chunks already share the same provider — the fixed code SHALL produce the
same result as the original code, preserving all existing transfer, deflection, scoping,
gating, and error-handling behavior.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6**

## Fix Implementation

### Changes Required

The fix binds the embedding provider to the knowledge base and makes dimension mismatches
loud. It touches the control-plane knowledge module only; the runtime worker and tool
behavior are unchanged.

**File**: `apps/api/app/knowledge/embeddings.py`

**Changes**:
1. **Give each provider a stable name.** Add a `name` identifier to `MockEmbedding`,
   `GeminiEmbedding`, and `LocalEmbedding` (`"mock"`, `"gemini"`, `"local"`).
2. **Add a reconstruct-by-name helper.** Add `provider_from_name(name: str) -> EmbeddingProvider`
   that returns the provider matching a recorded name (mirroring
   `default_embedding_provider`, including the Gemini API-key requirement). Query embedding at
   retrieval time is built through this helper so it always matches the stored chunks.
3. **Add a typed mismatch error.** Define `EmbeddingDimensionMismatch(ValueError)` used by
   retrieval when a stored chunk's vector length differs from the query vector length, so the
   failure is explicit and diagnosable rather than silent.

**File**: `apps/api/app/knowledge/ingest.py`

**Changes**:
4. **Record the provider that embedded the chunks.** When `ingest_document` embeds a
   document's chunks, persist the provider name (and dimension) used, so retrieval can
   reconstruct the identical provider. Store it on the `KnowledgeBase` (a KB is embedded by
   one provider); set/verify it during ingest. This is the source of truth that eliminates
   ingest/retrieve drift.

**File**: `apps/api/app/models.py` (+ Alembic migration)

**Changes**:
5. **Persist the provider on the knowledge base.** Add nullable columns
   `embed_provider: str | None` and `embed_dim: int | None` to `KnowledgeBase`. Nullable so
   existing (legacy) knowledge bases keep working via the default-provider fallback. Add the
   matching migration.

**File**: `apps/api/app/knowledge/retrieve.py`

**Changes**:
6. **Embed the query with the KB's recorded provider.** In `retrieve`, when the KB has a
   recorded `embed_provider`, build the query embedder with `provider_from_name(...)` instead
   of the ambient `default_embedding_provider()`. This guarantees the query vector matches the
   stored chunk vectors regardless of what `VOICEOPS_EMBED_PROVIDER` the server booted with —
   the core behavioral fix. Fall back to `default_embedding_provider()` only when no provider
   is recorded (legacy KBs).
7. **Fail loud on residual mismatch.** Before scoring, compare the query vector length to the
   stored chunk vector length; on a mismatch, raise `EmbeddingDimensionMismatch` (logged with
   the KB id and both dimensions) rather than letting `cosine_similarity` silently return
   `0.0`. This converts any remaining misconfiguration into an explicit, diagnosable error and
   is caught by the worker's existing `except` branch, keeping the call alive (Requirement
   3.6).

### What is deliberately NOT changed

- `min_score` stays at 0.05 (see ruled-out lead 3).
- The empty-result fallback string in `lookup_clinic_info` stays as-is (see ruled-out lead 4).
- Tenant/KB scoping, the `is_knowledge_query` gate, and `cosine_similarity`'s numeric contract
  for equal-length vectors are untouched.

## Testing Strategy

### Validation Approach

The strategy is two-phase: first reproduce the bug on the *unfixed* code to confirm the root
cause (a mismatched-provider query returns empty for an answerable question), then verify the
fix returns the right content and leaves every non-buggy path untouched.

### Exploratory Bug Condition Checking

**Goal**: Surface counterexamples that demonstrate the bug BEFORE implementing the fix, and
confirm the root cause. If the counterexamples do not reproduce, re-hypothesize.

**Test Plan**: Ingest clinic chunks with one provider (e.g. `mock`, 96 dims), then call
`retrieve()` (or the search endpoint) with the query embedded by a different-dimension provider
(e.g. a stub 384/768-dim embedder). Run against the UNFIXED code and observe empty results
despite relevant content.

**Test Cases**:
1. **Mismatch → empty (clinic name)**: chunks embedded at 96 dims, query embedded at 768 dims;
   assert `retrieve()` returns `[]` for "What is the clinic name?" even though the chunk exists
   (will fail to return content on unfixed code).
2. **Mismatch → empty (services)**: same setup, query "What services do you offer?"; assert
   empty (will fail on unfixed code).
3. **Silent zero score**: assert `cosine_similarity(vec_768, vec_96) == 0.0` — demonstrates the
   masking defect directly (passes on unfixed code, documenting the flaw).
4. **Matched-provider control**: chunks and query both `mock`; assert `retrieve()` returns
   non-empty for a covered question — proves `min_score` is not the culprit (passes on unfixed
   code).

**Expected Counterexamples**:
- Answerable questions return `[]` whenever the query and stored embeddings have different
  dimensions.
- Root cause: independently-selected embedding providers + `cosine_similarity` returning `0.0`
  on length mismatch + the `min_score` gate dropping the all-zero scores.

### Fix Checking

**Goal**: Verify that for all inputs where the bug condition holds, the fixed function returns
the matching content.

**Pseudocode:**
```
FOR ALL input WHERE isBugCondition(input) DO
  result := retrieve_fixed(input)
  ASSERT result IS NOT EMPTY
  ASSERT EXISTS chunk IN result WHERE isRelevant(chunk, input.query)
  ASSERT ALL chunk IN result:
           chunk.organization_id == input.organization_id
           AND chunk.knowledge_base_id == input.knowledge_base_id
END FOR
```

### Preservation Checking

**Goal**: Verify that for all inputs where the bug condition does NOT hold, the fixed function
produces the same result as the original function.

**Pseudocode:**
```
FOR ALL input WHERE NOT isBugCondition(input) DO
  ASSERT retrieve_original(input) == retrieve_fixed(input)
END FOR
```

**Testing Approach**: Property-based testing is recommended for preservation checking because:
- It generates many test cases automatically across the input domain (providers, queries,
  scoping).
- It catches edge cases that hand-written unit tests miss.
- It gives a strong guarantee that behavior is unchanged for all non-buggy inputs.

**Test Plan**: Observe behavior on the UNFIXED code for the preserved paths first, then write
tests asserting the fixed code matches.

**Test Cases**:
1. **Genuinely-absent topic**: with matched providers, a query about a topic not in the KB
   returns `[]` on both unfixed and fixed code (preserves Requirement 3.2).
2. **Matched providers unchanged**: with ingest and retrieval both `mock`, `retrieve()` returns
   the identical chunk set before and after the fix (preserves normal retrieval).
3. **Tenant/KB scoping**: a query for org A never returns org B / other-KB chunks, before and
   after the fix (preserves Requirement 3.4).
4. **Non-knowledge utterance**: `is_knowledge_query("okay")` is false, so the endpoint returns
   `{"chunks": []}` without retrieval, before and after (preserves Requirement 3.5).

### Unit Tests

- `provider_from_name` returns the correct provider and dimension for `mock`/`local`/`gemini`,
  and raises clearly for `gemini` without an API key.
- `ingest_document` records the KB's `embed_provider`/`embed_dim` after indexing.
- `retrieve` builds the query embedder from the KB's recorded provider and returns non-empty,
  relevant chunks even when `VOICEOPS_EMBED_PROVIDER` is set to a *different* provider than the
  one that seeded the KB.
- `retrieve` raises `EmbeddingDimensionMismatch` (and logs) when a stored chunk dimension does
  not match the query dimension and cannot be reconciled.
- `cosine_similarity` still returns the correct value for equal-length vectors (numeric
  contract unchanged).

### Property-Based Tests

- **Bug fixed across provider pairs**: for random (ingest_provider, retrieval_env_provider)
  pairs and random covered questions, the fixed `retrieve` returns the relevant chunk because
  it re-embeds the query with the KB's recorded provider (validates Property 1).
- **Preservation of absence**: for random non-covered queries against a populated KB, the fixed
  `retrieve` still returns `[]` (validates Property 2 / Requirement 3.2).
- **Matched-provider equivalence**: for random queries where ingest and retrieval already use
  the same provider, `retrieve_fixed == retrieve_original` (validates Property 2).

### Integration Tests

- **End-to-end lookup**: with the KB seeded by `mock` and the server env set to a *different*
  provider, `lookup_clinic_info("What is the clinic name?")` returns clinic content (not the
  deflection string), so the agent answers instead of transferring.
- **Explicit transfer preserved**: a caller asking for a person still triggers
  `transfer_to_human` (Requirement 3.1).
- **No-KB and backend-failure paths**: with `rag_client is None` the agent reports no KB
  configured (Requirement 3.3); when the search endpoint errors/raises, the agent gracefully
  offers to take a message or transfer (Requirement 3.6).
