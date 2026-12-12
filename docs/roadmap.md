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

### 🔜 v3.1 — Safe Local Write Backend & Quota Calibration
- Loopback-only `POST /api/action/{preview,apply,undo}` protected by per-launch `X-AGY-Token` + `Origin`/`Host` validation.
- Allowlist: append rule to `GEMINI.md`, toggle skills via `skills-disabled/`, and manage `~/.agy-dashboard/` state with diff preview, `.bak` backups, and 1-click Undo.
- Plan presets (AI Pro / Ultra / Custom) + interactive **Calibrate** modal.

### 🔜 v3.2 — Coach Brain, Tool Habits, Tip of the Day & Subagent Trace
- **AI Habits Score (0–100)** across 4 pillars (*Efficiency, Context Hygiene, Model Fit, Skill Reach*).
- **Actionable Tool Habits** (failure rates, wasted-call detector, token cost per tool, better-tool tips, week-over-week trends).
- **Guided "Tip of the Day"**, **Read-only Swarm & Subagent handoff view** (`invoke_subagent` traces), **Session search + JSON export**, and 3-line session stories.

### 🔜 v3.3 — Recommended Skills, Toggles, Packs & Opt-In Audio Briefing
- Personalized **Recommended for You** row, per-skill enable/disable toggles & Skill Packs (via `v3.1`), context-budget warnings, and opt-in **Gemini Notebook (`nlm`)** inline audio briefings for underused skills.

### 🔜 v3.4 — Pro Tabs Upgrade (Multi-Repo Hygiene & MCP Insights)
- Auto-discovered `~/source/repos/*` commit-quality badges, `~/.gitconfig` `includeIf` identity check, **local-only One-Click Commit to Repo** (staged preview + multi-line conventional message via `v3.1`), and sanitized MCP tool counts / last-used telemetry.

### 🧭 v4+ — Future Horizon
- Optional embedded AGY terminal companion, CLI proxy/routing, and remote lab integrations.
