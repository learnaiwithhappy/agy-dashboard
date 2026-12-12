// AGY Dashboard v4.2 — Embedded Terminal Drawer, Cockpit Mode, Co-Pilot Bar & Staging
// IMPORTANT: All top-level functions and bindings use the `tm` prefix so --snapshot IIFE bundling stays collision-free.

import {
  state,
  setTerminalOpen,
  setCockpitMode,
  setTerminalBlurred,
  setTerminalDrawerWidth,
  muteCopilotRule,
  resetCopilotMutes,
  getOpenPlaybookCards,
} from "./state.js";
import {
  esc,
  fmtK,
  fmtNum,
  maskRepoName,
  renderStatusPill,
  renderTickMeter,
  copyToClipboard,
  showToast,
} from "./util.js";
import { actionsEnabled, fetchWithToken, postAction, applyCoachRuleFlow, syncLiveQuotaFlow } from "./actions.js";

const TM_MAX_SESSIONS = 3;
let tmSlots = [];
let tmActiveSlotId = 0;
let tmNextSlotSeq = 1;
let tmStatus = null;
let tmPendingPrompt = "";
let tmRefreshCb = null;
let tmRenderAllCb = null;
let tmResizeObserver = null;
let tmDragging = false;
let tmInitialized = false;

function tmGetXtermCtors() {
  const TermCtor = typeof window.Terminal === "function" ? window.Terminal : window.Terminal?.Terminal;
  const FitCtor = typeof window.FitAddon === "function" ? window.FitAddon : window.FitAddon?.FitAddon;
  return { TermCtor, FitCtor };
}

export function tmSanitizeStageText(rawText) {
  return String(rawText ?? "")
    .replace(/[\r\n]+/g, " ")
    .replace(/\s+$/g, "");
}

export function tmCanUseTerminal() {
  return Boolean(
    actionsEnabled() &&
      tmStatus &&
      tmStatus.enabled !== false &&
      tmStatus.platform_supported !== false &&
      tmStatus.agy_available !== false
  );
}

function tmGetActiveSlot() {
  return tmSlots.find((s) => s.slotId === tmActiveSlotId) || tmSlots[0] || null;
}

function tmCreateEmptySlot(label = "AGY #1") {
  const slotId = tmNextSlotSeq++;
  return {
    slotId,
    label,
    cwd: "~",
    sessionMode: "new",
    conversationId: "",
    model: "",
    execMode: "default",
    effort: "",
    status: "idle", // "idle" | "connecting" | "live" | "disconnected" | "exited"
    sessionId: "",
    exitCode: null,
    ws: null,
    term: null,
    fitAddon: null,
    hostEl: null,
    settledTimer: null,
  };
}

function tmFitSlot(slot) {
  if (!slot || !slot.fitAddon || !slot.term) return;
  try {
    slot.fitAddon.fit();
  } catch (_err) {
    // Container might still be hidden or mid-transition
  }
}

function tmFitActive() {
  const slot = tmGetActiveSlot();
  if (!slot) return;
  requestAnimationFrame(() => tmFitSlot(slot));
}

function tmSyncHeaderHeight() {
  const hdr = document.querySelector(".top-header");
  const h = hdr?.getBoundingClientRect().height || 0;
  if (h > 0) {
    document.documentElement.style.setProperty("--header-h", `${Math.ceil(h)}px`);
  }
}

function tmApplyLayoutDom() {
  tmSyncHeaderHeight();
  const body = document.body;
  const pane = document.getElementById("terminalPane");
  const resizer = document.getElementById("terminalResizer");
  const leftRail = document.getElementById("cockpitLeftRail");
  const rightRail = document.getElementById("cockpitRightRail");
  const termBtn = document.getElementById("terminalToggleBtn");
  const cockpitBtn = document.getElementById("cockpitToggleBtn");
  const tmCockpitBtn = document.getElementById("tmCockpitBtn");
  const blurBtn = document.getElementById("tmBlurBtn");
  const blurCurtain = document.getElementById("tmBlurCurtain");
  const xtermHost = document.getElementById("tmXtermHost");

  const available = actionsEnabled() && !body.classList.contains("is-terminal-disabled");
  const isCockpit = available && state.cockpitMode;
  const isSplit = available && !isCockpit && state.terminalOpen;

  if (isCockpit) {
    body.setAttribute("data-layout", "cockpit");
  } else if (isSplit) {
    body.setAttribute("data-layout", "split");
  } else {
    body.removeAttribute("data-layout");
  }

  if (pane) {
    pane.hidden = !(isCockpit || isSplit);
    if (isSplit && state.terminalDrawerWidth) {
      const maxW = Math.floor(window.innerWidth * 0.65);
      const clamped = Math.max(320, Math.min(maxW, state.terminalDrawerWidth));
      pane.style.setProperty("--terminal-drawer-w", `${clamped}px`);
    } else {
      pane.style.removeProperty("--terminal-drawer-w");
    }
  }
  if (resizer) resizer.hidden = !isSplit;
  if (leftRail) leftRail.hidden = !isCockpit;
  if (rightRail) rightRail.hidden = !isCockpit;

  if (termBtn) termBtn.setAttribute("aria-pressed", isSplit || isCockpit ? "true" : "false");
  if (cockpitBtn) cockpitBtn.setAttribute("aria-pressed", isCockpit ? "true" : "false");
  if (tmCockpitBtn) {
    tmCockpitBtn.setAttribute("aria-pressed", isCockpit ? "true" : "false");
    tmCockpitBtn.textContent = isCockpit ? "Split Drawer" : "Cockpit";
  }

  if (blurBtn) {
    blurBtn.setAttribute("aria-pressed", state.terminalBlurred ? "true" : "false");
    blurBtn.textContent = state.terminalBlurred ? "Unblur" : "Blur Curtain";
  }
  if (xtermHost) xtermHost.classList.toggle("is-blurred", Boolean(state.terminalBlurred));
  if (blurCurtain) blurCurtain.hidden = !state.terminalBlurred;

  if (isCockpit) {
    tmRenderCockpitRails();
  }
  if (isCockpit || isSplit) {
    tmFitActive();
  }
}

