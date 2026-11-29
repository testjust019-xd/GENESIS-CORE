# Memory Evolution Engine

The Memory Evolution Engine adds a review lifecycle around conversation-derived memory candidates. It builds on the existing ConversationMemoryEngine, which extracts candidate memories using exact quotes from user-authored messages.

## Lifecycle

1. **Summarize** — create a local, source-linked session summary for continuity. A summary is not automatically added to long-term memory.
2. **Extract** — ask the configured model for durable memory candidates. Each candidate must cite an exact quote from a user message.
3. **Verify** — the Memory Observer checks whether the candidate is durable, useful, directly supported by its quote, and free of excluded sensitive data. Missing or changed source evidence fails closed.
4. **Inspect** — compare candidates with active memories. Exact/high-overlap duplicates and possible lexical conflicts are flagged for human review.
5. **Accept or reject** — acceptance requires an Observer status of verified, revalidated source evidence, and no unresolved related memory. uncertain and rejected candidates cannot be promoted.
6. **Merge** — a user may explicitly merge two or more active memories of the same type. The originals become inactive, not deleted, and an audit event records the source IDs and resulting memory ID.

## API

- POST /api/sessions/{session_id}/memory-summary — summarize and persist a source-linked session summary.
- POST /api/sessions/{session_id}/memory-extract — create pending candidates.
- POST /api/memory-candidates/{candidate_id}/verify — run Observer review.
- GET /api/memory-candidates/{candidate_id}/related — inspect duplicates and possible conflicts against active memories.
- POST /api/memory-candidates/{candidate_id} — accept or reject. Acceptance is gated by Observer verification and relationship checks.
- POST /api/memories/merge — explicitly merge active memories.
- GET /api/memory-evolution/events — inspect the merge audit trail.

## Safety and correctness boundaries

- The model proposes and reviews; it cannot directly write long-term memories.
- User-authored source quotes are rechecked immediately before acceptance.
- Observer verification is a review signal, not a guarantee of truth.
- Conflict detection is conservative lexical matching, not semantic proof. It may miss paraphrased conflicts or flag unrelated statements. Human review remains necessary.
- Merging is explicit, restricted to one memory type, and preserves source records as inactive entries with provenance.
- This engine does not train models, alter model weights, execute tools, or activate Skills. The existing Experience/Evolution engines remain responsible for evidence-backed procedural lesson proposals.

Run the test suite with:

    pytest -q
