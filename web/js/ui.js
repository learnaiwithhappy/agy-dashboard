// AGY Dashboard v3 — Tabs, Metric Tooltips, Plain-English Glossary Drawer & Skill Preview Modal

import { state, setActiveTab, setWelcomeDismissed, toggleBookmark } from "./state.js";
import { esc, copyToClipboard, renderStatusPill, showToast } from "./util.js";
import { actionsEnabled, previewAndApplyAction } from "./actions.js";

export const METRIC_TOOLTIPS = {
  burst_5h: {
    title: "5-Hour Burst Fuel",
    body: "Measures how much of your short-term Gemini sprint tank is used over the last 5 hours. Below 70% means smooth sailing; past 70%, switch pure-code work to Carbon (0.25x) or Claude Sonnet.",
  },
  daily_24h: {
    title: "24-Hour Daily Pace",
    body: "Tracks your rolling 24-hour credit burn so you can spot heavy multi-agent days before they dent your weekly allowance.",
  },
  weekly_7d: {
    title: "7-Day Weekly Tank & Dual Pools",
    body: "Your 7-day Gemini pool resets continuously. Claude (Opus/Sonnet) runs on a separate quota pool, so balancing across both pools stretches your subscription twice as far.",
  },
  whiteboard_ctx: {
    title: "Chat Whiteboard (/compact Meter)",
    body: "Every reply re-reads your conversation whiteboard (Fresh + Cache tokens). Past 70% (~105K) turns cost more and slow down. Run /compact to erase clutter while keeping a clean summary.",
  },
  do_this_next: {
    title: "Do This Next (Habit Coach)",
    body: "Concrete, zero-token habit upgrades spotted from your last 14 days of local transcripts—like adding a rule after repeated errors or loading an installed skill you haven't tried yet.",
  },
  daily_chart: {
    title: "7-Day Credit Spend",
    body: "Daily estimated credits across all conversations. Spikes usually point to long un-compacted chats on heavy Pro tiers.",
  },
  model_split: {
    title: "Model Tier Fit",
    body: "Shows which models carried your workload. Gemini 4 Neon / Argon cost 1.00x, Carbon (0.25x) is 4× lighter, Hydrogen (0.08x) is 12× lighter, Orchestrator pairs planner + Hydrogen, and Claude/GPT uses its own separate pool.",
  },
  token_mix: {
    title: "Token Mix & Cache Hit %",
    body: "Cache Read tokens reuse prompt history cheaply. High Fresh Input with low Cache Hit % means frequent context resets or huge tool outputs.",
  },
  top_tools: {
    title: "Actionable Tool Habits",
    body: "Analyzes 7-day tool calls for error rates, repeated identical reads/commands, token cost by tool family, and week-over-week spikes so you can turn friction into rules.",
  },
  habits_score: {
    title: "AI Habits Score (0–100)",
    body: "4 equal 25-point pillars: Efficiency (tool retries & loops), Context Hygiene (/compact & whiteboard peaks), Model Fit (right tier for the job), and Skill Reach (loading matching skills).",
  },
  tip_of_day: {
    title: "Guided Tip of the Day",
    body: "One bite-sized daily upgrade targeting slash commands or installed skills you haven't tried yet. Complete, skip, or mute anytime.",
  },
  swarm_traces: {
    title: "Swarm & Subagent Traces",
    body: "Read-only timeline of invoke_subagent, swarm, and run_workflow handoffs from local transcripts, flagging stalls or heavy-model research subagents.",
  },
  playbook: {
    title: "Coach Playbook",
    body: "Local pattern-matcher scanning recent chats for repeated corrections, shell error signatures, underused skills, and context bloat. Never calls external APIs.",
  },
  skills_library: {
    title: "Installed Skills Library",
    body: "Skills are reusable playbooks (SKILL.md) that teach Antigravity specialized workflows on demand. Filter by Used vs. Unused to discover tools already sitting on your machine.",
  },
  skills_recommended: {
    title: "Recommended for You",
    body: "Matched across 3 local signals: your last 14 days of chat themes, your discovered workspace repos, and Coach friction patterns — prioritizing unused Personal & Plugin skills first.",
  },
  skills_budget: {
    title: "Prompt Context Budget (~250 Active Skills)",
    body: "Antigravity includes up to ~250 active skills in its system prompt and excludes overflow skills alphabetically. Trimming unused Community Pack skills brings your important skills back into view with 1-click Undo.",
  },
  skills_audio: {
    title: "Gemini Notebook Audio Briefing",
    body: "Opt-in local pipeline using the nlm CLI to turn your 5–8 highest-fit unused skills into a short podcast briefing cached in ~/.agy-dashboard/audio/. Never runs automatically.",
  },
  repos_pro: {
    title: "Multi-Account Repos Hub (Pro)",
    body: "Scans local repositories across your configured roots and GitHub accounts, checks includeIf author identity and conventional commit quality, and supports safe local-only commits.",
  },
  repos_commits_feed: {
    title: "Recent Commits & Quality Feed (Pro)",
    body: "Aggregates recent commits across discovered repos and checks whether each uses a conventional subject (feat/fix/docs...) plus a multi-line Why/Changes body.",
  },
  mcp_pro: {
    title: "Sanitized MCP & Plugins (Pro)",
    body: "Lists configured Model Context Protocol servers, 7d/30d transcript call counts, tool schemas, and plugin skill bundles. API keys, env vars, headers, and CLI args are never read.",
  },
};

