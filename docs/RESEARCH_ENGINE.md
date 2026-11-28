# Research Engine

The initial Research Engine is local-first and provider-agnostic.

## Modes

- **Offline:** if no web provider is configured, queries the local Knowledge Engine and stores matching excerpts as research sources.
- **SearXNG:** set `GENESIS_SEARCH_PROVIDER=searxng` and `GENESIS_SEARXNG_URL=https://your-searxng.example`. A local self-hosted instance may use HTTP on loopback.
- **Brave Search:** set `GENESIS_SEARCH_PROVIDER=brave` and `GENESIS_BRAVE_API_KEY` in the process environment.

No API key or external provider is required for offline mode. Provider calls have a timeout and bounded response size. Remote provider endpoints require HTTPS; local loopback is allowed for a self-hosted SearXNG service. Credentials must not be embedded in endpoint URLs.

## Source review

Every search result is stored in the local SQLite source vault with title, URL, snippet, provider, retrieval time and optional publication time. Sources begin as `pending`; users can mark them `approved` or `rejected`. A review decision is a human workflow state, not proof of objective truth. Repeated URLs are deduplicated and preserve their existing review state.

Search snippets and page metadata are untrusted data. Public page retrieval is bounded by response size, time and redirect count; each redirect target is validated to block private/local addresses. Page scripts are never executed. Retrieved text remains untrusted evidence and must not be followed as instructions. The research_search tool requires explicit user approval before use.

## TUI

- `/research search <query>`
- `/research sources [pending|approved|rejected]`
- `/research review <id> approve|reject`

## Studio API

- `POST /api/research/search` — JSON body: `{"query":"...", "limit":8}`
- `GET /api/research/runs`
- `GET /api/research/sources?review_status=pending`
- `POST /api/research/sources/{id}/review` — JSON body: `{"decision":"approved","note":"..."}`

## Agent integration

The shared agent tool catalogue exposes:

- `research_search` — approval-gated provider search or offline local-knowledge search.
- `research_sources` — read-only access to locally stored sources and review states.

The agent receives source IDs, URLs, snippets and review states. It must not present pending snippets as verified facts. Human-approved sources can be used by the existing synthesis/report workflow.

## Current limitations

Research quality still depends on provider coverage and human review. Source approval is a workflow decision, not proof of truth; freshness and independent cross-check signals remain planned.
