// AGY Dashboard v3 — Home Tab (Layout B: Focus Cards — 2-Column Action-First Split)

import { state, getOpenPlaybookCards, setWelcomeDismissed, toggleCoachCardState } from "./state.js";
import {
  esc,
  fmtK,
  fmtNum,
  fmtAge,
  maskSessionTitle,
  renderStatusPill,
  renderTickMeter,
  renderInfoBtn,
  copyToClipboard,
  showToast,
} from "./util.js";
import { activateTab, openSkillModalBySlug } from "./ui.js";
import { actionsEnabled, applyCoachRuleFlow, openCalibrateModal, updateTipFlow, syncLiveQuotaFlow } from "./actions.js";
import { tmStagePrompt } from "./terminal.js";

function buildHeadline(w5, ctx, openCards) {
  if (ctx && ctx.state !== "compacted_pending" && ctx.status === "critical") {
    return {
      status: "critical",
      pill: "◆ Compact needed",
      title: `Your chat whiteboard is ${ctx.pct}% full (${fmtK(ctx.context_tokens)} tokens).`,
      sub: "Run /compact in Antigravity before your next big prompt so every turn stays fast and light.",
    };
  }
  if (w5 && w5.status === "critical") {
    return {
      status: "critical",
      pill: `◆ 5h Fuel ${w5.pct}%`,
      title: "Your 5-hour Gemini burst tank is above 85%.",
      sub: "Switch pure-code work to Claude Sonnet (separate quota pool) or Gemini 4 Carbon (4× lighter).",
    };
  }
  if (w5 && w5.status === "warn") {
    return {
      status: "warn",
      pill: `▲ 5h Fuel ${w5.pct}%`,
      title: "5-hour Gemini burst fuel crossed 70% — good time to pace model tiers.",
      sub: `You still have ${w5.remaining.toFixed(1)} cr left in this 5-hour window, plus your separate Claude pool.`,
    };
  }
  if (openCards.length > 0) {
    return {
      status: "healthy",
      pill: "✓ Fuel healthy",
      title: `Fuel & whiteboard look healthy — ${openCards.length} habit upgrade${openCards.length === 1 ? "" : "s"} ready to review.`,
      sub: "Start with the top coaching card below to save tokens and prevent repeat friction.",
    };
  }
  return {
    status: "healthy",
    pill: "✓ All clear",
    title: "Plenty of subscription fuel and zero recurring friction alerts.",
    sub: "Keep building — your context hygiene and model tier routing look sharp.",
  };
}

function kindLabel(kind) {
  if (kind === "rule") return "Rule Upgrade";
  if (kind === "underused_skill") return "Installed Skill";
  if (kind === "new_skill") return "Starter Skill";
  return "Efficiency Habit";
}

function impactPill(impact) {
  if (impact === "high") return renderStatusPill("crit", "High impact");
  if (impact === "med") return renderStatusPill("warn", "Medium impact");
  return renderStatusPill("ok", "Quick win");
}