function tmPopulateWorkspaces(slot) {
  const sel = document.getElementById("tmWorkspaceSelect");
  if (!sel) return;
  const repos = state.data.git_repos || [];
  const opts = [`<option value="~">~ (Home Folder)</option>`];
  const seen = new Set(["~"]);
  repos.forEach((r, idx) => {
    const val = r.path || "";
    if (!val || seen.has(val)) return;
    seen.add(val);
    const label = state.streamSafe ? maskRepoName(r, idx) : r.name || val;
    opts.push(`<option value="${esc(val)}">${esc(label)}</option>`);
  });
  sel.innerHTML = opts.join("");
  if (slot && slot.cwd && [...sel.options].some((o) => o.value === slot.cwd)) {
    sel.value = slot.cwd;
  } else if (slot) {
    sel.value = "~";
  }
}

function tmSyncLaunchBar(slot) {
  const s = slot || tmGetActiveSlot();
  if (!s) return;
  tmPopulateWorkspaces(s);
  const modeSel = document.getElementById("tmSessionModeSelect");
  const resumeInp = document.getElementById("tmResumeIdInput");
  const modelSel = document.getElementById("tmModelSelect");
  const execSel = document.getElementById("tmExecModeSelect");
  const effortSel = document.getElementById("tmEffortSelect");
  const startBtn = document.getElementById("tmStartBtn");
  const reconBtn = document.getElementById("tmReconnectBtn");
  const stopBtn = document.getElementById("tmStopBtn");
  const idleOverlay = document.getElementById("tmIdleOverlay");
  const idleText = document.getElementById("tmIdleText");
  const idleStartBtn = document.getElementById("tmIdleStartBtn");
  const pendingBanner = document.getElementById("tmPendingBanner");
  const footerStatus = document.getElementById("tmFooterStatus");

  const isRunning = s.status === "live" || s.status === "connecting" || s.status === "disconnected";
  if (modeSel) {
    modeSel.value = s.sessionMode || "new";
    modeSel.disabled = isRunning;
  }
  if (resumeInp) {
    resumeInp.value = s.conversationId || "";
    resumeInp.hidden = (modeSel?.value || s.sessionMode) !== "resume";
    resumeInp.disabled = isRunning;
  }
  if (modelSel) {
    modelSel.value = s.model || "";
    modelSel.disabled = isRunning;
  }
  if (execSel) {
    execSel.value = s.execMode || "default";
    execSel.disabled = isRunning;
  }
  if (effortSel) {
    effortSel.value = s.effort || "";
    effortSel.disabled = isRunning;
  }
  const wsSel = document.getElementById("tmWorkspaceSelect");
  if (wsSel) wsSel.disabled = isRunning;

  if (startBtn) {
    startBtn.hidden = isRunning;
    startBtn.textContent = s.status === "exited" ? "▶ Restart AGY" : "▶ Start AGY";
    startBtn.disabled = !tmCanUseTerminal();
  }
  if (reconBtn) {
    reconBtn.hidden = s.status !== "disconnected" || !s.sessionId;
  }
  if (stopBtn) {
    stopBtn.hidden = !s.sessionId || s.status === "exited";
  }

  if (idleOverlay) {
    const showOverlay = s.status === "idle";
    idleOverlay.hidden = !showOverlay;
  }
  if (idleStartBtn) {
    idleStartBtn.disabled = !tmCanUseTerminal();
  }
  if (idleText) {
    if (tmStatus && tmStatus.agy_available === false) {
      idleText.textContent = "Antigravity CLI (agy) was not detected in PATH or LocalAppData.";
    } else if (tmStatus && tmStatus.platform_supported === false) {
      idleText.textContent = "Embedded terminal PTY is not supported on this platform.";
    } else {
      idleText.textContent = "Pick a workspace and click Start AGY to launch a sandboxed Antigravity CLI session.";
    }
  }
  if (pendingBanner) {
    if (tmPendingPrompt) {
      const preview = state.streamSafe ? "[Prompt staged — masked in Stream-Safe]" : tmPendingPrompt;
      pendingBanner.hidden = false;
      pendingBanner.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span><strong>Staged prompt queued:</strong> <code>${esc(preview.slice(0, 140))}${preview.length > 140 ? "…" : ""}</code></span>
          <button type="button" class="btn btn-sm" id="tmClearPendingBtn">Clear</button>
        </div>
      `;
      document.getElementById("tmClearPendingBtn")?.addEventListener("click", () => {
        tmPendingPrompt = "";
        tmSyncLaunchBar();
      });
    } else {
      pendingBanner.hidden = true;
      pendingBanner.innerHTML = "";
    }
  }

  if (footerStatus) {
    if (s.status === "live") {
      footerStatus.textContent = `✓ Live · ${s.label} · Safe staging (never auto-sends Enter)`;
    } else if (s.status === "connecting") {
      footerStatus.textContent = `▲ Connecting WebSocket to ${s.label}...`;
    } else if (s.status === "disconnected") {
      footerStatus.textContent = `▲ Disconnected · Click Reconnect to re-attach`;
    } else if (s.status === "exited") {
      footerStatus.textContent = `◆ Exited (code ${s.exitCode ?? 0}) · Click Restart AGY`;
    } else {
      footerStatus.textContent = "Idle · Zero PTY processes spawned";
    }
  }
}

function tmRenderTabs() {
  const strip = document.getElementById("tmTabStrip");
  if (!strip) return;

  const tabsHtml = tmSlots
    .map((s) => {
      const selected = s.slotId === tmActiveSlotId;
      let glyph = "○";
      let glyphCls = "tm-glyph-idle";
      if (s.status === "live") {
        glyph = "✓";
        glyphCls = "tm-glyph-live";
      } else if (s.status === "connecting" || s.status === "disconnected") {
        glyph = "▲";
        glyphCls = "tm-glyph-warn";
      } else if (s.status === "exited") {
        glyph = "◆";
        glyphCls = "tm-glyph-exit";
      }
      const dispLabel = state.streamSafe && s.cwd !== "~" ? `repo-${s.slotId}` : s.label;
      return `
        <div class="tm-tab" role="tab" tabindex="0" aria-selected="${selected ? "true" : "false"}" data-tm-select="${s.slotId}">
          <span class="${glyphCls}" aria-hidden="true">${glyph}</span>
          <span>${esc(dispLabel)}</span>
          ${tmSlots.length > 1 ? `<button type="button" class="tm-tab-close" data-tm-close="${s.slotId}" aria-label="Close session tab ${esc(dispLabel)}">×</button>` : ""}
        </div>
      `;
    })
    .join("");

  const addBtn =
    tmSlots.length < TM_MAX_SESSIONS
      ? `<button type="button" class="tm-tab-add" id="tmAddTabBtn" title="New terminal session tab (max ${TM_MAX_SESSIONS})">+ Tab</button>`
      : "";

  strip.innerHTML = tabsHtml + addBtn;

  const xtermHost = document.getElementById("tmXtermHost");
  if (xtermHost) {
    tmSlots.forEach((s) => {
      if (s.hostEl) s.hostEl.hidden = s.slotId !== tmActiveSlotId;
    });
  }

  strip.querySelectorAll("[data-tm-select]").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.closest("[data-tm-close]")) return;
      const id = Number(el.dataset.tmSelect);
      if (id) tmSelectSlot(id);
    });
    el.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        const id = Number(el.dataset.tmSelect);
        if (id) tmSelectSlot(id);
      }
    });
  });

  strip.querySelectorAll("[data-tm-close]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = Number(btn.dataset.tmClose);
      await tmCloseTab(id);
    });
  });

  document.getElementById("tmAddTabBtn")?.addEventListener("click", () => {
    if (tmSlots.length >= TM_MAX_SESSIONS) return;
    const slot = tmCreateEmptySlot(`AGY #${tmSlots.length + 1}`);
    tmSlots.push(slot);
    tmSelectSlot(slot.slotId);
  });
}

