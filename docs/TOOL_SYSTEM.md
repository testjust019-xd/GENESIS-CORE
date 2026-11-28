# GENESIS Tool System

The Tool System exposes a small, explicit catalogue to the agent. Tools are registered in
`genesis_core.tools`, validated against JSON parameter schemas, and executed through a
permission manager. The same registry is used by the TUI agent runtime.

## Built-in workspace tools

| Tool | Capability | Risk | Behavior |
| --- | --- | --- | --- |
| `time_now` | `clock` | read | Return UTC time |
| `workspace_list` | `workspace_read` | read | List a workspace directory |
| `read_text_file` | `workspace_read` | read | Read UTF-8 text up to 256 KB |
| `write_text_file` | `workspace_write` | write | Create or replace UTF-8 text up to 256 KB |
| `create_directory` | `workspace_write` | write | Create a directory inside the workspace |

All filesystem tools resolve paths and reject paths that escape the configured GENESIS workspace.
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

## Deliberate boundaries

This first workspace-write milestone does not add arbitrary shell execution, Python execution,
network access, package installation, recursive deletion, or unrestricted filesystem access.
Those require separate designs, explicit permission scopes, and dedicated tests.
