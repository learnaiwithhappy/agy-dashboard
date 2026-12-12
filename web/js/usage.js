// AGY Dashboard v3 — Usage Tab (Rolling Windows, 7-Day Spend, Model Split, Token Mix, Top Tools & Loops)

import { state } from "./state.js";
import {
  esc,
  fmtK,
  fmtNum,
  renderStatusPill,
  renderTickMeter,
  renderInfoBtn,
  showToast,
} from "./util.js";
import {
  actionsEnabled,
  openCalibrateModal,
  syncLiveQuotaFlow,
  fetchIdleConversations,
  previewAndApplyAction,
} from "./actions.js";

function usgRenderCompactorCard(canAct) {
  const data = state.idleConvsData;
  const loading = Boolean(state.idleConvsLoading);
  const selected = state.idleConvsSelected || new Set();
  const convs = Array.isArray(data?.conversations) ? data.conversations : [];
  const compactableIds = convs.filter((c) => c.compactable).map((c) => c.id);
  const selectedValid = [...selected].filter((id) => compactableIds.includes(id));

  let bodyHtml = `<p class="meter-caption">Idle until clicked — click <strong>Scan Idle Disk Usage</strong> to inspect <code>~/.gemini/antigravity-cli/conversations</code> via <code>agy conversations list</code>.</p>`;
  if (loading) {
    bodyHtml = `<p class="meter-caption">Scanning saved Antigravity conversations...</p>`;
  } else if (data && data.agy_available === false) {
    bodyHtml = `<p class="meter-caption">${esc(data.message || "Antigravity CLI (agy) not found on this machine.")}</p>`;
  } else if (data && convs.length === 0) {
    bodyHtml = `<p class="meter-caption">✓ No large saved conversations found.</p>`;
  } else if (data && convs.length > 0) {
    const rowsHtml = convs
      .map((c, idx) => {
        const titleTxt = state.streamSafe ? `Conversation #${idx + 1} [Stream-Safe]` : c.title;
        const checked = selectedValid.includes(c.id) ? " checked" : "";
        const dis = !c.compactable || !canAct ? " disabled" : "";
        return `
          <label class="compactor-row">
            <span class="compactor-left">
              <input type="checkbox" data-conv-check="${esc(c.id)}"${checked}${dis} />
              <span style="min-width:0;">
                <strong style="font-size:12px;display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(titleTxt)}</strong>
                <span class="meter-unit mono">${esc(c.short_id)} · ${esc(c.modified)} · ${esc(c.status)}</span>
              </span>
            </span>
            <span class="tag-chip mono tabular">${esc(c.size)}</span>
          </label>
        `;
      })
      .join("");

    bodyHtml = `
      <div class="compactor-toolbar">
        <span class="meter-caption tabular"><strong>${fmtNum(data.total_count || convs.length)}</strong> saved conversations · <strong>${esc(data.total_size || "0 B")}</strong> total on disk</span>
        <button type="button" class="btn btn-primary btn-sm tm-live-only" id="usgCompactBtn" ${selectedValid.length && canAct ? "" : "disabled"}>Preview &amp; Compact Selected (${selectedValid.length})</button>
      </div>
      <div class="compactor-list">${rowsHtml}</div>
    `;
  }

  return `
    <div class="card-panel">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">Idle Conversation Disk Compactor</h2>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          ${data && data.ok ? `<span class="tag-chip tabular">${esc(data.total_size || "0 B")} total</span>` : ""}
          <button type="button" class="btn btn-sm tm-live-only" id="usgScanConvsBtn" ${canAct && !loading ? "" : "disabled"}>${loading ? "Scanning..." : data ? "Rescan Disk Usage" : "Scan Idle Disk Usage"}</button>
        </div>
      </div>
      <p class="so-what">So what: Shrink idle conversation caches safely while keeping reversible backups in <code>conversations_precompact</code> (1-click Undo supported).</p>
      ${bodyHtml}
    </div>
  `;
}