function tmSelectSlot(slotId) {
  if (!tmSlots.some((s) => s.slotId === slotId)) return;
  tmActiveSlotId = slotId;
  tmRenderTabs();
  tmSyncLaunchBar();
  tmFitActive();
  const s = tmGetActiveSlot();
  if (s && s.term && s.status === "live" && !state.terminalBlurred) {
    s.term.focus();
  }
}

function tmEnsureXtermForSlot(slot) {
  const host = document.getElementById("tmXtermHost");
  if (!host) return false;
  if (!slot.hostEl) {
    slot.hostEl = document.createElement("div");
    slot.hostEl.className = "tm-xterm-slot";
    slot.hostEl.hidden = slot.slotId !== tmActiveSlotId;
    host.appendChild(slot.hostEl);
  }
  if (slot.term) return true;
  const { TermCtor, FitCtor } = tmGetXtermCtors();
  if (!TermCtor) {
    showToast("xterm.js vendor script did not load");
    return false;
  }
  const term = new TermCtor({
    fontFamily: '"JetBrains Mono", Consolas, Menlo, monospace',
    fontSize: 13,
    lineHeight: 1.45,
    cursorBlink: true,
    scrollback: 5000,
    theme: {
      background: "#090D13",
      foreground: "#E6EDF3",
      cursor: "#6366F1",
      selectionBackground: "rgba(99, 102, 241, 0.32)",
    },
  });
  let fitAddon = null;
  if (FitCtor) {
    fitAddon = new FitCtor();
    term.loadAddon(fitAddon);
  }
  term.open(slot.hostEl);
  if (fitAddon) {
    try {
      fitAddon.fit();
    } catch (_e) {
      // Ignore if hidden
    }
  }
  term.onData((data) => {
    if (slot.ws && slot.ws.readyState === WebSocket.OPEN) {
      slot.ws.send(JSON.stringify({ type: "input", data }));
    }
  });
  term.onResize(({ cols, rows }) => {
    if (slot.ws && slot.ws.readyState === WebSocket.OPEN) {
      slot.ws.send(JSON.stringify({ type: "resize", cols, rows }));
    }
  });
  slot.term = term;
  slot.fitAddon = fitAddon;
  return true;
}

function tmFlushPendingToSlot(slot) {
  if (!tmPendingPrompt || !slot || !slot.ws || slot.ws.readyState !== WebSocket.OPEN) return;
  const staged = tmSanitizeStageText(tmPendingPrompt);
  tmPendingPrompt = "";
  if (!staged) return;
  clearTimeout(slot.settledTimer);
  slot.settledTimer = setTimeout(() => {
    if (slot.ws && slot.ws.readyState === WebSocket.OPEN) {
      slot.ws.send(JSON.stringify({ type: "input", data: staged }));
      slot.term?.focus();
      tmSyncLaunchBar(slot);
      showToast("Staged prompt written to AGY — press Enter to run");
    }
  }, 350);
}

