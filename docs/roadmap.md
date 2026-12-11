---
type: roadmap
title: AGY Dashboard — Roadmap (v3 ideas)
status: planning
updated: 2026-12-10
---

# AGY Dashboard — Roadmap (v3 ideas)

Ideas being collected for the next big planning pass. Nothing here is built yet.

## North Star

> **Help users get the most out of their Gemini subscription and keep improving their AI habits.**

Every widget must pass the **"So what?" test**:
1. What does this mean for me? (plain English)
2. Is this good or bad? (a benchmark or trend, not a raw count)
3. What should I do next? (one concrete, copyable action)

The dashboard is a **habit coach**, not a stats display: spot a habit → suggest a change → show that it improved.

## Known issues

- The active context / compact meter doesn't update after `/compact`.

## Idea areas

1. **UI overhaul:** full redesign, clearer tabs, grouped filter pills.
2. **Embedded AGY terminal:** the terminal in the middle, widgets around it (needs a secure, opt-in local backend).
3. **Beginner-friendly Overview & Usage:** tooltips, glossary, "so what?" summaries, Beginner/Pro modes, weekly health score.
4. **Actionable Top Tools:** success/failure rates, a wasted-call detector, token cost per tool, tool-mix health, better-tool suggestions, session timelines, week-over-week trends.
5. **Recent Tasks & Coach:** `💡 Try:` tips that explain *why* and *how they help this session*, hidden when a session was already efficient; sessions told as short stories.
6. **Skills:** redesign, an optional audio briefing of underused skills (via the Gemini Notebook CLI, played inline), per-skill enable/disable.
7. **Repos tab:** multi-repo / multi-account status, recent commits, identity and hygiene warnings.
8. **MCP & Plugins:** status, usage, enable/disable. Secrets are never read or displayed.

## Constraints that stay

Zero dependencies by default · loopback-only · Stream-Safe Mode · nothing auto-written without the user clicking.
