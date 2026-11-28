# GENESIS Tool System

The Tool System exposes a small, explicit catalogue to the agent. Tools are registered in
`genesis_core.tools`, validated against JSON parameter schemas, and executed through a
permission manager. The same registry is used by the TUI agent runtime.

## Built-in workspace tools

| Tool | Capability | Risk | Behavior |
| --- | --- | --- | --- |
| `time_now` | `clock` | read | Return UTC time |
| `workspace_list` | `workspace_read` | read | List a workspace directory |
| `read_text_file` | `workspace_read` | read | Read UTF-8 text up to 256 KB |\n| `verify_python_file` | `workspace_read` | read | Parse a workspace Python file for syntax errors without executing it |
| `write_text_file` | `workspace_write` | write | Create or replace UTF-8 text up to 256 KB |
| `create_directory` | `workspace_write` | write | Create a directory inside the workspace |
| `apply_text_patch` | `workspace_write` | write | Replace one exact, unique text fragment in an existing UTF-8 file |
| `research_sources` | `workspace_read` | read | List locally stored research sources and review states |
| `research_search` | `research_network` | network | Search configured providers or local knowledge; requires approval |

All filesystem tools resolve paths and reject paths that escape the configured GENESIS workspace.
Local-model action responses are normalized across common formats, including `tool_call`, `function_call`, `create_file` and `write_file` aliases, Markdown-fenced JSON, and nested `parameters`/`input` objects. If an action is still unsupported, GENESIS asks the model for one corrected response; it never executes an unknown operation.

Write operations are never silently allowed by the default permission profile: the agent creates
a durable approval request and the interactive TUI asks the user before executing it. Approval
is bound to the exact tool name and arguments, and can be used only once. Declined operations
are not executed.

## Try it in the TUI

List tools:

```text
/tools
```

Ask the agent to create a small file in its workspace, for example:

```text
Create a file named hello.txt in the workspace containing "Hello from GENESIS".
```

Review the displayed diff and approve or decline the write request. The file will be located
under `~/.genesis/workspace` (or `$GENESIS_HOME/workspace` when configured).

Manual read-only tool invocation is available with `/tool`. A write invoked manually returns
an approval request; inspect it with `/approvals`, approve it with `/approval <id> approve`,
then repeat the exact `/tool` command to consume that one-time approval.

## Research and code-editing tools

- `research_search` invokes the configured Research Engine. The request is approval-gated because
  the selected provider may access the network. Results remain untrusted and begin in `pending`.
- `research_sources` reads the local source vault without network access.
- `apply_text_patch` changes one existing UTF-8 workspace file by replacing an exact fragment.
  The fragment must match exactly once; ambiguous or missing matches are rejected. It is
  approval-gated like every other workspace write.

The agent can now research and make bounded code edits. Creating or patching a `.py` file automatically adds a Python AST syntax check to the tool result; the agent can also call `verify_python_file` on an existing file. A failed syntax check reports the line and error without executing the file. This check does not prove runtime behavior, imports, types, or logical correctness. GENESIS does not execute the resulting code.

## Deliberate boundaries

There is no arbitrary shell execution, Python execution, package installation, recursive deletion,
or unrestricted filesystem access. Running generated code requires a separate sandbox design,
resource limits, explicit permission scopes and dedicated tests.

## Reliability with small local models

Small models (for example a 3B model on CPU) often break the JSON action protocol or invent facts. GENESIS reduces that without pretending to fix it:

- **Constrained JSON**: with tools enabled, Ollama (`format: json`) and llama.cpp (`response_format: json_object`) are asked for one valid JSON object. LM Studio is left unconstrained because it only accepts `json_schema`.
- **Lenient decoding**: a JSON reply that only carries `message`, `response`, `answer` or `content` is treated as a final answer.
- **Two format corrections** instead of one before the turn stops with an explicit "No tool was executed" message.
- **Action-claim check**: if the user asked for a file change, the model says it did it, and no tool completed, the reply gets a visible warning that nothing was changed.
- **No-source note**: short questions about recent or precise facts (latest, score, price, year...) with no local knowledge hit get a "not verified" note, and the model is told not to state specifics from memory.

These are heuristics: they flag likely problems, they do not prove a reply is correct.
