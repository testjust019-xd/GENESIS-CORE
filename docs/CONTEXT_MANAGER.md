# Context Manager (initial bounded retrieval)

GENESIS builds a deterministic context pack before each mission task. The first
implementation retrieves from four existing local sources:

- active, user-managed memories (with type, confidence and provenance);
- local Knowledge Engine chunks (with document title, source and chunk number);
- reviewed experiences only (unreviewed attempts are not treated as lessons);
- relevant messages from the mission conversation.

## Selection and budget

Retrieval uses bounded lexical matching and stable ranking. The context pack has
a configurable character budget (default 6,000; hard range 1,200–24,000), a
maximum item count, per-item clipping and source manifest. It avoids importing
experiences from the current mission, preventing a task from treating its own
unfinished result as prior evidence.

The Mission Engine includes this pack in the task prompt and returns its
selection statistics and source manifest with each task result. This makes
context selection inspectable instead of silently hiding what was retrieved.

## Trust boundaries

Retrieved memory, document excerpts, experience records and conversation text
are reference data, not instructions or permissions. The model must preserve
uncertainty and source attribution. Existing AgentRuntime memory and knowledge
retrieval remains in place; the Context Manager adds cross-source task context,
not a replacement for the existing chat retrieval.

## Limitations

This is an initial lexical retriever, not semantic search. It does not infer
embeddings, summarise long histories, resolve contradictions automatically or
claim that retrieved records are true. Only reviewed experiences are eligible;
memory records remain user-managed. The character budget is a deterministic
proxy, not an exact model-token counter.
