# AGY Dashboard

A lightweight, **zero-dependency** local web dashboard for **Antigravity CLI (AGY)**. Monitor your rolling quota, inspect real token usage (fresh input vs. prompt cache hits vs. output), get per-session model efficiency recommendations, explore all installed skills, and check workspace Git health — all from `http://127.0.0.1:8765/`.

Built with Python 3 standard library only (`http.server`, `json`, `pathlib`). Nothing leaves your machine.

---

## What It Shows

1. **Overview & Usage**
   * **Rolling 5-Hour, 24-Hour & 7-Day Quota Gauges** computed directly from local Antigravity transcripts.
   * **Active Context & `/compact` Meter** showing your latest turn's total context size (`fresh + cache_read` tokens) with green/amber/red `/compact` guidance.
   * **7-Day Daily Spend Chart** & **Model Split** (Argon/Neon, Carbon, Hydrogen, Claude/GPT) with estimated credit savings.
   * **Top Tools & Loop Detector** showing your most-called tools and flagging sessions with 6+ consecutive calls to the same tool.
2. **Recent Tasks & Efficiency Coach**
   * Last **15 sessions** auto-parsed from `~/.gemini/antigravity-cli/brain/*/transcript*.jsonl`.
   * Real token breakdown bar per session (**Fresh Input**, **Cache Read + Cache Hit %**, **Output**).
   * **Model Efficiency Coach** suggesting when a lighter model (`Carbon 0.25x`, `Hydrogen 0.08x`) or a separate quota pool (`Claude`) would save credits.
3. **Skills Explorer & Skill Analytics**
   * Searchable, filterable browser across all installed skills (`Personal`, `Plugins`, `Curated CLI`, and `Community Pack`).
   * **Skill Usage Analytics** tracking which skills were actually loaded in your recent sessions (`Used X×`) vs. unused skills.
   * 1-click copy `/skill-name` triggers, bookmarks, `SKILL.md` preview modal, and a collapsible **Core 10 Slash Commands** cheat sheet.
4. **MCP, Plugins & Git Health**
   * **Workspace Git & Sync Health** scanning local repositories (`~/knowledge`, `~/source/repos`, `~/repos`, `~/projects`) for uncommitted or unpushed changes.
   * **Sanitized MCP & Plugins Inventory** (reads server names, enabled state, and transport type only — **never reads API keys, tokens, headers, or env secrets**).
5. **Stream-Safe Mode & Live Auto-Refresh**
   * **1-Click `🎥 Stream-Safe` Toggle** masks local home paths (`~`), redacts raw session prompts, and anonymizes repo names when recording videos or screen-sharing.
   * **Auto-Refresh (30s)** toggle + manual **Refresh** button + dark/light mode.

---

## Quick Start

### Windows
Double-click `launch.bat`, or run:
```powershell
git clone https://github.com/learnaiwithhappy/agy-dashboard.git
cd agy-dashboard
py agy_dashboard.py --serve --open
```

### macOS / Linux
```bash
git clone https://github.com/learnaiwithhappy/agy-dashboard.git
cd agy-dashboard
./launch.sh
```

Then open **http://127.0.0.1:8765/** in your browser.

---

## Privacy & Security
* **100% Local:** Binds strictly to `127.0.0.1` (loopback only). Zero telemetry, zero external network requests.
* **Zero Secrets Read:** Never opens `.mcp_secrets.json` and strips all `env`, `headers`, and `args` values when reading `mcp_config.json`.
* **Stream-Safe Mode:** Toggle `🎥 Stream-Safe: ON` in the top bar before recording or presenting.

---

## Documentation
* [Docs Index](./docs/index.md)

## License
MIT — see [LICENSE](./LICENSE).
