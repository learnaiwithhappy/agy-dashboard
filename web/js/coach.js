// AGY Dashboard v3.2 — Coach Tab (AI Habits Score, Playbook, Session Stories, Swarm Traces, Tip of the Day)

import { state, toggleCoachCardState } from "./state.js";
import {
  esc,
  fmtK,
  fmtNum,
  fmtAge,
  maskSessionTitle,
  renderStatusPill,
  renderInfoBtn,
  copyToClipboard,
  showToast,
} from "./util.js";
import { openSkillModalBySlug } from "./ui.js";
import { actionsEnabled, applyCoachRuleFlow, updateTipFlow } from "./actions.js";
import { tmStagePrompt, tmResumeSession } from "./terminal.js";

const KIND_LABELS = {
  rule: "Rule (GEMINI.md)",
  new_skill: "New Skill Idea",
  underused_skill: "Underused Skill",
  efficiency: "Efficiency Habit",
};

const SESSION_TAG_DEFS = [
  ["all", "All"],
  ["model-tier", "Model Tier"],
  ["context-bloat", "Context Bloat"],
  ["retries", "Retries"],
  ["loop", "Tool Loop"],
  ["missed-skill", "Missed Skill"],
];

function renderEvidenceList(card) {
  return (card.evidence || [])
    .map((ev, idx) => {
      if (state.streamSafe) {
        const safeDetail = card.signal === "corrections" ? "user correction (masked in Stream-Safe)" : esc(ev.detail);
        return `<li>Session #${idx + 1} — ${safeDetail}</li>`;
      }
      return `<li><code>${esc(ev.session_id)}</code> ${esc(ev.title)} — ${esc(ev.detail)}</li>`;
    })
    .join("");
}

function renderHabitsScoreCard(hs, cards, canAct) {
  if (!hs || typeof hs.score !== "number") return "";
  const pillStatus = hs.status === "critical" ? "crit" : hs.status === "warn" ? "warn" : "ok";
  const deltaBadge =
    hs.delta === null || hs.delta === undefined
      ? `<span class="tag-chip">First 7-day baseline</span>`
      : hs.delta > 0
      ? renderStatusPill("ok", `▲ +${hs.delta} vs last week`)
      : hs.delta < 0
      ? renderStatusPill("warn", `▼ ${hs.delta} vs last week`)
      : `<span class="tag-chip">Steady vs last week (0)</span>`;

  const pillarsHtml = (hs.pillars || [])
    .map((p) => {
      const pct = Math.round((p.score / Math.max(1, p.max)) * 100);
      const cls = p.status === "critical" ? "is-crit" : p.status === "warn" ? "is-warn" : "is-ok";
      const stPill = p.status === "critical" ? "crit" : p.status === "warn" ? "warn" : "ok";
      return `
        <div class="pillar-card">
          <div class="panel-head" style="margin-bottom:4px;">
            <strong style="font-size:13px;">${esc(p.label)}</strong>
            ${renderStatusPill(stPill, `${p.score}/${p.max}`)}
          </div>
          <div class="pillar-track"><div class="pillar-fill ${cls}" style="width:${pct}%"></div></div>
          <div class="meter-caption" style="margin-top:6px;">${esc(p.summary)}</div>
          <div class="meter-unit mono" style="font-size:11px;margin-top:2px;">${esc(p.detail || "")}</div>
        </div>
      `;
    })
    .join("");

  const topActions = hs.top_actions || [];
  const topActionsHtml = topActions.length
    ? `
      <div class="habits-top-actions">
        <div class="meter-caption" style="font-weight:600;margin-bottom:6px;">Top ${topActions.length} Highest-Gain Actions</div>
        <div class="stack-sm">
          ${topActions
            .map((act) => {
              const linkedCard = act.card_id ? cards.find((c) => c.id === act.card_id) : null;
              const canApply =
                linkedCard &&
                (linkedCard.kind === "rule" || linkedCard.kind === "underused_skill") &&
                !linkedCard.already_covered;
              return `
                <div class="session-callout">
                  <div>
                    <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                      <span class="tag-chip">+${act.est_gain} pts · ${esc(act.pillar)}</span>
                      <strong>${esc(act.title)}</strong>
                    </div>
                    <div class="meter-caption" style="margin-top:2px;">${esc(act.why)}</div>
                  </div>
                  <div style="display:flex;gap:6px;flex-wrap:wrap;flex-shrink:0;">
                    ${
                      linkedCard
                        ? `<button type="button" class="btn btn-primary btn-sm tm-live-only" data-hs-stage="${esc(linkedCard.id)}">▶ Send to Terminal</button>
                           <button type="button" class="btn btn-sm" data-hs-copy="${esc(linkedCard.id)}">Copy Prompt</button>`
                        : ""
                    }
                    ${
                      canApply && canAct
                        ? `<button type="button" class="btn btn-sm" data-hs-apply="${esc(linkedCard.id)}">Apply</button>`
                        : ""
                    }
                  </div>
                </div>
              `;
            })
            .join("")}
        </div>
      </div>
    `
    : "";

  return `
    <div class="card-panel">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">AI Habits Score</h2>
          ${renderInfoBtn("habits_score")}
        </div>
        <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
          ${deltaBadge}
          ${renderStatusPill(pillStatus, `${hs.score} / 100`)}
        </div>
      </div>
      <div class="habits-hero-row">
        <div class="habits-score-badge status-${pillStatus}">
          <span class="habits-score-num tabular">${hs.score}</span>
          <span class="habits-score-den">/ 100</span>
        </div>
        <div>
          <div class="action-title">${esc(hs.verdict_title)}</div>
          <p class="so-what" style="margin-bottom:0;">${esc(hs.verdict_sub)}</p>
        </div>
      </div>
      <div class="pillar-grid">${pillarsHtml}</div>
      ${topActionsHtml}
    </div>
  `;
}