function tmConnectWebSocket(slot, ticket) {
  if (slot.ws) {
    try {
      slot.ws.close();
    } catch (_e) {
      // ignore
    }
    slot.ws = null;
  }
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${location.host}/api/terminal/ws?session=${encodeURIComponent(slot.sessionId)}&ticket=${encodeURIComponent(ticket)}&ss=${state.streamSafe ? "1" : "0"}`;
  slot.status = "connecting";
  tmRenderTabs();
  tmSyncLaunchBar(slot);

  const ws = new WebSocket(url);
  slot.ws = ws;

  ws.addEventListener("open", () => {
    slot.status = "live";
    tmFitSlot(slot);
    if (slot.term) {
      ws.send(JSON.stringify({ type: "resize", cols: slot.term.cols || 100, rows: slot.term.rows || 28 }));
      if (!state.terminalBlurred) slot.term.focus();
    }
    tmRenderTabs();
    tmSyncLaunchBar(slot);
  });

  ws.addEventListener("message", (ev) => {
    let msg = null;
    try {
      msg = JSON.parse(ev.data);
    } catch (_err) {
      return;
    }
    if (!msg || typeof msg !== "object") return;
    if (msg.type === "output" && typeof msg.data === "string") {
      slot.term?.write(msg.data);
    } else if (msg.type === "meta") {
      if (msg.session?.label) slot.label = msg.session.label;
      tmRenderTabs();
      tmSyncLaunchBar(slot);
      tmFlushPendingToSlot(slot);
    } else if (msg.type === "exit") {
      slot.status = "exited";
      slot.exitCode = msg.code ?? 0;
      slot.term?.writeln(`\r\n[AGY session exited with code ${slot.exitCode}]`);
      tmRenderTabs();
      tmSyncLaunchBar(slot);
    } else if (msg.type === "error") {
      showToast(msg.message || "Terminal error");
    }
  });

  ws.addEventListener("close", () => {
    if (slot.ws !== ws) return;
    slot.ws = null;
    if (slot.status === "live" || slot.status === "connecting") {
      slot.status = "disconnected";
      tmRenderTabs();
      tmSyncLaunchBar(slot);
    }
  });
}

async function tmStartSlotSession(slot) {
  if (!slot || !tmCanUseTerminal()) {
    showToast("Terminal is unavailable right now");
    return;
  }
  tmReadLaunchBarIntoSlot(slot);
  if (slot.sessionMode === "resume" && !slot.conversationId.trim()) {
    showToast("Enter a conversation UUID to resume");
    document.getElementById("tmResumeIdInput")?.focus();
    return;
  }
  if (!tmEnsureXtermForSlot(slot)) return;
  slot.term?.clear();
  slot.exitCode = null;
  tmFitSlot(slot);

  const payload = {
    cwd: slot.cwd || "~",
    session_mode: slot.sessionMode || "new",
    cols: slot.term?.cols || 100,
    rows: slot.term?.rows || 28,
  };
  if (slot.sessionMode === "resume") payload.conversation_id = slot.conversationId.trim();
  if (slot.model) payload.model = slot.model;
  if (slot.execMode && slot.execMode !== "default") payload.mode = slot.execMode;
  if (slot.effort) payload.effort = slot.effort;

  try {
    slot.status = "connecting";
    tmRenderTabs();
    tmSyncLaunchBar(slot);
    const created = await postAction("/api/terminal/session", payload);
    slot.sessionId = created.session_id;
    slot.label = created.label || slot.label;
    tmConnectWebSocket(slot, created.ws_ticket);
  } catch (err) {
    slot.status = "idle";
    tmRenderTabs();
    tmSyncLaunchBar(slot);
    showToast(err.message || "Failed to start AGY session");
  }
}

async function tmReconnectSlot(slot) {
  if (!slot || !slot.sessionId) return;
  try {
    const res = await postAction("/api/terminal/ticket", { session_id: slot.sessionId });
    tmConnectWebSocket(slot, res.ws_ticket);
  } catch (err) {
    showToast(err.message || "Could not reconnect session");
  }
}

async function tmStopSlot(slot) {
  if (!slot) return;
  clearTimeout(slot.settledTimer);
  if (slot.ws) {
    try {
      slot.ws.close();
    } catch (_e) {
      // ignore
    }
    slot.ws = null;
  }
  const sid = slot.sessionId;
  slot.sessionId = "";
  slot.status = "idle";
  slot.exitCode = null;
  tmRenderTabs();
  tmSyncLaunchBar(slot);
  if (sid) {
    try {
      await postAction("/api/terminal/close", { session_id: sid });
    } catch (_e) {
      // Already exited or closed
    }
  }
}

async function tmCloseTab(slotId) {
  if (tmSlots.length <= 1) return;
  const idx = tmSlots.findIndex((s) => s.slotId === slotId);
  if (idx === -1) return;
  const slot = tmSlots[idx];
  await tmStopSlot(slot);
  slot.term?.dispose();
  slot.hostEl?.remove();
  tmSlots.splice(idx, 1);
  if (tmActiveSlotId === slotId) {
    tmActiveSlotId = tmSlots[Math.max(0, idx - 1)].slotId;
  }
  tmRenderTabs();
  tmSyncLaunchBar();
  tmFitActive();
}

function tmReadLaunchBarIntoSlot(slot) {
  if (!slot) return;
  const wsSel = document.getElementById("tmWorkspaceSelect");
  const modeSel = document.getElementById("tmSessionModeSelect");
  const resumeInp = document.getElementById("tmResumeIdInput");
  const modelSel = document.getElementById("tmModelSelect");
  const execSel = document.getElementById("tmExecModeSelect");
  const effortSel = document.getElementById("tmEffortSelect");
  if (wsSel?.value) slot.cwd = wsSel.value;
  if (modeSel?.value) slot.sessionMode = modeSel.value;
  if (resumeInp) slot.conversationId = resumeInp.value.trim();
  if (modelSel) slot.model = modelSel.value;
  if (execSel) slot.execMode = execSel.value;
  if (effortSel) slot.effort = effortSel.value;
}

export function tmStagePrompt(rawText) {
  const clean = tmSanitizeStageText(rawText);
  if (!clean) return;
  if (!tmCanUseTerminal()) {
    copyToClipboard(clean, "Copied prompt to clipboard");
    return;
  }

  if (!state.cockpitMode && !state.terminalOpen) {
    setTerminalOpen(true);
    tmApplyLayoutDom();
  }

  const slot = tmGetActiveSlot();
  if (slot && slot.ws && slot.ws.readyState === WebSocket.OPEN) {
    // Stage into active prompt buffer WITHOUT appending \r or \n
    slot.ws.send(JSON.stringify({ type: "input", data: clean }));
    if (!state.terminalBlurred) slot.term?.focus();
    const fs = document.getElementById("tmFooterStatus");
    if (fs) fs.textContent = "✓ Staged into prompt — review & press Enter to run";
    showToast("Staged in terminal — press Enter to run");
  } else {
    tmPendingPrompt = clean;
    tmSyncLaunchBar(slot);
    document.getElementById("tmIdleStartBtn")?.focus();
    showToast("Prompt queued — click Start AGY to load it safely");
  }
}

export async function tmResumeSession(conversationId) {
  const conv = String(conversationId || "").trim();
  if (!conv) return;
  if (!tmCanUseTerminal()) {
    copyToClipboard(`agy --conversation ${conv}`, "Copied resume command");
    return;
  }

  if (!state.cockpitMode && !state.terminalOpen) {
    setTerminalOpen(true);
  }
  let target = tmSlots.find((s) => s.status === "idle" || s.status === "exited");
  if (!target && tmSlots.length < TM_MAX_SESSIONS) {
    target = tmCreateEmptySlot(`Resume ${conv.slice(0, 8)}`);
    tmSlots.push(target);
  }
  if (!target) {
    showToast(`All ${TM_MAX_SESSIONS} terminal tabs are active — stop one first`);
    tmApplyLayoutDom();
    return;
  }
  tmActiveSlotId = target.slotId;
  target.sessionMode = "resume";
  target.conversationId = conv;
  target.label = `Resume ${conv.slice(0, 8)}`;
  tmApplyLayoutDom();
  tmRenderTabs();
  tmSyncLaunchBar(target);
  await tmStartSlotSession(target);
}

export function tmNotifyStreamSafe(enabled) {
  const ss = Boolean(enabled);
  tmSlots.forEach((slot) => {
    if (slot.ws && slot.ws.readyState === WebSocket.OPEN) {
      slot.ws.send(JSON.stringify({ type: "stream_safe", enabled: ss }));
    }
  });
  tmRenderTabs();
  tmSyncLaunchBar();
  tmRenderCopilotBar();
  if (state.cockpitMode) tmRenderCockpitRails();
}

export function tmExitCockpit() {
  if (!state.cockpitMode) return;
  setCockpitMode(false);
  tmApplyLayoutDom();
}

function tmComputeCopilotNudge() {
  const muted = state.copilotMuted || {};
  const ctx = state.data.active_ctx;
  if (!muted.whiteboard && ctx && ctx.state !== "compacted_pending" && Number(ctx.pct || 0) >= 70) {
    const crit = Number(ctx.pct) >= 85;
    return {
      key: "whiteboard",
      level: crit ? "crit" : "warn",
      glyph: crit ? "◆" : "▲",
      text: `Whiteboard at ${ctx.pct}% (${fmtK(ctx.context_tokens)} tok) — /compact recommended before your next big prompt.`,
      btnLabel: "▶ Stage /compact",
      stageText: "/compact",
    };
  }

  const w5 = (state.data.windows || []).find((w) => w.key === "5h");
  if (!muted.quota_5h && w5 && Number(w5.pct || 0) >= 70) {
    const cw7 = (state.data.claude_windows || []).find((w) => w.key === "7d");
    const claudeLowReserve = cw7 && cw7.pct !== null && cw7.pct !== undefined && Number(cw7.pct) > 50;
    const tip = claudeLowReserve
      ? "Claude weekly reserve is <50% — pace on Gemini 4 Carbon (4× lighter) until reset."
      : "Consider shifting pure-code turns to Claude Sonnet 5.5 or Gemini 4 Carbon.";
    return {
      key: "quota_5h",
      level: Number(w5.pct) >= 85 ? "crit" : "warn",
      glyph: Number(w5.pct) >= 85 ? "◆" : "▲",
      text: `Gemini 5h fuel at ${w5.pct}% (${w5.remaining.toFixed(1)} cr left). ${tip}`,
      btnLabel: "▶ Stage /usage",
      stageText: "/usage",
    };
  }

  const loops = state.data.loop_alerts || [];
  if (!muted.tool_loop && loops.length > 0) {
    const first = loops[0];
    const topCard = getOpenPlaybookCards()[0];
    return {
      key: "tool_loop",
      level: "warn",
      glyph: "▲",
      text: `Repeated ${first.tool} streak (${first.streak}×) detected — stage a targeted Coach fix or /plan reset.`,
      btnLabel: topCard ? "▶ Stage Coach Fix" : "▶ Stage /plan",
      stageText: topCard?.agy_prompt || "/plan",
    };
  }
  return null;
}

function tmRenderCopilotBar() {
  const bar = document.getElementById("tmCopilotBar");
  const unmuteBtn = document.getElementById("tmUnmuteCopilotBtn");
  const mutedKeys = Object.keys(state.copilotMuted || {}).filter((k) => state.copilotMuted[k]);
  if (unmuteBtn) unmuteBtn.hidden = mutedKeys.length === 0;
  if (!bar) return;

  const nudge = tmComputeCopilotNudge();
  if (!nudge) {
    bar.hidden = true;
    bar.className = "tm-copilot-bar";
    bar.innerHTML = "";
    return;
  }

  bar.hidden = false;
  bar.className = `tm-copilot-bar ${nudge.level === "crit" ? "is-crit" : "is-warn"}`;
  bar.innerHTML = `
    <div class="tm-copilot-msg">
      <span aria-hidden="true">${nudge.glyph}</span>
      <span>${esc(nudge.text)}</span>
    </div>
    <div class="tm-copilot-actions">
      <button type="button" class="btn btn-primary btn-sm" id="tmCopilotStageBtn">${esc(nudge.btnLabel)}</button>
      <button type="button" class="btn btn-sm" id="tmCopilotMuteBtn" title="Mute this Co-Pilot rule">Mute</button>
    </div>
  `;
  document.getElementById("tmCopilotStageBtn")?.addEventListener("click", () => tmStagePrompt(nudge.stageText));
  document.getElementById("tmCopilotMuteBtn")?.addEventListener("click", () => {
    muteCopilotRule(nudge.key);
    tmRenderCopilotBar();
  });
}

function tmRenderCockpitRails() {
  const left = document.getElementById("cockpitLeftRail");
  const right = document.getElementById("cockpitRightRail");
  if (!left || !right || !state.cockpitMode) return;

  const windows = state.data.windows || [];
  const w5 = windows.find((w) => w.key === "5h") || { used: 0, limit: 22.03, remaining: 22.03, pct: 0, status: "healthy" };
  const w7 = windows.find((w) => w.key === "7d") || { used: 0, limit: 634.4, remaining: 634.4, pct: 0, status: "healthy" };
  const cw7 = (state.data.claude_windows || []).find((w) => w.key === "7d") || null;
  const ctx = state.data.active_ctx;
  const hs = state.data.habits_score;

  const claudeRemPct =
    cw7 && cw7.live_synced
      ? Math.round(Number(cw7.live_remaining_pct ?? 0))
      : cw7 && cw7.pct !== null && cw7.pct !== undefined
      ? Math.max(0, Math.round(100 - cw7.pct))
      : null;
  const claudePill =
    claudeRemPct === null
      ? renderStatusPill("ok", `${fmtNum(cw7?.turns || 0)}t uncal.`)
      : claudeRemPct < 50
      ? renderStatusPill("warn", `${claudeRemPct}% left`)
      : renderStatusPill("ok", `${claudeRemPct}% left`);
  const liveSync = state.data.quota_meta?.live_sync || null;
  const w5ResetTxt = w5.live_synced && w5.reset_in ? ` · ${esc(w5.reset_in)}` : "";
  const w7ResetTxt = w7.live_synced && w7.reset_in ? ` · ${esc(w7.reset_in)}` : "";

  const wbPct = ctx ? (ctx.state === "compacted_pending" ? 25 : Number(ctx.pct || 0)) : 0;
  const wbPill = !ctx
    ? renderStatusPill("ok", "Idle")
    : ctx.state === "compacted_pending"
    ? renderStatusPill("ok", "Compacted")
    : ctx.status === "critical"
    ? renderStatusPill("crit", `Critical ${ctx.pct}%`)
    : ctx.status === "warn"
    ? renderStatusPill("warn", `Warm ${ctx.pct}%`)
    : renderStatusPill("ok", `${ctx.pct}%`);

  const pillarsHtml = (hs?.pillars || [])
    .map(
      (p) => `
      <div class="pillar-mini">
        <div class="pillar-mini-head">
          <span>${esc(p.label)}</span>
          <strong class="mono tabular">${p.score}/${p.max}</strong>
        </div>
        <div class="pillar-track"><div class="pillar-fill ${p.status === "critical" ? "is-crit" : p.status === "warn" ? "is-warn" : "is-ok"}" style="width:${Math.round((p.score / Math.max(1, p.max)) * 100)}%"></div></div>
      </div>
    `
    )
    .join("");

  left.innerHTML = `
    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>Fuel &amp; Reserve</span>
        ${renderStatusPill(w5.status, `5h ${w5.pct}%`)}
      </div>
      <div class="meter-figure">
        <span class="meter-unit">Gemini 5h Burst</span>
        <strong class="mono tabular">${w5.used.toFixed(1)} / ${w5.limit.toFixed(1)}${w5ResetTxt}</strong>
      </div>
      ${renderTickMeter(w5.pct, w5.status)}
      <div class="meter-figure" style="margin-top:6px;">
        <span class="meter-unit">Gemini 7d Weekly</span>
        <strong class="mono tabular">${w7.pct}%${w7ResetTxt}</strong>
      </div>
      ${renderTickMeter(w7.pct, w7.status)}
      <div class="meter-figure" style="margin-top:6px;">
        <span class="meter-unit">Claude Pool${cw7 && cw7.live_synced && cw7.reset_in ? ` (${esc(cw7.reset_in)})` : ""}</span>
        ${claudePill}
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;margin-top:4px;flex-wrap:wrap;">
        <span class="meter-unit">${liveSync ? `Synced ${liveSync.age_mins}m ago` : "Offline estimate"}</span>
        <button type="button" class="btn btn-sm tm-live-only" id="ckSyncQuotaBtn" ${state.quotaSyncLoading ? "disabled" : ""}>${state.quotaSyncLoading ? "Syncing..." : "↻ Sync Live Quota"}</button>
      </div>
    </div>

    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>Chat Whiteboard</span>
        ${wbPill}
      </div>
      ${renderTickMeter(wbPct, ctx?.status || "ok")}
      <div class="meter-caption">${ctx ? `${fmtK(ctx.context_tokens)} / ${fmtK(ctx.soft_limit)} tokens` : "No active chat telemetry"}</div>
      <button type="button" class="btn btn-primary btn-sm" id="ckStageCompactBtn">▶ Stage /compact</button>
    </div>

    ${
      hs
        ? `
      <div class="cockpit-card">
        <div class="cockpit-card-title">
          <span>AI Habits Score</span>
          ${renderStatusPill(hs.status === "critical" ? "crit" : hs.status === "warn" ? "warn" : "ok", `${hs.score}/100`)}
        </div>
        <div class="pillar-mini-grid">${pillarsHtml}</div>
      </div>
    `
        : ""
    }
  `;

  const topCoach = getOpenPlaybookCards().slice(0, 2);
  const swarm = state.data.swarm_traces;
  const recs = (state.data.recommended_skills || []).slice(0, 4);
  const mcps = (state.data.mcp_servers || []).slice(0, 4);

  const coachHtml = topCoach.length
    ? topCoach
        .map(
          (c) => `
          <div class="cockpit-row" style="flex-direction:column;align-items:stretch;">
            <div style="font-weight:600;color:var(--text);">${esc(c.title)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
              <button type="button" class="btn btn-primary btn-sm" data-ck-stage-card="${esc(c.id)}">▶ Send to Terminal</button>
              ${(c.kind === "rule" || c.kind === "underused_skill") && !c.already_covered ? `<button type="button" class="btn btn-sm" data-ck-apply-card="${esc(c.id)}">Apply</button>` : ""}
            </div>
          </div>
        `
        )
        .join("")
    : `<p class="meter-caption">No open Coach fixes.</p>`;

  const recHtml = recs.length
    ? recs
        .map(
          (r) => `
          <div class="cockpit-row">
            <span class="mono" style="overflow:hidden;text-overflow:ellipsis;">/${esc(r.id)}</span>
            <button type="button" class="btn btn-primary btn-sm" data-ck-stage-skill="${esc(r.id)}">▶ Stage</button>
          </div>
        `
        )
        .join("")
    : `<p class="meter-caption">All top matching skills used.</p>`;

  const mcpHtml = mcps.length
    ? mcps
        .map(
          (m) => `
          <div class="cockpit-row">
            <span class="mono">${esc(m.name)}</span>
            ${m.enabled ? renderStatusPill("ok", `${fmtNum(m.calls_7d || 0)} / 7d`) : renderStatusPill("warn", "Off")}
          </div>
        `
        )
        .join("")
    : `<p class="meter-caption">No MCP servers configured.</p>`;

  right.innerHTML = `
    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>Top Coach Fixes</span>
        <span class="tag-chip tabular">${getOpenPlaybookCards().length} open</span>
      </div>
      ${coachHtml}
    </div>

    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>Swarm &amp; Subagents</span>
        ${swarm && Number(swarm.stalls_count || 0) > 0 ? renderStatusPill("crit", `${swarm.stalls_count} stall`) : renderStatusPill("ok", "✓ Healthy")}
      </div>
      <div class="meter-caption tabular">${fmtNum(swarm?.total_runs_7d || 0)} runs (7d) · ${fmtNum(swarm?.overkill_count || 0)} heavy research alerts</div>
    </div>

    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>Recommended Skills</span>
        <span class="tag-chip">Quick Stage</span>
      </div>
      ${recHtml}
    </div>

    <div class="cockpit-card">
      <div class="cockpit-card-title">
        <span>MCP Status</span>
        <span class="tag-chip tabular">${fmtNum((state.data.mcp_servers || []).filter((m) => m.enabled).length)} active</span>
      </div>
      ${mcpHtml}
    </div>
  `;

  document.getElementById("ckStageCompactBtn")?.addEventListener("click", () => tmStagePrompt("/compact"));
  document.getElementById("ckSyncQuotaBtn")?.addEventListener("click", () => syncLiveQuotaFlow(false, tmRefreshCb));
  right.querySelectorAll("[data-ck-stage-card]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const card = (state.data.coach_playbook || []).find((c) => c.id === btn.dataset.ckStageCard);
      if (card) tmStagePrompt(card.agy_prompt);
    });
  });
  right.querySelectorAll("[data-ck-apply-card]").forEach((btn) => {
    btn.addEventListener("click", () => applyCoachRuleFlow(btn.dataset.ckApplyCard, tmRefreshCb));
  });
  right.querySelectorAll("[data-ck-stage-skill]").forEach((btn) => {
    btn.addEventListener("click", () => {
      tmStagePrompt(`Use the ${btn.dataset.ckStageSkill} skill to help me with `);
    });
  });
}

function tmWireResizer() {
  const resizer = document.getElementById("terminalResizer");
  const pane = document.getElementById("terminalPane");
  if (!resizer || !pane) return;

  const setWidth = (px) => {
    const maxW = Math.floor(window.innerWidth * 0.65);
    const clamped = Math.max(320, Math.min(maxW, Math.round(px)));
    setTerminalDrawerWidth(clamped);
    resizer.setAttribute("aria-valuenow", String(clamped));
    pane.style.setProperty("--terminal-drawer-w", `${clamped}px`);
    tmFitActive();
  };

  resizer.addEventListener("mousedown", (e) => {
    e.preventDefault();
    tmDragging = true;
    resizer.classList.add("is-dragging");
  });
  window.addEventListener("mousemove", (e) => {
    if (!tmDragging) return;
    setWidth(window.innerWidth - e.clientX);
  });
  window.addEventListener("mouseup", () => {
    if (!tmDragging) return;
    tmDragging = false;
    resizer.classList.remove("is-dragging");
  });
  resizer.addEventListener("keydown", (e) => {
    const cur = pane.getBoundingClientRect().width || 560;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      setWidth(cur + 24);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      setWidth(cur - 24);
    }
  });
}

export function tmOnDataUpdated() {
  if (!tmInitialized) return;
  tmPopulateWorkspaces(tmGetActiveSlot());
  tmRenderCopilotBar();
  if (state.cockpitMode) tmRenderCockpitRails();
}

export async function tmInit(onStateChange, onRefresh) {
  tmRenderAllCb = onStateChange;
  tmRefreshCb = onRefresh;

  if (!actionsEnabled()) {
    document.body.classList.add("is-offline-snapshot");
    const liveBadge = document.getElementById("headerLiveBadge");
    if (liveBadge) {
      liveBadge.className = "status-pill status-neutral";
      liveBadge.innerHTML = `<span class="status-glyph" aria-hidden="true">▲</span> Offline Snapshot`;
    }
    setCockpitMode(false);
    setTerminalOpen(false);
    return;
  }

  tmSlots = [tmCreateEmptySlot("AGY #1")];
  tmActiveSlotId = tmSlots[0].slotId;

  try {
    tmStatus = await fetchWithToken("/api/terminal/status");
    if (!tmStatus || tmStatus.enabled === false) {
      document.body.classList.add("is-terminal-disabled");
      setCockpitMode(false);
      setTerminalOpen(false);
      return;
    }
  } catch (_err) {
    document.body.classList.add("is-terminal-disabled");
    setCockpitMode(false);
    setTerminalOpen(false);
    return;
  }

  tmInitialized = true;

  document.getElementById("terminalToggleBtn")?.addEventListener("click", () => {
    if (state.cockpitMode) {
      setCockpitMode(false);
      setTerminalOpen(true);
    } else {
      setTerminalOpen(!state.terminalOpen);
    }
    tmApplyLayoutDom();
  });

  const toggleCockpit = () => {
    const next = !state.cockpitMode;
    setCockpitMode(next);
    if (next) setTerminalOpen(true);
    tmApplyLayoutDom();
  };
  document.getElementById("cockpitToggleBtn")?.addEventListener("click", toggleCockpit);
  document.getElementById("tmCockpitBtn")?.addEventListener("click", toggleCockpit);

  document.getElementById("tmCloseBtn")?.addEventListener("click", () => {
    setCockpitMode(false);
    setTerminalOpen(false);
    tmApplyLayoutDom();
  });

  const toggleBlur = () => {
    setTerminalBlurred(!state.terminalBlurred);
    tmApplyLayoutDom();
    if (!state.terminalBlurred) tmGetActiveSlot()?.term?.focus();
  };
  document.getElementById("tmBlurBtn")?.addEventListener("click", toggleBlur);
  document.getElementById("tmUnblurBtn")?.addEventListener("click", () => {
    setTerminalBlurred(false);
    tmApplyLayoutDom();
    tmGetActiveSlot()?.term?.focus();
  });

  document.getElementById("tmSessionModeSelect")?.addEventListener("change", (e) => {
    const slot = tmGetActiveSlot();
    if (slot) slot.sessionMode = e.target.value;
    const resumeInp = document.getElementById("tmResumeIdInput");
    if (resumeInp) resumeInp.hidden = e.target.value !== "resume";
  });

  document.getElementById("tmStartBtn")?.addEventListener("click", () => tmStartSlotSession(tmGetActiveSlot()));
  document.getElementById("tmIdleStartBtn")?.addEventListener("click", () => tmStartSlotSession(tmGetActiveSlot()));
  document.getElementById("tmReconnectBtn")?.addEventListener("click", () => tmReconnectSlot(tmGetActiveSlot()));
  document.getElementById("tmStopBtn")?.addEventListener("click", () => tmStopSlot(tmGetActiveSlot()));

  document.getElementById("tmUnmuteCopilotBtn")?.addEventListener("click", () => {
    resetCopilotMutes();
    tmRenderCopilotBar();
    showToast("Co-Pilot nudges unmuted ✓");
  });

  document.querySelectorAll("[data-tm-slash]").forEach((btn) => {
    btn.addEventListener("click", () => tmStagePrompt(btn.dataset.tmSlash));
  });

  // Ctrl+` keyboard shortcut toggles terminal drawer
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.key === "`" && !e.altKey && !e.metaKey) {
      e.preventDefault();
      if (state.cockpitMode) {
        setCockpitMode(false);
        setTerminalOpen(true);
      } else {
        setTerminalOpen(!state.terminalOpen);
      }
      tmApplyLayoutDom();
    }
  });

  tmWireResizer();
  window.addEventListener("resize", () => {
    tmSyncHeaderHeight();
    tmFitActive();
  });

  const pane = document.getElementById("terminalPane");
  if (pane && typeof ResizeObserver === "function") {
    tmResizeObserver = new ResizeObserver((entries) => {
      for (const entry of entries) {
        pane.classList.toggle("is-narrow", entry.contentRect.width > 0 && entry.contentRect.width < 520);
      }
      tmFitActive();
    });
    tmResizeObserver.observe(pane);
  }

  tmRenderTabs();
  tmSyncLaunchBar();
  tmRenderCopilotBar();
  tmApplyLayoutDom();
  if (tmRenderAllCb) tmRenderAllCb();
}
