<!--
  GENESIS CORE — multilingual README
  Main language: English
  Translations: README.fr.md · README.es.md · README.pt-BR.md
-->

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:09090f,35:312e81,70:6d28d9,100:06b6d4&height=210&section=header&text=GENESIS%20CORE&fontSize=58&fontColor=ffffff&fontAlignY=38&animation=fadeIn&desc=LOCAL-FIRST%20AI%20AGENT%20FRAMEWORK&descAlignY=60&descSize=15" width="100%" alt="GENESIS CORE animated banner"/>

<a href="README.md">🇬🇧 English</a> · <a href="README.fr.md">🇫🇷 Français</a> · <a href="README.es.md">🇪🇸 Español</a> · <a href="README.pt-BR.md">🇧🇷 Português</a>

<br/>

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=600&size=18&duration=2600&pause=800&color=8B5CF6&center=true&vCenter=true&width=760&lines=One+engine.+Multiple+interfaces.;Local-first+by+design.;Give+small+models+better+tools%2C+context+and+workflows.;Build.+Explore.+Learn.+Evolve." alt="Animated project tagline"/>

<br/>

<a href="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml"><img src="https://github.com/testjust019-xd/GENESIS-CORE/actions/workflows/ci.yml/badge.svg" alt="CI"/></a>
<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.11+"/>
<img src="https://img.shields.io/badge/Architecture-Local--first-06b6d4?style=for-the-badge" alt="Local first"/>
<img src="https://img.shields.io/badge/Stage-Early%20development-f59e0b?style=for-the-badge" alt="Early development"/>
<img src="https://img.shields.io/badge/License-MIT-22c55e?style=for-the-badge" alt="MIT license"/>

<br/><br/>

**An open-source environment for building, running and improving AI-agent workflows — with your local models, your tools and your data.**