function renderCoachTipCard(tipPayload) {
  if (!tipPayload) return "";
  const lt = state.localTipState;
  const mutedAll = tipPayload.muted_all || lt.mutedAll;
  const tip = tipPayload.tip;
  const isLocallyHidden = tip && (lt.completed.includes(tip.id) || lt.muted.includes(tip.id) || lt.skipped.includes(tip.id));

  if (mutedAll) {
    return `
      <div class="card-panel card-panel-sm" style="margin-bottom:14px;">
        <div class="panel-head" style="margin-bottom:0;">
          <span class="meter-caption">Daily tips muted (${tipPayload.completed_count || 0} done).</span>
          <button type="button" class="btn btn-sm" data-coach-tip-op="unmute_all">Unmute</button>
        </div>
      </div>
    `;
  }
  if (!tip || isLocallyHidden) return "";

  return `
    <div class="card-panel card-panel-sm tip-card" style="margin-bottom:14px;">
      <div class="panel-head">
        <div class="panel-title-row">
          <h3 class="panel-title">Tip of the Day</h3>
          ${renderInfoBtn("tip_of_day")}
        </div>
        <span class="tag-chip">${esc(tip.category || "Tip")}</span>
      </div>
      <div class="action-title" style="font-size:14px;margin-bottom:4px;">${esc(tip.title)}</div>
      <p class="meter-caption" style="margin-bottom:6px;">${esc(tip.why)}</p>
      <p class="meter-caption" style="margin-bottom:10px;"><strong>Helps by:</strong> ${esc(tip.how_it_helps)}</p>
      <div class="action-foot">
        <button type="button" class="btn btn-primary btn-sm tm-live-only" data-coach-tip-stage="${esc(tip.try_prompt || "")}">▶ Send to Terminal</button>
        <button type="button" class="btn btn-sm" data-coach-tip-try="${esc(tip.try_prompt || "")}">Copy Prompt</button>
        <button type="button" class="btn btn-sm" data-coach-tip-op="complete" data-coach-tip-id="${esc(tip.id)}">✓ Done</button>
        <button type="button" class="btn btn-sm" data-coach-tip-op="skip" data-coach-tip-id="${esc(tip.id)}">Skip</button>
        <button type="button" class="btn btn-sm" data-coach-tip-op="mute_all">Mute</button>
      </div>
    </div>
  `;
}

