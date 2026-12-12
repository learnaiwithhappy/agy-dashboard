// AGY Dashboard v3 — Formatting, Stream-Safe Masking, CVD Status & Clipboard Helpers

import { state } from "./state.js";

export function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export function fmtNum(n) {
  return Number(n || 0).toLocaleString();
}

export function fmtK(n) {
  const num = Number(n || 0);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}K`;
  return String(num);
}

export function fmtAge(session) {
  if (session.active) return "Active now";
  const mins = Number(session.age_mins || 0);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 48) return `${hrs}h ago`;
  return `${Math.round(hrs / 24)}d ago`;
}

export function maskSessionTitle(session, index) {
  if (!state.streamSafe) return session.title || `Session ${session.id}`;
  return `Session #${index + 1} (${session.primary_model} · ${session.turns} turns)`;
}

export function maskRepoName(repo, index) {
  if (!state.streamSafe) return repo.name;
  return `workspace-repo-${index + 1}`;
}

export function maskRepoPath(repo, index) {
  if (!state.streamSafe) return repo.path_masked || repo.path;
  return `~/repos/workspace-repo-${index + 1}`;
}

export function maskBranchName(branch, index = 0) {
  const b = branch || "";
  if (!state.streamSafe) return b;
  if (!b || b === "main" || b === "master" || b === "HEAD") return b;
  return `feature/branch-${index + 1}`;
}

export function maskPath(fullPath, maskedPath) {
  if (state.streamSafe) {
    return (maskedPath || fullPath || "").replace(/~\/[^/]+\/[^/]+/, "~/workspace/project");
  }
  return maskedPath || fullPath || "";
}

/**
 * CVD-Safe Status Chip (WCAG 1.4.1: Shape + Luminance + Hue + Human Wording)
 * status: "healthy" | "ok" | "warn" | "critical" | "crit"
 */
export function renderStatusPill(status, label) {
  let cls = "status-ok";
  let glyph = "✓";
  if (status === "critical" || status === "crit" || status === "high") {
    cls = "status-crit";
    glyph = "◆";
  } else if (status === "warn" || status === "med") {
    cls = "status-warn";
    glyph = "▲";
  }
  return `<span class="status-pill ${cls}"><span class="status-glyph" aria-hidden="true">${glyph}</span><span>${esc(label)}</span></span>`;
}

/**
 * Fuel & Whiteboard Meter with permanent 70% and 85% vertical threshold tick marks
 */
export function renderTickMeter(pct, status) {
  const clamped = Math.min(100, Math.max(0, Number(pct || 0)));
  const fillWidth = clamped > 0 ? Math.max(2, clamped) : 0;
  let fillCls = "is-ok";
  if (status === "critical" || status === "crit" || clamped >= 85) {
    fillCls = "is-crit";
  } else if (status === "warn" || clamped >= 70) {
    fillCls = "is-warn";
  }
  return `
    <div class="meter-wrap" aria-hidden="true">
      <div class="meter-track">
        <div class="meter-fill ${fillCls}" style="width:${fillWidth}%"></div>
      </div>
      <span class="meter-tick tick-70"></span>
      <span class="meter-tick tick-85"></span>
      <span class="meter-tick-label tick-70">70%</span>
      <span class="meter-tick-label tick-85">85%</span>
    </div>
  `;
}

export function renderInfoBtn(metricKey, label = "What does this mean?") {
  return `<button type="button" class="info-btn" data-tooltip-key="${esc(metricKey)}" aria-label="${esc(label)}">i</button>`;
}

let toastTimer = null;
export function showToast(message) {
  const box = document.getElementById("toastBox");
  if (!box) return;
  box.textContent = message;
  box.classList.add("is-visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    box.classList.remove("is-visible");
  }, 2000);
}

export async function copyToClipboard(text, toastMessage = "Copied to clipboard") {
  try {
    await navigator.clipboard.writeText(text);
    showToast(toastMessage);
  } catch (_err) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    showToast(toastMessage);
  }
}
