// AGY Dashboard v3 — Entry Point, Global Header Controls & 30s Auto-Refresh Loop

import {
  state,
  setData,
  setTheme,
  setProMode,
  setStreamSafe,
  setAutoRefresh,
  getOpenPlaybookCards,
} from "./state.js";
import { fmtNum, showToast } from "./util.js";
import {
  initTabs,
  initTooltips,
  initGlossaryDrawer,
  initModalEvents,
  syncProTabsVisibility,
  registerBookmarkCallback,
  registerRefreshCallback,
  registerUiRenderCallback,
  registerTerminalStageCallback,
  registerExitCockpitCallback,
} from "./ui.js";
import { renderHome } from "./home.js";
import { renderUsage } from "./usage.js";
import { renderCoach } from "./coach.js";
import { renderSkills } from "./skills.js";
import { renderRepos } from "./repos.js";
import { renderMcp } from "./mcp.js";
import { actionsEnabled, initActionUI } from "./actions.js";
import {
  tmInit,
  tmOnDataUpdated,
  tmNotifyStreamSafe,
  tmStagePrompt,
  tmExitCockpit,
} from "./terminal.js";

let mnSseSource = null;
let mnSseTimer = null;
let mnRefreshInFlight = false;

function mnUpdateLiveBadge(sseActive) {
  const liveBadge = document.getElementById("headerLiveBadge");
  if (!liveBadge || document.body.classList.contains("is-offline-snapshot")) return;
  liveBadge.className = "status-pill status-ok";
  liveBadge.innerHTML = sseActive
    ? `<span class="status-glyph" aria-hidden="true">✓</span> Live · SSE`
    : `<span class="status-glyph" aria-hidden="true">✓</span> Live`;
}

function mnInitSseStream() {
  if (!actionsEnabled() || typeof EventSource !== "function") return;
  if (mnSseSource) {
    try {
      mnSseSource.close();
    } catch (_e) {
      // ignore
    }
    mnSseSource = null;
  }
  const es = new EventSource("/api/events");
  mnSseSource = es;

  es.addEventListener("ready", () => {
    state.sseConnected = true;
    mnUpdateLiveBadge(true);
  });

  es.addEventListener("update", () => {
    if (!state.autoRefresh || document.hidden) return;
    clearTimeout(mnSseTimer);
    mnSseTimer = setTimeout(() => {
      if (!mnRefreshInFlight) {
        refreshNow(true);
      }
    }, 500);
  });

  es.addEventListener("error", () => {
    state.sseConnected = false;
    mnUpdateLiveBadge(false);
  });

  window.addEventListener("beforeunload", () => {
    clearTimeout(mnSseTimer);
    try {
      es.close();
    } catch (_e) {
      // ignore
    }
  });
}

function syncHeaderControls() {
  document.getElementById("activeModelTop").textContent = state.data.active_model || "Unknown";

  const w5 = (state.data.windows || []).find((w) => w.key === "5h");
  const openActions = getOpenPlaybookCards();
  const dirtyRepos = Number(state.data.dirty_repos_count || 0);
  const mcpTotal = (state.data.mcp_servers || []).length + (state.data.plugins || []).length;

  const skillsMeta = state.data.skills_budget_meta;
  document.getElementById("pillHome").textContent = openActions.length ? `${openActions.length} next` : "OK";
  document.getElementById("pillUsage").textContent = w5 ? `${w5.pct}%` : "0%";
  document.getElementById("pillCoach").textContent = String(openActions.length);
  document.getElementById("pillSkills").textContent = fmtNum(
    skillsMeta && typeof skillsMeta.enabled_count === "number"
      ? skillsMeta.enabled_count
      : (state.data.skills || []).length
  );
  document.getElementById("pillRepos").textContent = dirtyRepos > 0 ? `${dirtyRepos} dirty` : "Clean";
  document.getElementById("pillMcp").textContent = String(mcpTotal);

  const autoBtn = document.getElementById("autoRefreshBtn");
  if (autoBtn) {
    autoBtn.setAttribute("aria-pressed", state.autoRefresh ? "true" : "false");
    autoBtn.textContent = state.autoRefresh ? "Auto 30s: ON" : "Auto 30s: OFF";
  }

  const ssBtn = document.getElementById("streamSafeBtn");
  if (ssBtn) {
    ssBtn.setAttribute("aria-pressed", state.streamSafe ? "true" : "false");
    ssBtn.textContent = state.streamSafe ? "Stream-Safe: ON" : "Stream-Safe: OFF";
  }

  const themeBtn = document.getElementById("themeBtn");
  if (themeBtn) {
    themeBtn.textContent = state.theme === "dark" ? "Light Theme" : "Dark Theme";
  }

  const proBtn = document.getElementById("proModeBtn");
  if (proBtn) {
    proBtn.setAttribute("aria-pressed", state.proMode ? "true" : "false");
    proBtn.textContent = state.proMode ? "Pro Mode: ON" : "Pro Mode: OFF";
  }
}