const GLOSSARY_ITEMS = [
  {
    term: "Token",
    def: "A small chunk of text (~4 characters or ¾ of an English word). Every prompt, file read, and AI reply is measured in tokens.",
  },
  {
    term: "Context Window = Your Chat Whiteboard",
    def: "Everything the AI keeps on its whiteboard for the current conversation. As the whiteboard fills past 70% (~105K tokens), each new turn has to re-read everything on it.",
  },
  {
    term: "/compact = Erase & Summarize the Whiteboard",
    def: "Type /compact in Antigravity to condense a long chat into a crisp checkpoint summary—shrinking context by 60–75% so responses stay fast and thrifty.",
  },
  {
    term: "Credits = Your Subscription Fuel Gauge",
    def: "Weighted fuel units combining token volume with model weight: Gemini 4 Neon / Argon (1.00x), Carbon (0.25x — 4× lighter), Hydrogen (0.08x — 12× lighter), Orchestrator, and the separate Claude/GPT pool.",
  },
  {
    term: "5-Hour Burst vs. 7-Day Weekly Pools",
    def: "Your subscription has both a short 5-hour sprint tank (22.03 cr) and a 7-day marathon tank (634.40 cr). Gemini models and Claude/GPT models draw from two independent pools.",
  },
  {
    term: "Prompt Cache Hit %",
    def: "The share of your whiteboard that the model reused from memory instead of re-processing from scratch. Higher cache hit % (75%+) is healthier and faster.",
  },
  {
    term: "Skill (/skill-name) vs. Rule (GEMINI.md)",
    def: "A Rule is an always-on guardrail loaded in every chat. A Skill is an on-demand specialist guide loaded only when relevant, keeping your everyday whiteboard lean.",
  },
];

let activeModalSkill = null;
let lastFocusedBeforeOverlay = null;
let onBookmarkChangedCallback = null;
let onSkillActionRefreshCallback = null;
let onUiRenderAllCallback = null;
let onTerminalStageCallback = null;
let onExitCockpitCallback = null;

export function registerBookmarkCallback(fn) {
  onBookmarkChangedCallback = fn;
}

export function registerRefreshCallback(fn) {
  onSkillActionRefreshCallback = fn;
}

export function registerUiRenderCallback(fn) {
  onUiRenderAllCallback = fn;
}

export function registerTerminalStageCallback(fn) {
  onTerminalStageCallback = fn;
}

export function registerExitCockpitCallback(fn) {
  onExitCockpitCallback = fn;
}

export function syncProTabsVisibility() {
  document.querySelectorAll("[data-pro-tab='true']").forEach((btn) => {
    btn.hidden = !state.proMode;
  });
  if (!state.proMode && (state.activeTab === "repos" || state.activeTab === "mcp")) {
    activateTab("home", false);
  }
}