function renderWhiteboardCard(ctx) {
  if (!ctx) {
    return `
      <div class="card-panel card-panel-sm">
        <div class="panel-head">
          <div class="panel-title-row">
            <h3 class="panel-title">Chat Whiteboard</h3>
            ${renderInfoBtn("whiteboard_ctx")}
          </div>
          ${renderStatusPill("ok", "Idle")}
        </div>
        <p class="meter-caption">No recent conversation context measured yet.</p>
      </div>
    `;
  }

  const isPending = ctx.state === "compacted_pending";
  const pill = isPending
    ? renderStatusPill("ok", "Compacted · Measuring")
    : ctx.status === "critical"
    ? renderStatusPill("crit", `Critical ${ctx.pct}%`)
    : ctx.status === "warn"
    ? renderStatusPill("warn", `Warm ${ctx.pct}%`)
    : renderStatusPill("ok", "Plenty of room");

  let compactionNote = "";
  if (isPending) {
    const atTxt = ctx.compacted_at ? ` at ${esc(ctx.compacted_at)}` : "";
    compactionNote = `
      <div class="session-callout" style="margin-top:8px;border-color:var(--ok-border);background:var(--ok-soft);">
        <span><strong>✓ Compacted${atTxt}:</strong> ${fmtK(ctx.compacted_before || ctx.context_tokens)} → new size measured after your next message.</span>
      </div>
    `;
  } else if (ctx.last_compaction && ctx.last_compaction.saved_pct > 0) {
    compactionNote = `
      <div class="meter-caption" style="margin-top:4px;color:var(--ok);font-weight:500;">
        ✓ Last <code>/compact</code> saved ${ctx.last_compaction.saved_pct}% (${fmtK(ctx.last_compaction.before)} → ${fmtK(ctx.last_compaction.after)})
      </div>
    `;
  }

  const displayPct = isPending ? 25 : ctx.pct;

  return `
    <div class="card-panel card-panel-sm">
      <div class="panel-head">
        <div class="panel-title-row">
          <h3 class="panel-title">Chat Whiteboard</h3>
          ${renderInfoBtn("whiteboard_ctx")}
        </div>
        ${pill}
      </div>
      <p class="so-what" style="margin-bottom:10px;">How full your active chat memory is before <code>/compact</code> pays off.</p>
      <div class="meter-block">
        <div class="meter-figure">
          <span class="meter-big">${fmtK(ctx.context_tokens)} <span class="meter-unit">/ ${fmtK(ctx.soft_limit)} soft limit</span></span>
          <span class="meter-unit">${fmtK(ctx.fresh_tokens)} fresh + ${fmtK(ctx.cache_tokens)} cache</span>
        </div>
        ${renderTickMeter(displayPct, isPending ? "ok" : ctx.status)}
        <div class="meter-caption">${esc(ctx.advice)}</div>
        ${compactionNote}
      </div>
      <div style="margin-top:10px;display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
        <span class="meter-unit mono">Session ${esc(ctx.session_id)}</span>
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm tm-live-only" data-stage-cmd="/compact">▶ Stage /compact</button>
          <button type="button" class="btn btn-sm" data-copy-cmd="/compact">Copy /compact</button>
        </div>
      </div>
    </div>
  `;
}

function renderHomeHabitsStrip(hs) {
  if (!hs || typeof hs.score !== "number") return "";
  const deltaTxt =
    hs.delta === null || hs.delta === undefined
      ? "First 7d baseline"
      : hs.delta > 0
      ? `▲ +${hs.delta} vs last week`
      : hs.delta < 0
      ? `▼ ${hs.delta} vs last week`
      : "Steady vs last week";
  const pillStatus = hs.status === "critical" ? "crit" : hs.status === "warn" ? "warn" : "ok";
  const pillarsHtml = (hs.pillars || [])
    .map((p) => {
      const pct = Math.round((p.score / Math.max(1, p.max)) * 100);
      const cls = p.status === "critical" ? "is-crit" : p.status === "warn" ? "is-warn" : "is-ok";
      return `
        <div class="pillar-mini">
          <div class="pillar-mini-head">
            <span>${esc(p.label)}</span>
            <strong class="mono tabular">${p.score}/${p.max}</strong>
          </div>
          <div class="pillar-track"><div class="pillar-fill ${cls}" style="width:${pct}%"></div></div>
        </div>
      `;
    })
    .join("");

  return `
    <div class="card-panel card-panel-sm">
      <div class="panel-head">
        <div class="panel-title-row">
          <h3 class="panel-title">AI Habits Score</h3>
          ${renderInfoBtn("habits_score")}
        </div>
        ${renderStatusPill(pillStatus, `${hs.score}/100`)}
      </div>
      <div class="habits-rail-meta">
        <span class="meter-caption">${esc(deltaTxt)} · ${fmtNum(hs.sessions_7d || 0)} chats (7d)</span>
        <button type="button" class="btn btn-sm" data-goto-tab="coach">Details →</button>
      </div>
      <div class="pillar-mini-grid">${pillarsHtml}</div>
    </div>
  `;
}

