# Kettu and extended ACP clients: `freehand-acp`

This Fork ships two entry points in **one** `freehand-ai` distribution. `freehand acp` is the upstream
[server](acp.md); `freehand-acp` runs the extended adapter in `src/freehand_acp` with the same local runtime.
It is adapted from [yophon/freehand-acp](https://github.com/yophon/freehand-acp) under the MIT license.
The adapter protocol identity and version are independent of the distribution version.

## Upgrading an existing Kettu installation

Use a clean, versioned environment: the old standalone distribution owns overlapping files and must not be
installed alongside this wheel. From a pinned checkout in the Fork, set `UV_PROJECT_ENVIRONMENT` to a new
absolute directory and run `uv sync --locked --no-dev --no-editable`. Verify `bin/freehand-acp --version`
and initialize over stdio before pointing `current` at the environment. Keep the old environment for rollback.
Keep Kettu's `current/bin/freehand-acp` command, empty args, MCP forward mode, hook paths and environment.
Restart existing adapter processes after switching. Leave `FREEHAND_ACP_FREEHAND` unset for Embedded mode.
Keep both home directories: `~/.freehand-acp` maps existing `acp-…` IDs to `~/.freehand` sessions.
Do not switch those sessions to `freehand acp`, which expects native IDs.

The editor starts `freehand-acp` over stdio. Each active session keeps a Freehand Agent in memory across
prompts. A worker thread runs each turn and forwards events to the editor, including text, reasoning,
commands, usage and context edits.

## What you get

| In the editor | From Freehand |
|---|---|
| Streamed reply and reasoning | `text` and `reasoning` events |
| Each command as an `execute` tool call showing the command, its output in a terminal view (clients that support the `_meta.terminal_*` extension, such as Zed) or a code block, and its status | `tool_start` / `tool_end` (`[exit N]`, `[killed …]`) |
| Context used, window size and cost | the session's meter (`usage_update`) |
| "The model edited its own context (~48.2K → ~12.0K tokens, 12 → 5 items)" | `context_edit`, as `compaction_update` when the editor supports it, else a short entry in the thread |
| Stop | Cancel the active turn and keep the Agent available for the next message |
| Model and reasoning effort pickers | Session settings for subsequent turns (`Default` leaves Freehand's own choice) |
| Session history and reload | sessions you started here, and Freehand sessions started in the same folder from the terminal or web UI |
| Mentions (`@file`), pasted files, images | `@path` in the message, files in `<file>` blocks, images saved to a file the message names |

By default the adapter adds nothing to the model input. It never asks for permission (Freehand has no approval
step), and Freehand runs its own commands rather than the editor's terminal.

## Requirements

- Freehand credentials (`freehand login`, or an API key / gateway in `~/.freehand/config.json`).
- Python 3.10 or later, and [uv](https://docs.astral.sh/uv/) (recommended).
- On native Windows Preview, install Git for Windows; the Freehand agent uses its Git Bash shell. The Windows
  preview is source-only; follow [the Windows guide](windows.md) to install it. Linux under WSL2 remains supported.

**Freehand has no sandbox:** the model's commands run with your permissions and nothing asks first. That stays true
when an editor drives it. Read [Freehand's security notes](https://github.com/microsoft/FreeHand/blob/main/docs/security.md).

## Install

Run from this checkout. To try it without installing, use `uv run --locked freehand-acp`.

```bash
uv tool install .
freehand-acp --version
```

## Set up your editor

### Zed (macOS, Linux)

Add a custom agent to your Zed settings:

```json
{
  "agent_servers": {
    "Freehand": {
      "type": "custom",
      "command": "freehand-acp",
      "args": []
    }
  }
}
```

Then pick **Freehand** in the agent panel's new-thread menu. If Zed cannot find the command, use the full path from
`which freehand-acp`.

### Zed on native Windows (Preview)

Install Freehand and the adapter from the Windows source checkout using the instructions in
[windows.md](windows.md). Git for Windows provides the Bash runtime. In Zed's custom agent settings, use
`freehand-acp.exe` as the command and leave `args` empty, as in the macOS/Linux example above. This native Windows
preview is not included in the PyPI `freehand-ai` 0.1.6 package.

### Zed on Windows, with Freehand in WSL

Install this Fork inside WSL, then let Zed start the adapter through `wsl.exe`. A login shell
(`bash -lc`) gives it the same `PATH` and environment (for example an API key variable) as your WSL terminal:

```json
{
  "agent_servers": {
    "Freehand": {
      "type": "custom",
      "command": "wsl.exe",
      "args": ["-e", "bash", "-lc", "freehand-acp"]
    }
  }
}
```

The adapter translates the Windows paths the editor sends (`D:\work\app`, `file:///D:/work/app`,
`\\wsl.localhost\Ubuntu\home\me\app`) into WSL paths. Projects inside the WSL file system are much faster for Freehand
than projects on `/mnt/c` or `/mnt/d`.

### Other ACP clients

Any client that can start an ACP agent over standard input and output can run `freehand-acp` the same way.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `FREEHAND_ACP_FREEHAND` | unset | Set a CLI command to opt into the legacy subprocess backend, one `freehand -p` per prompt |
| `FREEHAND_ACP_HOME` | `~/.freehand-acp` | where the adapter keeps its session records and attachments |
| `FREEHAND_HOME` | `~/.freehand` | Freehand's own home, read for session history and usage |
| `FREEHAND_ACP_LOG` | `WARNING` | log level of the adapter's messages on standard error |

## Slash commands

Send a command as a single line without attachments or mentions. Adapter commands do not call the model or run the
adapter's turn hooks. Unrecognized commands still go to Freehand as regular prompts.

| Command | Behavior in ACP |
| --- | --- |
| `/help` | Lists available commands and client/terminal equivalents. |
| `/model [NAME\|default]`, `/effort [LEVEL\|default]` | Read or change the current session's config and update the client's selectors. Provider and global Freehand defaults are unchanged. |
| `/thinking [full\|titles\|off]` | Controls future reasoning updates: full summaries, a short marker, or no summary events. Does not change reasoning effort, stored Freehand history, or messages already shown by the client. |
| `/rename TITLE`, `/status`, `/usage` | Rename this session, show its configuration, or show usage recorded locally. |
| `/skills`, `/mcp [SERVER]` | List the skills reported by `freehand skills`, list MCP servers, or list a configured server's tools without calling them. |
| `/copy [N]`, `/copy code [N [BLOCK]]` | Put the selected reply or code block in the chat for the client's Copy button. It does not write to the browser clipboard directly. |
| `/context` | Return the host path of the editable Freehand transcript. Use a host editor while the session is idle; the adapter does not launch `$EDITOR` or send the transcript body to chat. |
| `/fork` (alias `/branch`) | Make a separate copy of the current transcript, not the workspace. The slash command leaves the current conversation in place. Clients such as Codeg can also open a branch with ACP `session/fork` (tail only). |
| `/diff [all] [PATH]` | Compare files against the last checkpoint (first with `all`), optionally restricted to a relative path. Includes changes made outside the model turn; this is a file comparison, not proof of authorship. |
| `/undo` → `/undo confirm TOKEN` | Preview and then restore files from the last successful, owned checkpoint. Refuses later edits to affected files and overlapping checkpoints; does not rewind chat, model context or memories. Run this only when other processes are not modifying the workspace. |
| `/export [html\|md]` | Save the native export to `$FREEHAND_ACP_HOME/exports/` (default `~/.freehand-acp/exports/`) and return the host path. No custom paths. May include hook context and tool output not shown in ACP. |
| `/login` | Points to ACP terminal authentication or `freehand login` on the host. Never paste credentials into chat. |

`/new` (`/clear`), `/resume`, `/quit` (`/exit`), `/theme`, `/vim`, `/mouse`, and `/logout` give client or host-terminal
instructions when typed manually. They are not listed as executable ACP actions: an agent cannot switch the
client's conversation, close its UI, change browser settings, or reproduce its terminal key/mouse features.
Freehand logout affects shared credentials and stays in the host terminal.

Git is needed for file snapshots. Native commands such as `/diff` run separately using the bundled Freehand
interpreter by default. With a wrapped CLI, set `FREEHAND_ACP_NATIVE_PYTHON` to the interpreter path.
Older ACP turns have no adapter checkpoints: send a new ordinary message before using file
history. Snapshots follow Freehand's exclusions (including ignored files and some large files); they are not backups.
Only file changes between checkpoints are tracked, not external side effects. User-defined prompt templates and
Freehand web-only controls are not part of this built-in terminal command mapping.

## Optional turn hooks and OpenViking

Hooks are **off by default**. Configure them in the ACP agent's environment, not in a repository. Set
`FREEHAND_ACP_OPENVIKING_PLUGIN` to the **absolute path of the trusted, installed Codex OpenViking plugin root**
(the directory containing `scripts/`); tested with `openviking-memory` 0.11.20. Set `FREEHAND_ACP_OPENVIKING_NODE`
if the client's process cannot find `node`. No change to Freehand or Codex is needed. The installed scripts use
OpenViking's existing credential/config resolution (including the active `ovcli.conf` or environment variables).
They also honor the OpenViking workspace policy and peer scope. Pin the plugin directory to a known version.

- `UserPromptSubmit`: `auto-recall.mjs` receives the plain user text before Freehand starts. The adapter reads
  `hookSpecificOutput.additionalContext` from stdout, then adds a bounded reference block to the actual Freehand
  prompt, not to the chat replay. It **is** part of Freehand's local task/transcript and provider input, and future
  requests can carry it as history. Recall times out after **30 s** by default, then the turn continues without it. The adapter sets `OPENVIKING_RECALL_COMPRESS=0` for this hook unless you set it yourself: the plugin's default
  compressor launches **Codex**, which is absent or wrong here and can delay recall past the deadline.
- `Stop`: after a **successful** Freehand turn, the adapter adds the plain user text and final assistant reply to
  an append-only, Codex-compatible rollout under `$FREEHAND_ACP_HOME/openviking/rollouts/`. It runs
  `auto-capture.mjs` against that file, not against Freehand's editable transcript. It doesn't copy injected recall,
  attachments, tool arguments/results or reasoning into the rollout. Text, including anything pasted into the prompt
  or repeated by the assistant, may be sent to the configured OpenViking server. Do not enable capture for private
  prompts you don't want to store. `OPENVIKING_AUTO_CAPTURE=0` in the ACP agent environment disables capture **and** the local rollout. A workspace
  policy can also prevent the plugin from uploading, but that policy is evaluated after the local rollout is written. Plugin state is separated under
  `$FREEHAND_ACP_HOME/openviking/state/`, but the OpenViking account and memories can be shared with Codex.
- On an explicit ACP `session/close` of an idle session, `session-end.mjs` asks OpenViking to commit pending memory.
  `Stop` itself uploads messages and commits at the plugin threshold; killing the client does not guarantee a close
  notification or an immediate commit. Configure a lower `OPENVIKING_COMMIT_TOKEN_THRESHOLD` if desired (plugin
  0.11.20 accepts a minimum of 1000). The plugin defaults to writing asynchronously.

### Optional prompt filter

Set `FREEHAND_ACP_PROMPT_FILTER_HOOK` to a JSON argv array for a trusted local script, for example
`["/usr/bin/python3","/home/me/filter.py"]`. It runs in the session directory without a shell, with a
5-second default timeout (`FREEHAND_ACP_PROMPT_FILTER_TIMEOUT_S`). It receives the turn metadata, the
`PromptFilter` event name in `hook_event_name`, `prompt` (joined text), and `text_blocks` (original text blocks,
without attachments). It returns `{"prompt": "text to use for recall and capture"}` on stdout.

The result is shared by the OpenViking and custom turn hooks but does not replace the model prompt. An empty
result, failure or timeout skips both turn hooks for that turn; Freehand still runs. Unset the filter to retain
unfiltered hook behavior. The example `examples/hooks/filter-leading-context.py` drops complete markup-only
leading blocks followed by a blank line. This is a client convention, not a reliable way to identify user text
when the client sends its context and the user's input in the same block. Use a policy suited to your client.

For other integrations,
`FREEHAND_ACP_PRE_PROMPT_HOOK` and `FREEHAND_ACP_POST_TURN_HOOK` are JSON argv arrays
(e.g. `["/usr/bin/python3","/home/me/hook.py"]`), executed in the session directory without a shell. Both read one
JSON object from stdin containing `hook_event_name`, `session_id`, `acp_session_id`, `freehand_session_id` (possibly
null before the first run), `turn_id`, `cwd`, and `prompt`. `Stop` also receives `status` and `last_assistant_message`;
its stdout is ignored. `UserPromptSubmit` may return the Codex JSON envelope with `additionalContext`; this is not
an approval or blocking interface. Timeouts (`FREEHAND_ACP_PRE_HOOK_TIMEOUT_S`, `FREEHAND_ACP_POST_HOOK_TIMEOUT_S`,
defaults 30 seconds **per hook**) and nonzero exits only log a short diagnostic. Replacing the command with a
local source checkout in Codeg uses `distribution.uvx.package` = its absolute path and
`distribution.uvx.cmd` = `freehand-acp`; put the hook settings in `distribution.uvx.env`.

## Limitations

- **One active turn per session.** Different sessions can work concurrently. Close idle sessions to release memory.
- **Command output arrives when the command ends**, not line by line: the headless events carry the output in
  `tool_end`.
- **Session MCP and skills.** The embedded runtime accepts stdio and Streamable HTTP from a trusted ACP
  client. Only connect clients you trust to launch local programs. Legacy SSE is unsupported.
  Native Freehand servers remain available through the usual CLI. The model gets a separate Bash command
  for the session servers. It connects to a private Unix socket during each turn. Server definitions
  stay in memory and are replaced on load, resume or fork. No MCP settings are written to Freehand's config.
  Use `/mcp` to see both lists and `/mcp NAME` for tools (the session wins name collisions).
  In Kettu, register with `--mcp forward`. The built-in session server supplies `list_skills` and `read_skill`.
  `/skills` shows those alongside native Freehand skills. An optional symlink from `~/.freehand/skills`
  to `~/.agents/skills` shares personal skills. Existing project trust rules apply. External Kettu MCP can stay off.
  The legacy `FREEHAND_ACP_FREEHAND` subprocess override only supports native servers.
- **The adapter needs Freehand's environment.** Freehand reads API keys from environment variables (for example
  the variable a gateway's `api_key_env` names), so the adapter must start with them: a login shell (`bash -lc`) or
  the editor's `env` setting for the agent. A gateway that gets no key may answer with an unhelpful error page.
- **Folder trust.** Like `freehand -p`, a session in a folder you have not trusted in Freehand runs without that
  folder's `AGENTS.md` and project skills; the adapter tells you once. Run `freehand` in the folder and trust it.
- Interactive sessions replay user messages from the journal. Legacy headless sessions also use the saved first prompt.

## Local verification

```bash
uv sync --locked --extra dev
uv run --no-sync pytest -q tests/acp_adapter tests/test_acp.py tests/test_acp_mcp.py
```

`scripts/try_acp_client.py` is a manual client; it can invoke a real model and run commands.
