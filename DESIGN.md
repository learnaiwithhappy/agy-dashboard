---
okf_version: "0.2"
type: Design System
title: "Design System: AGY Dashboard v3 (Obsidian Focus — CVD-Safe)"
description: Semantic design system and CSS token source of truth synthesized from Stitch project 6512477605481222129 with WCAG 1.4.1 color-blind accessibility guardrails.
tags: [agy-dashboard, design-system, stitch, accessibility, cvd, v3]
status: approved
updated: 2026-12-11
---

# Design System: AGY Dashboard v3
**Project ID:** `6512477605481222129` · **Stitch Asset:** `assets/206efeab751548ab852602dbaa328235` (*Obsidian Focus — CVD-Safe*)

## 1. Visual Theme & Atmosphere

AGY Dashboard v3 pairs **Linear/Raycast-inspired task-first clarity** with a **calm, plain-English AI habit coach** voice. The workspace defaults to a low-glare obsidian-navy dark theme engineered for long coding sessions, while keeping every metric approachable for non-DevOps beginners:

- **Action-First Asymmetric Hierarchy:** Primary *"Do This Next"* coaching cards sit immediately at eye level on the left (`65%`), while passive fuel gauges and cheat sheets anchor a quiet right-hand HUD rail (`35%`).
- **Tonal Layering Over Heavy Shadows:** Depth comes from crisp `1px` low-contrast hairlines and subtle surface steps rather than muddy dark-mode drop shadows.
- **Color-Blind Safe by Construction (WCAG 1.4.1 & AA):** Interactive controls live exclusively on the **Blue/Indigo axis**, completely decoupled from status health. Every status indicator combines **luminance-separated Okabe-Ito-inspired hues**, **distinct geometric icons** (`✓` / `▲` / `◆`), and **positional `70%` & `85%` tick marks** on gauges so the entire dashboard remains unmistakable in Deuteranopia, Protanopia, Tritanopia, or pure grayscale.

---

## 2. Color Palette & Roles

### Dark Theme (Default `:root`)
- **Deep Obsidian Canvas (`#0D1117` / `--bg`):** Quiet base backdrop framing the application shell.
- **Elevated Focus Surface (`#161B22` / `--surface`):** Primary container fill for focus cards, gauge panels, and facet sidebars.
- **Popover & Hover Slate (`#1C2128` / `--surface-hover`):** Subtle step-up surface for row hovers, tooltips, glossary drawers, and modal dialogs.
- **Crisp Steel Hairline (`#293241` / `--border`):** `1px` structural outline separating cards from the obsidian canvas (`#30363D` on floating popovers).
- **Snow White Primary Ink (`#F0F6FC` / `--text`):** High-legibility primary headlines, figures, and card titles.
- **Muted Slate Secondary Ink (`#9CA3AF` / `--text-muted`):** *"So what?"* explanations, evidence lines, and helper captions (`>= 4.5:1` contrast on `#161B22`).
- **Electric Indigo Interactive Accent (`#6366F1` / `--accent`, hover `#818CF8`):** Reserved **strictly** for interactive buttons (`Copy Prompt`, `Calibrate Limits`), active tab underlines, focus rings, and links—never used to represent health status.

### Color-Blind-Safe Status Trio (Luminance + Hue + Shape Separated)
- **Healthy Cyan-Teal (`#2DD4BF` / `--ok`, tint `rgba(45, 212, 191, 0.14)`, border `rgba(45, 212, 191, 0.38)`):** Paired exclusively with the **`✓` checkmark** icon. Shifted toward cyan/blue so it never collides with amber or rose in red-green color vision deficiency.
- **High-Luminance Bright Gold (`#FACC15` / `--warn`, tint `rgba(250, 204, 21, 0.14)`, border `rgba(250, 204, 21, 0.38)`):** Paired exclusively with the **`▲` warning triangle** icon for approaching limits (`70–84%`), unused recommended skills, and soft friction nudges.
- **Warm Vermilion-Rose (`#FB7185` / `--crit`, tint `rgba(251, 113, 133, 0.16)`, border `rgba(251, 113, 133, 0.50)`):** Paired exclusively with the **`◆` diamond / `!` alert** icon (and diagonal stripe fill above `85%` on meters) for critical context saturation or repeated tool-loop failures.

### Light Theme Override (`[data-theme="light"]`)
- **Cool Paper Canvas (`#F8FAFC` / `--bg`)**, **Pure White Cards (`#FFFFFF` / `--surface`)**, **Soft Slate Hover (`#F1F5F9` / `--surface-hover`)**, **Mist Hairline (`#E2E8F0` / `--border`)**, **Deep Ink (`#0F172A` / `--text`)**, **Slate Caption (`#475569` / `--text-muted`)**, **Royal Indigo CTA (`#4F46E5` / `--accent`)**, and darkened AA-compliant status text (**Deep Teal `#0F766E` `✓`**, **Warm Ochre `#B45309` `▲`**, **Crimson Rose `#BE123C` `◆`**).