export function activateTab(tabId, focusTab = false) {
  const allowed = (!state.proMode && (tabId === "repos" || tabId === "mcp")) ? "home" : tabId;
  setActiveTab(allowed);

  const tabs = [...document.querySelectorAll("#mainTabList [role='tab']")];
  tabs.forEach((btn) => {
    const isSel = btn.dataset.tab === allowed;
    btn.setAttribute("aria-selected", isSel ? "true" : "false");
    btn.tabIndex = isSel ? 0 : -1;
    if (isSel && focusTab) btn.focus();
  });

  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.hidden = panel.id !== `panel-${allowed}`;
  });
}

export function initTabs() {
  const tabList = document.getElementById("mainTabList");
  if (!tabList) return;

  tabList.addEventListener("click", (e) => {
    const btn = e.target.closest("[role='tab']");
    if (!btn || btn.hidden) return;
    if (state.cockpitMode && onExitCockpitCallback) {
      onExitCockpitCallback();
    }
    activateTab(btn.dataset.tab, false);
  });

  tabList.addEventListener("keydown", (e) => {
    const visibleTabs = [...tabList.querySelectorAll("[role='tab']")].filter((b) => !b.hidden);
    const idx = visibleTabs.indexOf(document.activeElement);
    if (idx === -1) return;

    let nextIdx = -1;
    if (e.key === "ArrowRight") nextIdx = (idx + 1) % visibleTabs.length;
    else if (e.key === "ArrowLeft") nextIdx = (idx - 1 + visibleTabs.length) % visibleTabs.length;
    else if (e.key === "Home") nextIdx = 0;
    else if (e.key === "End") nextIdx = visibleTabs.length - 1;

    if (nextIdx !== -1) {
      e.preventDefault();
      activateTab(visibleTabs[nextIdx].dataset.tab, true);
    }
  });

  syncProTabsVisibility();
  activateTab(state.activeTab, false);
}

export function initTooltips() {
  const pop = document.getElementById("metricTooltip");
  if (!pop) return;

  function showFor(btn) {
    const key = btn.dataset.tooltipKey;
    const item = METRIC_TOOLTIPS[key];
    if (!item) return;
    pop.innerHTML = `<strong>${esc(item.title)}</strong><span>${esc(item.body)}</span>`;
    pop.hidden = false;

    const rect = btn.getBoundingClientRect();
    const popRect = pop.getBoundingClientRect();
    let left = rect.left + rect.width / 2 - popRect.width / 2;
    left = Math.max(12, Math.min(window.innerWidth - popRect.width - 12, left));
    let top = rect.bottom + 8;
    if (top + popRect.height > window.innerHeight - 12) {
      top = Math.max(12, rect.top - popRect.height - 8);
    }
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
  }

  function hide() {
    pop.hidden = true;
  }

  document.addEventListener("mouseover", (e) => {
    const btn = e.target.closest("[data-tooltip-key]");
    if (btn) showFor(btn);
  });
  document.addEventListener("mouseout", (e) => {
    if (e.target.closest("[data-tooltip-key]")) hide();
  });
  document.addEventListener("focusin", (e) => {
    const btn = e.target.closest("[data-tooltip-key]");
    if (btn) showFor(btn);
  });
  document.addEventListener("focusout", (e) => {
    if (e.target.closest("[data-tooltip-key]")) hide();
  });
}

