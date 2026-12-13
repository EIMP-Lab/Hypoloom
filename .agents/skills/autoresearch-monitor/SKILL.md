---
name: autoresearch-monitor
description: Find or observe an existing Hypoloom research run, inspect its status or open its monitor without changing run state.
---

# Observe Hypoloom

Run the helper through the shell tool from the Git root. Use the user's language. Check the inherited `HYPOLOOM_RUNTIME_FAMILY` and stop if it has a nonempty value other than `hypoloom`. Use the repository's control Python. Keep private Profiles, credentials and transcripts out of discovery.

1. When asked to open the TUI for an exact run ID, **execute** the command below. Substitute the requested ID as one quoted argument. Forward explicit `--state-root`, `--interval`, `--web-port` or `--no-web` options. Run the helper even if `TMUX` is empty. On Linux it can match a parent process to a unique tmux session. Completed and failed runs can be monitored without a live Host.

   ```bash
   ./.conda/envs/hypoloom/bin/python -B -m hypoloom.monitor_launch --open "$RUN_ID"
   ```

2. For discovery or status, use `--inspect` in place of `--open "$RUN_ID"`. Include `--run-id "$RUN_ID"` if known. If several runs match, show the IDs, state roots and durable states and ask for a selection. Never guess the state root. If a user requested the TUI and discovery is `ready`, run `commands.launcher_argv`. For a JSON snapshot use `commands.json_argv`. Pass the arguments directly.
3. In tmux, report the returned window ID and how to switch to it, for example `tmux select-window -t @7` for window `@7`. If the helper reports `tmux_access_denied`, the shell cannot access the tmux socket. Use the tool’s permission flow to retry the same helper on the host if available. If only a terminal command is available, return it verbatim. An empty `TMUX` variable alone cannot establish whether the user is inside tmux. Never run Textual in captured output. In Antigravity CLI the user can type `!` at an empty prompt to run the helper in Bash mode.

Use the [shared monitor procedure](../../../.claude/skills/autoresearch-monitor/SKILL.md) for selection and diagnostics. Never start, resume or cancel research while opening a monitor. Pressing `q` closes only the observer.