function renderHomeTipCard(tipPayload) {
  if (!tipPayload) return "";
  const lt = state.localTipState;
  const mutedAll = tipPayload.muted_all || lt.mutedAll;
  const tip = tipPayload.tip;
  const isLocallyHidden = tip && (lt.completed.includes(tip.id) || lt.muted.includes(tip.id) || lt.skipped.includes(tip.id));

  if (mutedAll) {
    return `
      <div class="card-panel card-panel-sm tip-card-muted">
        <div class="panel-head" style="margin-bottom:0;">
          <span class="meter-caption">Daily tips are muted (${tipPayload.completed_count || 0} completed).</span>
          <button type="button" class="btn btn-sm" data-tip-op="unmute_all">Show Daily Tips</button>
        </div>
      </div>
    `;
  }
  if (!tip || isLocallyHidden) return "";

  return `
    <div class="card-panel card-panel-sm tip-card">
      <div class="panel-head">
        <div class="panel-title-row">
          <span class="tag-chip">${esc(tip.category || "Daily Tip")}</span>
          <h3 class="panel-title">Tip of the Day</h3>
          ${renderInfoBtn("tip_of_day")}
        </div>
        <span class="meter-unit mono">${tipPayload.completed_count || 0}/${tipPayload.total_tips || 0} done</span>
      </div>
      <div class="action-title" style="margin-bottom:4px;">${esc(tip.title)}</div>
      <p class="action-why" style="margin-bottom:4px;">${esc(tip.why)}</p>
      <p class="meter-caption" style="margin-bottom:10px;"><strong>How it helps:</strong> ${esc(tip.how_it_helps)}</p>
      <div class="action-foot">
        <button type="button" class="btn btn-primary btn-sm tm-live-only" data-tip-stage="${esc(tip.try_prompt || "")}">▶ Send to Terminal</button>
        <button type="button" class="btn btn-sm" data-tip-try="${esc(tip.try_prompt || "")}">Copy Prompt</button>
        ${tip.skill_slug ? `<button type="button" class="btn btn-sm" data-home-skill="${esc(tip.skill_slug)}">Preview Skill</button>` : ""}
        <button type="button" class="btn btn-sm" data-tip-op="complete" data-tip-id="${esc(tip.id)}">✓ Complete</button>
        <button type="button" class="btn btn-sm" data-tip-op="skip" data-tip-id="${esc(tip.id)}">Skip</button>
        <button type="button" class="btn btn-sm" data-tip-op="mute_all" title="Mute all daily tips">Mute</button>
      </div>
    </div>
  `;
}

function hmRenderWelcomeCard(canAct) {
  if (state.welcomeDismissed) return "";
  return `
    <section class="card-panel welcome-card" aria-label="Welcome quick-start guide">
      <div class="panel-head" style="margin-bottom:6px;">
        <div class="panel-title-row">
          <h2 class="panel-title">Welcome to AGY Dashboard v3</h2>
          <span class="tag-chip">3-Step Quick Start</span>
        </div>
        <button type="button" class="btn btn-sm" id="dismissWelcomeBtn" aria-label="Dismiss welcome guide">Dismiss ✕</button>
      </div>
      <p class="so-what" style="margin-bottom:12px;">Three quick steps to get the most out of your Gemini Neon / Carbon / Hydrogen and Claude subscriptions.</p>
      <div class="welcome-steps-grid">
        <div class="action-card">
          <div class="action-title">1. Calibrate Quota</div>
          <p class="action-why">Run <code>/usage</code> in Antigravity once, then match your 5-hour &amp; weekly gauges to your plan.</p>
          <div class="action-foot">
            <button type="button" class="btn btn-primary btn-sm" data-home-cal-pool="gemini" data-home-cal-win="5h" ${canAct ? "" : 'disabled title="Live mode only"'}>Calibrate Quota</button>
          </div>
        </div>
        <div class="action-card">
          <div class="action-title">2. Meet Whiteboard &amp; /compact</div>
          <p class="action-why">Context is your chat whiteboard. Past 70% (~105K tok), run <code>/compact</code> to shrink token burn by 60–75%.</p>
          <div class="action-foot">
            <button type="button" class="btn btn-primary btn-sm tm-live-only" data-stage-cmd="/compact">▶ Stage /compact</button>
            <button type="button" class="btn btn-sm" data-copy-cmd="/compact">Copy /compact</button>
          </div>
        </div>
        <div class="action-card">
          <div class="action-title">3. Try Your #1 Coach Fix</div>
          <p class="action-why">Copy an evidence-backed prompt below or apply a permanent rule to <code>GEMINI.md</code> with 1-click Undo.</p>
          <div class="action-foot">
            <button type="button" class="btn btn-sm" data-goto-tab="coach">Open Coach →</button>
          </div>
        </div>
      </div>
    </section>
  `;
}