export function initGlossaryDrawer() {
  const drawer = document.getElementById("glossaryDrawer");
  const list = document.getElementById("glossaryList");
  const openBtn = document.getElementById("glossaryBtn");
  const closeBtn = document.getElementById("glossaryCloseBtn");
  if (!drawer || !list) return;

  list.innerHTML = GLOSSARY_ITEMS.map(
    (g) => `
      <div class="glossary-entry">
        <div class="glossary-term">${esc(g.term)}</div>
        <div class="glossary-def">${esc(g.def)}</div>
      </div>
    `
  ).join("");

  function openDrawer() {
    lastFocusedBeforeOverlay = document.activeElement;
    drawer.hidden = false;
    closeBtn?.focus();
  }

  function closeDrawer() {
    drawer.hidden = true;
    if (lastFocusedBeforeOverlay && typeof lastFocusedBeforeOverlay.focus === "function") {
      lastFocusedBeforeOverlay.focus();
    }
  }

  openBtn?.addEventListener("click", openDrawer);
  closeBtn?.addEventListener("click", closeDrawer);
  drawer.addEventListener("click", (e) => {
    if (e.target === drawer) closeDrawer();
  });

  document.getElementById("replayWelcomeBtn")?.addEventListener("click", () => {
    setWelcomeDismissed(false);
    closeDrawer();
    activateTab("home", true);
    if (onUiRenderAllCallback) onUiRenderAllCallback();
    showToast("Welcome guide restored on Home ✓");
  });
}

