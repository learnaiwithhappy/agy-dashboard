---
okf_version: "0.2"
type: Project Index
title: AGY Dashboard Documentation
description: Architecture, design system, and roadmap documentation for the zero-dependency local Antigravity (AGY) Dashboard (v3 shipped + v4 Embedded Terminal Cockpit on main).
tags: [antigravity, dashboard, telemetry, coach, skills, terminal, pty, sse, cvd, okf]
status: active
updated: 2026-12-12
---

# AGY Dashboard — Documentation Index

* [Project README](../README.md) — Quick start, v4 Embedded Terminal Cockpit & CLI live controls, v3 tab tour, Pro Mode, accessibility guarantees, and privacy rules.
* [Design System (`DESIGN.md`)](../DESIGN.md) — *Obsidian Focus (CVD-Safe)* tokens, dark/light palettes, typography, `70%`/`85%` tick meters, and Section 6 (*Embedded Terminal Drawer, Cockpit Mode & Co-Pilot Bar*).

## Architecture Overview
* **`pty_bridge.py`** *(v4.1)* — Zero-dependency cross-platform PTY manager (`ConPtySession` via Windows `ctypes` `CreatePseudoConsole` + POSIX `pty.openpty()`). Enforces the `agy`-only binary allowlist, closed launch flag allowlist (no shell spawning, never `--dangerously-skip-permissions`), workspace root allowlist, `MAX_TERMINAL_SESSIONS = 3` cap, 30s single-use `ws_ticket` redemption, scrollback replay, and column-preserving equal-length Stream-Safe output scrubbing (`TerminalStreamer`).
* **`ws_stdlib.py`** *(v4.1)* — Pure Python stdlib RFC 6455 loopback WebSocket codec (handshake verification, mandatory client frame masking, 64 KB frame / 256 KB message caps, ping/pong, fragmentation, and clean close frames).
* **`agy_cli.py`** *(v4.3)* — Validated wrapper around native `agy` CLI subcommands: `QuotaSyncCache` (`agy usage --json`, 10-minute TTL persisted to `~/.agy-dashboard/live_quota_sync.json`, never blocking `/api/refresh`), `overlay_live_quota()`, `list_agy_models()`, `list_idle_conversations()`, `run_mcp_toggle()`, `run_plugin_toggle()`, and `run_conversations_compact()`.
* **`sse_watcher.py`** *(v4.3)* — `TranscriptSseHub` polling active `transcript.jsonl` files and `~/.agy-dashboard/` state JSON/audit logs (1.0s debounce, 15s keepalive, clean shutdown) to push sanitized `event: update` notifications to loopback EventSource clients.
* **`actions.py`** — Typed allowlisted loopback write engine (`ActionEngine`): `coach.apply_rule`, `skill.{disable,enable,set_category,batch_toggle}`, `repos.set_roots`, local-only `git.commit` (with safe soft-reset undo when unpushed at `HEAD`), `quota.{set,calibrate}`, `mcp.toggle`, `plugin.toggle`, and `conversations.compact` (`--dry-run` / `--yes` / `--undo`), single-use 5-minute diff previews, SHA-256 tamper guards, timestamped `.bak` backups, `GhStatusCache`, and `~`-masked `actions.jsonl` Undo history.
* **`audio_briefing.py`** — Zero-dependency async Gemini Notebook (`nlm`) audio briefing pipeline (`AudioBriefingManager`) generating personalized underused-skills Markdown briefings and caching `.m4a` audio under `~/.agy-dashboard/audio/` behind allowlisted `/api/audio/*` endpoints (never triggers `nlm login` automatically).
* **`collectors.py`** — Zero-dependency Python 3 collectors reading local Antigravity CLI transcripts (`~/.gemini/antigravity-cli/brain/`, incl. full `conversation_id` for Resume in Terminal), active/disabled skill manifests (`SKILL.md` + prompt-budget `hidden_by_budget`), `~/.agy-dashboard/` overrides/live quota sync cache, sanitized MCP tool schemas & 7d/30d call telemetry + plugin enabled state (never secrets/env/headers/args), and multi-account `git` health.
* **`coach.py`** — Pure-function Smart Rules & Skills Coach: `build_coach_playbook()`, `compute_habits_score()` (0–100), `build_tool_habits()`, `build_tip_of_the_day()`, `enrich_session_story()`, and 3-signal `build_recommended_skills()`.
* **`agy_dashboard.py`** — Local loopback-only `ThreadingHTTPServer` (`127.0.0.1:8765`) serving `/`, `/api/refresh`, `/api/events` (SSE), `/api/quota/sync`, `/api/conversations/idle`, `/api/terminal/{status,session,ticket,close,ws}`, `/api/repos/{inspect,gh_status}`, `/api/audio/*`, path-traversal-safe `/static/*` assets (incl. vendored `xterm.js`), and 7/8-step security gating. Supports `--no-terminal` kill-switch and `--snapshot` single-file offline bundling (stripping tokens and live vendor scripts).
* **`web/`** — Modular zero-bundler front-end:
  * `web/index.html` — App shell, 2-row header (`>_ Terminal`, `Cockpit`, utilities + ARIA `tablist`), Split-Pane & 3-Column Cockpit workspace shell, modals, drawers, and Undo toast.
  * `web/vendor/` — Vendored MIT `@xterm/xterm@5.5.0` (`xterm.js`, `xterm.css`, `XTERM_LICENSE.txt`) and `@xterm/addon-fit@0.10.0` (`xterm-addon-fit.js`).
  * `web/css/{tokens,base,components}.css` — Semantic CSS custom properties for Dark/Light themes, Cockpit rails, Blur Curtain, Co-Pilot bar, and WCAG 1.4.1 color-blind-safe components.
  * `web/js/{state,util,ui,actions,terminal,home,usage,coach,skills,repos,mcp,main}.js` — Plain ES module renderers for **Home · Usage · Coach · Skills**, **Pro Mode** (**Repos · MCP & Plugins**), `tm*`-prefixed Embedded Terminal / Cockpit / Co-Pilot / `▶ Send to Terminal` staging, `maskBranchName()`, SSE EventSource auto-refresh, and local action flows.
* **`tests/`** — `unittest` suite (`test_actions.py`, `test_coach.py`, `test_coach_v32.py`, `test_collectors_ctx.py`, `test_skills_v33.py`, `test_repos_mcp_v34.py`, `test_static.py`, `test_v30_release.py`, `test_terminal_v41.py`, `test_terminal_ui_v42.py`, `test_live_control_v43.py`) covering `91` unit, PTY/WebSocket/SSE, snapshot, and HTTP security gate tests.

## Roadmap

* [Project Roadmap](roadmap.md) — Shipped `v3.0.0` milestones, built `v4.1`–`v4.3` Cockpit & Live Control milestones on `main`, and upcoming `v4.0.0` release polish.