function renderSessionStoryCard(s, idx, canAct) {
  const tot = Math.max(1, s.input_tokens + s.cache_tokens + s.output_tokens);
  const pFresh = Math.round((s.input_tokens / tot) * 100);
  const pCache = Math.round((s.cache_tokens / tot) * 100);
  const pOut = Math.max(1, 100 - pFresh - pCache);
  const hasSavings = Number(s.coach?.savings_cr || 0) > 0;
  const story = Array.isArray(s.story_lines) ? s.story_lines : [];
  const tags = Array.isArray(s.friction_tags) ? s.friction_tags : [];
  const showTry = Boolean(s.needs_attention && s.skill_hints && s.skill_hints.length);

  const tryChipsHtml = showTry
    ? `
      <div class="try-row">
        <span>Try next time:</span>
        ${s.skill_hints
          .map((h) => {
            const key = `${s.id}::${h.slug}`;
            const isOpen = state.expandedTryKey === key;
            return `<button type="button" class="try-chip ${isOpen ? "is-open" : ""}" data-try-toggle="${esc(key)}" aria-expanded="${isOpen ? "true" : "false"}">/${esc(h.slug)} ${isOpen ? "▴" : "▾"}</button>`;
          })
          .join("")}
      </div>
      ${s.skill_hints
        .map((h) => {
          const key = `${s.id}::${h.slug}`;
          if (state.expandedTryKey !== key) return "";
          return `
            <div class="try-detail-box">
              <div><strong>Why /${esc(h.slug)} fits this session:</strong> ${esc(h.why || "")}</div>
              <div class="meter-caption" style="margin-top:4px;"><strong>How it helps:</strong> ${esc(h.how_it_helps || "")}</div>
              <div class="action-foot" style="margin-top:8px;">
                <button type="button" class="btn btn-primary btn-sm tm-live-only" data-try-stage="${esc(h.copy_prompt || "")}">▶ Send to Terminal</button>
                <button type="button" class="btn btn-sm" data-try-copy="${esc(h.copy_prompt || "")}">Copy Prompt</button>
                <button type="button" class="btn btn-sm" data-coach-skill="${esc(h.slug)}">Preview Skill</button>
                ${
                  h.card_id && canAct
                    ? `<button type="button" class="btn btn-sm" data-try-apply="${esc(h.card_id)}">Apply to GEMINI.md</button>`
                    : ""
                }
              </div>
            </div>
          `;
        })
        .join("")}
    `
    : "";

  return `
    <div class="session-row ${s.active ? "is-live" : ""}">
      <div class="session-head">
        <div>
          <div class="session-title">${esc(maskSessionTitle(s, idx))}</div>
          <div class="session-meta">
            <span>${esc(fmtAge(s))} (${esc(s.updated_at)})</span>
            <span>Model: <strong>${esc(s.primary_model)}</strong></span>
            <span>${fmtNum(s.turns)} turns · ${fmtNum(s.tools)} tools</span>
            <span><strong>${s.credits.toFixed(2)} cr</strong></span>
          </div>
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          ${
            hasSavings
              ? renderStatusPill("warn", `Save ~${s.coach.savings_cr.toFixed(2)} cr`)
              : s.needs_attention
              ? renderStatusPill("warn", "Review")
              : renderStatusPill("ok", "Went well")
          }
          <span class="tag-chip tabular">Cache ${s.cache_hit_pct}%</span>
          <span class="tag-chip tabular">Whiteboard ${fmtK(s.last_turn_ctx)}</span>
          <button type="button" class="btn btn-sm tm-live-only" data-resume-conv="${esc(s.conversation_id || s.id)}" title="Resume this conversation inside the embedded AGY terminal">▶ Resume in Terminal</button>
        </div>
      </div>

      ${
        story.length
          ? `<ul class="story-list">${story.map((ln) => `<li>${esc(ln)}</li>`).join("")}</ul>`
          : ""
      }

      ${
        tags.length
          ? `<div style="display:flex;gap:5px;flex-wrap:wrap;margin:6px 0;">${tags
              .map((t) => `<span class="tag-chip">${esc(t)}</span>`)
              .join("")}</div>`
          : ""
      }

      <div class="tok-bar" title="Fresh: ${fmtNum(s.input_tokens)} | Cache: ${fmtNum(s.cache_tokens)} | Output: ${fmtNum(s.output_tokens)}">
        <div class="tok-seg-fresh" style="width:${pFresh}%"></div>
        <div class="tok-seg-cache" style="width:${pCache}%"></div>
        <div class="tok-seg-out" style="width:${pOut}%"></div>
      </div>
      <div class="tok-legend">
        <span><i class="legend-swatch swatch-fresh"></i>Fresh: <strong>${fmtK(s.input_tokens)}</strong></span>
        <span><i class="legend-swatch swatch-cache"></i>Cache: <strong>${fmtK(s.cache_tokens)}</strong></span>
        <span><i class="legend-swatch swatch-out"></i>Output: <strong>${fmtK(s.output_tokens)}</strong></span>
      </div>

      ${tryChipsHtml}
    </div>
  `;
}

