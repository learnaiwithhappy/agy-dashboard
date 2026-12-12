// AGY Dashboard v3 — Coach Tab (Playbook Cards, Recent Session Stories, History & Slash Cheat Sheet)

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
import { actionsEnabled, applyCoachRuleFlow } from "./actions.js";

const KIND_LABELS = {
  rule: "Rule (GEMINI.md)",
  new_skill: "New Skill Idea",
  underused_skill: "Underused Skill",
  efficiency: "Efficiency Habit",
};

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
                <button type="button" class="btn btn-primary btn-sm" data-pb-action="copy-prompt">Copy AGY Prompt</button>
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

  const sessionsHtml = sessions.length
    ? sessions
        .map((s, idx) => {
          const tot = Math.max(1, s.input_tokens + s.cache_tokens + s.output_tokens);
          const pFresh = Math.round((s.input_tokens / tot) * 100);
          const pCache = Math.round((s.cache_tokens / tot) * 100);
          const pOut = Math.max(1, 100 - pFresh - pCache);
          const hasSavings = Number(s.coach?.savings_cr || 0) > 0;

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
                  ${renderStatusPill(s.cache_hit_pct >= 70 ? "ok" : "warn", `Cache ${s.cache_hit_pct}%`)}
                  <span class="tag-chip tabular">Whiteboard ${fmtK(s.last_turn_ctx)}</span>
                </div>
              </div>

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

              <div class="session-callout">
                <div>
                  <strong>Model Fit: ${esc(s.coach?.recommended || "")}</strong>
                  <span class="meter-caption"> — ${esc(s.coach?.reason || "")}</span>
                </div>
                ${
                  hasSavings
                    ? renderStatusPill("warn", `Save ~${s.coach.savings_cr.toFixed(2)} cr`)
                    : renderStatusPill("ok", "Optimal")
                }
              </div>

              ${
                s.skill_hints && s.skill_hints.length
                  ? `<div class="try-row"><span>Installed skills that matched this work:</span>${s.skill_hints
                      .map((h) => `<button type="button" class="try-chip" data-coach-skill="${esc(h.slug)}" title="${esc(h.source)} skill">/${esc(h.slug)}</button>`)
                      .join("")}</div>`
                  : ""
              }
            </div>
          `;
        })
        .join("")
    : `<p class="meter-caption">No recent sessions found.</p>`;

  const slashHtml = slashCommands
    .map(
      ([cmd, desc, example]) => `
        <div class="slash-item">
          <div class="slash-item-head">
            <span class="slash-name">${esc(cmd)}</span>
            <button type="button" class="btn btn-sm" data-copy-slash="${esc(cmd)} ">Copy</button>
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
        <div class="card-panel">
          <div class="panel-head">
            <div class="panel-title-row">
              <h2 class="panel-title">Coach Playbook — Rules &amp; Skills to Add</h2>
              ${renderInfoBtn("playbook")}
            </div>
            <span class="tag-chip tabular">${state.data.coach_sessions_scanned || 0} chats · ${handledCount} handled · ${stats.covered_hidden || 0} in GEMINI.md</span>
          </div>
          <p class="so-what">So what: Every card below comes from real friction in your last ${state.data.coach_lookback_days || 14} days. Copy the prompt into AGY to fix the habit permanently.</p>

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
              <h2 class="panel-title">Recent Sessions (${sessions.length})</h2>
              ${renderInfoBtn("token_mix")}
            </div>
          </div>
          <p class="so-what">So what: Check Cache Hit % (aim for 70%+) and whether a lighter model or matching skill could have saved credits.</p>
          <div class="stack-sm">${sessionsHtml}</div>
        </div>

        ${historyHtml}
      </div>

      <!-- Sticky Right Rail: Everyday Slash Command Cheat Sheet -->
      <aside class="rail-sticky" aria-label="Slash command cheat sheet">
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
      renderCoach(onStateChange);
    };
  });

  root.querySelector("#pbToggleHandled")?.addEventListener("change", (e) => {
    state.coachShowHandled = e.target.checked;
    renderCoach(onStateChange);
  });

  root.querySelector("#pbToggleCovered")?.addEventListener("change", (e) => {
    state.coachShowCovered = e.target.checked;
    renderCoach(onStateChange);
  });

  root.querySelector("#coachPlaybookList")?.addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    const cardEl = btn.closest("[data-pb-id]");
    const card = cards.find((c) => c.id === cardEl?.dataset.pbId);
    if (!card) return;

    if (btn.dataset.pbAction === "copy-prompt") {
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

  root.querySelectorAll("[data-coach-skill]").forEach((btn) => {
    btn.onclick = () => openSkillModalBySlug(btn.dataset.coachSkill);
  });

  root.querySelectorAll("[data-copy-slash]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.copySlash, `Copied ${btn.dataset.copySlash.trim()}`);
  });

  root.querySelector("#coachHistorySearch")?.addEventListener("input", (e) => {
    state.historyQuery = e.target.value;
    const pos = e.target.selectionStart;
    renderCoach(onStateChange);
    const nextInput = document.getElementById("coachHistorySearch");
    if (nextInput) {
      nextInput.focus();
      nextInput.setSelectionRange(pos, pos);
    }
  });
}
