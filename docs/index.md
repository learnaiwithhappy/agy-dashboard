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
* **`collectors.py`** — Zero-dependency Python 3 collectors reading local Antigravity CLI transcripts (`~/.gemini/antigravity-cli/brain/`), skill manifests (`SKILL.md`), optional `~/.agy-dashboard/skill_categories.json` category overrides, sanitized MCP/plugin metadata, and local `git status` health. Tracks `/compact` (`CHECKPOINT`) events and selects `active_ctx` from the latest human-prompt conversation (`<USER_REQUEST>`) rather than raw file `mtime`.
* **`coach.py`** — Pure-function Smart Rules & Skills Coach. `build_coach_playbook()` turns 14-day session signals, installed skills, and a read-only `GEMINI.md` overlap check into `rule` / `underused_skill` / `new_skill` / `efficiency` action cards.
* **`agy_dashboard.py`** — Local loopback-only `ThreadingHTTPServer` (`127.0.0.1:8765`) serving `/`, `/api/refresh`, and path-traversal-safe `/static/*` assets with `Content-Security-Policy` (`self` only) and `X-Content-Type-Options: nosniff`. Also supports `--snapshot` single-file offline bundling.
* **`web/`** — Modular zero-bundler front-end:
  * `web/index.html` — App shell, ARIA `tablist`, skill preview modal, and Plain-English AI Glossary drawer.
  * `web/css/{tokens,base,components}.css` — Semantic CSS custom properties for Dark/Light themes and WCAG 1.4.1 color-blind-safe components.
  * `web/js/{state,util,ui,home,usage,coach,skills,repos,mcp,main}.js` — Plain ES module renderers for **Home · Usage · Coach · Skills** plus **Pro Mode** (**Repos · MCP & Plugins**).
* **`tests/`** — `unittest` suite (`test_coach.py`, `test_collectors_ctx.py`, `test_static.py`).

## Roadmap

* [v3 Roadmap](roadmap.md) — Shipped Phase 1 milestones and upcoming `v3.1`–`v3.4` phases.