---

## 3. Typography Rules

- **Display & Section Headlines (`Plus Jakarta Sans`, system geometric fallback):** Friendly geometric character that softens technical telemetry.
  - `headline-lg`: `28px` / `36px` line-height, `600` weight, `-0.02em` tracking.
  - `headline-md`: `22px` / `28px` line-height, `600` weight, `-0.015em` tracking.
  - `headline-sm`: `18px` / `24px` line-height, `600` weight, `-0.01em` tracking.
- **Body, Labels & Controls (`Inter`, system UI fallback):** High x-height clarity at compact dashboard sizes.
  - `title-md`: `15px` / `22px`, `600` weight (card titles).
  - `body-md`: `14px` / `20px`, `400` weight (*"So what?"* subtitles and session stories).
  - `body-sm`: `13px` / `18px`, `400` weight (secondary metadata).
  - `label-md`: `12px` / `16px`, `500` weight, `+0.01em` tracking (tabs, pills, facet labels).
  - `label-sm`: `11px` / `14px`, `500` weight, `+0.02em` tracking (compact badges and axis ticks).
- **Monospace Commands & Numerals:** Inline slash commands (`/compact`, `ux-audit`) use system monospace (`JetBrains Mono, Consolas, monospace`) inside subtle inset pills; all credit counters, percentages, and facet counts enforce `font-variant-numeric: tabular-nums`.

---

## 4. Component Stylings

- **Buttons:** Moderately rounded corners (`8px` / `0.5rem`). Primary actions fill with Electric Indigo (`#6366F1`) and crisp white `#FFFFFF` labels (`600` weight). Secondary actions (`Preview Fix`, `Preview SKILL.md`) sit transparent on `#161B22` with a `1px solid #293241` stroke, brightening to `#1C2128` on hover. Visible keyboard focus uses a `2px` `#6366F1` outline with `2px` offset.
- **Focus Cards & Containers:** Generously structured `12px` (`0.75rem`) corners on `#161B22` with `1px solid #293241` outlines and `20px` (`1.25rem`) internal padding. Every metric card pairs its header with an `ⓘ` tooltip trigger and a one-line plain-English *"So what:"* caption.
- **Color-Blind-Safe Status Pills:** Full pill shape (`9999px`), `24px` height, `1px` tinted border, `12px` (`label-md`) text, **mandatory leading geometric glyph** (`✓`, `▲`, or `◆`) plus explicit human wording (`✓ Plenty of room`, `▲ Halfway used`, `◆ Critical 88%`). Plain circular colored dots without shape differentiation are disallowed.
- **Fuel & Whiteboard Meters:** `8px`-tall rounded tracks (`#262C36`) featuring **two permanent vertical threshold tick lines at `70%` (soft compact threshold) and `85%` (critical threshold)** with small numeric labels below. Fills use Cyan-Teal (`#2DD4BF`) below `70%`, Bright Gold (`#FACC15`) from `70–84%`, and Vermilion-Rose (`#FB7185`) with subtle diagonal striping at `>= 85%`.
- **Inputs, Search & Facet Checkboxes:** Recessed `#0D1117` input backgrounds with `1px solid #293241` strokes and `8px` corners; checkboxes use `16px` squares (`4px` radius) filling with Electric Indigo (`#6366F1`) when selected, paired with right-aligned tabular item counts.

---

## 5. Layout Principles

- **Max Frame & Grid:** Centered container up to `1360px`–`1440px` wide with `24px` (`1.5rem`) outer margins and `16px` (`1rem`) grid gutters.
- **Top Navigation Bar:** Persistent single-row header with brand mark left, core tabs (`Home · Usage · Coach · Skills`) plus conditional Pro tabs (`Repos · MCP & Plugins`) center-left with a `2px` Electric Indigo active underline, and global utility controls (`Refresh · Auto 30s`, `Stream-Safe`, `Glossary ?`, `Theme`, `Pro mode`) right.
- **Two-Column Asymmetric Split (Home & Coach):** `65%` primary action/story column on the left + `35%` sticky gauge/reference rail on the right (`>= 1024px`), stacking cleanly to a single column below `1024px`.
- **Faceted Library Split (Skills):** Fixed `260px` left facet rail (`Status`, `Source`, `Category`) paired with a responsive 3-column card grid (`2` columns at `1024px`, `1` column on mobile).

