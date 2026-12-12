# AGY Dashboard v3

A lightweight, **zero-dependency** local web dashboard and AI habit coach for **Antigravity CLI (AGY)**. Monitor rolling Gemini & Claude quota pools, keep your active chat whiteboard lean with `/compact` tracking, turn repeat friction into permanent rules or skills, and explore your entire installed skill library — all locally at `http://127.0.0.1:8765/`.

Built with Python 3 standard library (`http.server`, `json`, `pathlib`) + plain HTML, CSS tokens, and native ES modules. Nothing leaves your machine.

---

## Screenshots (Stream-Safe Mode)

| Home (Focus Cards + Live `/compact` Meter) | Usage (Rolling Pools + Token Mix) |
|---|---|
| ![Home tab](./docs/screenshots/home.png) | ![Usage tab](./docs/screenshots/usage.png) |

| Coach Playbook & Slash Cheat Sheet | Skills Faceted Library |
|---|---|
| ![Coach tab](./docs/screenshots/coach.png) | ![Skills tab](./docs/screenshots/skills.png) |

---

## v3 Tab Tour (Beginner-First + Pro Mode)

Every widget answers three plain-English questions: *What does this mean for me? · Is it good or bad? · What do I do next?*

1. **Home (Focus Cards Layout)**
   * **1-Line Plain-English Status Banner** summarizing fuel health, whiteboard headroom, and open habit upgrades.
   * **Do This Next (Top 3 Coaching Cards)** surfacing highest-leverage rules, underused skills, or efficiency tweaks from your last 14 days of transcripts.
   * **5-Hour Burst, 7-Day Dual-Pool & Chat Whiteboard Meters** with permanent `70%` and `85%` threshold ticks and live `/compact` `CHECKPOINT` tracking (`Compacted · Measuring` → `Last /compact saved N%`).
   * **Recent Sessions at a Glance** showing model tier fit and matching skills to try.
2. **Usage**
   * **Rolling 5-Hour, 24-Hour & 7-Day Quota Gauges + Claude / GPT Separate Pool** with `ⓘ` plain-English tooltips and an interactive **Calibrate** modal matching Antigravity's `/usage` readout.
   * **7-Day Daily Credit Spend Chart** & **Model Split / Dual-Pool Balance** (`Argon 1.00x`, `Carbon 0.25x`, `Hydrogen 0.08x`, and separate `Claude / GPT` pool).
   * **7-Day Token Mix & Cache Hit %** (`Fresh Input` vs. `Cache Read` vs. `Output`).
   * **Actionable Tool Habits & Loop Detector** turning 7-day tool calls into error rates, error signatures, repeated/wasted-call detection, Read/Write/Exec/MCP/Agent token mix, 7-day volume timeline, and better-tool swap tips.
3. **Coach**
   * **AI Habits Score (0–100)** across 4 × 25-pt pillars (*Efficiency, Context Hygiene, Model Fit, Skill Reach*) with Week-over-Week delta and Top 3 highest-point-gain actions.
   * **Guided Tip of the Day** targeting untried slash commands and installed skills with *Try It Now*, Complete, Skip, and Mute controls.
   * **Coach Playbook** scanning local transcripts (zero AI calls, zero token cost) for repeated corrections, shell error signatures, underused skills, starter `SKILL.md` ideas, and un-compacted context bloat — with 1-click **Apply to GEMINI.md** diff preview, `.bak` backups, and **Undo**.
   * **Session Stories + Search + JSON Export** splitting sessions into *Needs attention* (3-line plain-English story + expandable *Try* chips) vs. collapsible *Went well ✓* (Try chips hidden), plus **Read-Only Swarm & Subagent Traces**, **Logged Milestone Credit History**, and the sticky **Slash Command Cheat Sheet** right rail.
4. **Skills**
   * **260px Left Facet Sidebar with Live Counts** across **Status** (`My Stack`, `Used`, `Unused`, `Bookmarked`), **Source** (`Personal`, `Plugin`, `Curated CLI`, `Community Pack`), and **Category** (with optional `~/.agy-dashboard/skill_categories.json` overrides).
   * Responsive 3-column skill card grid with 1-click prompt copy, bookmarks, and a full `SKILL.md` preview modal.
5. **Pro Mode Toggle (`Repos` & `MCP & Plugins`)**
   * Toggle **Pro Mode: ON** in the top bar (persisted in `localStorage`, off by default for beginners) to unlock:
     * **Repos**: Multi-repo Git branch, uncommitted dirty count, and ahead/behind sync health across `~/knowledge` and `~/source/repos`.
     * **MCP & Plugins**: Sanitized MCP server transport inventory and installed plugin skill bundles (secrets, env vars, headers, and args are never read).

---

## Color-Blind Safe & Keyboard Accessible (`DESIGN.md`)

* **WCAG 1.4.1 Color-Vision-Deficiency (CVD) Guardrails**: Electric Indigo (`#6366F1`) is reserved strictly for interactive buttons, links, and active tab underlines. Health statuses combine luminance-separated hues, distinct geometric icons (`✓` Cyan-Teal `#2DD4BF`, `▲` Bright Gold `#FACC15`, `◆` Vermilion-Rose `#FB7185`), explicit wording, and `70%` / `85%` positional gauge ticks (with diagonal striping above `85%`).
* **Full Keyboard Navigation**: Arrow-key `tablist` navigation, `Escape`-closable **Plain-English AI Glossary** drawer and skill modal, `/` shortcut to search skills, and `prefers-reduced-motion` support in both Dark (*Obsidian Focus*) and Light (*Cool Paper*) themes.

---

## Quick Start

### Windows
Double-click `launch.bat`, or run with your real Python 3 interpreter:
```powershell
git clone https://github.com/learnaiwithhappy/agy-dashboard.git
cd agy-dashboard
& "$env:LOCALAPPDATA\Python\bin\python.exe" agy_dashboard.py --serve --open
```

### macOS / Linux
```bash
git clone https://github.com/learnaiwithhappy/agy-dashboard.git
cd agy-dashboard
./launch.sh
```

Then open **http://127.0.0.1:8765/** in your browser.

To export a standalone single-file offline HTML bundle (with all CSS and JS inlined):
```bash
python3 agy_dashboard.py --snapshot
```

---

## Privacy & Security
* **100% Local & CSP-Hardened:** Binds strictly to `127.0.0.1` with `Content-Security-Policy: default-src 'self'`, `X-Content-Type-Options: nosniff`, `Host` + `Origin` + per-launch `X-AGY-Token` request gating on all local write actions, and path-traversal-safe `/static/*` extension allowlisting (`.css`, `.js`, `.svg`).
* **Zero Secrets Read:** Never opens `.mcp_secrets.json` and ignores all `env`, `headers`, and `args` values when reading `mcp_config.json`.
* **Safe Local Writes with Backups & Undo (v3.1):** Offline `--snapshot` builds strip the action token completely (`Live mode only`). In `--serve` mode, allowlisted edits (`coach.apply_rule`, `quota.set`, `quota.calibrate`) require a single-use diff preview, save timestamped `.bak` backups in `~/.agy-dashboard/backups/`, and support 1-click Undo via the header **History** drawer.
* **Stream-Safe Mode:** Toggle `Stream-Safe: ON` in the top header before recording or screen-sharing to mask local paths, prompt titles, correction quotes, and repository names.

---

## Documentation
* [Docs Index](./docs/index.md)
* [Design System (`DESIGN.md`)](./DESIGN.md)
* [v3 Roadmap](./docs/roadmap.md)

## License
MIT — see [LICENSE](./LICENSE).