function renderSwarmTracesCard(swarm) {
  if (!swarm) return "";
  const runs = swarm.runs || [];
  const total7d = Number(swarm.total_runs_7d || 0);
  const stalls = Number(swarm.stalls_count || 0);
  const overkill = Number(swarm.overkill_count || 0);

  const bodyHtml = runs.length
    ? `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Parent Session</th>
              <th>Tool / Role</th>
              <th>Model Tier</th>
              <th>Handoffs</th>
              <th>Health</th>
            </tr>
          </thead>
          <tbody>
            ${runs
              .slice(0, 12)
              .map((r, i) => {
                const sessLabel = state.streamSafe
                  ? `Session #${i + 1} [Stream-Safe]`
                  : `${r.session_id} · ${String(r.session_title || "").slice(0, 48)}`;
                const healthPill = r.stall
                  ? renderStatusPill("crit", "Stall loop")
                  : r.overkill_model
                  ? renderStatusPill("warn", "Use flash_lite")
                  : renderStatusPill("ok", "Clean");
                return `
                  <tr>
                    <td class="mono meter-unit" style="white-space:nowrap;">${esc(r.at || "—")}</td>
                    <td style="font-size:12px;">${esc(sessLabel)}</td>
                    <td><span class="tag-chip mono">${esc(r.tool)}</span> <span class="meter-caption">${esc(r.role)}</span></td>
                    <td class="mono">${esc(r.model || "inherit")}</td>
                    <td class="mono tabular">${fmtNum(r.handoffs || 0)}</td>
                    <td>${healthPill}</td>
                  </tr>
                `;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    `
    : `<p class="meter-caption">No <code>invoke_subagent</code>, <code>swarm</code>, or <code>run_workflow</code> runs recorded in the last 14 days.</p>`;

  return `
    <div class="card-panel">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">Swarm &amp; Subagent Traces (Read-Only)</h2>
          ${renderInfoBtn("swarm_traces")}
        </div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
          <span class="tag-chip tabular">${fmtNum(total7d)} runs (7d)</span>
          ${stalls > 0 ? renderStatusPill("crit", `${stalls} stall(s)`) : renderStatusPill("ok", "0 stalls")}
          ${overkill > 0 ? renderStatusPill("warn", `${overkill} heavy research`) : ""}
        </div>
      </div>
      <p class="so-what">So what: Verify subagent handoffs stay lean—delegate read-only research to <code>flash_lite</code> (12× lighter) and spot stalled loops early.</p>
      ${bodyHtml}
    </div>
  `;
}

function exportSessionsJson(filteredSessions) {
  const payload = filteredSessions.map((s, idx) => ({
    id: state.streamSafe ? `session-${idx + 1}` : s.id,
    title: maskSessionTitle(s, idx),
    updated_at: s.updated_at,
    primary_model: s.primary_model,
    tier: s.tier,
    turns: s.turns,
    tools: s.tools,
    credits: s.credits,
    cache_hit_pct: s.cache_hit_pct,
    last_turn_ctx: s.last_turn_ctx,
    needs_attention: Boolean(s.needs_attention),
    improvement_score: s.improvement_score || 0,
    friction_tags: s.friction_tags || [],
    story_lines: s.story_lines || [],
    coach: s.coach || {},
  }));
  const blob = new Blob([JSON.stringify({ exported_at: new Date().toISOString(), stream_safe: state.streamSafe, sessions: payload }, null, 2)], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `agy-sessions-${new Date().toISOString().slice(0, 10)}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`Exported ${payload.length} session(s) to JSON ✓`);
}

