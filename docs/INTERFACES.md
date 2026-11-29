# GENESIS CORE Interfaces

## Decision

GENESIS CORE provides two first-party interfaces:

1. **GENESIS TUI** — an interactive terminal workspace, designed for keyboard-first use.
2. **GENESIS Studio** — a graphical local workspace with an IDE-like layout.

They are two clients of the same GENESIS engine. Neither interface is a wrapper around Ollama, LM Studio, llama.cpp, or another model runtime.

## Shared engine

Both interfaces use the same application services and persistent state:

- conversation and session management
- agent loop, planning, and mission queue
- model selection and provider adapters
- memory and knowledge retrieval
- tools, extensions, and permission checks
- autonomy settings and approval requests
- research, skills, evaluation, and evolution workflows
- activity events, logs, and checkpoints

A task started in the TUI must be visible in Studio, and vice versa. There must not be two separate agent implementations.

## GENESIS TUI

The terminal interface is launched with `genesis`. It should provide:

- interactive conversations and streaming responses
- mission/task creation and progress
- visible tool activity and approval prompts
- model/runtime selection and status
- project and workspace navigation
- command palette and keyboard shortcuts
- session history and resume
- configuration and diagnostics

The TUI should remain usable over SSH and on modest Linux machines.

### Terminal experience (`genesis_core/ui.py`)

The TUI uses a dependency-free presentation layer (standard library only, so it works on Termux, SSH and minimal containers):