[Quick start](#-quick-start) · [Features](#-what-is-genesis) · [Architecture](#-architecture) · [Documentation](#-documentation) · [Roadmap](ROADMAP.md)

</div>

---

## ✦ What is GENESIS?

GENESIS CORE is a **local-first AI agent framework** with a shared Python engine and two main interfaces: a terminal workspace and a browser-based Studio.

It connects local inference runtimes such as **Ollama, llama.cpp and LM Studio** to orchestration, persistent context, registered tools, research workflows and a reviewable experience system.

> GENESIS does not magically increase a model's parameter count or rewrite its weights. It gives a model a structured environment: useful context, scoped tools, repeatable workflows and evidence-based feedback.

## ⚡ What you can do

<table>
<tr>
<td width="50%" valign="top">

### ◈ Work from your terminal
- Interactive terminal UI (TUI)
- Full-screen Workbench
- Command-line setup and diagnostics
- Workspace-oriented agent tasks

</td>
<td width="50%" valign="top">

### ◈ Use the browser Studio
- Chat and mission workspace
- Memory, skills and system status
- File workspace and reviewable changes
- Explorer activity and task controls

</td>
</tr>
<tr>
<td width="50%" valign="top">

### ◈ Give models useful capabilities
- Persistent SQLite context
- Knowledge ingestion and retrieval
- Optional web research providers
- Registered tools and approval boundaries

</td>
<td width="50%" valign="top">

### ◈ Turn experience into improvements
- Mission and tool outcome records
- Evaluation and diagnostics
- Evidence-guided reusable lessons
- Artifact creation and local preview

</td>
</tr>
</table>

## 🧬 Core systems

| System | Responsibility |
| --- | --- |
| **Agent Runtime** | Bounded planning, observation and tool execution |
| **Memory & Context** | Persistent sessions and task-relevant context |
| **Knowledge Engine** | Local knowledge ingestion and retrieval |
| **Research Engine** | Optional search providers and source-aware synthesis |
| **Mission Engine** | Structured tasks, progress and outcomes |
| **Experience & Evaluation** | Records results and evaluates behavior |
| **Evolution Feedback** | Turns reviewed evidence into reusable lessons |
| **Artifact Engine** | Creates and previews local HTML/CSS/JS artifacts |
| **Explorer** | Background exploration with activity, limits and audit visibility |
| **Workbench** | Terminal-first workspace with file review and change approvals |

## 🚀 Quick start

**Requirements:** Linux, Git and Python 3.11+.

```bash
git clone https://github.com/testjust019-xd/GENESIS-CORE.git
cd GENESIS-CORE

python3 -m venv .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -e ".[web,dev]"

genesis test
genesis init
genesis studio
```

Open **http://127.0.0.1:8765** in your browser.

The Studio can be explored without connecting a model. To use AI chat or agent execution, connect a supported local model runtime.

➡️ Full guide: [Installation](docs/INSTALLATION.md)

## 🔌 Connect a local model

GENESIS can discover local **Ollama**, **llama.cpp** and **LM Studio** endpoints.

```bash
genesis models
genesis recommend
genesis setup
```

Example configuration (use an identifier actually available on your machine):

```bash
genesis model set ollama gemma3:1b
genesis model show
```

The model name above is only an example. Choose a model that fits your available memory and hardware. GENESIS does not silently download model weights or install runtimes.

## 🖥️ Interfaces

### Terminal

```bash
genesis tui
```

Inside the TUI, open the full-screen workspace with `/workbench`.

### Browser Studio

```bash
genesis studio
```

Then visit **http://127.0.0.1:8765**.

### Artifact Engine

The Studio includes a local artifact workspace for self-contained HTML/CSS/JavaScript prototypes, with live preview and a sandboxed rendering surface. Artifacts remain local unless you publish them yourself.

See the [Artifact Engine guide](docs/ARTIFACT_ENGINE.md).

## 🏗️ Architecture

The interfaces share one engine and one local state store. Model and search providers are optional integrations.

```mermaid
flowchart TB
    TUI[Terminal UI] --> CORE[GENESIS CORE]
    STUDIO[Browser Studio] --> CORE
    CORE --> STATE[(SQLite state)]
    CORE --> AGENT[Bounded agent runtime]
    AGENT --> TOOLS[Registered tools and approvals]
    AGENT --> MODEL[Local model adapters]
    CORE --> MEMORY[Memory and context]
    CORE --> KNOWLEDGE[Knowledge and research]
    CORE --> EXPERIENCE[Experience and evaluation]
    STUDIO --> ARTIFACTS[Artifact Engine]
    MODEL --> OLLAMA[Ollama]
    MODEL --> LLAMA[llama.cpp]
    MODEL --> LM[LM Studio]
```

## 🔐 Local-first, with boundaries

- Default data directory: `~/.genesis`.
- Default database: `~/.genesis/data/genesis.db`.
- Set `GENESIS_HOME` to choose another data directory.
- Studio binds to `127.0.0.1` by default.
- Agents can use registered tools; elevated actions can require approval.
- Research sources are evidence to review, not automatically trusted instructions.
- Experience records and learning scores do **not** modify model weights.

Keep Studio local unless you configure appropriate access controls.

## 🧪 Test it

Run the offline Test Bench:

```bash
genesis test
```

The default checks use temporary test data and do not require model downloads or network access. Optional local model endpoint checks:

```bash
genesis test --full
```

CI uses mock providers. For real hardware and inference checks, follow the [real-world verification checklist](docs/REAL_WORLD_TEST.md).

## 📚 Documentation

Browse the complete, categorized [documentation index](docs/README.md).

| Guide | Description |
| --- | --- |
| [Installation](docs/INSTALLATION.md) | Install, configure, update and troubleshoot |
| [First launch](docs/FIRST_LAUNCH.md) | Hardware detection and model setup |
| [Interfaces](docs/INTERFACES.md) | Terminal and browser interface |
| [Tool System](docs/TOOL_SYSTEM.md) | Tool registration, permissions and approvals |
| [Artifact Engine](docs/ARTIFACT_ENGINE.md) | Local artifacts and sandboxed preview |
| [Research Engine](docs/RESEARCH_ENGINE.md) | Search, knowledge and source review |
| [Context Manager](docs/CONTEXT_MANAGER.md) | Context retrieval and trust boundaries |
| [Experience Engine](docs/EXPERIENCE_ENGINE.md) | Outcomes and provenance |
| [Evolution Feedback](docs/EVOLUTION_FEEDBACK_LOOP.md) | Evidence-guided improvement |
| [Test Bench](docs/TEST_BENCH.md) | Offline diagnostics |
| [Roadmap](ROADMAP.md) | Milestones and planned work |

## 🌍 Languages

GENESIS documentation starts with four README editions:

- 🇬🇧 [English — main README](README.md)
- 🇫🇷 [Français](README.fr.md)
- 🇪🇸 [Español](README.es.md)
- 🇧🇷 [Português (Brasil)](README.pt-BR.md)

Translations are maintained alongside the English edition. Technical command names and file paths remain unchanged.

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, validation and pull request guidelines.

Issues and pull requests are welcome. For substantial changes, describe the expected behavior, constraints and tests. Preserve the local-first approach, keep optional services optional, and document new permissions or network access.

## 📄 License

MIT — see [LICENSE](LICENSE).

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:06b6d4,45:6d28d9,100:09090f&height=120&section=footer&animation=fadeIn" width="100%" alt="Animated footer"/>

**GENESIS CORE** · *Build locally. Think systematically. Evolve with evidence.*

</div>

## Web search and GENESIS Link

Web research uses DuckDuckGo by default, with nothing to set up (`genesis search set offline`
turns it off; SearXNG and Brave remain available).

To use your computer's model from your phone, both on the same trusted Wi-Fi:

```bash
genesis link host              # on the computer: prints the join command
genesis link join URL KEY      # on the phone
genesis link off               # on the phone: back to your earlier model
```

The link is protected by a one-session key but is not encrypted. Never expose it to the internet.