export function renderCoach(onStateChange, onLiveRefresh) {
  const root = document.getElementById("panel-coach");
  if (!root) return;
  const refreshCb = onLiveRefresh || onStateChange;
  const canAct = actionsEnabled();

  const cards = state.data.coach_playbook || [];
  const stats = state.data.coach_stats || {};
  const sessions = state.data.sessions || [];
  const slashCommands = state.data.slash_commands || [];
  const history = state.data.history || [];
  const habitsScore = state.data.habits_score || null;
  const tipPayload = state.data.tip_of_the_day || null;
  const swarmTraces = state.data.swarm_traces || null;

  const openCount = cards.filter((c) => !c.already_covered && !state.coachHandled[c.id]).length;
  const handledCount = Object.keys(state.coachHandled).length;

  const filterDefs = [
    ["all", `All (${openCount})`],
    ["rule", `Rules (${stats.rules || 0})`],
    ["underused_skill", `Underused Skills (${stats.underused || 0})`],
    ["new_skill", `New Skills (${stats.new_skills || 0})`],
    ["efficiency", `Efficiency (${stats.efficiency || 0})`],
  ];

  const visibleCards = cards.filter(
    (c) =>
      (state.coachFilter === "all" || c.kind === state.coachFilter) &&
      (state.coachShowCovered || !c.already_covered) &&
      (state.coachShowHandled || !state.coachHandled[c.id])
  );

  const playbookHtml = visibleCards.length
    ? visibleCards
        .map((c) => {
          const handled = state.coachHandled[c.id];
          const impactPill =
            c.impact === "high"
              ? renderStatusPill("crit", "High impact")
              : c.impact === "med"
              ? renderStatusPill("warn", "Med impact")
              : renderStatusPill("ok", "Low impact");

          return `
            <article class="action-card ${handled ? "is-handled" : ""}" data-pb-id="${esc(c.id)}">
              <div class="action-head">
                <div>
                  <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:5px;">
                    <span class="tag-chip">${esc(KIND_LABELS[c.kind] || c.kind)}</span>
                    ${impactPill}
                    ${c.already_covered ? renderStatusPill("ok", "In GEMINI.md") : ""}
                    ${handled ? `<span class="tag-chip">${handled === "applied" ? "✓ Applied" : "✕ Dismissed"}</span>` : ""}
                  </div>
                  <div class="action-title">${esc(c.title)}</div>
                </div>
              </div>

              <p class="action-why">${esc(c.why)}</p>
              ${c.skill_desc ? `<p class="meter-caption"><em>${esc(c.skill_desc)}</em></p>` : ""}

              <details class="action-details">
                <summary>Why this triggered &amp; proposed ${c.kind === "new_skill" ? "SKILL.md" : "rule"}</summary>
                <ul class="evidence-list">${renderEvidenceList(c)}</ul>
                <pre class="code-preview">${esc(c.markdown)}</pre>
              </details>

              <div class="action-foot">
                <button type="button" class="btn btn-primary btn-sm tm-live-only" data-pb-action="stage-prompt">▶ Send to Terminal</button>
                <button type="button" class="btn btn-sm" data-pb-action="copy-prompt">Copy AGY Prompt</button>
                <button type="button" class="btn btn-sm" data-pb-action="copy-md">Copy Markdown</button>
                ${c.skill_slug ? `<button type="button" class="btn btn-sm" data-pb-skill="${esc(c.skill_slug)}">Preview Skill</button>` : ""}
                ${
                  (c.kind === "rule" || c.kind === "underused_skill") && !c.already_covered
                    ? canAct
                      ? `<button type="button" class="btn btn-sm" data-pb-action="apply-rule">Apply to GEMINI.md</button>`
                      : `<button type="button" class="btn btn-sm" disabled title="Live mode only — run agy_dashboard.py --serve">Apply (Live mode only)</button>`
                    : ""
                }
                <button type="button" class="btn btn-sm" data-pb-toggle="applied">${handled === "applied" ? "Undo Applied" : "✓ Mark Applied"}</button>
                <button type="button" class="btn btn-sm" data-pb-toggle="dismissed">${handled === "dismissed" ? "Restore" : "Dismiss"}</button>
              </div>
            </article>
          `;
        })
        .join("")
    : `
      <div class="action-card">
        <div class="action-head">
          <div class="action-title">${cards.length ? "Nothing open in this filter" : "Zero recurring friction found"}</div>
          ${renderStatusPill("ok", "All caught up")}
        </div>
        <p class="action-why">Scanned ${state.data.coach_sessions_scanned || 0} sessions over the last ${state.data.coach_lookback_days || 14} days. Toggle "Show handled" above if you want to revisit applied tips.</p>
      </div>
    `;

  // Session search & friction tag filter
  const sq = state.sessionQuery.trim().toLowerCase();
  const filteredSessions = sessions.filter((s, idx) => {
    const tags = s.friction_tags || [];
    if (state.sessionTag !== "all" && !tags.includes(state.sessionTag)) return false;
    if (!sq) return true;
    const hay = `${maskSessionTitle(s, idx)} ${s.primary_model} ${tags.join(" ")} ${(s.story_lines || []).join(" ")}`.toLowerCase();
    return hay.includes(sq);
  });

  const needsAttention = filteredSessions
    .filter((s) => s.needs_attention)
    .sort((a, b) => Number(b.improvement_score || 0) - Number(a.improvement_score || 0));
  const wentWell = filteredSessions.filter((s) => !s.needs_attention);

  const attentionHtml = needsAttention.length
    ? needsAttention.map((s, idx) => renderSessionStoryCard(s, idx, canAct)).join("")
    : `<div class="session-callout" style="border-color:var(--ok-border);background:var(--ok-soft);"><span><strong>✓ Zero sessions need attention</strong> in this filter.</span>${renderStatusPill("ok", "Clean")}</div>`;

  const wentWellHtml = wentWell.length
    ? `
      <details class="went-well-group">
        <summary><strong>Went well ✓ (${wentWell.length})</strong> — efficient sessions with no coaching alerts</summary>
        <div class="stack-sm" style="margin-top:10px;">
          ${wentWell.map((s, idx) => renderSessionStoryCard(s, idx + needsAttention.length, canAct)).join("")}
        </div>
      </details>
    `
    : "";

  const slashHtml = slashCommands
    .map(
      ([cmd, desc, example]) => `
        <div class="slash-item">
          <div class="slash-item-head">
            <span class="slash-name">${esc(cmd)}</span>
            <div style="display:flex;gap:4px;">
              <button type="button" class="btn btn-sm tm-live-only" data-stage-slash="${esc(cmd)} ">▶ Stage</button>
              <button type="button" class="btn btn-sm" data-copy-slash="${esc(cmd)} ">Copy</button>
            </div>
          </div>
          <div class="meter-caption">${esc(desc)}</div>
          <div class="mono" style="font-size:11px;color:var(--text-muted);">${esc(example)}</div>
        </div>
      `
    )
    .join("");

  const qHist = state.historyQuery.trim().toLowerCase();
  const filteredHist = history.filter(
    (r) => !qHist || `${r.task} ${r.model} ${r.recommended} ${r.timestamp}`.toLowerCase().includes(qHist)
  );
  const historyHtml = history.length
    ? `
      <div class="card-panel">
        <div class="panel-head" style="margin-bottom:12px;">
          <div>
            <h2 class="panel-title">Logged Milestone Credit History</h2>
            <p class="so-what" style="margin-bottom:0;">Milestones recorded via <code>log_model_usage.py</code> during <code>/update</code> and <code>/wrapup</code>.</p>
          </div>
          <input type="search" class="input-field" id="coachHistorySearch" placeholder="Filter milestones..." value="${esc(state.historyQuery)}" aria-label="Filter logged milestones" style="width:220px;" />
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Milestone</th>
                <th>Model</th>
                <th>Turns / Tools</th>
                <th>Credits</th>
                <th>Coach Recommendation</th>
              </tr>
            </thead>
            <tbody>
              ${filteredHist
                .map(
                  (r, i) => `
                  <tr>
                    <td class="mono meter-unit" style="white-space:nowrap;">${esc(r.timestamp)}</td>
                    <td style="font-weight:500;">${state.streamSafe ? `Milestone #${filteredHist.length - i} [Stream-Safe]` : esc(r.task)}</td>
                    <td class="mono">${esc(r.model)}</td>
                    <td class="mono tabular">${fmtNum(r.turns)} / ${fmtNum(r.tools)}</td>
                    <td class="mono tabular"><strong>${r.credits.toFixed(2)} cr</strong></td>
                    <td class="meter-caption">${esc(r.recommended || "—")}</td>
                  </tr>
                `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    `
    : "";

  root.innerHTML = `
    <div class="split-focus">
      <div class="stack-md">
        ${renderHabitsScoreCard(habitsScore, cards, canAct)}

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Coach Playbook — Rules &amp; Skills to Add</h2>
              ${renderInfoBtn("playbook")}
            </div>
            <span class="tag-chip tabular">${state.data.coach_sessions_scanned || 0} chats · ${handledCount} handled · ${stats.covered_hidden || 0} in GEMINI.md</span>
          </div>
          <p class="so-what">So what: Every card below comes from real friction in your last ${state.data.coach_lookback_days || 14} days. Apply to GEMINI.md or copy the prompt into AGY to fix the habit permanently.</p>

          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px;">
            <div class="pill-bar" role="group" aria-label="Filter coach cards">
              ${filterDefs
                .map(
                  ([id, lbl]) =>
                    `<button type="button" class="pill-btn" data-pb-filter="${id}" aria-pressed="${state.coachFilter === id ? "true" : "false"}">${esc(lbl)}</button>`
                )
                .join("")}
            </div>
            <div style="display:flex;gap:12px;align-items:center;font-size:12px;color:var(--text-muted);">
              <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="checkbox" id="pbToggleHandled" ${state.coachShowHandled ? "checked" : ""} /> Show handled
              </label>
              <label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;">
                <input type="checkbox" id="pbToggleCovered" ${state.coachShowCovered ? "checked" : ""} /> Show in GEMINI.md
              </label>
            </div>
          </div>

          <div class="stack-sm" id="coachPlaybookList">${playbookHtml}</div>
        </div>

        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Session Stories (${filteredSessions.length})</h2>
              ${renderInfoBtn("token_mix")}
            </div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <input type="search" class="input-field" id="coachSessionSearch" placeholder="Search sessions, models, tags..." value="${esc(state.sessionQuery)}" aria-label="Search recent sessions" style="width:220px;" />
              <button type="button" class="btn btn-sm" id="coachExportJsonBtn">Export JSON</button>
            </div>
          </div>
          <p class="so-what">So what: Sessions with room to save credits or prevent retries float to the top; clean runs collapse into "Went well ✓".</p>

          <div class="pill-bar" role="group" aria-label="Filter sessions by friction" style="margin-bottom:14px;">
            ${SESSION_TAG_DEFS.map(
              ([id, lbl]) =>
                `<button type="button" class="pill-btn" data-sess-tag="${id}" aria-pressed="${state.sessionTag === id ? "true" : "false"}">${esc(lbl)}</button>`
            ).join("")}
          </div>

          <div class="meter-caption" style="font-weight:600;margin-bottom:8px;">Needs attention (${needsAttention.length})</div>
          <div class="stack-sm" id="coachSessionsList">${attentionHtml}</div>
          ${wentWellHtml}
        </div>

        ${renderSwarmTracesCard(swarmTraces)}

        ${historyHtml}
      </div>

      <!-- Sticky Right Rail: Tip of the Day + Slash Command Cheat Sheet -->
      <aside class="rail-sticky" aria-label="Daily tip and slash command cheat sheet">
        ${renderCoachTipCard(tipPayload)}
        <div class="card-panel card-panel-sm">
          <div class="panel-head">
            <h3 class="panel-title">Slash Command Cheat Sheet</h3>
          </div>
          <p class="so-what" style="margin-bottom:12px;">Built-in Antigravity shortcuts that save tokens and keep long builds organized.</p>
          <div class="slash-list">${slashHtml}</div>
        </div>
      </aside>
    </div>
  `;

  root.querySelectorAll("[data-pb-filter]").forEach((btn) => {
    btn.onclick = () => {
      state.coachFilter = btn.dataset.pbFilter;
      renderCoach(onStateChange, onLiveRefresh);
    };
  });

  root.querySelector("#pbToggleHandled")?.addEventListener("change", (e) => {
    state.coachShowHandled = e.target.checked;
    renderCoach(onStateChange, onLiveRefresh);
  });

  root.querySelector("#pbToggleCovered")?.addEventListener("change", (e) => {
    state.coachShowCovered = e.target.checked;
    renderCoach(onStateChange, onLiveRefresh);
  });

  root.querySelectorAll("[data-hs-stage]").forEach((btn) => {
    btn.onclick = () => {
      const card = cards.find((c) => c.id === btn.dataset.hsStage);
      if (card) tmStagePrompt(card.agy_prompt);
    };
  });
  root.querySelectorAll("[data-hs-copy]").forEach((btn) => {
    btn.onclick = () => {
      const card = cards.find((c) => c.id === btn.dataset.hsCopy);
      if (card) copyToClipboard(card.agy_prompt, "Copied AGY prompt — paste into Antigravity");
    };
  });
  root.querySelectorAll("[data-hs-apply]").forEach((btn) => {
    btn.onclick = () => applyCoachRuleFlow(btn.dataset.hsApply, refreshCb);
  });

  root.querySelector("#coachPlaybookList")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    const cardEl = btn.closest("[data-pb-id]");
    const card = cards.find((c) => c.id === cardEl?.dataset.pbId);
    if (!card) return;

    if (btn.dataset.pbAction === "stage-prompt") {
      tmStagePrompt(card.agy_prompt);
    } else if (btn.dataset.pbAction === "copy-prompt") {
      copyToClipboard(card.agy_prompt, "Copied AGY prompt — paste into Antigravity");
    } else if (btn.dataset.pbAction === "copy-md") {
      copyToClipboard(card.markdown, "Copied proposed Markdown");
    } else if (btn.dataset.pbAction === "apply-rule") {
      applyCoachRuleFlow(card.id, refreshCb);
    } else if (btn.dataset.pbSkill) {
      openSkillModalBySlug(btn.dataset.pbSkill);
    } else if (btn.dataset.pbToggle) {
      const next = toggleCoachCardState(card.id, btn.dataset.pbToggle);
      showToast(next === "applied" ? "Marked applied ✓" : next === "dismissed" ? "Dismissed" : "Restored");
      if (onStateChange) onStateChange();
    }
  });

  root.querySelectorAll("[data-sess-tag]").forEach((btn) => {
    btn.onclick = () => {
      state.sessionTag = btn.dataset.sessTag;
      renderCoach(onStateChange, onLiveRefresh);
    };
  });

  root.querySelector("#coachSessionSearch")?.addEventListener("input", (e) => {
    state.sessionQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderCoach(onStateChange, onLiveRefresh);
    const nextInput = document.getElementById("coachSessionSearch");
    if (nextInput) {
      nextInput.focus();
      nextInput.setSelectionRange(pos, pos);
    }
  });

  root.querySelector("#coachExportJsonBtn")?.addEventListener("click", () => {
    exportSessionsJson(filteredSessions);
  });

  root.querySelectorAll("[data-try-toggle]").forEach((btn) => {
    btn.onclick = () => {
      const k = btn.dataset.tryToggle;
      state.expandedTryKey = state.expandedTryKey === k ? "" : k;
      renderCoach(onStateChange, onLiveRefresh);
    };
  });

  root.querySelectorAll("[data-try-stage]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.tryStage);
  });

  root.querySelectorAll("[data-try-copy]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.tryCopy, "Copied skill prompt — paste into Antigravity");
  });

  root.querySelectorAll("[data-resume-conv]").forEach((btn) => {
    btn.onclick = () => tmResumeSession(btn.dataset.resumeConv);
  });

  root.querySelectorAll("[data-try-apply]").forEach((btn) => {
    btn.onclick = () => applyCoachRuleFlow(btn.dataset.tryApply, refreshCb);
  });

  root.querySelectorAll("[data-coach-skill]").forEach((btn) => {
    btn.onclick = () => openSkillModalBySlug(btn.dataset.coachSkill);
  });

  root.querySelectorAll("[data-coach-tip-stage]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.coachTipStage);
  });

  root.querySelectorAll("[data-coach-tip-try]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.coachTipTry, "Copied prompt — paste into Antigravity");
  });

  root.querySelectorAll("[data-coach-tip-op]").forEach((btn) => {
    btn.onclick = () => updateTipFlow(btn.dataset.coachTipOp, btn.dataset.coachTipId || "", refreshCb);
  });

  root.querySelectorAll("[data-stage-slash]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.stageSlash);
  });

  root.querySelectorAll("[data-copy-slash]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.copySlash, `Copied ${btn.dataset.copySlash.trim()}`);
  });

  root.querySelector("#coachHistorySearch")?.addEventListener("input", (e) => {
    state.historyQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderCoach(onStateChange, onLiveRefresh);
    const nextInput = document.getElementById("coachHistorySearch");
    if (nextInput) {
      nextInput.focus();
      nextInput.setSelectionRange(pos, pos);
    }
  });
}
