// AGY Dashboard v3.1 — Safe Local Write Actions, Diff Preview Modal, History Drawer & Calibrate Modal

import { state, toggleCoachCardState } from "./state.js";
import { esc, fmtK, fmtNum, renderStatusPill, showToast } from "./util.js";

let undoToastTimer = null;
let actionLastFocusEl = null;
let activeApplyConfirm = null;
let activeHistoryRefresh = null;
let activeCalibrateRefresh = null;

function readActionToken() {
  const meta = document.querySelector('meta[name="agy-action-token"]');
  return meta ? String(meta.getAttribute("content") || "").trim() : "";
}

export function actionsEnabled() {
  return readActionToken().length > 0;
}

export function getActionHeaders(extra = {}) {
  const token = readActionToken();
  return token ? { "X-AGY-Token": token, ...extra } : { ...extra };
}

export async function fetchWithToken(path) {
  const token = readActionToken();
  if (!token) {
    throw new Error("Live mode only — start agy_dashboard.py --serve.");
  }
  const res = await fetch(path, {
    headers: { "X-AGY-Token": token },
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export async function postAction(path, body) {
  const token = readActionToken();
  if (!token) {
    throw new Error("Live mode only — start agy_dashboard.py --serve to enable local actions.");
  }
  const res = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-AGY-Token": token,
    },
    body: JSON.stringify(body || {}),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

export async function syncLiveQuotaFlow(force = false, onRefresh = null) {
  if (!actionsEnabled()) {
    showToast("Live mode only — run agy_dashboard.py --serve");
    return null;
  }
  if (state.quotaSyncLoading) return null;
  state.quotaSyncLoading = true;
  if (onRefresh) await onRefresh().catch(() => {});
  try {
    const res = await postAction("/api/quota/sync", { force: Boolean(force) });
    showToast(res.cached ? "Live quota loaded (10m cache ✓)" : "Live quota synced from agy usage ✓");
    return res;
  } catch (err) {
    showToast(err.message || "Live quota sync failed");
    return null;
  } finally {
    state.quotaSyncLoading = false;
    if (onRefresh) await onRefresh();
  }
}

export async function fetchIdleConversations(limit = 20, sort = "size") {
  const qs = `limit=${encodeURIComponent(String(limit))}&sort=${encodeURIComponent(String(sort))}`;
  return fetchWithToken(`/api/conversations/idle?${qs}`);
}

async function fetchActionHistory() {
  const token = readActionToken();
  if (!token) {
    throw new Error("Live mode only — start agy_dashboard.py --serve to view action history.");
  }
  const res = await fetch("/api/action/history", {
    headers: { "X-AGY-Token": token },
    cache: "no-store",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `History load failed (${res.status})`);
  }
  return Array.isArray(data.history) ? data.history : [];
}

function hideUndoToast() {
  const box = document.getElementById("undoToastBox");
  if (box) box.hidden = true;
  clearTimeout(undoToastTimer);
}

export function showUndoToast(message, actionId, onRefresh) {
  const box = document.getElementById("undoToastBox");
  const msgEl = document.getElementById("undoToastMsg");
  const btn = document.getElementById("undoToastBtn");
  if (!box || !msgEl || !btn) {
    showToast(message);
    return;
  }

  msgEl.textContent = message;
  btn.disabled = false;
  btn.textContent = "Undo";
  btn.onclick = async () => {
    btn.disabled = true;
    btn.textContent = "Undoing...";
    try {
      await postAction("/api/action/undo", { action_id: actionId });
      hideUndoToast();
      showToast("Reverted change and restored backup ✓");
      if (onRefresh) await onRefresh();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Undo";
      showToast(err.message || "Undo failed");
    }
  };

  box.hidden = false;
  clearTimeout(undoToastTimer);
  undoToastTimer = setTimeout(hideUndoToast, 8000);
}

function renderDiffLines(container, diffText) {
  container.replaceChildren();
  const lines = String(diffText || "").split(/\r?\n/);
  if (!lines.length || (lines.length === 1 && !lines[0])) {
    const empty = document.createElement("div");
    empty.className = "diff-line";
    empty.textContent = "(No textual changes)";
    container.appendChild(empty);
    return;
  }

  for (const rawLine of lines) {
    const row = document.createElement("div");
    row.className = "diff-line";
    if (rawLine.startsWith("+++") || rawLine.startsWith("---")) {
      row.classList.add("diff-file");
      row.textContent = rawLine;
    } else if (rawLine.startsWith("@@")) {
      row.classList.add("diff-hunk");
      row.textContent = rawLine;
    } else if (rawLine.startsWith("+")) {
      row.classList.add("diff-add");
      row.textContent = rawLine;
    } else if (rawLine.startsWith("-")) {
      row.classList.add("diff-del");
      row.textContent = `−${rawLine.slice(1)}`;
    } else {
      row.textContent = rawLine;
    }
    container.appendChild(row);
  }
}

export function openDiffModal(preview, onConfirmApply) {
  const modal = document.getElementById("actionDiffModal");
  if (!modal) return;
  if (!actionLastFocusEl) {
    actionLastFocusEl = document.activeElement;
  }

  document.getElementById("diffModalTitle").textContent = "Review Local File Change";
  document.getElementById("diffTargetLabel").textContent = preview.target_label || "";
  document.getElementById("diffSummaryText").textContent = preview.summary || "";

  const warnBox = document.getElementById("diffWarningsBox");
  warnBox.replaceChildren();
  const warnings = Array.isArray(preview.warnings) ? preview.warnings : [];
  if (warnings.length) {
    warnBox.hidden = false;
    for (const w of warnings) {
      const callout = document.createElement("div");
      callout.className = "session-callout diff-warn";
      callout.textContent = `▲ ${w}`;
      warnBox.appendChild(callout);
    }
  } else {
    warnBox.hidden = true;
  }

  renderDiffLines(document.getElementById("diffLinesBox"), preview.diff || "");

  const applyBtn = document.getElementById("diffApplyBtn");
  applyBtn.disabled = false;
  applyBtn.textContent = "Confirm & Apply";
  activeApplyConfirm = async () => {
    applyBtn.disabled = true;
    applyBtn.textContent = "Applying...";
    try {
      await onConfirmApply(preview);
      closeActionOverlays();
    } catch (err) {
      applyBtn.disabled = false;
      applyBtn.textContent = "Confirm & Apply";
      showToast(err.message || "Apply failed");
    }
  };

  modal.hidden = false;
  document.getElementById("diffCancelBtn")?.focus();
}

export async function previewAndApplyAction(actionName, params, toastPrefix = "", onRefresh = null) {
  try {
    const prev = await postAction("/api/action/preview", {
      action: actionName,
      params: params || {},
    });
    openDiffModal(prev, async (confirmedPreview) => {
      const res = await postAction("/api/action/apply", {
        preview_id: confirmedPreview.preview_id,
      });
      if (onRefresh) await onRefresh();
      const msg = toastPrefix ? `${toastPrefix} · ${res.summary}` : (res.summary || "Applied change");
      showUndoToast(msg, res.action_id, onRefresh);
    });
  } catch (err) {
    showToast(err.message || "Could not preview local action");
  }
}

export async function applyCoachRuleFlow(cardId, onRefresh) {
  try {
    const prev = await postAction("/api/action/preview", {
      action: "coach.apply_rule",
      params: { card_id: cardId },
    });
    openDiffModal(prev, async (confirmedPreview) => {
      const res = await postAction("/api/action/apply", {
        preview_id: confirmedPreview.preview_id,
      });
      if (state.coachHandled[cardId] !== "applied") {
        toggleCoachCardState(cardId, "applied");
      }
      if (onRefresh) await onRefresh();
      showUndoToast(`Added to GEMINI.md · ${res.summary}`, res.action_id, onRefresh);
    });
  } catch (err) {
    showToast(err.message || "Could not preview rule");
  }
}

export async function updateTipFlow(op, tipId = "", onRefresh = null) {
  const today = state.data.tip_of_the_day?.today || "";
  if (actionsEnabled()) {
    try {
      await postAction("/api/action/tip", { op, tip_id: tipId, today });
      if (op === "complete") showToast("Tip marked complete ✓");
      else if (op === "skip") showToast("Skipped for today — showing next tip");
      else if (op === "mute") showToast("Tip muted");
      else if (op === "mute_all") showToast("Daily tips muted (you can re-enable anytime)");
      else if (op === "unmute_all") showToast("Daily tips re-enabled ✓");
      if (onRefresh) await onRefresh();
    } catch (err) {
      showToast(err.message || "Could not update tip state");
    }
    return;
  }
  // Offline --snapshot fallback (in-memory for current view)
  const lt = state.localTipState;
  if (op === "complete" && tipId && !lt.completed.includes(tipId)) lt.completed.push(tipId);
  else if (op === "mute" && tipId && !lt.muted.includes(tipId)) lt.muted.push(tipId);
  else if (op === "skip" && tipId && !lt.skipped.includes(tipId)) lt.skipped.push(tipId);
  else if (op === "mute_all") lt.mutedAll = true;
  else if (op === "unmute_all") lt.mutedAll = false;
  showToast(op === "complete" ? "Tip completed ✓ (offline snapshot)" : "Tip updated (offline snapshot)");
  if (onRefresh) await onRefresh();
}

export async function openHistoryDrawer(onRefresh) {
  const drawer = document.getElementById("historyDrawer");
  const listEl = document.getElementById("historyDrawerList");
  if (!drawer || !listEl) return;

  activeHistoryRefresh = onRefresh || activeHistoryRefresh;
  actionLastFocusEl = document.activeElement;
  listEl.innerHTML = `<p class="meter-caption">Loading local action history...</p>`;
  drawer.hidden = false;
  document.getElementById("historyCloseBtn")?.focus();

  try {
    const entries = await fetchActionHistory();
    if (!entries.length) {
      listEl.innerHTML = `
        <div class="glossary-entry">
          <div class="glossary-term">No local edits applied yet</div>
          <div class="glossary-def">When you click <strong>Apply to GEMINI.md</strong> or <strong>Calibrate</strong> quotas, every write and backup appears here with 1-click Undo.</div>
        </div>
      `;
      return;
    }

    listEl.innerHTML = entries
      .map((e) => {
        const pill = e.undone
          ? `<span class="tag-chip">Undone</span>`
          : e.can_undo
          ? renderStatusPill("ok", "Applied")
          : renderStatusPill("warn", "Modified since apply");
        return `
          <div class="history-entry">
            <div class="panel-head">
              <strong style="font-size:13px;">${esc(e.summary)}</strong>
              ${pill}
            </div>
            <div class="meter-caption mono">${esc(e.target_label)} · ${esc(e.ts)}</div>
            ${e.backup ? `<div class="meter-caption mono">Backup: ${esc(e.backup)}</div>` : ""}
            ${
              e.can_undo
                ? `<div class="action-foot"><button type="button" class="btn btn-sm" data-history-undo="${esc(e.id)}">Undo Change</button></div>`
                : ""
            }
          </div>
        `;
      })
      .join("");
  } catch (err) {
    listEl.innerHTML = `<div class="session-callout"><span>▲ ${esc(err.message || "Failed to load history")}</span></div>`;
  }
}

function getPoolWindowUsage(pool, winKey) {
  if (pool === "gemini") {
    const w = (state.data.windows || []).find((x) => x.key === winKey);
    return w ? Number(w.used || 0) : 0;
  }
  const cw = (state.data.claude_windows || []).find((x) => x.key === winKey);
  return cw ? Number(cw.used_tokens || 0) : 0;
}

function updateCalibratePreviewText() {
  const pool = document.getElementById("calPoolSelect")?.value || "gemini";
  const winSel = document.getElementById("calWindowSelect");
  const modeSel = document.getElementById("calMethodSelect");
  const pctInput = document.getElementById("calPctInput");
  const pctTypeSel = document.getElementById("calPctTypeSelect");
  const customInput = document.getElementById("calCustomInput");
  const liveBox = document.getElementById("calLiveEstimate");
  const pctGroup = document.getElementById("calPctGroup");
  const customGroup = document.getElementById("calCustomGroup");
  const customLabel = document.getElementById("calCustomLabel");
  if (!winSel || !modeSel || !liveBox) return;

  // Claude only supports 5h and 7d windows
  const opt24 = winSel.querySelector('option[value="24h"]');
  if (opt24) {
    opt24.hidden = pool === "claude";
    if (pool === "claude" && winSel.value === "24h") {
      winSel.value = "7d";
    }
  }

  const mode = modeSel.value;
  if (pctGroup) pctGroup.hidden = mode !== "calibrate";
  if (customGroup) customGroup.hidden = mode !== "custom";

  const unit = pool === "gemini" ? "credits" : "estimated tokens";
  if (customLabel) {
    customLabel.textContent = pool === "gemini" ? "Custom ceiling (credits)" : "Custom ceiling (estimated tokens)";
  }

  const winKey = winSel.value;
  const used = getPoolWindowUsage(pool, winKey);

  if (mode === "reset") {
    liveBox.textContent =
      pool === "gemini"
        ? "Resets Gemini estimated ceilings back to calibrated-default (22.03 / 88.12 / 634.4 cr)."
        : "Resets Claude estimated token ceilings to uncalibrated (null).";
    return;
  }

  if (mode === "custom") {
    const val = Number(customInput?.value || 0);
    liveBox.textContent =
      val > 0
        ? `Sets your ${pool} ${winKey} estimated ceiling directly to ${fmtNum(val)} ${unit}.`
        : `Enter a positive estimated ceiling in ${unit}.`;
    return;
  }

  const rawPct = Number(pctInput?.value || 0);
  const usedPct = pctTypeSel?.value === "remaining" ? 100 - rawPct : rawPct;
  const usedTxt = pool === "gemini" ? `${used.toFixed(2)} cr` : `${fmtK(used)} est. tok`;
  if (!(usedPct >= 1 && usedPct <= 100)) {
    liveBox.textContent = `Enter a percentage between 1% and 99% (currently recorded in ${winKey}: ${usedTxt}).`;
    return;
  }
  if (used <= 0) {
    liveBox.textContent = `Recorded ${pool} ${winKey} usage is 0 — switch Mode to "Enter custom ceiling" to set a limit manually.`;
    return;
  }

  const estCeiling = pool === "gemini" ? (used / (usedPct / 100)).toFixed(2) : fmtNum(Math.round(used / (usedPct / 100)));
  liveBox.textContent = `AGY says you've used ${usedPct.toFixed(1)}% of your ${pool} ${winKey} window (we tracked ${usedTxt}) → we'll set your estimated ceiling to ${estCeiling} ${unit}.`;
}

export function openCalibrateModal(pool = "gemini", winKey = "5h", onRefresh = null) {
  const modal = document.getElementById("calibrateModal");
  if (!modal) return;
  activeCalibrateRefresh = onRefresh || activeCalibrateRefresh;
  actionLastFocusEl = document.activeElement;

  const poolSel = document.getElementById("calPoolSelect");
  const winSel = document.getElementById("calWindowSelect");
  const modeSel = document.getElementById("calMethodSelect");
  const pctTypeSel = document.getElementById("calPctTypeSelect");
  const pctInput = document.getElementById("calPctInput");
  const customInput = document.getElementById("calCustomInput");

  if (poolSel) poolSel.value = pool === "claude" ? "claude" : "gemini";
  if (winSel) winSel.value = pool === "claude" && winKey === "24h" ? "7d" : winKey;
  if (modeSel) modeSel.value = getPoolWindowUsage(poolSel?.value || "gemini", winSel?.value || "5h") > 0 ? "calibrate" : "custom";
  if (pctTypeSel) pctTypeSel.value = "used";
  if (pctInput) pctInput.value = "50";
  if (customInput) customInput.value = pool === "claude" ? "500000" : "22.03";

  updateCalibratePreviewText();
  modal.hidden = false;
  pctInput?.focus();
}

export function closeActionOverlays() {
  const diffModal = document.getElementById("actionDiffModal");
  const calModal = document.getElementById("calibrateModal");
  const histDrawer = document.getElementById("historyDrawer");
  const commitModal = document.getElementById("repoCommitModal");
  const rootsModal = document.getElementById("repoRootsModal");
  const wasOpen =
    (diffModal && !diffModal.hidden) ||
    (calModal && !calModal.hidden) ||
    (histDrawer && !histDrawer.hidden) ||
    (commitModal && !commitModal.hidden) ||
    (rootsModal && !rootsModal.hidden);

  if (diffModal) diffModal.hidden = true;
  if (calModal) calModal.hidden = true;
  if (histDrawer) histDrawer.hidden = true;
  if (commitModal) commitModal.hidden = true;
  if (rootsModal) rootsModal.hidden = true;

  if (wasOpen && actionLastFocusEl && typeof actionLastFocusEl.focus === "function") {
    actionLastFocusEl.focus();
  }
  if (wasOpen) {
    actionLastFocusEl = null;
  }
}

export function initActionUI(onRefresh) {
  activeHistoryRefresh = onRefresh;
  activeCalibrateRefresh = onRefresh;

  const histBtn = document.getElementById("historyBtn");
  if (histBtn) {
    if (!actionsEnabled()) {
      histBtn.disabled = true;
      histBtn.title = "Live mode only — run agy_dashboard.py --serve";
    } else {
      histBtn.addEventListener("click", () => openHistoryDrawer(onRefresh));
    }
  }

  document.getElementById("diffCloseBtn")?.addEventListener("click", closeActionOverlays);
  document.getElementById("diffCancelBtn")?.addEventListener("click", closeActionOverlays);
  document.getElementById("diffApplyBtn")?.addEventListener("click", () => {
    if (activeApplyConfirm) activeApplyConfirm();
  });
  document.getElementById("actionDiffModal")?.addEventListener("click", (e) => {
    if (e.target.id === "actionDiffModal") closeActionOverlays();
  });

  document.getElementById("historyCloseBtn")?.addEventListener("click", closeActionOverlays);
  document.getElementById("historyDrawer")?.addEventListener("click", (e) => {
    if (e.target.id === "historyDrawer") closeActionOverlays();
  });
  document.getElementById("historyDrawerList")?.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-history-undo]");
    if (!btn) return;
    const aid = btn.dataset.historyUndo;
    btn.disabled = true;
    btn.textContent = "Undoing...";
    try {
      await postAction("/api/action/undo", { action_id: aid });
      showToast("Reverted change and restored backup ✓");
      await openHistoryDrawer(activeHistoryRefresh);
      if (activeHistoryRefresh) await activeHistoryRefresh();
    } catch (err) {
      btn.disabled = false;
      btn.textContent = "Undo Change";
      showToast(err.message || "Undo failed");
    }
  });

  document.getElementById("calCloseBtn")?.addEventListener("click", closeActionOverlays);
  document.getElementById("calCancelBtn")?.addEventListener("click", closeActionOverlays);
  document.getElementById("calibrateModal")?.addEventListener("click", (e) => {
    if (e.target.id === "calibrateModal") closeActionOverlays();
  });

  for (const id of ["calPoolSelect", "calWindowSelect", "calMethodSelect", "calPctTypeSelect", "calPctInput", "calCustomInput"]) {
    document.getElementById(id)?.addEventListener("input", updateCalibratePreviewText);
    document.getElementById(id)?.addEventListener("change", updateCalibratePreviewText);
  }

  document.getElementById("calPreviewBtn")?.addEventListener("click", async () => {
    const pool = document.getElementById("calPoolSelect")?.value || "gemini";
    const winKey = document.getElementById("calWindowSelect")?.value || "5h";
    const mode = document.getElementById("calMethodSelect")?.value || "calibrate";
    const refreshFn = activeCalibrateRefresh;

    try {
      let reqBody;
      if (mode === "reset") {
        reqBody = { action: "quota.set", params: { pool, preset: "calibrated-default" } };
      } else if (mode === "custom") {
        const val = Number(document.getElementById("calCustomInput")?.value || 0);
        reqBody = { action: "quota.set", params: { pool, preset: "custom", limits: { [winKey]: val } } };
      } else {
        const rawPct = Number(document.getElementById("calPctInput")?.value || 0);
        const pctType = document.getElementById("calPctTypeSelect")?.value || "used";
        const usedPct = pctType === "remaining" ? 100 - rawPct : rawPct;
        reqBody = { action: "quota.calibrate", params: { pool, window: winKey, agy_pct: usedPct } };
      }

      const prev = await postAction("/api/action/preview", reqBody);
      const calModal = document.getElementById("calibrateModal");
      if (calModal) calModal.hidden = true;
      openDiffModal(prev, async (confirmedPreview) => {
        const res = await postAction("/api/action/apply", { preview_id: confirmedPreview.preview_id });
        if (refreshFn) await refreshFn();
        showUndoToast(res.summary || "Updated quota ceiling", res.action_id, refreshFn);
      });
    } catch (err) {
      showToast(err.message || "Calibration preview failed");
    }
  });

  document.getElementById("undoToastDismissBtn")?.addEventListener("click", hideUndoToast);

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeActionOverlays();
    }
  });
}