- welcome panel with session, model and workspace
- streamed replies rendered as lightweight markdown (headings, bullets, `inline code`, fenced code blocks)
- animated "thinking" indicator; **Ctrl+C** cancels a reply and returns to the prompt, **Ctrl+D** quits
- tool-activity trace after each reply and a pending-approvals notice above the prompt
- Tab completion for slash commands and sub-commands, persistent input history (`~/.genesis/tui_history`)
- the GENESIS avatar in four styles (orb default, robot, owl, spark; `/avatar <style>`, saved in settings) with wake-up blink on start (disable with `GENESIS_NO_ANIMATION=1`) and faces tied to events: working (tool running), alert (approval/cancel), happy (reply), error. Faces: idle/blink/thinking/working/happy/alert/error in the welcome panel, spinner and replies
- live tool trace while the agent works and inline `[y/N]` approval of gated tools (`on_activity` / `on_approval` callbacks on `AgentRuntime.chat`; clients without them keep the approval queue)
- multi-line input (end a line with `\`), reply footer with duration and an approximate token count
- `/model` to list and switch the primary model, `/export` to save a conversation as Markdown
- **native models, no Ollama needed:** `/model install` recommends a GGUF model for the device's RAM, downloads it from Hugging Face (resumable, size-checked, HTTPS to huggingface.co only) into `~/.genesis/models`, and GENESIS starts and stops its own `llama-server` (llama.cpp) on a loopback port. `/model use` starts a downloaded model; with no other model configured it starts automatically on the first message. The engine itself must be installed once (`pkg install llama-cpp` on Termux; or set `GENESIS_LLAMA_SERVER`)
- **Evolution Lab:** `/eval run` measures the model on a fixed rule-based suite, `/eval skill <id>` compares baseline vs with-skill and stores the evidence (shown when you approve a skill), `/evolve` reports the score timeline, skills and memory. Add suites as JSON in `~/.genesis/evals`. Scores are measured behaviour on that suite, not weight changes
- syntax-coloured code blocks (Python, shell, JS/JSON), coloured diffs in approval cards for file-writing tools (read only inside the workspace) and `[a]lways` to auto-approve a tool for the current session only
- **optional rich prompt** (`pip install "genesis-core[pro]"`): live slash-command menu with descriptions as you type, a bottom status bar (model, session, tools, last benchmark, pending approvals) and Alt+Enter for a new line. Used only on a real terminal; otherwise (or with `GENESIS_NO_PT=1`) the plain readline prompt is kept
- grouped, filterable help (`/help <text>`) and `/clear`
- colour is disabled automatically when output is not a terminal or `NO_COLOR` is set


### Full-screen Workbench (/workbench)

The TUI can open a separate full-screen, keyboard-driven workspace using the terminal alternate
screen (the same terminal behavior used by editors such as nano). Exiting returns to the original
terminal view.

- Left pane: confined project/workspace browser; directories open with Enter, Backspace moves up,
  and regular text files can be previewed.
- Main pane: shared conversation history, streamed model output and tool activity.
- Bottom input: type a task and press Enter; Tab switches between the file pane and chat input.
- F1 help, F5 refresh, Page Up/Page Down scroll, F10 exits; /quit also exits from the input.
- Tool approvals are shown inside the workbench and require an explicit y or n.
- Uses the existing AgentRuntime, Research Engine, ToolExecutor, approvals and SQLite session;
  it does not create a second agent or a separate conversation database.
- The file browser is read-only in this first version. The agent's own file changes remain subject
  to the existing workspace approval policy.
- Requires an interactive terminal with curses support; otherwise the normal TUI remains available.

## GENESIS Studio

The graphical interface is launched locally through a command such as `genesis studio` and opened in the user's browser. It should provide:

- project/file explorer
- central agent conversation with server-sent-event token streaming
- integrated terminal and editor panels
- mission control and task timeline
- live activity/tool trace
- model and provider management
- memory, research, and skills views
- an Experience Engine view with mission-attempt filters, evidence details and a captured/reviewed/archived workflow
- responsive access to Studio's right-side panels on narrow screens
- permissions and autonomy controls
- settings, logs, and checkpoints

Studio is a first-party GENESIS interface, not the model provider's UI.

### Studio v2 (current implementation)

`genesis studio` serves a redesigned, fully offline interface (static files in `src/genesis_core/static/studio/`, no CDN fonts or scripts):

- a living orb whose state (idle, thinking, working, happy, alert, error) tints the whole UI
- streaming chat with live tool chips (`activity` SSE events), copyable code blocks and a slash menu
- Ctrl+K command palette, conversations sheet, light/dark theme, phone layout with bottom bar
- Missions, Memory, Skills (with benchmark evidence), Evolution (measured score timeline from `GET /api/evolution`) and System views
- an inspector panel with approval cards for pending tool permissions

- Library: indexed documents with search, plus web research where you approve each source before writing a cited report
- Learn: courses and lessons with answer checking
- Experiences (under Missions): evidence from past task attempts, reviewable and archivable
- Evolution has a "Measure now" button that runs the core-basics suite on the current model (`POST /api/evolution/run`)
- Tool approvals appear inline in the chat while a turn is paused; the turn resumes as soon as you approve or reject (denied automatically after 5 minutes)

The previous single-page interface is still served at `/classic` as a fallback.

## Shared local API

The interfaces communicate with the same local engine through a versioned API and event stream. The API is an internal boundary first; it may later be documented for external integrations.

## Model providers are backends

Ollama, llama.cpp, LM Studio, Hugging Face runtimes, and remote APIs are interchangeable model backends. They supply inference only. GENESIS owns the user experience, agent orchestration, memory, tools, permissions, and workflows.

## Implementation principles

- Linux-first, local-first, and offline-capable where possible.
- One engine and one source of truth for state.
- Provider-neutral interfaces and adapters.
- Resource-aware defaults for modest hardware.
- Explicit permissions, sandboxing, approvals, and rollback for consequential actions.
- Do not present simulated progress or accumulated activity as proof that model weights or intelligence have improved.

## Delivery order

1. Define stable engine services, session state, and event contracts.
2. Build the TUI as the first usable client.
3. Build Studio against the same contracts.
4. Add parity tests so shared tasks and state behave consistently in both clients.


## Launcher and first-run setup

Running `genesis` in a terminal opens GENESIS's own full-screen app (curses alternate screen, so your shell is restored untouched on exit):

1. **Choose an interface**: Terminal or Web (Studio in your browser). "Remember my choice" saves it; `genesis launch --ask` asks again, `--terminal` / `--web` skip the question.
2. **First-run setup** (once): your name, how you heard about GENESIS, the autonomy level, plugins (listed as "soon"), then a model picked from a hardware-aware list. Choosing a model starts the install: the language engine, the model download with a progress bar, the Python extras, and a private SearXNG when Docker is available. Tips rotate while it runs, and Esc cancels (partial downloads resume).
3. **Workspace**: the full-screen workbench (chat plus workspace browser) opens when setup ends.

Autonomy levels map to permission profiles: *Careful* asks before every change and network request, *Balanced* lets GENESIS edit files in its own workspace, *Trusted* also lets it use web search. Explicit deny rules always win.

`genesis tui` (classic prompt) and `genesis studio` (web) still work directly. Without a TTY, bare `genesis` prints the help.

## Terminal workbench v2

The full-screen workbench runs on the shared `Canvas`, so it is tested without a terminal.
Header with live state, workspace sidebar (full-width view on narrow terminals), markdown-lite
chat with code gutters and tool chips, slash-command popup, multi-line input (`\` + Enter),
input history, and a file viewer. **Esc** stops a running answer. File writes open an approval
modal with a diff: `y` approve, `n` reject, `a` always allow that tool for the session.

## First-run assistant in Studio

On first start Studio shows a full-screen assistant (also reachable at `#setup`): name, how you
heard about GENESIS, autonomy level, plugins (listed as "Soon"), a one-click model list with a
recommendation for this device, then live install progress with tips. It uses the same
`setup_core` logic as the terminal app through `/api/setup/state`, `/profile`, `/install`,
`/install/status` and `/install/cancel`. Saving the autonomy level takes effect immediately.

## Files view and diff approvals in Studio

The **Files** view browses GENESIS's workspace (read-only, confined to it, text files up to 256 KB)
with a line-numbered viewer and an "Ask GENESIS" shortcut. When GENESIS asks to write a file, the
approval card shows the exact diff (`POST /api/workspace/diff`) instead of raw arguments.
Routes: `GET /api/workspace/tree`, `GET /api/workspace/file`, `POST /api/workspace/diff`.

## Explorer (autonomy level 4)

At the **Explorer** level GENESIS also researches, while idle, current trends and how people
write (slang, abbreviations, in English and French). Rules: nothing runs unless the user picked
Explorer; it waits for an idle period; budgets cap runs per day, results per run and the gap
between runs (`genesis explore` shows them); every step is in the audit log (`--audit`). Findings
are unverified notes in an inbox. Memory, skills and code are never changed automatically: an
approved note (`--approve ID`) is added to the Library, a rejected one is dropped. `--pause` and
`--resume` stop and restart background research. Studio and terminal views for the inbox come next.

### Explorer in Studio

The **Explorer** view shows the state (on, paused, running), the review inbox (add to Library or
reject), topics, the activity log and the limits. A background worker starts with Studio and does
nothing unless the Explorer level is on and the user has been idle for the configured time.
Routes: `/api/explorer/{state,level,pause,budgets,topics,run,inbox,audit}`.

### Explorer sources

A topic can read from **Web** (the configured search provider), **YouTube** and **GitHub**.
GitHub: public repository search and READMEs through the unauthenticated REST API. YouTube:
videos found through the search provider, then public captions when they exist; no video
download, no account. Hosts are allow-listed, responses are size-capped, and if one source fails
the others still produce a note. Unauthenticated GitHub access is rate-limited (about 60
requests per hour), which the daily run budget keeps well below.