export function openSkillModal(skill, onRefresh = null) {
  if (!skill) return;
  activeModalSkill = skill;
  lastFocusedBeforeOverlay = document.activeElement;
  const refreshFn = onRefresh || onSkillActionRefreshCallback;
  const canAct = actionsEnabled();

  const modal = document.getElementById("skillModal");
  document.getElementById("modalTitle").textContent = `/${skill.id}`;
  document.getElementById("modalDesc").textContent = skill.desc || "";

  const isEnabled = skill.enabled !== false;
  const usedPill = !isEnabled
    ? renderStatusPill("warn", "Disabled")
    : skill.used_count > 0
    ? renderStatusPill("ok", `Used ${skill.used_count}×`)
    : `<span class="tag-chip">Unused so far</span>`;
  const pluginSuffix = skill.plugin ? ` · ${skill.plugin}` : "";

  document.getElementById("modalBadges").innerHTML = `
    ${usedPill}
    <span class="tag-chip">${esc(skill.source)}${esc(pluginSuffix)}</span>
    <span class="tag-chip">${esc(skill.category)}</span>
    ${skill.hidden_by_budget ? renderStatusPill("warn", "Hidden by budget") : ""}
  `;

  // Skill category override & enable/disable controls (v3.3)
  const catSel = document.getElementById("modalCategorySelect");
  const saveCatBtn = document.getElementById("modalSaveCategoryBtn");
  const resetCatBtn = document.getElementById("modalResetCategoryBtn");
  const toggleBtn = document.getElementById("modalToggleSkillBtn");
  const roNote = document.getElementById("modalReadonlyNote");

  if (catSel) {
    const cats = state.data.skills_budget_meta?.categories || [
      "Security & Cyber",
      "Flutter & Mobile",
      "Cloud, DevOps & Containers",
      "Web & Frontend",
      "AI, Agents & Prompts",
      "Marketing, YouTube & Writing",
      "Data, Backend & Databases",
      "Testing & QA",
      "Workflow, Git & Docs",
      "Other",
    ];
    catSel.innerHTML = cats
      .map((c) => `<option value="${esc(c)}" ${c === skill.category ? "selected" : ""}>${esc(c)}</option>`)
      .join("");
    catSel.disabled = !canAct;
  }

  if (saveCatBtn) {
    saveCatBtn.disabled = !canAct;
    saveCatBtn.title = canAct ? "Save category override to ~/.agy-dashboard/skill_categories.json" : "Live mode only";
    saveCatBtn.onclick = () => {
      const chosen = catSel ? catSel.value : skill.category;
      modal.hidden = true;
      previewAndApplyAction(
        "skill.set_category",
        { slug: skill.id.toLowerCase(), category: chosen },
        "Updated skill category",
        refreshFn
      );
    };
  }

  if (resetCatBtn) {
    resetCatBtn.hidden = !skill.category_overridden;
    resetCatBtn.disabled = !canAct;
    resetCatBtn.onclick = () => {
      modal.hidden = true;
      previewAndApplyAction(
        "skill.set_category",
        { slug: skill.id.toLowerCase(), category: "reset" },
        "Reset skill category override",
        refreshFn
      );
    };
  }

  const toggleable = Boolean(skill.toggleable ?? (skill.source === "Personal" || skill.source === "Community Pack"));
  if (toggleBtn && roNote) {
    if (toggleable) {
      toggleBtn.hidden = false;
      roNote.hidden = true;
      toggleBtn.disabled = !canAct;
      toggleBtn.textContent = isEnabled ? "Disable Skill" : "Enable Skill";
      toggleBtn.title = canAct
        ? (isEnabled ? "Move folder to skills-disabled/ (undoable)" : "Restore folder to active skills/")
        : "Live mode only";
      toggleBtn.onclick = () => {
        const actName = isEnabled ? "skill.disable" : "skill.enable";
        modal.hidden = true;
        previewAndApplyAction(
          actName,
          { slug: skill.id },
          isEnabled ? "Disabled skill" : "Enabled skill",
          refreshFn
        );
      };
    } else {
      toggleBtn.hidden = true;
      roNote.hidden = false;
    }
  }

  const triggerPrompt = `Use the ${skill.id} skill to help me with `;
  document.getElementById("modalTriggerText").textContent = `${triggerPrompt}<your task>`;
  document.getElementById("modalCopyTriggerBtn").onclick = () =>
    copyToClipboard(triggerPrompt, `Copied prompt for ${skill.id}`);
  const sendTriggerBtn = document.getElementById("modalSendTriggerBtn");
  if (sendTriggerBtn) {
    sendTriggerBtn.onclick = () => {
      modal.hidden = true;
      if (onTerminalStageCallback) onTerminalStageCallback(triggerPrompt);
    };
  }

  const hSec = document.getElementById("modalHeadingsSection");
  const hList = document.getElementById("modalHeadingsList");
  if (skill.headings && skill.headings.length) {
    hSec.hidden = false;
    hList.innerHTML = skill.headings.map((h) => `<span class="tag-chip">${esc(h)}</span>`).join("");
  } else {
    hSec.hidden = true;
  }

  document.getElementById("modalPreviewBox").textContent = skill.preview || "(No SKILL.md body preview)";
  const displayPath = state.streamSafe ? skill.path_masked : skill.path;
  document.getElementById("modalPathText").textContent = displayPath;
  document.getElementById("modalCopyPathBtn").onclick = () =>
    copyToClipboard(displayPath, "Copied SKILL.md path");

  const starBtn = document.getElementById("modalStarBtn");
  const syncStar = () => {
    const starred = state.bookmarks.has(skill.id);
    starBtn.setAttribute("aria-pressed", starred ? "true" : "false");
    starBtn.textContent = starred ? "★ Bookmarked" : "☆ Bookmark";
  };
  syncStar();
  starBtn.onclick = () => {
    toggleBookmark(skill.id);
    syncStar();
    if (onBookmarkChangedCallback) onBookmarkChangedCallback();
  };

  modal.hidden = false;
  document.getElementById("modalCloseBtn")?.focus();
}

export function openSkillModalBySlug(slug) {
  const sk = (state.data.skills || []).find(
    (s) => String(s.id).toLowerCase() === String(slug).toLowerCase()
  );
  if (sk) openSkillModal(sk);
}

export function closeOverlays() {
  const modal = document.getElementById("skillModal");
  const drawer = document.getElementById("glossaryDrawer");
  const wasOpen = (modal && !modal.hidden) || (drawer && !drawer.hidden);
  if (modal) modal.hidden = true;
  if (drawer) drawer.hidden = true;
  if (wasOpen && lastFocusedBeforeOverlay && typeof lastFocusedBeforeOverlay.focus === "function") {
    lastFocusedBeforeOverlay.focus();
  }
}

export function initModalEvents() {
  const modal = document.getElementById("skillModal");
  document.getElementById("modalCloseBtn")?.addEventListener("click", closeOverlays);
  modal?.addEventListener("click", (e) => {
    if (e.target === modal) closeOverlays();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeOverlays();
      const pop = document.getElementById("metricTooltip");
      if (pop) pop.hidden = true;
    }
  });
}
