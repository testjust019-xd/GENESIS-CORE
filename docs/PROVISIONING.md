# Automatic tool provisioning

GENESIS installs or starts the tools it needs, and says what it is doing.

| Tool | What GENESIS does |
| --- | --- |
| llama.cpp engine (`llama-server`) | Termux: `pkg install llama-cpp`. Linux, macOS, Windows: downloads the CPU build from the official llama.cpp GitHub release into `~/.genesis/engines/`, checks the published SHA-256 digest, extracts it safely. |
| Ollama | Never installed by GENESIS. If it is installed and your selected model uses it, GENESIS starts `ollama serve`. |
| Python extras (`web`, `documents`, `pro`) | `pip install` of the matching packages with the current interpreter, when the feature is first needed. |
| SearXNG | With Docker available, runs a private container on `127.0.0.1:8888` with JSON output enabled and selects it as the search provider. Without Docker, research stays offline. |

Run everything at once with `genesis provision`, or only look with `genesis provision --check`.
`genesis tui` and `genesis studio` run the cheap steps automatically; the terminal installs the engine when you download a model.

Safety rules: downloads use HTTPS from an allow-list of GitHub hosts only, archives with paths outside the target folder are rejected, symlinks inside archives are skipped, and no downloaded script is ever executed.
Set `GENESIS_AUTO_PROVISION=0` to turn off the automatic steps.