export function renderHome(onStateChange, onLiveRefresh) {
  const root = document.getElementById("panel-home");
  if (!root) return;
  const refreshCb = onLiveRefresh || onStateChange;
  const canAct = actionsEnabled();

  const windows = state.data.windows || [];
  const claudeWindows = state.data.claude_windows || [];
  const w5 = windows.find((w) => w.key === "5h") || { used: 0, limit: 22.03, remaining: 22.03, pct: 0, turns: 0, status: "healthy" };
  const w7 = windows.find((w) => w.key === "7d") || { used: 0, limit: 634.4, remaining: 634.4, pct: 0, turns: 0, status: "healthy" };
  const cw7 = claudeWindows.find((w) => w.key === "7d") || null;
  const ctx = state.data.active_ctx;
  const openCards = getOpenPlaybookCards();
  const topActions = openCards.slice(0, 3);
  const recentSessions = (state.data.sessions || []).slice(0, 3);

  const claudeModels = (state.data.model_breakdown || []).filter((m) => m.tier === "Claude / GPT Pool");
  const claudeTurns7d = cw7 ? Number(cw7.turns || 0) : claudeModels.reduce((acc, m) => acc + Number(m.turns || 0), 0);

  const hero = buildHeadline(w5, ctx, openCards);

  const renderApplyBtn = (c) => {
    if (c.kind !== "rule" && c.kind !== "underused_skill") return "";
    if (c.already_covered) return "";
    if (!canAct) {
      return `<button type="button" class="btn btn-sm" disabled title="Live mode only — run agy_dashboard.py --serve">Apply (Live mode only)</button>`;
    }
    return `<button type="button" class="btn btn-sm" data-home-apply="${esc(c.id)}">Apply to GEMINI.md</button>`;
  };

  const actionsHtml = topActions.length
    ? topActions
        .map(
          (c) => `
          <article class="action-card" data-card-id="${esc(c.id)}">
            <div class="action-head">
              <div>
                <div style="margin-bottom:4px;display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                  <span class="tag-chip">${esc(kindLabel(c.kind))}</span>
                  ${impactPill(c.impact)}
                </div>
                <div class="action-title">${esc(c.title)}</div>
              </div>
            </div>
            <p class="action-why">${esc(c.why)}</p>
            <div class="action-foot">
              <button type="button" class="btn btn-primary btn-sm tm-live-only" data-home-stage="${esc(c.id)}">▶ Send to Terminal</button>
              <button type="button" class="btn btn-sm" data-home-copy="${esc(c.id)}">Copy AGY Prompt</button>
              ${c.skill_slug ? `<button type="button" class="btn btn-sm" data-home-skill="${esc(c.skill_slug)}">Preview Skill</button>` : ""}
              ${renderApplyBtn(c)}
              <button type="button" class="btn btn-sm" data-home-done="${esc(c.id)}">✓ Done</button>
            </div>
          </article>
        `
        )
        .join("")
    : `
      <div class="action-card">
        <div class="action-head">
          <div class="action-title">No urgent habit fixes right now</div>
          ${renderStatusPill("ok", "Clean 14-day scan")}
        </div>
        <p class="action-why">Your recent sessions didn't trigger repeated retry loops, un-compacted 150K+ bloat, or uncovered error rules. Explore your installed Skills library to try a new workflow.</p>
        <div class="action-foot">
          <button type="button" class="btn btn-primary btn-sm" data-goto-tab="skills">Explore Skills</button>
        </div>
      </div>
    `;

  const sessionsHtml = recentSessions.length
    ? recentSessions
        .map((s, idx) => {
          const hasSavings = Number(s.coach?.savings_cr || 0) > 0;
          const pill = hasSavings
            ? renderStatusPill("warn", `Save ~${s.coach.savings_cr.toFixed(2)} cr`)
            : renderStatusPill("ok", "Well-matched model");
          return `
            <div class="session-row ${s.active ? "is-live" : ""}">
              <div class="session-head">
                <div>
                  <div class="session-title">${esc(maskSessionTitle(s, idx))}</div>
                  <div class="session-meta">
                    <span>${esc(fmtAge(s))}</span>
                    <span>Model: <strong>${esc(s.primary_model)}</strong></span>
                    <span>${fmtNum(s.turns)} turns · ${s.credits.toFixed(2)} cr</span>
                    <span>Cache hit ${s.cache_hit_pct}%</span>
                  </div>
                </div>
                ${pill}
              </div>
              <div class="meter-caption">
                <strong>Coach:</strong> ${esc(s.coach?.recommended || "")} — ${esc(s.coach?.reason || "")}
              </div>
              ${
                s.needs_attention && s.skill_hints && s.skill_hints.length
                  ? `<div class="try-row"><span>Try next time:</span>${s.skill_hints
                      .map((h) => `<button type="button" class="try-chip" data-home-skill="${esc(h.slug)}" title="${esc(h.why || "")}">/${esc(h.slug)}</button>`)
                      .join("")}</div>`
                  : ""
              }
            </div>
          `;
        })
        .join("")
    : `<p class="meter-caption">No recent Antigravity sessions recorded yet.</p>`;

  const w5StatusLabel =
    w5.status === "critical" ? `Critical ${w5.pct}%` : w5.status === "warn" ? `Pacing ${w5.pct}%` : `Plenty of room · ${w5.pct}%`;
  const w7StatusLabel =
    w7.status === "critical" ? `Critical ${w7.pct}%` : w7.status === "warn" ? `Halfway+ ${w7.pct}%` : `Healthy · ${w7.pct}%`;
  const liveSync = state.data.quota_meta?.live_sync || null;
  const w5LiveMeta = w5.live_synced
    ? `✓ Live${w5.reset_in ? ` · Resets in ${esc(w5.reset_in)}` : ""}${liveSync ? ` · Synced ${liveSync.age_mins}m ago` : ""}`
    : `${fmtNum(w5.turns)} turns (${fmtK(w5.tokens)} tok) in the last 5h.`;
  const w7LiveNote = w7.live_synced && w7.reset_in ? ` · Gemini resets in ${esc(w7.reset_in)}` : "";
  const cw7LiveNote = cw7 && cw7.live_synced ? ` · ${cw7.live_remaining_pct}% left` : "";

  root.innerHTML = `
    <div class="hero-banner">
      <div>
        <div class="hero-headline">${esc(hero.title)}</div>
        <div class="hero-sub">${esc(hero.sub)}</div>
      </div>
      ${renderStatusPill(hero.status, hero.pill.replace(/^[✓▲◆]\s*/, ""))}
    </div>

    ${hmRenderWelcomeCard(canAct)}

    <div class="split-focus">
      <!-- Primary 65% Action & Story Column -->
      <div class="stack-md">
        ${renderHomeTipCard(state.data.tip_of_the_day)}

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Do This Next</h2>
              ${renderInfoBtn("do_this_next")}
            </div>
            <button type="button" class="btn btn-sm" data-goto-tab="coach">All ${openCards.length} Coach tips →</button>
          </div>
          <p class="so-what">Highest-leverage habit tweaks from your last ${state.data.coach_lookback_days || 14} days — paste into AGY to save credits and retries.</p>
          <div class="stack-sm">${actionsHtml}</div>
        </div>

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Recent Sessions at a Glance</h2>
            </div>
            <button type="button" class="btn btn-sm" data-goto-tab="coach">Full breakdown →</button>
          </div>
          <p class="so-what">Did your latest chats pick the right model tier and load helpful skills?</p>
          <div class="stack-sm">${sessionsHtml}</div>
        </div>
      </div>

      <!-- Sticky 35% Fuel & Whiteboard HUD Rail -->
      <aside class="rail-sticky" aria-label="Subscription fuel and chat whiteboard meters">
        ${renderHomeHabitsStrip(state.data.habits_score)}

        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <div class="panel-title-row">
              <h3 class="panel-title">5-Hour Burst Fuel</h3>
              ${renderInfoBtn("burst_5h")}
            </div>
            ${renderStatusPill(w5.status, w5StatusLabel)}
          </div>
          <p class="so-what" style="margin-bottom:10px;">Short-term Gemini sprint tank. Resets continuously as turns age past 5 hours.</p>
          <div class="meter-block">
            <div class="meter-figure">
              <span class="meter-big">${w5.used.toFixed(2)} <span class="meter-unit">/ ${w5.limit.toFixed(1)} est. cr</span></span>
              <span class="meter-unit">${w5.remaining.toFixed(2)} cr left</span>
            </div>
            ${renderTickMeter(w5.pct, w5.status)}
            <div class="meter-caption">${w5LiveMeta}</div>
          </div>
          <div style="margin-top:8px;display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm tm-live-only" data-home-quota-sync="1" ${state.quotaSyncLoading ? "disabled" : ""}>${state.quotaSyncLoading ? "Syncing..." : "↻ Sync Live Quota"}</button>
            ${canAct ? `<button type="button" class="btn btn-sm" data-home-cal-pool="gemini" data-home-cal-win="5h">Calibrate</button>` : `<button type="button" class="btn btn-sm" disabled title="Live mode only">Calibrate</button>`}
          </div>
        </div>

        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <div class="panel-title-row">
              <h3 class="panel-title">7-Day Weekly Pools</h3>
              ${renderInfoBtn("weekly_7d")}
            </div>
            ${renderStatusPill(w7.status, w7StatusLabel)}
          </div>
          <p class="so-what" style="margin-bottom:10px;">Gemini weekly marathon tank + separate Claude/GPT activity.</p>
          <div class="meter-block">
            <div class="meter-figure">
              <span class="meter-big">${w7.used.toFixed(1)} <span class="meter-unit">/ ${w7.limit.toFixed(0)} est. cr</span></span>
              <span class="meter-unit">${w7.remaining.toFixed(1)} cr left</span>
            </div>
            ${renderTickMeter(w7.pct, w7.status)}
            <div class="meter-caption">
              Gemini pool: ${fmtNum(w7.turns)} turns${w7LiveNote} · Claude/GPT pool: <strong>${fmtNum(claudeTurns7d)} turns</strong>${cw7 && cw7.pct !== null ? ` (${cw7.pct}%${cw7LiveNote})` : cw7 ? ` (${fmtK(cw7.used_tokens)} est. tok · uncalibrated)` : " (0 Gemini cr)"}.
            </div>
          </div>
          <div style="margin-top:8px;display:flex;justify-content:flex-end;gap:6px;">
            ${canAct ? `<button type="button" class="btn btn-sm" data-home-cal-pool="gemini" data-home-cal-win="7d">Calibrate Gemini</button>` : ""}
            ${canAct ? `<button type="button" class="btn btn-sm" data-home-cal-pool="claude" data-home-cal-win="7d">Calibrate Claude</button>` : ""}
          </div>
        </div>

        ${renderWhiteboardCard(ctx)}
      </aside>
    </div>
  `;

  root.querySelectorAll("[data-goto-tab]").forEach((btn) => {
    btn.onclick = () => activateTab(btn.dataset.gotoTab, true);
  });
  root.querySelectorAll("[data-copy-cmd]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.copyCmd, `Copied ${btn.dataset.copyCmd}`);
  });
  root.querySelectorAll("[data-stage-cmd]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.stageCmd);
  });
  root.querySelectorAll("[data-home-skill]").forEach((btn) => {
    btn.onclick = () => openSkillModalBySlug(btn.dataset.homeSkill);
  });
  root.querySelectorAll("[data-home-stage]").forEach((btn) => {
    btn.onclick = () => {
      const card = (state.data.coach_playbook || []).find((c) => c.id === btn.dataset.homeStage);
      if (card) tmStagePrompt(card.agy_prompt);
    };
  });
  root.querySelectorAll("[data-home-copy]").forEach((btn) => {
    btn.onclick = () => {
      const card = (state.data.coach_playbook || []).find((c) => c.id === btn.dataset.homeCopy);
      if (card) copyToClipboard(card.agy_prompt, "Copied AGY prompt — paste into Antigravity");
    };
  });
  root.querySelectorAll("[data-home-apply]").forEach((btn) => {
    btn.onclick = () => applyCoachRuleFlow(btn.dataset.homeApply, refreshCb);
  });
  root.querySelectorAll("[data-home-cal-pool]").forEach((btn) => {
    btn.onclick = () =>
      openCalibrateModal(btn.dataset.homeCalPool || "gemini", btn.dataset.homeCalWin || "5h", refreshCb);
  });
  root.querySelectorAll("[data-home-quota-sync]").forEach((btn) => {
    btn.onclick = () => syncLiveQuotaFlow(false, refreshCb);
  });
  root.querySelectorAll("[data-home-done]").forEach((btn) => {
    btn.onclick = () => {
      toggleCoachCardState(btn.dataset.homeDone, "applied");
      showToast("Marked action as done ✓");
      if (onStateChange) onStateChange();
    };
  });
  root.querySelectorAll("[data-tip-stage]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.tipStage);
  });
  root.querySelectorAll("[data-tip-try]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.tipTry, "Copied prompt — paste into Antigravity");
  });
  root.querySelectorAll("[data-tip-op]").forEach((btn) => {
    btn.onclick = () => updateTipFlow(btn.dataset.tipOp, btn.dataset.tipId || "", refreshCb);
  });
  document.getElementById("dismissWelcomeBtn")?.addEventListener("click", () => {
    setWelcomeDismissed(true);
    showToast("Welcome guide dismissed — replay anytime from Glossary ?");
    if (onStateChange) onStateChange();
    else renderHome(onStateChange, onLiveRefresh);
  });
}
