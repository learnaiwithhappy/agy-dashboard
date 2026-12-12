---
okf_version: "0.2"
type: Project Index
title: AGY Dashboard Documentation
description: Architecture, design system, and roadmap documentation for the zero-dependency local Antigravity (AGY) Dashboard v3.
tags: [antigravity, dashboard, telemetry, coach, skills, cvd, okf]
status: active
updated: 2026-12-11
---

# AGY Dashboard v3 — Documentation Index

* [Project README](../README.md) — Quick start, v3 tab tour, Pro Mode, accessibility guarantees, and privacy rules.
* [Design System (`DESIGN.md`)](../DESIGN.md) — *Obsidian Focus (CVD-Safe)* tokens, dark/light palettes, typography, `70%`/`85%` tick meters, and layout grids.

## Architecture Overview
* **`actions.py`** — Typed allowlisted loopback write engine (`ActionEngine`): `coach.apply_rule`, `skill.{disable,enable,set_category,batch_toggle}`, `repos.set_roots`, local-only `git.commit` (with safe soft-reset undo when unpushed at `HEAD`), `quota.{set,calibrate}`, single-use 5-minute diff previews, SHA-256 tamper guards, timestamped `.bak` backups, `GhStatusCache` (opt-in 5-min PR/CI cache), and `~`-masked `actions.jsonl` Undo history.
* **`audio_briefing.py`** — Zero-dependency async Gemini Notebook (`nlm`) audio briefing pipeline (`AudioBriefingManager`) generating personalized underused-skills Markdown briefings and caching `.m4a` audio under `~/.agy-dashboard/audio/` behind allowlisted `/api/audio/*` endpoints (never triggers `nlm login` automatically).
* **`collectors.py`** — Zero-dependency Python 3 collectors reading local Antigravity CLI transcripts (`~/.gemini/antigravity-cli/brain/`), active/disabled skill manifests (`SKILL.md` + prompt-budget `hidden_by_budget`), `~/.agy-dashboard/skill_categories.json`, `~/.agy-dashboard/repos_config.json`, layered quota calibration, sanitized MCP tool schemas & 7d/30d call telemetry (never secrets/env/headers/args), and multi-account `git` health + conventional commit quality.
* **`coach.py`** — Pure-function Smart Rules & Skills Coach: `build_coach_playbook()`, `compute_habits_score()` (0–100), `build_tool_habits()`, `build_tip_of_the_day()`, `enrich_session_story()`, and 3-signal `build_recommended_skills()`.
* **`agy_dashboard.py`** — Local loopback-only `ThreadingHTTPServer` (`127.0.0.1:8765`) serving `/`, `/api/refresh`, `/api/repos/inspect`, `/api/repos/gh_status`, `/api/audio/*`, path-traversal-safe `/static/*` assets (`Content-Security-Policy` self-only + `media-src 'self'`, `X-Content-Type-Options: nosniff`), and 7-step write gating. Supports `--snapshot` single-file offline bundling with token stripping.
* **`web/`** — Modular zero-bundler front-end:
  * `web/index.html` — App shell, ARIA `tablist`, skill preview/manage modal, diff preview modal, Calibrate modal, Commit modal, Scan Folders modal, History drawer, Undo toast, and Plain-English AI Glossary drawer (with Welcome Guide replay).
  * `web/css/{tokens,base,components}.css` — Semantic CSS custom properties for Dark/Light themes and WCAG 1.4.1 color-blind-safe components.
  * `web/js/{state,util,ui,actions,home,usage,coach,skills,repos,mcp,main}.js` — Plain ES module renderers for **Home · Usage · Coach · Skills**, **Pro Mode** (**Repos · MCP & Plugins**), and local action flows.
* **`tests/`** — `unittest` suite (`test_actions.py`, `test_coach.py`, `test_coach_v32.py`, `test_collectors_ctx.py`, `test_skills_v33.py`, `test_repos_mcp_v34.py`, `test_static.py`, `test_v30_release.py`) covering 54 unit & HTTP security tests.

## Roadmap

* [v3 Roadmap](roadmap.md) — Shipped `v3.0.0` milestones (`Phase 1`, `v3.1`–`v3.4`, onboarding) and `v4+` horizon.
