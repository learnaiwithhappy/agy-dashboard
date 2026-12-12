// AGY Dashboard v3 — Shared State & localStorage Migration

const STORAGE_KEYS = {
  theme: "agy.v3.theme",
  legacyTheme: "agy_skills_theme",
  proMode: "agy.v3.pro_mode",
  streamSafe: "agy.v3.stream_safe",
  legacyStreamSafe: "agy_stream_safe",
  autoRefresh: "agy.v3.auto_refresh",
  bookmarks: "agy.v3.bookmarks",
  legacyBookmarks: "agy_skills_explorer_stars_v1",
  coachState: "agy.coach.state",
  activeTab: "agy.v3.active_tab",
  welcomeDismissed: "agy.v3.welcome_dismissed",
};

function readInitialPayload() {
  const el = document.getElementById("agy-initial-data");
  if (!el) return {};
  try {
    return JSON.parse(el.textContent || "{}");
  } catch (_err) {
    return {};
  }
}

function loadMigratedString(key, legacyKey, fallback) {
  const cur = localStorage.getItem(key);
  if (cur !== null) return cur;
  if (legacyKey) {
    const leg = localStorage.getItem(legacyKey);
    if (leg !== null) {
      localStorage.setItem(key, leg);
      return leg;
    }
  }
  return fallback;
}

function loadBookmarks() {
  const raw = loadMigratedString(STORAGE_KEYS.bookmarks, STORAGE_KEYS.legacyBookmarks, "[]");
  try {
    const arr = JSON.parse(raw);
    return new Set(Array.isArray(arr) ? arr : []);
  } catch (_e) {
    return new Set();
  }
}

function loadCoachState() {
  try {
    const obj = JSON.parse(localStorage.getItem(STORAGE_KEYS.coachState) || "{}");
    return obj && typeof obj === "object" ? obj : {};
  } catch (_e) {
    return {};
  }
}

export const state = {
  data: readInitialPayload(),
  lastRefreshAt: Date.now(),
  theme: loadMigratedString(STORAGE_KEYS.theme, STORAGE_KEYS.legacyTheme, "dark") === "light" ? "light" : "dark",
  proMode: localStorage.getItem(STORAGE_KEYS.proMode) === "1",
  streamSafe: loadMigratedString(STORAGE_KEYS.streamSafe, STORAGE_KEYS.legacyStreamSafe, "0") === "1",
  autoRefresh: localStorage.getItem(STORAGE_KEYS.autoRefresh) !== "0",
  activeTab: localStorage.getItem(STORAGE_KEYS.activeTab) || "home",
  bookmarks: loadBookmarks(),
  coachHandled: loadCoachState(),
  welcomeDismissed: localStorage.getItem(STORAGE_KEYS.welcomeDismissed) === "1",

  // Coach view filters
  coachFilter: "all",
  coachShowHandled: false,
  coachShowCovered: false,
  historyQuery: "",
  sessionQuery: "",
  sessionTag: "all",
  expandedTryKey: "",
  localTipState: { completed: [], muted: [], skipped: [], mutedAll: false },

  // Skills faceted view filters
  skillsQuery: "",
  skillsSort: "recommended",
  skillsStatusSet: new Set(),   // "recommended" | "used" | "unused" | "disabled" | "hidden_budget" | "bookmarked"
  skillsSourceSet: new Set(),   // "Personal" | "Plugin" | "Curated CLI" | "Community Pack"
  skillsCategorySet: new Set(), // category labels
  skillsLimit: 48,
  skillsPacksOpen: false,
  audioStatus: null,
  audioFormat: "brief",
  audioSelectedFile: "",

  // Pro Repos & MCP filters (v3.4)
  reposAccountFilter: "all",
  reposGhStatus: null,
  reposGhLoading: false,
  expandedMcpServer: "",
};

export function setData(nextPayload) {
  state.data = nextPayload || {};
  state.lastRefreshAt = Date.now();
}

export function setTheme(nextTheme) {
  state.theme = nextTheme === "light" ? "light" : "dark";
  localStorage.setItem(STORAGE_KEYS.theme, state.theme);
  document.documentElement.setAttribute("data-theme", state.theme);
}

export function setProMode(enabled) {
  state.proMode = Boolean(enabled);
  localStorage.setItem(STORAGE_KEYS.proMode, state.proMode ? "1" : "0");
}

export function setStreamSafe(enabled) {
  state.streamSafe = Boolean(enabled);
  localStorage.setItem(STORAGE_KEYS.streamSafe, state.streamSafe ? "1" : "0");
}

export function setAutoRefresh(enabled) {
  state.autoRefresh = Boolean(enabled);
  localStorage.setItem(STORAGE_KEYS.autoRefresh, state.autoRefresh ? "1" : "0");
}

export function setActiveTab(tabId) {
  state.activeTab = tabId;
  localStorage.setItem(STORAGE_KEYS.activeTab, tabId);
}

export function setWelcomeDismissed(dismissed) {
  state.welcomeDismissed = Boolean(dismissed);
  localStorage.setItem(STORAGE_KEYS.welcomeDismissed, state.welcomeDismissed ? "1" : "0");
}

export function toggleBookmark(skillId) {
  if (state.bookmarks.has(skillId)) {
    state.bookmarks.delete(skillId);
  } else {
    state.bookmarks.add(skillId);
  }
  localStorage.setItem(STORAGE_KEYS.bookmarks, JSON.stringify([...state.bookmarks]));
  return state.bookmarks.has(skillId);
}

export function toggleCoachCardState(cardId, actionValue) {
  if (state.coachHandled[cardId] === actionValue) {
    delete state.coachHandled[cardId];
  } else {
    state.coachHandled[cardId] = actionValue;
  }
  localStorage.setItem(STORAGE_KEYS.coachState, JSON.stringify(state.coachHandled));
  return state.coachHandled[cardId] || null;
}

export function getOpenPlaybookCards() {
  const all = state.data.coach_playbook || [];
  return all.filter((c) => !c.already_covered && !state.coachHandled[c.id]);
}
