---
name: autoresearch-monitor
description: Find or observe an existing Hypoloom research run, inspect its status or open its monitor without changing run state.
---

# Observe Hypoloom

Use the [shared monitor procedure](../../../.claude/skills/autoresearch-monitor/SKILL.md) for discovery, selection, JSON status and terminal launch. It uses the repository's control Python and works without a Claude Code installation. Resolve paths from the Git root. Run the helper directly via the available terminal tool, without invoking a slash command. Treat a noninteractive client as a captured terminal and return the generated terminal command if no interactive launcher is available. Keep private Profiles, credentials and transcripts out of discovery.