export function renderUsage(onRefresh) {
  const root = document.getElementById("panel-usage");
  if (!root) return;
  const canAct = actionsEnabled();

  const windows = state.data.windows || [];
  const claudeWindows = state.data.claude_windows || [];
  const daily = state.data.daily_7d || [];
  const models = state.data.model_breakdown || [];
  const toolHabits = state.data.tool_habits || null;
  const tools = toolHabits ? toolHabits.tools || [] : state.data.top_tools || [];
  const loops = state.data.loop_alerts || [];
  const sessions = state.data.sessions || [];
  const savings = Number(state.data.total_potential_savings_7d || 0);

  // Aggregate 7d token mix from model breakdown
  const totFresh = models.reduce((a, m) => a + Number(m.input_tokens || 0), 0);
  const totCache = models.reduce((a, m) => a + Number(m.cache_tokens || 0), 0);
  const totOut = models.reduce((a, m) => a + Number(m.output_tokens || 0), 0);
  const sumTok = Math.max(1, totFresh + totCache + totOut);
  const pFresh = Math.round((totFresh / sumTok) * 100);
  const pCache = Math.round((totCache / sumTok) * 100);
  const pOut = Math.max(1, 100 - pFresh - pCache);
  const cacheHitOverall = (totFresh + totCache) > 0 ? Math.round((totCache / (totFresh + totCache)) * 100) : 0;

  const tooltipForWin = { "5h": "burst_5h", "24h": "daily_24h", "7d": "weekly_7d" };
  const soWhatForWin = {
    "5h": "Your short sprint limit. Crossing 70% means switch coding tasks to Carbon or Claude.",
    "24h": "Your 24-hour burn rate — helps pace heavy multi-agent sessions across the week.",
    "7d": "Your full-week Gemini budget. Resets smoothly hour by hour over a 7-day rolling window.",
  };

  const winCardsHtml = windows
    .map((w) => {
      const stTxt =
        w.status === "critical" ? `Critical ${w.pct}%` : w.status === "warn" ? `Warm ${w.pct}%` : `Healthy ${w.pct}%`;
      const liveBadge = w.live_synced
        ? `<span class="tag-chip">✓ Live${w.reset_in ? ` · Resets in ${esc(w.reset_in)}` : ""}</span>`
        : "";
      return `
        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">${esc(w.label)}</h2>
              ${renderInfoBtn(tooltipForWin[w.key] || "burst_5h")}
            </div>
            ${renderStatusPill(w.status, stTxt)}
          </div>
          <p class="so-what" style="margin-bottom:10px;">${esc(soWhatForWin[w.key] || w.sub)}</p>
          <div class="meter-block">
            <div class="meter-figure">
              <span class="meter-big">${w.used.toFixed(2)} <span class="meter-unit">/ ${w.limit.toFixed(1)} est. cr</span></span>
              <span class="meter-unit">${w.live_synced ? `${w.live_remaining_pct}% left` : `${w.remaining.toFixed(2)} cr left`}</span>
            </div>
            ${renderTickMeter(w.pct, w.status)}
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;flex-wrap:wrap;">
              <span class="meter-caption">${fmtNum(w.turns)} turns · ${fmtK(w.tokens)} est. tokens ${liveBadge}</span>
              ${canAct ? `<button type="button" class="btn btn-sm" data-cal-pool="gemini" data-cal-win="${esc(w.key)}">Calibrate</button>` : `<button type="button" class="btn btn-sm" disabled title="Live mode only">Calibrate</button>`}
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  const claudeCardsHtml = claudeWindows
    .map((cw) => {
      const calibrated = cw.limit_tokens !== null && cw.limit_tokens !== undefined;
      const hasMeter = calibrated || Boolean(cw.live_synced);
      const stTxt = !hasMeter
        ? "Not calibrated yet"
        : cw.status === "critical"
        ? `Critical ${cw.pct}%`
        : cw.status === "warn"
        ? `Warm ${cw.pct}%`
        : `Healthy ${cw.pct}%`;
      const pillKind = !hasMeter ? "ok" : cw.status;
      const liveBadge = cw.live_synced
        ? `<span class="tag-chip">✓ Live${cw.reset_in ? ` · Resets in ${esc(cw.reset_in)}` : ""}</span>`
        : "";
      return `
        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">${esc(cw.label)}</h2>
              ${renderInfoBtn("weekly_7d")}
            </div>
            ${hasMeter ? renderStatusPill(pillKind, stTxt) : `<span class="tag-chip">${esc(stTxt)}</span>`}
          </div>
          <p class="so-what" style="margin-bottom:10px;">Separate Claude / GPT quota pool tracked in estimated tokens.</p>
          <div class="meter-block">
            <div class="meter-figure">
              <span class="meter-big">${fmtK(cw.used_tokens)} <span class="meter-unit">${calibrated ? `/ ${fmtK(cw.limit_tokens)} est. tok` : "est. tokens used"}</span></span>
              <span class="meter-unit">${cw.live_synced ? `${cw.live_remaining_pct}% left` : calibrated ? `${fmtK(cw.remaining_tokens)} est. left` : `${fmtNum(cw.turns)} turns`}</span>
            </div>
            ${
              hasMeter
                ? renderTickMeter(cw.pct, cw.status)
                : `<div class="meter-caption">Run <code>/usage</code> or click <strong>Sync Live Quota</strong> above to populate live percentages.</div>`
            }
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;flex-wrap:wrap;">
              <span class="meter-caption">${fmtNum(cw.turns)} turns · ${esc(cw.sub)} ${liveBadge}</span>
              ${canAct ? `<button type="button" class="btn btn-sm" data-cal-pool="claude" data-cal-win="${esc(cw.key)}">Calibrate</button>` : `<button type="button" class="btn btn-sm" disabled title="Live mode only">Calibrate</button>`}
            </div>
          </div>
        </div>
      `;
    })
    .join("");

  const maxDailyCr = Math.max(1, ...daily.map((d) => Number(d.credits || 0)));
  const dailyBarsHtml = daily
    .map((d) => {
      const h = d.credits > 0 ? Math.max(4, Math.round((d.credits / maxDailyCr) * 100)) : 0;
      return `
        <div class="chart-col" title="${esc(d.label)}: ${d.credits.toFixed(2)} cr · ${fmtNum(d.turns)} turns">
          <span class="chart-num">${d.credits.toFixed(1)}</span>
          <div class="chart-well"><div class="chart-fill" style="height:${h}%"></div></div>
          <span class="chart-day">${esc(d.label)}</span>
        </div>
      `;
    })
    .join("");

  const maxModelTurns = Math.max(1, ...models.map((m) => Number(m.turns || 0)));
  const modelsHtml = models.length
    ? models
        .map((m) => {
          const w = Math.max(4, Math.round((Number(m.turns || 0) / maxModelTurns) * 100));
          const isClaude = m.tier === "Claude / GPT Pool";
          return `
            <div class="hbar-item">
              <div class="hbar-meta">
                <span><strong>${esc(m.model)}</strong> <span class="meter-unit">(${esc(m.tier)})</span></span>
                <span class="mono">${isClaude ? "Separate pool" : `${m.credits.toFixed(2)} cr`} · ${fmtNum(m.turns)} turns</span>
              </div>
              <div class="hbar-rail"><div class="hbar-bar" style="width:${w}%"></div></div>
            </div>
          `;
        })
        .join("")
    : `<p class="meter-caption">No model turns recorded in the last 7 days.</p>`;

  // Actionable Tool Habits (all 7 v3.2 insights)
  const thTotal = Number(toolHabits?.total_calls_7d || 0);
  const thFailRate = Number(toolHabits?.failure_rate_pct || 0);
  const thWasted = Number(toolHabits?.wasted_calls_7d || 0);
  const thWow = toolHabits?.wow_pct;
  const thWowTxt =
    thWow === null || thWow === undefined
      ? "New 7d baseline"
      : thWow > 0
      ? `+${thWow}% vs prior 7d`
      : `${thWow}% vs prior 7d`;
  const thMix = toolHabits?.mix || [];
  const thTimeline = toolHabits?.daily_timeline || [];
  const thSuggestions = toolHabits?.suggestions || [];
  const maxDayTools = Math.max(1, ...thTimeline.map((d) => Number(d.calls || 0)));

  const mixStripHtml = thMix.length
    ? thMix
        .map(
          (m) => `
          <div class="mix-chip">
            <span class="mix-fam">${esc(m.family)}</span>
            <strong class="mono tabular">${fmtNum(m.calls)}</strong>
            <span class="meter-unit">${m.pct}% · ~${fmtK(m.est_tokens)} tok</span>
          </div>
        `
        )
        .join("")
    : `<span class="meter-caption">No tool calls recorded in the last 7 days.</span>`;

  const toolTimelineHtml = thTimeline.length
    ? thTimeline
        .map((d) => {
          const h = d.calls > 0 ? Math.max(8, Math.round((d.calls / maxDayTools) * 100)) : 2;
          return `
            <div class="mini-bar-col" title="${esc(d.label)}: ${fmtNum(d.calls)} tool calls">
              <div class="mini-bar-well"><div class="mini-bar-fill" style="height:${h}%"></div></div>
              <span class="mini-bar-lbl">${esc(d.label.split(" ")[0])}</span>
            </div>
          `;
        })
        .join("")
    : "";

  const suggestionsHtml = thSuggestions.length
    ? thSuggestions
        .map((sg) => {
          const pill =
            sg.impact === "high"
              ? renderStatusPill("crit", "High impact")
              : sg.impact === "med"
              ? renderStatusPill("warn", "Med impact")
              : renderStatusPill("ok", "Quick win");
          return `
            <div class="action-card">
              <div class="action-head">
                <div class="action-title">${esc(sg.title)}</div>
                ${pill}
              </div>
              <p class="action-why">${esc(sg.why)}</p>
              <div class="meter-caption"><strong>Next move:</strong> ${esc(sg.action_hint)}</div>
            </div>
          `;
        })
        .join("")
    : `
      <div class="session-callout" style="border-color:var(--ok-border);background:var(--ok-soft);">
        <div>
          <strong>✓ Tool habits look clean this week</strong>
          <div class="meter-caption">Low failure rate (${thFailRate}%) and minimal repeated identical tool calls.</div>
        </div>
        ${renderStatusPill("ok", "Healthy")}
      </div>
    `;

  const toolsTableHtml = tools.length
    ? `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Tool</th>
              <th>Family</th>
              <th>7d Calls</th>
              <th>WoW</th>
              <th>Error Rate</th>
              <th>Est. Tokens</th>
              <th>Top Error Signatures</th>
            </tr>
          </thead>
          <tbody>
            ${tools
              .slice(0, 10)
              .map((t) => {
                const deltaStr =
                  t.delta_pct === null || t.delta_pct === undefined
                    ? "—"
                    : t.delta_pct > 0
                    ? `+${Math.round(t.delta_pct)}%`
                    : `${Math.round(t.delta_pct)}%`;
                const errPill =
                  Number(t.fail_rate_pct || 0) >= 15
                    ? renderStatusPill("crit", `${t.fail_rate_pct}% (${t.failures})`)
                    : Number(t.fail_rate_pct || 0) > 0
                    ? renderStatusPill("warn", `${t.fail_rate_pct}% (${t.failures})`)
                    : `<span class="meter-unit">0%</span>`;
                const errs = (t.top_errors || []).length
                  ? (t.top_errors || []).map((e) => `<span class="tag-chip mono">${esc(e)}</span>`).join(" ")
                  : `<span class="meter-unit">—</span>`;
                return `
                  <tr>
                    <td class="mono" style="font-weight:500;">${esc(t.tool)}</td>
                    <td><span class="tag-chip">${esc(t.family || "Other")}</span></td>
                    <td class="mono tabular"><strong>${fmtNum(t.count)}</strong></td>
                    <td class="mono meter-unit">${esc(deltaStr)}</td>
                    <td>${errPill}</td>
                    <td class="mono tabular meter-unit">${fmtK(t.est_tokens || 0)}</td>
                    <td>${errs}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    `
    : `<p class="meter-caption">No tool calls recorded in the last 7 days.</p>`;

  const loopsHtml = loops.length
    ? loops
        .map((a, idx) => {
          const sTitle = state.streamSafe ? `Session #${idx + 1} [Stream-Safe]` : a.title;
          return `
            <div class="session-callout" style="border-color:var(--warn-border);background:var(--warn-soft);">
              <div>
                <div><strong>▲ ${esc(a.tool)} called ${a.streak}× in a row</strong></div>
                <div class="meter-caption">${esc(sTitle)} — check Coach tab for a rule or helper skill to prevent retries.</div>
              </div>
              ${renderStatusPill("warn", `${a.streak}× streak`)}
            </div>
          `;
        })
        .join("")
    : `
      <div class="session-callout" style="border-color:var(--ok-border);background:var(--ok-soft);">
        <div>
          <strong>✓ Zero runaway tool loops in the last 7 days</strong>
          <div class="meter-caption">No conversation called the same tool 6+ times back-to-back across ${sessions.length} recent sessions.</div>
        </div>
        ${renderStatusPill("ok", "Clean")}
      </div>
    `;

  const liveSync = state.data.quota_meta?.live_sync || null;
  const syncStatusHtml = liveSync
    ? `<span><strong>Live Quota Sync:</strong> Last synced ${liveSync.age_mins}m ago via <code>agy usage --json</code>${liveSync.stale ? ` ${renderStatusPill("warn", "Stale (>6h)")}` : ` ${renderStatusPill("ok", "Active")}`}</span>`
    : `<span class="meter-caption"><strong>Live Quota Sync:</strong> Not synced yet — manual Calibrate ceilings active until you sync with <code>agy usage</code>.</span>`;

  root.innerHTML = `
    <div class="stack-md">
      <div class="quota-sync-bar tm-live-only">
        <div>${syncStatusHtml}</div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="usageQuotaSyncBtn" ${canAct && !state.quotaSyncLoading ? "" : "disabled"}>${state.quotaSyncLoading ? "Syncing (agy usage)..." : "↻ Sync Live Quota (agy usage)"}</button>
        </div>
      </div>

      <div class="grid-3">${winCardsHtml}</div>
      ${claudeCardsHtml ? `<div class="grid-2">${claudeCardsHtml}</div>` : ""}

      <div class="grid-2">
        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">7-Day Daily Credit Spend</h2>
              ${renderInfoBtn("daily_chart")}
            </div>
            <span class="tag-chip tabular">${fmtNum(state.data.active_convs_7d || 0)} active chats (7d)</span>
          </div>
          <p class="so-what">So what: Tall spikes usually come from long chats on 1.0x Pro tiers without running <code>/compact</code>.</p>
          <div class="chart-7d">${dailyBarsHtml}</div>
        </div>

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Model Split &amp; Dual-Pool Balance</h2>
              ${renderInfoBtn("model_split")}
            </div>
            ${
              savings > 0
                ? renderStatusPill("warn", `~${savings.toFixed(2)} cr saveable`)
                : renderStatusPill("ok", "Routing optimal")
            }
          </div>
          <p class="so-what">So what: Shifting routine edits to Carbon (0.25x) or Claude Sonnet stretches your 5-hour Gemini tank 4×.</p>
          <div class="hbar-stack">${modelsHtml}</div>
        </div>
      </div>

      <div class="card-panel">
        <div class="panel-head">
          <div class="panel-title-row">
            <h2 class="panel-title">7-Day Token Mix &amp; Cache Reuse</h2>
            ${renderInfoBtn("token_mix")}
          </div>
          ${renderStatusPill(cacheHitOverall >= 70 ? "ok" : "warn", `${cacheHitOverall}% Cache Hit`)}
        </div>
        <p class="so-what">So what: High cache reuse (70%+) means Antigravity is recycling conversation memory cheaply instead of re-reading from scratch.</p>
        <div class="tok-bar" style="height:10px;margin-bottom:10px;">
          <div class="tok-seg-fresh" style="width:${pFresh}%"></div>
          <div class="tok-seg-cache" style="width:${pCache}%"></div>
          <div class="tok-seg-out" style="width:${pOut}%"></div>
        </div>
        <div class="tok-legend">
          <span><i class="legend-swatch swatch-fresh"></i>Fresh Input: <strong>${fmtK(totFresh)}</strong> (${pFresh}%)</span>
          <span><i class="legend-swatch swatch-cache"></i>Cache Read: <strong>${fmtK(totCache)}</strong> (${pCache}%)</span>
          <span><i class="legend-swatch swatch-out"></i>Model Output: <strong>${fmtK(totOut)}</strong> (${pOut}%)</span>
        </div>
      </div>

      <div class="card-panel">
        <div class="panel-head">
          <div class="panel-title-row">
            <h2 class="panel-title">Actionable Tool Habits (Last 7 Days)</h2>
            ${renderInfoBtn("top_tools")}
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span class="tag-chip tabular">${fmtNum(thTotal)} calls · ${esc(thWowTxt)}</span>
            ${renderStatusPill(thFailRate >= 15 ? "crit" : thFailRate >= 6 ? "warn" : "ok", `${thFailRate}% errors`)}
            ${thWasted > 0 ? renderStatusPill("warn", `${thWasted} repeated calls`) : renderStatusPill("ok", "0 wasted repeats")}
          </div>
        </div>
        <p class="so-what">So what: Turns raw tool counts into error rates, repeated calls, token cost by family, and concrete better-tool swaps.</p>

        <div class="tool-hud-grid">
          <div>
            <div class="meter-caption" style="margin-bottom:6px;font-weight:600;">Read / Write / Exec / MCP / Agent Mix &amp; Est. Tokens</div>
            <div class="mix-grid">${mixStripHtml}</div>
          </div>
          <div>
            <div class="meter-caption" style="margin-bottom:6px;font-weight:600;">7-Day Tool Volume</div>
            <div class="mini-timeline">${toolTimelineHtml}</div>
          </div>
        </div>

        <div class="grid-2" style="margin-top:14px;">
          <div class="stack-sm">
            <div class="meter-caption" style="font-weight:600;">Recommended Tool Improvements</div>
            ${suggestionsHtml}
          </div>
          <div class="stack-sm">
            <div class="meter-caption" style="font-weight:600;">Loop Detector &amp; Retry Alerts</div>
            ${loopsHtml}
          </div>
        </div>

        <div style="margin-top:16px;">${toolsTableHtml}</div>
      </div>

      ${usgRenderCompactorCard(canAct)}
    </div>
  `;

  root.querySelectorAll("[data-cal-pool]").forEach((btn) => {
    btn.onclick = () =>
      openCalibrateModal(btn.dataset.calPool || "gemini", btn.dataset.calWin || "5h", onRefresh);
  });
  document.getElementById("usageQuotaSyncBtn")?.addEventListener("click", () => {
    syncLiveQuotaFlow(true, onRefresh);
  });
  document.getElementById("usgScanConvsBtn")?.addEventListener("click", async () => {
    state.idleConvsLoading = true;
    renderUsage(onRefresh);
    try {
      const res = await fetchIdleConversations(20, "size");
      state.idleConvsData = res;
      state.idleConvsSelected = new Set();
    } catch (err) {
      showToast(err.message || "Failed to scan idle conversations");
    } finally {
      state.idleConvsLoading = false;
      renderUsage(onRefresh);
    }
  });
  root.querySelectorAll("[data-conv-check]").forEach((cb) => {
    cb.onchange = () => {
      const cid = cb.dataset.convCheck;
      if (!cid) return;
      if (cb.checked) state.idleConvsSelected.add(cid);
      else state.idleConvsSelected.delete(cid);
      const compactBtn = document.getElementById("usgCompactBtn");
      const count = state.idleConvsSelected.size;
      if (compactBtn) {
        compactBtn.disabled = count === 0;
        compactBtn.textContent = `Preview & Compact Selected (${count})`;
      }
    };
  });
  document.getElementById("usgCompactBtn")?.addEventListener("click", () => {
    const ids = [...(state.idleConvsSelected || [])];
    if (!ids.length) return;
    previewAndApplyAction("conversations.compact", { ids }, "Compacted conversations", async () => {
      try {
        state.idleConvsData = await fetchIdleConversations(20, "size");
        state.idleConvsSelected = new Set();
      } catch (_e) {
        // Ignore rescan error after compact
      }
      if (onRefresh) await onRefresh();
    });
  });
}
