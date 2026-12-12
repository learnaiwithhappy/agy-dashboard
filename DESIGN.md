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
