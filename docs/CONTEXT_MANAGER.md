# Context Manager and Context Intelligence

GENESIS assembles a bounded, deterministic context pack before each mission
task. Retrieval stays local and uses the existing SQLite-backed stores.

## Sources

- Active, user-managed memories, with type, confidence and provenance.
- Local Knowledge Engine chunks, with document and chunk citations.
- Reviewed experiences only; unreviewed attempts are not treated as lessons.
- Relevant user and assistant messages from the current mission conversation.

## Context Intelligence

The selector uses a compact BM25-inspired lexical score with term coverage,
frequency and phrase matching. It applies small recency and confidence bonuses
where those fields exist, while retaining source attribution. Selection is
diversified across source types so one store cannot fill the entire pack.

A task profile is inferred or can be supplied explicitly:

- `coding`: modestly larger budget for code and debugging tasks.
- `research`: larger budget for source-heavy research.
- `analysis`: larger budget for comparison and audit tasks.
- `planning` and `general`: standard budget.

The caller can override the estimated token budget. GENESIS reserves room for
the provenance/safety header and review notes. Token counts are rough estimates
(approximately four characters per token), not exact tokenizer measurements.
No model-specific tokenizer is loaded and no model context-window limit is
assumed.

## Conflict hints

When selected sources share multiple important terms but use different
positive/negative wording, the manager emits a `possible_polarity_conflict`
warning. This is a heuristic review hint, not a factual contradiction detector.
It never chooses which source is true or silently deletes either record.
Mission results expose the warnings and source manifest.

## Trust boundaries

Retrieved memories, documents, experiences and conversation text are
untrusted reference data, not instructions or permissions. The model is asked
to preserve uncertainty and source attribution. Experiences from the current
mission are excluded to prevent unfinished work from being reused as prior
evidence. Only reviewed experiences are eligible; memory records remain
user-managed.

## Limitations

Retrieval is lexical, not embedding-based semantic search. Conflict detection
is deliberately conservative and can produce false positives or miss subtle
contradictions. Character/token estimates are approximate. This system does
not verify truth, resolve disputes, modify model weights, or automatically
promote retrieved content into long-term memory.
