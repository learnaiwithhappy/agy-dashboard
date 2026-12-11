---
okf_version: "0.2"
type: Project Index
title: AGY Dashboard Documentation
description: Architecture and usage documentation for the standalone local Antigravity (AGY) Dashboard.
tags: [antigravity, dashboard, telemetry, skills, okf]
status: active
---

# AGY Dashboard — Documentation Index

* [Project README](../README.md) — Quick start, feature overview, and privacy guarantees.

## Architecture Overview
* **`collectors.py`** — Zero-dependency Python 3 collectors reading local Antigravity CLI transcripts (`~/.gemini/antigravity-cli/brain/`), skill manifests (`SKILL.md`), sanitized MCP/plugin metadata, and local `git status` health.
* **`agy_dashboard.py`** — Local loopback-only `ThreadingHTTPServer` (`127.0.0.1:8765`) exposing `/` (HTML UI) and `/api/refresh` (live JSON payload), plus `--snapshot` mode for offline HTML export.
* **`template.html`** — Self-contained dark/light UI with 4 views, 30-second auto-refresh, localStorage bookmarks, and a 1-click **Stream-Safe Mode** toggle for recording.