---

## 6. Embedded Terminal Drawer, Cockpit Mode & Co-Pilot Bar (v4 Addendum)

**v4 Reference Screens (Project `6512477605481222129`, Asset `assets/206efeab751548ab852602dbaa328235`):**
- **Split-Pane Terminal Drawer:** `screens/e54a4dbdf75c4443b23652f1f9802ce5` (`2560×2072`)
- **Full 3-Column Cockpit Mode:** `screens/1e07db99bd2d46f9b5010c46d4f4e19c` (`2560×2048`)

### Terminal & Cockpit Surface Tokens
- **Recessed PTY Canvas (`--term-bg`):** `#090D13` in Dark theme (`#0F172A` high-contrast dark terminal even in Light theme, with `#1E293B` frame border so ANSI colors remain legible across both themes).
- **Terminal Typography:** `13px` / `1.45` line-height `JetBrains Mono, Consolas, Menlo, monospace`, zero letter-spacing distortion so Unicode box-drawing borders (`┌─┐│└─┘`) remain column-aligned under equal-length Stream-Safe scrubbing.
- **Resize Divider:** `4px` hit target (`1px` visible `#293241` hairline, brightening to `#6366F1` Electric Indigo on hover/drag/keyboard focus) clamping Split-Pane Drawer width between `320px` and `65%` of viewport width.
- **Blur Curtain (`.is-blurred`):** `filter: blur(10px)` over the `xterm.js` viewport with an explicit high-contrast centered `"Terminal Blurred — Click Unblur"` pill when active.

### Layout Grid Specifications
- **Split-Pane Workspace:** Left dashboard pane (`flex: 1; min-width: 0;`) + `4px` draggable divider + Right docked AGY Terminal Drawer (`width: var(--terminal-drawer-w, 560px)`, `min-width: 320px`). Stacks cleanly on narrow viewports.
- **3-Column Cockpit Mode (`body[data-layout="cockpit"]`):** Full-viewport height (`calc(100vh - var(--header-h))`) 3-column CSS Grid:
  - **Left HUD Rail (`270px`):** `Sync Live Quota` trigger, Gemini 5h/7d & Claude Reserve meters (with `70%` & `85%` vertical ticks), Chat Whiteboard meter + **`▶ Stage /compact`**, and compact AI Habits Score (`4` labeled mini-pillars).
  - **Center Terminal Command Center (`minmax(460px, 1fr)`):** 3-tab Session Strip (`MAX_TERMINAL_SESSIONS = 3`) + `Blur Curtain` toggle → compact single-row Launch Bar (`Workspace`, `New/Continue/Resume`, `Model`, `Mode`, `Effort`, `Stop`) → Non-Intrusive Live Co-Pilot Bar (`aria-live="polite"`) → Quick-Slash Chip Bar (`/compact`, `/plan`, `/grill-me`, `/wrapup`, `/usage`) → Full-height `xterm.js` canvas → slim `28px` staging hint footer (`Staged prompts wait for your Enter · Ctrl+\` toggles drawer`).
  - **Right Coach & Swarm Rail (`310px`):** Top 2 Coach fix cards (`▶ Send to Terminal` + `Apply`), Active Swarm & Subagent Trace (`✓ Healthy` / `◆ stall`), Recommended Skills quick-stage rows (`▶ Stage`), and compact MCP Status strip.

### Visual & Accessibility Guardrails
1. **Preserve 2-Row Header (Zero Nav Collision):** Keep Row 1 for Brand + Utilities (`>_ Terminal`, `Cockpit`, `Refresh`, `Auto 30s`, `Stream-Safe`, `History`, `Glossary ?`, `Theme`, `Pro Mode`) and Row 2 (`<nav class="tab-bar-wrap">`) for tabs so utility buttons never collide with `MCP & Plugins`.
2. **WCAG AA Button Ink on Electric Indigo:** Every primary Electric Indigo CTA (`▶ Send to Terminal`, `▶ Stage /compact`, `↻ Sync Live Quota`, `Cockpit`) MUST use `#FFFFFF` (`--accent-fg`) text (`>= 4.5:1` contrast).
3. **Zero Bare Status Dots (WCAG 1.4.1):** Status pills and active session tabs use explicit geometric glyphs + labels (`✓ Live · SSE`, `✓`, `▲`, `◆`) and `70%`/`85%` vertical ticks on meters.
4. **Single-Row Launch Bar & Native `xterm.js` Staging:** Keep the Launch Bar compact on one row (compact `■` stop button below `520px`), and write staged prompts directly into AGY's `xterm.js` input buffer without appending `\r` or `\n`.
