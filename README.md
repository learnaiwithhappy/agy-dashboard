# AGY Dashboard (v3 + v4 Cockpit on `main`)

A lightweight, **zero-dependency** local web dashboard, embedded AGY terminal cockpit, and AI habit coach for **Antigravity CLI (AGY)**. Monitor rolling Gemini & Claude quota pools, keep your active chat whiteboard lean with `/compact` tracking, turn repeat friction into permanent rules or skills, stage prompts directly into a sandboxed `agy` terminal, and manage MCP servers, plugins, and idle conversation disk usage — all locally at `http://127.0.0.1:8765/`.

Built with Python 3 standard library (`http.server`, `ctypes` ConPTY / `pty`, RFC 6455 WebSocket, SSE, `json`, `pathlib`) + plain HTML, CSS tokens, native ES modules, and vendored MIT `xterm.js`. Nothing leaves your machine.

---

## Screenshots (Stream-Safe Mode)

| Home (Welcome Guide + Focus Cards + Live `/compact` Meter) | Usage (Rolling Pools + Tool Habits) |
|---|---|
| ![Home tab](./docs/screenshots/home.png) | ![Usage tab](./docs/screenshots/usage.png) |

| Coach Playbook & AI Habits Score | Skills Manager & Audio Briefing |
|---|---|
| ![Coach tab](./docs/screenshots/coach.png) | ![Skills tab](./docs/screenshots/skills.png) |

| Pro: Multi-Account Repos & Local Commit | Pro: Sanitized MCP Tool Drawer & Plugins |
|---|---|
| ![Repos tab](./docs/screenshots/repos.png) | ![MCP and Plugins tab](./docs/screenshots/mcp.png) |

---

## v4 Embedded Terminal Cockpit & Live CLI Controls (on `main`)

The latest commits on `main` (`v4.1`–`v4.3`, building toward `v4.0.0`) close the loop from telemetry insights to live Antigravity execution with zero `pip` or `npm` install steps:

* **Resizable Split-Pane Terminal Drawer & 3-Column Cockpit Mode:** Press `` Ctrl+` `` or click **`>_ Terminal`** from any tab to dock a resizable live terminal drawer, or click **`Cockpit`** to switch into a 3-column IDE layout (*Fuel & Whiteboard HUD* left · *Live AGY Terminal* center · *Coach, Swarm & Skills quick-stage* right).
* **Multi-Session Launch Bar & Vendored `xterm.js`:** Run up to `3` concurrent tabbed sessions (`MAX_TERMINAL_SESSIONS = 3`) over a pure Python 3 stdlib PTY (`pty_bridge.py`: Windows ConPTY / POSIX `pty`) and RFC 6455 loopback WebSocket (`ws_stdlib.py`) with vendored MIT `xterm.js` (`5.5.0`) + `xterm-addon-fit` (`0.10.0`). Configure Workspace (`~` or discovered Git repos), Session Mode (`New`, `Continue Latest -c`, or `Resume UUID` wired to Coach Session Story cards), Model preset (incl. `Orchestrator (Neon)` & `Orchestrator (Carbon)`), Execution Mode, and Reasoning Effort.
* **Safe Prompt Staging (`▶ Send to Terminal`) & Quick-Slash Bar:** Click **`▶ Send to Terminal`** or **`▶ Stage`** on Coach cards, Guided Tips, Skills, MCP tools, Whiteboard `/compact`, or the Quick-Slash bar (`/compact`, `/plan`, `/grill-me`, `/wrapup`, `/usage`) to write text into AGY's input buffer **without** sending `\r`/`\n`, so you review before pressing `Enter`.
* **Non-Intrusive Co-Pilot Bar (`aria-live="polite"`):** Surfaces actionable nudges right above the terminal canvas when Whiteboard crosses `70%`/`85%`, 5h fuel crosses `70%` (honoring `<50%` Claude weekly reserve), or a tool loop occurs — with 1-click mute per rule.
* **Stream-Safe Terminal & Branch Masking:** Equal-length live PTY scrubbing masks OS usernames (`benso` → `user_`) and email addresses without misaligning ANSI TUI box-drawing borders, paired with a 1-click **Blur Curtain** (`blur(10px)`) and custom git branch masking (`feature/branch-N`).
* **Native `agy` CLI Live Controls & Real-Time SSE HUD (`✓ Live · SSE`):**
  * **1-Click Live Quota Sync (`POST /api/quota/sync`):** Runs `agy usage --json` via a 10-minute cached `QuotaSyncCache` on explicit click (never blocking `/api/refresh`) to overlay live Gemini & Claude % remaining and reset countdowns across Home, Usage, and Cockpit, keeping manual `Calibrate` as the offline fallback.
  * **MCP & Plugin Enable/Disable Toggles (`mcp.toggle`, `plugin.toggle`):** Allowlisted diff preview + byte-exact `.bak` backup + 1-click Undo on **Pro → MCP & Plugins** (never reads `.mcp_secrets.json` or MCP `env`/`headers`/`args`).
  * **Idle Conversation Disk Compactor (`conversations.compact`):** Scans idle saved chats (`GET /api/conversations/idle`), previews `agy conversations compact --dry-run`, applies `--yes`, and restores with 1-click `--undo`.
  * **Real-Time SSE Watcher (`GET /api/events`):** `sse_watcher.py` polls active transcripts and `~/.agy-dashboard/` every `1.0s` (debounced) to auto-refresh HUD meters right after each turn finishes.

---

## v3 Tab Tour (Beginner-First + Pro Mode)

Every widget answers three plain-English questions: *What does this mean for me? · Is it good or bad? · What do I do next?*

1. **Home (Focus Cards Layout + First-Run Welcome Guide)**
   * **Dismissible 3-Step Quick Start** guiding new users through *(1) Calibrate quota · (2) Meet Whiteboard & `/compact` · (3) Try #1 Coach fix* (replay anytime from **Glossary ?**).
   * **1-Line Plain-English Status Banner** summarizing fuel health, whiteboard headroom, and open habit upgrades.
   * **Do This Next (Top 3 Coaching Cards)** surfacing highest-leverage rules, underused skills, or efficiency tweaks from your last 14 days of transcripts.
   * **5-Hour Burst, 7-Day Dual-Pool & Chat Whiteboard Meters** with permanent `70%` and `85%` threshold ticks and live `/compact` `CHECKPOINT` tracking (`Compacted · Measuring` → `Last /compact saved N%`).
   * **Recent Sessions at a Glance** showing model tier fit and matching skills to try.
2. **Usage**
   * **Rolling 5-Hour, 24-Hour & 7-Day Quota Gauges + Claude / GPT Separate Pool** with `ⓘ` plain-English tooltips and an interactive **Calibrate** modal matching Antigravity's `/usage` readout.
   * **7-Day Daily Credit Spend Chart** & **Model Split / Dual-Pool Balance** (`Gemini 4 Neon / Argon 1.00x`, `Carbon 0.25x`, `Hydrogen 0.08x`, `Orchestrator`, and separate `Claude / GPT` pool).
   * **7-Day Token Mix & Cache Hit %** (`Fresh Input` vs. `Cache Read` vs. `Output`).
   * **Actionable Tool Habits & Loop Detector** turning 7-day tool calls into error rates, error signatures, repeated/wasted-call detection, Read/Write/Exec/MCP/Agent token mix, 7-day volume timeline, and better-tool swap tips.
3. **Coach**
   * **AI Habits Score (0–100)** across 4 × 25-pt pillars (*Efficiency, Context Hygiene, Model Fit, Skill Reach*) with Week-over-Week delta and Top 3 highest-point-gain actions.
   * **Guided Tip of the Day** targeting untried slash commands and installed skills with *Try It Now*, Complete, Skip, and Mute controls.
   * **Coach Playbook** scanning local transcripts (zero AI calls, zero token cost) for repeated corrections, shell error signatures, underused skills, unused MCP servers, prompt-budget saturation, starter `SKILL.md` ideas, and un-compacted context bloat — with 1-click **Apply to GEMINI.md** diff preview, `.bak` backups, and **Undo**.
   * **Session Stories + Search + JSON Export** splitting sessions into *Needs attention* (3-line plain-English story + expandable *Try* chips) vs. collapsible *Went well ✓* (Try chips hidden), plus **Read-Only Swarm & Subagent Traces**, **Logged Milestone Credit History**, and the sticky **Slash Command Cheat Sheet** right rail.
4. **Skills**
   * **Recommended for You Row**: Smart 3-signal match (recent 14d chat themes + discovered repo stack + Coach friction) over unused active skills, prioritizing Personal & Plugin tools first.
   * **Prompt-Budget Meter, 1-Click Trim & Category Packs**: Tracks active skills against Antigravity's ~250 prompt-budget ceiling, offers a 1-click **Trim Unused Community Skills** (protecting Personal, Plugin, Curated CLI, Used, and `★ Bookmarked` skills with 1-click Undo), and expandable **Auto Category Packs**.
   * **Per-Skill Toggles & Inline Category Override**: Enable/disable Personal & Community Pack skills via `skills-disabled/` and customize categories (`~/.agy-dashboard/skill_categories.json`) inside the preview modal.
   * **Opt-In Async Gemini Notebook (`nlm`) Audio Briefing**: Generates a ~3-min tactical audio briefing (or downloadable Markdown report) cached locally in `~/.agy-dashboard/audio/` for inline `<audio controls>` playback, with manual `nlm_login.bat` setup guidance if unauthenticated.
   * **260px Left Facet Sidebar with Live Counts** across **Status** (`My Stack`, `Used`, `Unused`, `Hidden by Budget`, `Disabled`, `Bookmarked`), **Source** (`Personal`, `Plugin`, `Curated CLI`, `Community Pack`), and **Category**.
5. **Pro Mode Toggle (`Repos` & `MCP & Plugins`)**
   * Toggle **Pro Mode: ON** in the top bar (persisted in `localStorage`, off by default for beginners) to unlock:
     * **Repos**: Multi-account Git hub (`All` / per-account pills, `~/.gitconfig` `includeIf` author identity verification, conventional commit quality badges, **Manage Scan Folders**, opt-in 5-min cached **Check GitHub PRs & CI** via `gh`, **Recent Commits & Hygiene Feed**, and **Local Commit to Repo** with expandable per-file diffs + safe `git reset --soft HEAD~1` Undo).
     * **MCP & Plugins**: Sanitized MCP server inventory with 7d/30d transcript call counts, expandable per-server **Tool Drawer** (`~/.gemini/antigravity-cli/mcp/<server>/*.json`), 1-click **Copy Starter Prompt**, and installed plugin skill bundles (secrets, env vars, headers, and args are never read).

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

To export a standalone single-file offline HTML bundle (with all CSS and JS inlined, tokens stripped, and live terminal controls cleanly hidden behind `▲ Offline Snapshot`):
```bash
python3 agy_dashboard.py --snapshot
```

To launch the live dashboard with the embedded terminal disabled (`403 terminal_disabled` on `/api/terminal/*`):
```bash
python3 agy_dashboard.py --serve --no-terminal
```

---

## Privacy & Security
* **100% Local & CSP-Hardened:** Binds strictly to `127.0.0.1` with `Content-Security-Policy: default-src 'self'; ... connect-src 'self' ws://127.0.0.1:* ws://localhost:*`, `X-Content-Type-Options: nosniff`, `Host` + `Origin` + `Sec-Fetch-Site` + per-launch `X-AGY-Token` request gating on all local write, CLI sync, and media actions, plus path-traversal-safe `/static/*` extension allowlisting (`.css`, `.js`, `.svg`).
* **AGY-Only Terminal Sandbox & Single-Use Tickets:** Spawns **zero** PTY processes at startup (idle until clicked), resolves **only** the `agy`/`agy.exe` binary (never `powershell.exe`, `cmd.exe`, or `bash`, and never permits `--dangerously-skip-permissions`), restricts workspaces to `~` or discovered/configured repo roots, requires a 30-second single-use `ws_ticket` to upgrade WebSockets, and can be completely disabled with `--no-terminal`.
* **Zero Secrets Read:** Never opens `.mcp_secrets.json` and ignores all `env`, `headers`, and `args` values when reading `mcp_config.json` or previewing `mcp.toggle` diffs.
* **Safe Local Writes with Backups & Undo (v3.1–v4.3):** Offline `--snapshot` builds strip the action token completely (`Live mode only`). In `--serve` mode, allowlisted edits (`coach.apply_rule`, `quota.set`, `quota.calibrate`, `skill.disable`/`enable`/`set_category`/`batch_toggle`, `repos.set_roots`, local-only `git.commit`, `mcp.toggle`, `plugin.toggle`, and `conversations.compact`) require a single-use diff preview, save timestamped `.bak` backups in `~/.agy-dashboard/backups/` (or use `--undo` / unpushed `git reset --soft HEAD~1`), and support 1-click Undo via the header **History** drawer.
* **Stream-Safe Mode:** Toggle `Stream-Safe: ON` in the top header before recording or screen-sharing to mask local paths, prompt titles, correction quotes, account names, commit subjects, non-default git branch names, and equal-length live terminal output (plus a 1-click **Blur Curtain** over the terminal canvas).

---

## Documentation
* [Docs Index](./docs/index.md)
* [Design System (`DESIGN.md`)](./DESIGN.md)
* [Roadmap (`docs/roadmap.md`)](./docs/roadmap.md)

## License
MIT — see [LICENSE](./LICENSE).
