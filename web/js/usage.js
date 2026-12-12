// AGY Dashboard v3 — Usage Tab (Rolling Windows, 7-Day Spend, Model Split, Token Mix, Top Tools & Loops)

import { state } from "./state.js";
import {
  esc,
  fmtK,
  fmtNum,
  renderStatusPill,
  renderTickMeter,
  renderInfoBtn,
} from "./util.js";
import { actionsEnabled, openCalibrateModal } from "./actions.js";

export function renderUsage(onRefresh) {
  const root = document.getElementById("panel-usage");
  if (!root) return;
  const canAct = actionsEnabled();

  const windows = state.data.windows || [];
  const claudeWindows = state.data.claude_windows || [];
  const daily = state.data.daily_7d || [];
  const models = state.data.model_breakdown || [];
  const tools = state.data.top_tools || [];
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
              <span class="meter-unit">${w.remaining.toFixed(2)} cr left</span>
            </div>
            ${renderTickMeter(w.pct, w.status)}
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;">
              <span class="meter-caption">${fmtNum(w.turns)} turns · ${fmtK(w.tokens)} est. tokens</span>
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
      const stTxt = !calibrated
        ? "Not calibrated yet"
        : cw.status === "critical"
        ? `Critical ${cw.pct}%`
        : cw.status === "warn"
        ? `Warm ${cw.pct}%`
        : `Healthy ${cw.pct}%`;
      const pillKind = !calibrated ? "ok" : cw.status;
      return `
        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">${esc(cw.label)}</h2>
              ${renderInfoBtn("weekly_7d")}
            </div>
            ${calibrated ? renderStatusPill(pillKind, stTxt) : `<span class="tag-chip">${esc(stTxt)}</span>`}
          </div>
          <p class="so-what" style="margin-bottom:10px;">Separate Claude / GPT quota pool tracked in estimated tokens.</p>
          <div class="meter-block">
            <div class="meter-figure">
              <span class="meter-big">${fmtK(cw.used_tokens)} <span class="meter-unit">${calibrated ? `/ ${fmtK(cw.limit_tokens)} est. tok` : "est. tokens used"}</span></span>
              <span class="meter-unit">${calibrated ? `${fmtK(cw.remaining_tokens)} est. left` : `${fmtNum(cw.turns)} turns`}</span>
            </div>
            ${
              calibrated
                ? renderTickMeter(cw.pct, cw.status)
                : `<div class="meter-caption">Run <code>/usage</code> in Antigravity and click <strong>Calibrate</strong> to set your estimated ceiling.</div>`
            }
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:4px;">
              <span class="meter-caption">${fmtNum(cw.turns)} turns · ${esc(cw.sub)}</span>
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

  const maxToolCount = Math.max(1, ...tools.map((t) => Number(t.count || 0)));
  const toolsHtml = tools.length
    ? tools
        .slice(0, 8)
        .map((t) => {
          const w = Math.max(5, Math.round((t.count / maxToolCount) * 100));
          return `
            <div class="hbar-item">
              <div class="hbar-meta">
                <span class="mono">${esc(t.tool)}</span>
                <span class="mono meter-unit">${fmtNum(t.count)} calls</span>
              </div>
              <div class="hbar-rail"><div class="hbar-bar" style="width:${w}%"></div></div>
            </div>
          `;
        })
        .join("")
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

  root.innerHTML = `
    <div class="stack-md">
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

      <div class="grid-2">
        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Top Tools (Last 7 Days)</h2>
              ${renderInfoBtn("top_tools")}
            </div>
            <span class="tag-chip">Actionable Tool Habits in v3.2</span>
          </div>
          <p class="so-what">So what: Heavy <code>run_command</code> or <code>read_file</code> counts can often be replaced by dedicated MCP analyzers or targeted search.</p>
          <div class="hbar-stack">${toolsHtml}</div>
        </div>

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Loop Detector &amp; Retry Alerts</h2>
              ${renderInfoBtn("top_tools")}
            </div>
          </div>
          <p class="so-what">So what: Flags 6+ consecutive calls to one tool — a sign the agent got stuck and needs a clearer rule or skill.</p>
          <div class="stack-sm">${loopsHtml}</div>
        </div>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-cal-pool]").forEach((btn) => {
    btn.onclick = () =>
      openCalibrateModal(btn.dataset.calPool || "gemini", btn.dataset.calWin || "5h", onRefresh);
  });
}
