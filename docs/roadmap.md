---
okf_version: "0.2"
type: roadmap
title: AGY Dashboard — Project Roadmap (v3 Shipped + v4 Cockpit)
status: in_progress
updated: 2026-12-12
---

# AGY Dashboard — Project Roadmap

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

### ✅ v4.1 — Zero-Dep PTY + Loopback WebSocket Engine & Security Gate (Built on `main`)
- Pure Python stdlib PTY bridge (`pty_bridge.py`: Windows ConPTY via `ctypes` + POSIX `pty.openpty()`) and RFC 6455 loopback WebSocket handler (`ws_stdlib.py`).
- Strictly resolves only `agy`/`agy.exe`, enforces a closed argv allowlist (never `--dangerously-skip-permissions`), restricts workspaces to `~` or discovered/configured repos, caps at `3` concurrent sessions, requires 30s single-use `ws_ticket`, provides equal-length Stream-Safe scrubbing (`TerminalStreamer`), and supports `--no-terminal` (`77/77` tests passing).

### ✅ v4.2 — Split-Pane Drawer, 3-Column Cockpit, Co-Pilot Bar & `▶ Send to Terminal` (Built on `main`)
- Vendored MIT `xterm.js@5.5.0` + `xterm-addon-fit@0.10.0` (`web/vendor/`).
- Resizable Split-Pane Terminal Drawer (`` Ctrl+` ``), 1-click 3-Column Cockpit Mode, 3-tab single-row Launch Bar (Workspace, New/Continue/Resume UUID, Model, Mode, Effort), Quick-Slash chip bar, Non-Intrusive Co-Pilot bar (`aria-live="polite"` + per-rule mute), 1-click Blur Curtain (`blur(10px)`), and `maskBranchName()` for non-default branches (`82/82` tests passing).
- Wired **`▶ Send to Terminal`** / **`▶ Stage`** (never sends `\r`/`\n`) + **`▶ Resume in Terminal`** across Home, Coach, Skills, and MCP & Plugins, while keeping offline `--snapshot` isolated cleanly.

### ✅ v4.3 — Native `agy` CLI Live Control & Real-Time SSE Watcher (Built on `main`)
- **`agy_cli.py`**: Cached 1-click **Sync Live Quota** (`POST /api/quota/sync` → `agy usage --json`, 10m TTL, never blocking `/api/refresh`) overlaying live Gemini & Claude % remaining + reset timers, alongside validated `models`, `conversations list`, `mcp/plugin` toggles, and `conversations compact` wrappers.
- **`sse_watcher.py` & `GET /api/events`**: 1.0s debounced transcript & state watcher powering `✓ Live · SSE` auto-refresh in `web/js/main.js`.
- **`actions.py` & UI Controls**: Allowlisted `mcp.toggle`, `plugin.toggle` (`.bak` + 1-click Undo, zero secret/env/header/arg exposure), and `conversations.compact` (`--dry-run` / `--yes` / `--undo`), plus Orchestrator (`Neon`/`Carbon`) launch presets (`91/91` tests passing).

### 🚧 v4.0.0 — Final Release Polish, Visual/A11y Audit & Tag (Next)
- Full Playwright visual & accessibility sweep across all 6 tabs + Split-Pane Drawer + Cockpit Mode (Dark/Light, Stream-Safe ON), refreshed `docs/screenshots/*.png` (incl. `cockpit.png`), and annotated `v4.0.0` release tag.
