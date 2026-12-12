// AGY Dashboard v3.3 — Skills Manager (Recommended Row, Toggles, Category Packs, Budget Trim & Audio Briefing)

import { state, toggleBookmark } from "./state.js";
import {
  esc,
  fmtNum,
  renderStatusPill,
  renderTickMeter,
  renderInfoBtn,
  copyToClipboard,
  showToast,
} from "./util.js";
import { openSkillModal, openSkillModalBySlug } from "./ui.js";
import {
  actionsEnabled,
  fetchWithToken,
  postAction,
  previewAndApplyAction,
} from "./actions.js";
import { tmStagePrompt } from "./terminal.js";

const SK_PAGE_STEP = 48;
let skAudioFetchedOnce = false;
let skAudioPollTimer = null;
let skLastRefreshCb = null;

function skMatchesQuery(skill, query) {
  if (!query) return true;
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = `${skill.name} ${skill.id} ${skill.desc} ${skill.category} ${skill.plugin} ${skill.source} ${(skill.headings || []).join(" ")}`.toLowerCase();
  return terms.every((t) => hay.includes(t));
}

function skSkillStatus(skill) {
  if (skill.enabled === false || skill.status === "disabled") return "disabled";
  if (skill.status) return skill.status;
  return skill.used_count > 0 ? "used" : "unused";
}

function skMatchesStatusSet(skill, set) {
  if (!set.size) return true;
  const statusVal = skSkillStatus(skill);
  if (set.has("used") && statusVal === "used") return true;
  if (set.has("unused") && statusVal === "unused") return true;
  if (set.has("disabled") && statusVal === "disabled") return true;
  if (set.has("hidden_budget") && skill.enabled !== false && skill.hidden_by_budget) return true;
  if (set.has("bookmarked") && state.bookmarks.has(skill.id)) return true;
  if (set.has("recommended") && skill.recommended && skill.enabled !== false) return true;
  return false;
}

function skMatchesSourceSet(skill, set) {
  if (!set.size) return true;
  return set.has(skill.source);
}

function skMatchesCategorySet(skill, set) {
  if (!set.size) return true;
  return set.has(skill.category);
}

function skSortSkills(list, sortBy) {
  const arr = [...list];
  if (sortBy === "used") {
    arr.sort((a, b) => (b.used_count - a.used_count) || a.name.localeCompare(b.name));
  } else if (sortBy === "az") {
    arr.sort((a, b) => a.id.localeCompare(b.id));
  } else {
    // recommended: enabled -> bookmarked -> used -> priority -> name
    arr.sort((a, b) => {
      const aEn = a.enabled === false ? 1 : 0;
      const bEn = b.enabled === false ? 1 : 0;
      if (aEn !== bEn) return aEn - bEn;
      const bStar = state.bookmarks.has(b.id) ? 1 : 0;
      const aStar = state.bookmarks.has(a.id) ? 1 : 0;
      if (bStar !== aStar) return bStar - aStar;
      if (b.used_count !== a.used_count) return b.used_count - a.used_count;
      if (a.priority !== b.priority) return a.priority - b.priority;
      return a.id.localeCompare(b.id);
    });
  }
  return arr;
}

function skBuildOfflineMarkdownReport() {
  const recs = state.data.recommended_skills || [];
  const meta = state.data.skills_budget_meta || {};
  const skills = state.data.skills || [];
  const picks = recs.slice(0, 8);
  if (picks.length < 5) {
    const seen = new Set(picks.map((x) => String(x.id || "").toLowerCase()));
    for (const s of skills) {
      if (s.enabled === false || Number(s.used_count || 0) > 0) continue;
      if (seen.has(String(s.id || "").toLowerCase())) continue;
      picks.push({
        id: s.id,
        source: s.source,
        plugin: s.plugin,
        category: s.category,
        desc: s.desc,
        why_it_fits: `Unused ${s.source} skill in your library.`,
        starter_prompt: `Use the ${s.id} skill to help me with `,
      });
      seen.add(String(s.id || "").toLowerCase());
      if (picks.length >= 8) break;
    }
  }
  const lines = [
    "# AGY Underused Skills Tactical Briefing",
    "",
    `- **Active Skills:** ${meta.enabled_count ?? skills.length} active (${meta.hidden_count || 0} hidden by ~${meta.budget_limit || 250} prompt budget)`,
    `- **Trimmable Community Skills:** ${meta.unused_community_trim_count || 0}`,
    "",
    "## Top Unused Skills Matching Your Work",
    "",
  ];
  picks.forEach((p, idx) => {
    const plug = p.plugin ? ` (${p.plugin})` : "";
    lines.push(`### ${idx + 1}. /${p.id} — ${p.source}${plug} [${p.category}]`);
    lines.push(`- **What it does:** ${p.desc}`);
    lines.push(`- **Why it fits:** ${p.why_it_fits}`);
    lines.push(`- **Prompt:** \`${p.starter_prompt}<your task>\``);
    lines.push("");
  });
  return lines.join("\n");
}

