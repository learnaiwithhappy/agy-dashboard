---
okf_version: "0.2"
type: roadmap
title: AGY Dashboard — v3 Roadmap
status: in_progress
updated: 2026-12-11
---

# AGY Dashboard — v3 Roadmap

## North Star

> **Help users get the most out of their Gemini & Claude subscriptions and keep improving their AI habits.**

Every widget passes the **"So what?" test**:
1. **What does this mean for me?** (plain English + `ⓘ` tooltips + Glossary drawer)
2. **Is this good or bad?** (CVD-safe `✓` / `▲` / `◆` chips + `70%` & `85%` gauge ticks)
3. **What should I do next?** (one concrete, copyable action)

---

## Milestones

### ✅ Phase 1 — Design System, Modular `web/` Overhaul & `/compact` Meter Fix (Built)
- **Active Whiteboard & `/compact` Fix**: Parses `CHECKPOINT` events (`compacted_pending` → `measured` with `% saved`) and picks `active_ctx` from the latest conversation containing human prompts (`<USER_REQUEST>`).
- **Beginner-First IA + Pro Mode**: Regrouped into **Home · Usage · Coach · Skills**, with **Repos** and **MCP & Plugins** behind a persistent **Pro Mode** switch.
- **Modular Zero-Build Front-End**: Split monolithic `template.html` into `web/index.html`, `web/css/*.css`, and `web/js/*.js` with CSP-hardened `/static/*` serving and single-file `--snapshot` export.
- **CVD-Safe Accessibility (`DESIGN.md`)**: Decoupled Electric Indigo interactive CTAs from health statuses (`✓` Cyan-Teal, `▲` Bright Gold, `◆` Vermilion-Rose) and added `70%`/`85%` threshold ticks on all meters.

### ✅ v3.1 — Safe Local Write Backend & Quota Calibration (Built)
- Loopback-only `POST /api/action/{preview,apply,undo}` and `GET /api/action/history` protected by per-launch `X-AGY-Token`, strict `Origin` + `Host` allowlisting, JSON-only validation, and `OPTIONS` rejection (zero CORS headers).
- Allowlist: append rule to `GEMINI.md` (`Apply to GEMINI.md` diff modal), toggle Personal/Community Pack skills via `skills-disabled/` (backend + tests), and manage `~/.agy-dashboard/quota_config.json` with `.bak` backups and 1-click Undo.
- `calibrated-default` + `custom` quota presets plus interactive **Calibrate** modal (`/usage` % used or remaining → estimated ceiling) and parallel `claude_windows` tracking (all figures labelled *estimated*).

### ✅ v3.2 — Coach Brain, Tool Habits, Tip of the Day & Subagent Trace (Built)
- **AI Habits Score (0–100)** across 4 equal 25-pt pillars (*Efficiency, Context Hygiene, Model Fit, Skill Reach*) with Week-over-Week delta and Top 3 highest-gain actions.
- **Actionable Tool Habits** replacing raw tool counts with error rates, top error signatures, repeated/wasted-call detection, token cost by family (`Read`/`Write`/`Exec`/`MCP`/`Agent`), 7-day volume timeline, week-over-week trends, and concrete better-tool suggestions.
- **Guided "Tip of the Day"** persisted via allowlisted `POST /api/action/tip` (`~/.agy-dashboard/tips_state.json`) with *Try It Now*, Complete, Skip, and Mute controls.
- **Read-Only Swarm & Subagent Traces** (`invoke_subagent`, `swarm`, `run_workflow` handoffs with stall & heavy-model research flags).
- **Session Stories + Search + JSON Export**: 3-line plain-English stories split into *Needs attention* vs. collapsible *Went well ✓*, friction-tag filtering, expandable *Try* chips (hidden on efficient sessions), and Stream-Safe-aware JSON export.

### ✅ v3.3 — Recommended Skills, Toggles, Packs & Opt-In Audio Briefing (Shipped)
- Personalized **Recommended for You** row (3-signal match across recent chats, repos, and Coach friction), per-skill `skills-disabled/` toggles, **1-Click Trim Unused Community Skills**, **Auto Category Packs**, inline category overrides (`skill_categories.json`), context-budget warnings, and opt-in async **Gemini Notebook (`nlm`)** inline audio briefings (`audio_briefing.py`).

### ✅ v3.4 — Pro Tabs Upgrade (Multi-Repo Hygiene & MCP Insights) (Shipped)
- Auto-discovered multi-account repos with account filter pills, commit-quality badges, `~/.gitconfig` `includeIf` identity checks, **Manage Scan Folders**, opt-in 5-min cached **GitHub PRs & CI** check (`gh`), **local-only One-Click Commit to Repo** (expandable per-file diffs + safe `git reset --soft HEAD~1` Undo), and sanitized MCP 7d/30d tool counts & schema drawer.

### ✅ v3.0.0 — Onboarding Welcome Guide & Final Release (Shipped)
- Dismissible 3-step first-run Welcome Card on **Home** (replayable from Glossary), `Gemini 4 Neon` + `Orchestrator` telemetry parity, and full 6-tab Dark/Light + Stream-Safe verification (`54/54` tests passing).

### 🧭 v4+ — Future Horizon
- Optional embedded AGY terminal companion, CLI proxy/routing, and remote lab integrations.