export function renderAll() {
  syncHeaderControls();
  const refreshCb = () => refreshNow(true);
  renderHome(renderAll, refreshCb);
  renderUsage(refreshCb);
  renderCoach(renderAll, refreshCb);
  renderSkills(refreshCb);
  renderRepos(refreshCb);
  renderMcp(refreshCb);
  tmOnDataUpdated();
}

async function refreshNow(silent = false) {
  if (mnRefreshInFlight) return;
  mnRefreshInFlight = true;
  const btn = document.getElementById("refreshBtn");
  if (!silent && btn) {
    btn.disabled = true;
    btn.textContent = "Refreshing...";
  }
  try {
    const res = await fetch("/api/refresh", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const payload = await res.json();
    setData(payload);
    renderAll();
    if (!silent) showToast("Live stats refreshed");
  } catch (_err) {
    const liveBadge = document.getElementById("headerLiveBadge");
    if (liveBadge) {
      liveBadge.className = "status-pill status-neutral";
      liveBadge.innerHTML = "<span>Snapshot</span>";
    }
    if (!silent) showToast("Offline snapshot — run agy_dashboard.py --serve for live polling");
  } finally {
    mnRefreshInFlight = false;
    if (!silent && btn) {
      btn.disabled = false;
      btn.textContent = "Refresh";
    }
  }
}

function boot() {
  setTheme(state.theme);
  registerBookmarkCallback(() => renderSkills(() => refreshNow(true)));
  registerRefreshCallback(() => refreshNow(true));
  registerUiRenderCallback(() => renderAll());
  registerTerminalStageCallback((text) => tmStagePrompt(text));
  registerExitCockpitCallback(() => tmExitCockpit());
  initTabs();
  initTooltips();
  initGlossaryDrawer();
  initModalEvents();
  initActionUI(() => refreshNow(true));
  tmInit(renderAll, () => refreshNow(true));
  mnInitSseStream();

  document.getElementById("refreshBtn")?.addEventListener("click", () => refreshNow(false));

  document.getElementById("autoRefreshBtn")?.addEventListener("click", () => {
    setAutoRefresh(!state.autoRefresh);
    syncHeaderControls();
    showToast(state.autoRefresh ? "30s auto-refresh enabled" : "Auto-refresh paused");
  });

  document.getElementById("streamSafeBtn")?.addEventListener("click", () => {
    setStreamSafe(!state.streamSafe);
    renderAll();
    tmNotifyStreamSafe(state.streamSafe);
    showToast(state.streamSafe ? "Stream-Safe ON — paths & prompts masked" : "Stream-Safe OFF");
  });

  document.getElementById("themeBtn")?.addEventListener("click", () => {
    setTheme(state.theme === "dark" ? "light" : "dark");
    syncHeaderControls();
  });

  document.getElementById("proModeBtn")?.addEventListener("click", () => {
    setProMode(!state.proMode);
    syncProTabsVisibility();
    syncHeaderControls();
    showToast(state.proMode ? "Pro Mode ON — Repos & MCP tabs unlocked" : "Pro Mode OFF — focused 4-tab view");
  });

  // Press "/" on Skills tab to focus search
  document.addEventListener("keydown", (e) => {
    if (
      e.key === "/" &&
      state.activeTab === "skills" &&
      !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName || "")
    ) {
      const searchEl = document.getElementById("skillsSearchInput");
      if (searchEl) {
        e.preventDefault();
        searchEl.focus();
      }
    }
  });

  renderAll();

  setInterval(() => {
    const secs = Math.floor((Date.now() - state.lastRefreshAt) / 1000);
    const agoEl = document.getElementById("agoLabel");
    if (agoEl) agoEl.textContent = secs < 5 ? "just now" : `${secs}s ago`;
    if (state.autoRefresh && secs >= 30 && !document.hidden) {
      refreshNow(true);
    }
  }, 1000);
}

boot();