function skTriggerDownload(filename, content, mime = "text/markdown;charset=utf-8") {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function skLoadAudioStatus(forceCheck = false) {
  if (!actionsEnabled()) return;
  try {
    const url = forceCheck ? "/api/audio/status?check=1" : "/api/audio/status";
    const status = await fetchWithToken(url);
    state.audioStatus = status;
    if (!state.audioSelectedFile && status.briefings && status.briefings.length) {
      state.audioSelectedFile = status.briefings[0].filename;
    }
    if (status.job && status.job.state === "running") {
      clearTimeout(skAudioPollTimer);
      skAudioPollTimer = setTimeout(() => skLoadAudioStatus(false), 3000);
    } else {
      clearTimeout(skAudioPollTimer);
      skAudioPollTimer = null;
      if (status.job && status.job.state === "done" && status.job.filename) {
        state.audioSelectedFile = status.job.filename;
      }
    }
    renderSkills(skLastRefreshCb);
  } catch (err) {
    state.audioStatus = { error: err.message || "Could not check audio status." };
    renderSkills(skLastRefreshCb);
  }
}

function skRenderRecommendedSection(recs) {
  if (!recs || !recs.length) return "";
  const cards = recs
    .map(
      (r) => `
      <article class="skill-card">
        <div class="skill-card-top">
          <div class="skill-slug">/${esc(r.id)}</div>
          <span class="tag-chip">${esc(r.source)}${r.plugin ? ` · ${esc(r.plugin)}` : ""}</span>
        </div>
        <div class="rec-why-line">✓ ${esc(r.why_it_fits)}</div>
        <p class="skill-desc">${esc(r.desc)}</p>
        <div class="skill-card-actions">
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm tm-live-only" data-stage-skill="${esc(r.id)}">▶ Send to Terminal</button>
            <button type="button" class="btn btn-sm" data-copy-skill="${esc(r.id)}">Copy Prompt</button>
            <button type="button" class="btn btn-sm" data-open-skill="${esc(r.id)}">Preview SKILL.md</button>
          </div>
        </div>
      </article>
    `
    )
    .join("");

  return `
    <div class="card-panel" style="margin-bottom:16px;">
      <div class="panel-head" style="margin-bottom:4px;">
        <div class="panel-title-row">
          <h2 class="panel-title">Recommended for You</h2>
          ${renderInfoBtn("skills_recommended")}
        </div>
        <span class="tag-chip tabular">${recs.length} unused high-fit picks</span>
      </div>
      <p class="so-what" style="margin-bottom:12px;">Matched to your last 14 days of chat themes, discovered repos, and Coach friction — Personal &amp; Plugin tools prioritized first.</p>
      <div class="rec-skills-grid">${cards}</div>
    </div>
  `;
}

function skRenderAudioCard(canAct) {
  const st = state.audioStatus;
  const job = st?.job || null;
  const briefings = st?.briefings || [];
  const activeFile = state.audioSelectedFile || (briefings[0]?.filename || "");
  const activeBriefing = briefings.find((b) => b.filename === activeFile) || briefings[0] || null;
  const isRunning = job?.state === "running";
  const stepPct = job ? Math.min(100, Math.round(((job.step || 1) / (job.total_steps || 4)) * 100)) : 0;

  let statusHtml = "";
  if (!canAct) {
    statusHtml = `<p class="meter-caption">Live mode is required to run Gemini Notebook audio generation. You can still download your personalized Markdown briefing below offline.</p>`;
  } else if (!st) {
    statusHtml = `<p class="meter-caption">Checking Gemini Notebook (<code>nlm</code>) availability...</p>`;
  } else if (st.error) {
    statusHtml = `<div class="session-callout diff-warn"><span>▲ ${esc(st.error)}</span></div>`;
  } else if (!st.nlm_found || !st.nlm_authenticated) {
    const whyMsg = !st.nlm_found
      ? "The Gemini Notebook CLI (nlm) wasn't found automatically."
      : "nlm CLI is installed, but not logged in yet.";
    statusHtml = `
      <div class="session-callout" style="margin-top:8px;">
        <div>
          <strong>Setup Required:</strong> ${esc(whyMsg)}
          <div class="meter-caption">Run <code>nlm_login.bat</code> in your own terminal once, then click Re-check Auth (never triggered automatically).</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-sm" id="audioDownloadBatBtn">Download nlm_login.bat</button>
          <button type="button" class="btn btn-sm" id="audioCopyLoginCmdBtn">Copy nlm login</button>
          <button type="button" class="btn btn-sm" id="audioRecheckBtn">Re-check Auth</button>
        </div>
      </div>
    `;
  } else if (isRunning) {
    statusHtml = `
      <div class="session-callout" style="margin-top:8px;border-color:var(--accent-border);background:var(--accent-soft);">
        <div style="width:100%;">
          <div style="display:flex;justify-content:space-between;gap:8px;margin-bottom:6px;">
            <strong>${esc(job.message || "Generating audio briefing...")}</strong>
            <span class="mono tabular">${stepPct}%</span>
          </div>
          <div class="pillar-track"><div class="pillar-fill is-ok" style="width:${stepPct}%;background:var(--accent);"></div></div>
        </div>
      </div>
    `;
  } else if (job?.state === "error" && job.error) {
    statusHtml = `<div class="session-callout diff-warn" style="margin-top:8px;"><span>▲ ${esc(job.error)}</span></div>`;
  }

  let playerHtml = "";
  if (canAct && activeBriefing) {
    const optionsHtml = briefings
      .map(
        (b) =>
          `<option value="${esc(b.filename)}" ${b.filename === activeBriefing.filename ? "selected" : ""}>${esc(b.created_at)} · ${esc(b.format)} (${Math.max(1, Math.round(b.size_bytes / 1024))} KB)</option>`
      )
      .join("");
    playerHtml = `
      <div class="audio-player-row">
        <audio controls preload="metadata" src="${esc(activeBriefing.url)}" style="flex:1;min-width:240px;height:36px;"></audio>
        ${briefings.length > 1 ? `<select id="audioSelectBriefing" class="select-field" aria-label="Select cached audio briefing">${optionsHtml}</select>` : ""}
        <a class="btn btn-sm" href="${esc(st?.notebook_url || "https://notebooklm.google.com/")}" target="_blank" rel="noopener noreferrer">Open Notebook</a>
      </div>
    `;
  }

  const readyToGenerate = Boolean(canAct && st && st.nlm_found && st.nlm_authenticated && !isRunning);

  return `
    <div class="card-panel audio-brief-card" style="margin-bottom:16px;">
      <div class="panel-head" style="margin-bottom:4px;">
        <div class="panel-title-row">
          <h2 class="panel-title">Underused Skills Audio Briefing</h2>
          ${renderInfoBtn("skills_audio")}
        </div>
        ${
          readyToGenerate
            ? renderStatusPill("ok", "nlm Ready")
            : isRunning
            ? renderStatusPill("warn", "Generating...")
            : `<span class="tag-chip">Opt-in · Gemini Notebook</span>`
        }
      </div>
      <p class="so-what" style="margin-bottom:10px;">Turn your top 5–8 highest-fit unused skills into a 3-minute Gemini Notebook audio podcast saved locally for inline playback.</p>

      <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
        <select id="audioFormatSelect" class="select-field" aria-label="Audio briefing format" ${!canAct || isRunning ? "disabled" : ""}>
          <option value="brief" ${state.audioFormat === "brief" ? "selected" : ""}>Short Tactical Brief (~3 min, default)</option>
          <option value="deep_dive" ${state.audioFormat === "deep_dive" ? "selected" : ""}>Deep Dive Overview (~10 min)</option>
          <option value="critique" ${state.audioFormat === "critique" ? "selected" : ""}>Coach Critique</option>
        </select>
        <button type="button" class="btn btn-primary btn-sm" id="audioGenerateBtn" ${readyToGenerate ? "" : "disabled"}>
          ${isRunning ? "Generating Audio..." : "Generate Audio Briefing"}
        </button>
        <button type="button" class="btn btn-sm" id="audioDownloadMdBtn">Download Markdown Report</button>
      </div>

      ${statusHtml}
      ${playerHtml}
    </div>
  `;
}

function skRenderBudgetAndPacksSection(meta, allSkills, canAct) {
  const enabledCount = Number(meta?.enabled_count ?? allSkills.filter((s) => s.enabled !== false).length);
  const disabledCount = Number(meta?.disabled_count ?? allSkills.filter((s) => s.enabled === false).length);
  const budgetLim = Number(meta?.budget_limit || 250);
  const hiddenCount = Number(meta?.hidden_count ?? allSkills.filter((s) => s.enabled !== false && s.hidden_by_budget).length);
  const trimCount = Number(meta?.unused_community_trim_count ?? 0);
  const pct = Math.min(100, Math.round((enabledCount / Math.max(1, budgetLim)) * 100));
  const meterStatus = hiddenCount > 0 ? "crit" : enabledCount >= Math.round(budgetLim * 0.7) ? "warn" : "ok";

  const packs = meta?.category_packs || [];
  const packsHtml = state.skillsPacksOpen
    ? `
      <div class="pack-grid" style="margin-top:12px;">
        ${packs
          .map(
            (pk) => `
          <div class="pack-card">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong style="font-size:13px;">${esc(pk.category)}</strong>
              <span class="tag-chip tabular">${fmtNum(pk.enabled_count)} / ${fmtNum(pk.total_count)} active</span>
            </div>
            <div class="meter-caption">${fmtNum(pk.unused_enabled_count)} unused active · ${fmtNum(pk.disabled_count)} disabled</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
              <button type="button" class="btn btn-sm" data-pack-cat="${esc(pk.category)}" data-pack-op="disable" ${canAct && pk.unused_enabled_count > 0 ? "" : "disabled"}>Disable Unused</button>
              <button type="button" class="btn btn-sm" data-pack-cat="${esc(pk.category)}" data-pack-op="enable" ${canAct && pk.disabled_count > 0 ? "" : "disabled"}>Enable All</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    `
    : "";

  return `
    <div class="card-panel card-panel-sm" style="margin-bottom:16px;">
      <div class="panel-head" style="margin-bottom:6px;">
        <div class="panel-title-row">
          <h3 class="panel-title">Context Budget &amp; Category Packs</h3>
          ${renderInfoBtn("skills_budget")}
        </div>
        ${
          hiddenCount > 0
            ? renderStatusPill("warn", `${fmtNum(hiddenCount)} hidden by prompt budget`)
            : renderStatusPill("ok", `All ${fmtNum(enabledCount)} active skills fit in prompt`)
        }
      </div>
      <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:12px;">
        <div style="flex:1;min-width:240px;">
          <div class="meter-figure">
            <span class="meter-big">${fmtNum(enabledCount)} <span class="meter-unit">/ ~${fmtNum(budgetLim)} prompt budget</span></span>
            <span class="meter-unit">${fmtNum(disabledCount)} disabled</span>
          </div>
          ${renderTickMeter(pct, meterStatus)}
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" class="btn btn-primary btn-sm" id="trimUnusedBtn" ${canAct && trimCount > 0 ? "" : "disabled"} title="${canAct ? "Move unused, unbookmarked Community Pack skills to skills-disabled/ (1-click Undo)" : "Live mode only"}">
            Trim Unused Community Skills (${fmtNum(trimCount)})
          </button>
          <button type="button" class="btn btn-sm" id="togglePacksBtn" aria-expanded="${state.skillsPacksOpen ? "true" : "false"}">
            ${state.skillsPacksOpen ? "Hide Category Packs" : `Category Packs (${packs.length})`}
          </button>
        </div>
      </div>
      ${packsHtml}
    </div>
  `;
}

export function renderSkills(onRefresh = null) {
  const root = document.getElementById("panel-skills");
  if (!root) return;
  skLastRefreshCb = onRefresh || skLastRefreshCb;
  const canAct = actionsEnabled();

  if (canAct && !skAudioFetchedOnce) {
    skAudioFetchedOnce = true;
    skLoadAudioStatus(false);
  }

  const allSkills = state.data.skills || [];
  const meta = state.data.skills_budget_meta || {};
  const q = state.skillsQuery.trim();
  const queryMatched = allSkills.filter((s) => skMatchesQuery(s, q));

  // Cross-faceted counts (each facet counts items matching search + OTHER two facets)
  const forStatusCounts = queryMatched.filter(
    (s) => skMatchesSourceSet(s, state.skillsSourceSet) && skMatchesCategorySet(s, state.skillsCategorySet)
  );
  const statusDefs = [
    ["recommended", "My Stack (Personal/CLI/Used)", forStatusCounts.filter((s) => s.recommended && s.enabled !== false).length],
    ["used", "Used in Recent Chats", forStatusCounts.filter((s) => skSkillStatus(s) === "used").length],
    ["unused", "Unused (Active)", forStatusCounts.filter((s) => skSkillStatus(s) === "unused").length],
    ["hidden_budget", "Hidden by Prompt Budget", forStatusCounts.filter((s) => s.enabled !== false && s.hidden_by_budget).length],
    ["disabled", "Disabled (skills-disabled/)", forStatusCounts.filter((s) => skSkillStatus(s) === "disabled").length],
    ["bookmarked", "★ Bookmarked", forStatusCounts.filter((s) => state.bookmarks.has(s.id)).length],
  ];

  const forSourceCounts = queryMatched.filter(
    (s) => skMatchesStatusSet(s, state.skillsStatusSet) && skMatchesCategorySet(s, state.skillsCategorySet)
  );
  const sourceOrder = ["Personal", "Plugin", "Curated CLI", "Community Pack"];
  const sourceDefs = sourceOrder.map((src) => [
    src,
    src,
    forSourceCounts.filter((s) => s.source === src).length,
  ]);

  const forCatCounts = queryMatched.filter(
    (s) => skMatchesStatusSet(s, state.skillsStatusSet) && skMatchesSourceSet(s, state.skillsSourceSet)
  );
  const catMap = new Map();
  allSkills.forEach((s) => {
    if (!catMap.has(s.category)) catMap.set(s.category, 0);
  });
  forCatCounts.forEach((s) => {
    catMap.set(s.category, (catMap.get(s.category) || 0) + 1);
  });
  const catDefs = [...catMap.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));

  const filtered = skSortSkills(
    queryMatched.filter(
      (s) =>
        skMatchesStatusSet(s, state.skillsStatusSet) &&
        skMatchesSourceSet(s, state.skillsSourceSet) &&
        skMatchesCategorySet(s, state.skillsCategorySet)
    ),
    state.skillsSort
  );

  const hasActiveFilters =
    Boolean(q) ||
    state.skillsStatusSet.size > 0 ||
    state.skillsSourceSet.size > 0 ||
    state.skillsCategorySet.size > 0;

  const visible = filtered.slice(0, state.skillsLimit);

  const cardsHtml = visible.length
    ? visible
        .map((s) => {
          const isStar = state.bookmarks.has(s.id);
          const isEnabled = s.enabled !== false;
          const toggleable = Boolean(s.toggleable ?? (s.source === "Personal" || s.source === "Community Pack"));
          const pluginTag = s.plugin ? ` · ${s.plugin}` : "";
          const usedBadge = !isEnabled
            ? renderStatusPill("warn", "Disabled")
            : s.used_count > 0
            ? renderStatusPill("ok", `Used ${s.used_count}×`)
            : `<span class="tag-chip">Unused</span>`;
          const toggleBtnHtml = toggleable
            ? `<button type="button" class="btn btn-sm" data-toggle-skill="${esc(s.id)}" data-toggle-op="${isEnabled ? "disable" : "enable"}" ${canAct ? "" : 'disabled title="Live mode only"'}>${isEnabled ? "Disable" : "Enable"}</button>`
            : `<span class="meter-unit" title="Plugin and Curated CLI skills are managed by Antigravity">Read-only</span>`;

          return `
            <article class="skill-card ${isEnabled ? "" : "is-disabled"}" data-skill-card="${esc(s.id)}">
              <div class="skill-card-top">
                <div class="skill-slug">/${esc(s.id)}</div>
                <button type="button" class="star-btn" data-star-id="${esc(s.id)}" aria-pressed="${isStar ? "true" : "false"}" aria-label="Bookmark ${esc(s.id)}">${isStar ? "★" : "☆"}</button>
              </div>
              <p class="skill-desc">${esc(s.desc)}</p>
              <div class="skill-meta-row">
                ${usedBadge}
                <span class="tag-chip">${esc(s.source)}${esc(pluginTag)}</span>
                <span class="tag-chip">${esc(s.category)}</span>
                ${isEnabled && s.hidden_by_budget ? renderStatusPill("warn", "Hidden by budget") : ""}
              </div>
              <div class="skill-card-actions">
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  <button type="button" class="btn btn-primary btn-sm tm-live-only" data-stage-skill="${esc(s.id)}">▶ Stage</button>
                  <button type="button" class="btn btn-sm" data-copy-skill="${esc(s.id)}">Copy Prompt</button>
                  <button type="button" class="btn btn-sm" data-open-skill="${esc(s.id)}">Preview</button>
                </div>
                ${toggleBtnHtml}
              </div>
            </article>
          `;
        })
        .join("")
    : `
      <div class="card-panel" style="grid-column:1 / -1;text-align:center;">
        <div class="panel-title" style="margin-bottom:6px;">No skills match your current filters</div>
        <p class="so-what">Clear one or more sidebar facets or broaden your search term.</p>
        <button type="button" class="btn btn-primary btn-sm" id="emptyResetFiltersBtn">Reset all filters</button>
      </div>
    `;

  root.innerHTML = `
    <div class="card-panel" style="margin-bottom:16px;">
      <div class="panel-head" style="margin-bottom:4px;">
        <div class="panel-title-row">
          <h2 class="panel-title">Skills Library &amp; Usage Analytics</h2>
          ${renderInfoBtn("skills_library")}
        </div>
        <span class="tag-chip tabular">${fmtNum(state.data.skills_used_count || 0)} used · ${fmtNum(meta.enabled_count ?? allSkills.length)} active</span>
      </div>
      <p class="so-what" style="margin-bottom:14px;">So what: Skills give Antigravity specialist workflows on demand. Keep active skills under ~250 so your core stack stays in the prompt budget.</p>

      <div class="search-toolbar" style="margin-bottom:0;">
        <div class="search-box">
          <input type="search" class="input-field" id="skillsSearchInput" placeholder="Search ${fmtNum(allSkills.length)} skills by name, topic, or description (press / to focus)..." value="${esc(state.skillsQuery)}" aria-label="Search installed skills" />
          ${state.skillsQuery ? `<button type="button" class="search-clear" id="skillsClearSearchBtn" aria-label="Clear search">✕</button>` : ""}
        </div>
        <label style="display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--text-muted);">
          <span>Sort:</span>
          <select class="select-field" id="skillsSortSelect" aria-label="Sort skills">
            <option value="recommended" ${state.skillsSort === "recommended" ? "selected" : ""}>Recommended &amp; Used</option>
            <option value="used" ${state.skillsSort === "used" ? "selected" : ""}>Most Used First</option>
            <option value="az" ${state.skillsSort === "az" ? "selected" : ""}>Alphabetical (A–Z)</option>
          </select>
        </label>
        ${hasActiveFilters ? `<button type="button" class="btn btn-sm" id="resetSkillFacetsBtn">Clear Filters</button>` : ""}
      </div>
    </div>

    ${skRenderRecommendedSection(state.data.recommended_skills || [])}
    ${skRenderAudioCard(canAct)}
    ${skRenderBudgetAndPacksSection(meta, allSkills, canAct)}

    <div class="skills-layout">
      <!-- 260px Left Facet Sidebar -->
      <aside class="facet-rail card-panel card-panel-sm" aria-label="Filter skills by status, source, and category">
        <div class="facet-group">
          <div class="facet-heading">Status</div>
          <div class="facet-list">
            ${statusDefs
              .map(
                ([val, label, cnt]) => `
                <label class="facet-option">
                  <span class="facet-left">
                    <input type="checkbox" data-facet-status="${esc(val)}" ${state.skillsStatusSet.has(val) ? "checked" : ""} />
                    <span class="facet-label">${esc(label)}</span>
                  </span>
                  <span class="facet-count">${fmtNum(cnt)}</span>
                </label>
              `
              )
              .join("")}
          </div>
        </div>

        <div class="facet-group">
          <div class="facet-heading">Source</div>
          <div class="facet-list">
            ${sourceDefs
              .map(
                ([val, label, cnt]) => `
                <label class="facet-option">
                  <span class="facet-left">
                    <input type="checkbox" data-facet-source="${esc(val)}" ${state.skillsSourceSet.has(val) ? "checked" : ""} />
                    <span class="facet-label">${esc(label)}</span>
                  </span>
                  <span class="facet-count">${fmtNum(cnt)}</span>
                </label>
              `
              )
              .join("")}
          </div>
        </div>

        <div class="facet-group">
          <div class="facet-heading">Category</div>
          <div class="facet-list">
            ${catDefs
              .map(
                ([cat, cnt]) => `
                <label class="facet-option">
                  <span class="facet-left">
                    <input type="checkbox" data-facet-cat="${esc(cat)}" ${state.skillsCategorySet.has(cat) ? "checked" : ""} />
                    <span class="facet-label">${esc(cat)}</span>
                  </span>
                  <span class="facet-count">${fmtNum(cnt)}</span>
                </label>
              `
              )
              .join("")}
          </div>
        </div>
      </aside>

      <!-- Right Card Grid -->
      <div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;font-size:12px;color:var(--text-muted);" class="tabular">
          <span>Showing <strong>${fmtNum(visible.length)}</strong> of <strong>${fmtNum(filtered.length)}</strong> matching skills</span>
          <span>Toggle Personal &amp; Community Pack skills safely with 1-click Undo</span>
        </div>

        <div class="skills-grid" id="skillsCardsGrid">${cardsHtml}</div>

        ${
          filtered.length > visible.length
            ? `<div style="text-align:center;margin-top:20px;">
                 <button type="button" class="btn" id="skillsLoadMoreBtn">Load More (${fmtNum(filtered.length - visible.length)} remaining)</button>
               </div>`
            : ""
        }
      </div>
    </div>
  `;

  // Recommended section actions (Stage / Copy / Preview)
  root.querySelectorAll(".rec-skills-grid [data-stage-skill]").forEach((btn) => {
    btn.onclick = () => {
      const slug = btn.dataset.stageSkill;
      tmStagePrompt(`Use the ${slug} skill to help me with `);
    };
  });
  root.querySelectorAll(".rec-skills-grid [data-copy-skill]").forEach((btn) => {
    btn.onclick = () => {
      const slug = btn.dataset.copySkill;
      copyToClipboard(`Use the ${slug} skill to help me with `, `Copied prompt for ${slug}`);
    };
  });
  root.querySelectorAll(".rec-skills-grid [data-open-skill]").forEach((btn) => {
    btn.onclick = () => openSkillModalBySlug(btn.dataset.openSkill);
  });

  // Audio Briefing handlers
  document.getElementById("audioFormatSelect")?.addEventListener("change", (e) => {
    state.audioFormat = e.target.value;
  });
  document.getElementById("audioSelectBriefing")?.addEventListener("change", (e) => {
    state.audioSelectedFile = e.target.value;
    renderSkills(skLastRefreshCb);
  });
  document.getElementById("audioGenerateBtn")?.addEventListener("click", async () => {
    try {
      const fmt = document.getElementById("audioFormatSelect")?.value || "brief";
      state.audioFormat = fmt;
      await postAction("/api/audio/generate", { format: fmt, length: "short" });
      showToast("Started Gemini Notebook audio generation");
      skLoadAudioStatus(false);
    } catch (err) {
      showToast(err.message || "Could not start audio generation");
      skLoadAudioStatus(true);
    }
  });
  document.getElementById("audioDownloadMdBtn")?.addEventListener("click", () => {
    const md = state.audioStatus?.markdown_report || skBuildOfflineMarkdownReport();
    skTriggerDownload("agy-underused-skills-briefing.md", md, "text/markdown;charset=utf-8");
    showToast("Downloaded Markdown briefing");
  });
  document.getElementById("audioDownloadBatBtn")?.addEventListener("click", () => {
    const bat = state.audioStatus?.login_bat_content || "@echo off\r\nnlm login\r\npause\r\n";
    skTriggerDownload("nlm_login.bat", bat, "text/plain;charset=utf-8");
    showToast("Downloaded nlm_login.bat — double-click to authenticate");
  });
  document.getElementById("audioCopyLoginCmdBtn")?.addEventListener("click", () => {
    copyToClipboard("nlm login", "Copied nlm login command");
  });
  document.getElementById("audioRecheckBtn")?.addEventListener("click", () => {
    skLoadAudioStatus(true);
  });

  // Context budget Trim + Category Packs handlers
  document.getElementById("trimUnusedBtn")?.addEventListener("click", () => {
    previewAndApplyAction(
      "skill.batch_toggle",
      { mode: "trim_unused", op: "disable", protected_slugs: [...state.bookmarks] },
      "Trimmed unused skills",
      skLastRefreshCb
    );
  });
  document.getElementById("togglePacksBtn")?.addEventListener("click", () => {
    state.skillsPacksOpen = !state.skillsPacksOpen;
    renderSkills(skLastRefreshCb);
  });
  root.querySelectorAll("[data-pack-cat]").forEach((btn) => {
    btn.onclick = () => {
      const cat = btn.dataset.packCat;
      const op = btn.dataset.packOp || "disable";
      previewAndApplyAction(
        "skill.batch_toggle",
        {
          mode: "category_pack",
          category: cat,
          op,
          protected_slugs: op === "disable" ? [...state.bookmarks] : [],
        },
        op === "disable" ? `Disabled unused ${cat}` : `Enabled ${cat}`,
        skLastRefreshCb
      );
    };
  });

  // Search, sort, facets
  const searchEl = document.getElementById("skillsSearchInput");
  searchEl?.addEventListener("input", (e) => {
    state.skillsQuery = e.target.value;
    state.skillsLimit = SK_PAGE_STEP;
    const caret = e.target.selectionStart;
    renderSkills(skLastRefreshCb);
    const nextEl = document.getElementById("skillsSearchInput");
    if (nextEl) {
      nextEl.focus();
      nextEl.setSelectionRange(caret, caret);
    }
  });

  document.getElementById("skillsClearSearchBtn")?.addEventListener("click", () => {
    state.skillsQuery = "";
    state.skillsLimit = SK_PAGE_STEP;
    renderSkills(skLastRefreshCb);
    document.getElementById("skillsSearchInput")?.focus();
  });

  document.getElementById("skillsSortSelect")?.addEventListener("change", (e) => {
    state.skillsSort = e.target.value;
    state.skillsLimit = SK_PAGE_STEP;
    renderSkills(skLastRefreshCb);
  });

  const resetAll = () => {
    state.skillsQuery = "";
    state.skillsStatusSet.clear();
    state.skillsSourceSet.clear();
    state.skillsCategorySet.clear();
    state.skillsLimit = SK_PAGE_STEP;
    renderSkills(skLastRefreshCb);
  };
  document.getElementById("resetSkillFacetsBtn")?.addEventListener("click", resetAll);
  document.getElementById("emptyResetFiltersBtn")?.addEventListener("click", resetAll);

  root.querySelectorAll("[data-facet-status]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetStatus;
      if (cb.checked) state.skillsStatusSet.add(v);
      else state.skillsStatusSet.delete(v);
      state.skillsLimit = SK_PAGE_STEP;
      renderSkills(skLastRefreshCb);
    });
  });

  root.querySelectorAll("[data-facet-source]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetSource;
      if (cb.checked) state.skillsSourceSet.add(v);
      else state.skillsSourceSet.delete(v);
      state.skillsLimit = SK_PAGE_STEP;
      renderSkills(skLastRefreshCb);
    });
  });

  root.querySelectorAll("[data-facet-cat]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetCat;
      if (cb.checked) state.skillsCategorySet.add(v);
      else state.skillsCategorySet.delete(v);
      state.skillsLimit = SK_PAGE_STEP;
      renderSkills(skLastRefreshCb);
    });
  });

  document.getElementById("skillsLoadMoreBtn")?.addEventListener("click", () => {
    state.skillsLimit += SK_PAGE_STEP;
    renderSkills(skLastRefreshCb);
  });

  document.getElementById("skillsCardsGrid")?.addEventListener("click", (e) => {
    const starBtn = e.target.closest("[data-star-id]");
    if (starBtn) {
      toggleBookmark(starBtn.dataset.starId);
      renderSkills(skLastRefreshCb);
      return;
    }
    const stageBtn = e.target.closest("[data-stage-skill]");
    if (stageBtn) {
      const slug = stageBtn.dataset.stageSkill;
      tmStagePrompt(`Use the ${slug} skill to help me with `);
      return;
    }
    const copyBtn = e.target.closest("[data-copy-skill]");
    if (copyBtn) {
      const slug = copyBtn.dataset.copySkill;
      copyToClipboard(`Use the ${slug} skill to help me with `, `Copied prompt for ${slug}`);
      return;
    }
    const toggleBtn = e.target.closest("[data-toggle-skill]");
    if (toggleBtn) {
      const slug = toggleBtn.dataset.toggleSkill;
      const op = toggleBtn.dataset.toggleOp;
      previewAndApplyAction(
        op === "enable" ? "skill.enable" : "skill.disable",
        { slug },
        op === "enable" ? "Enabled skill" : "Disabled skill",
        skLastRefreshCb
      );
      return;
    }
    const openBtn = e.target.closest("[data-open-skill]");
    if (openBtn) {
      const sk = allSkills.find((x) => x.id === openBtn.dataset.openSkill);
      if (sk) openSkillModal(sk, skLastRefreshCb);
    }
  });
}
