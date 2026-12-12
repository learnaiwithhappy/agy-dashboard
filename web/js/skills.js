// AGY Dashboard v3 — Skills Tab (260px Faceted Sidebar with Live Counts + 3-Col Card Grid)

import { state, toggleBookmark } from "./state.js";
import {
  esc,
  fmtNum,
  renderStatusPill,
  renderInfoBtn,
  copyToClipboard,
} from "./util.js";
import { openSkillModal } from "./ui.js";

const PAGE_STEP = 48;

function matchesQuery(skill, query) {
  if (!query) return true;
  const terms = query.toLowerCase().split(/\s+/).filter(Boolean);
  const hay = `${skill.name} ${skill.id} ${skill.desc} ${skill.category} ${skill.plugin} ${skill.source} ${(skill.headings || []).join(" ")}`.toLowerCase();
  return terms.every((t) => hay.includes(t));
}

function matchesStatusSet(skill, set) {
  if (!set.size) return true;
  const statusVal = skill.status || (skill.used_count > 0 ? "used" : "unused");
  if (set.has("used") && statusVal === "used") return true;
  if (set.has("unused") && statusVal === "unused") return true;
  if (set.has("bookmarked") && state.bookmarks.has(skill.id)) return true;
  if (set.has("recommended") && skill.recommended) return true;
  return false;
}

function matchesSourceSet(skill, set) {
  if (!set.size) return true;
  return set.has(skill.source);
}

function matchesCategorySet(skill, set) {
  if (!set.size) return true;
  return set.has(skill.category);
}

function sortSkills(list, sortBy) {
  const arr = [...list];
  if (sortBy === "used") {
    arr.sort((a, b) => (b.used_count - a.used_count) || a.name.localeCompare(b.name));
  } else if (sortBy === "az") {
    arr.sort((a, b) => a.id.localeCompare(b.id));
  } else {
    // recommended: bookmarked -> used -> priority -> name
    arr.sort((a, b) => {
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

export function renderSkills() {
  const root = document.getElementById("panel-skills");
  if (!root) return;

  const allSkills = state.data.skills || [];
  const q = state.skillsQuery.trim();
  const queryMatched = allSkills.filter((s) => matchesQuery(s, q));

  // Cross-faceted counts (each facet counts items matching search + OTHER two facets)
  const forStatusCounts = queryMatched.filter(
    (s) => matchesSourceSet(s, state.skillsSourceSet) && matchesCategorySet(s, state.skillsCategorySet)
  );
  const statusDefs = [
    ["recommended", "My Stack (Personal/CLI/Used)", forStatusCounts.filter((s) => s.recommended).length],
    ["used", "Used in Recent Chats", forStatusCounts.filter((s) => (s.status || (s.used_count > 0 ? "used" : "unused")) === "used").length],
    ["unused", "Unused So Far", forStatusCounts.filter((s) => (s.status || (s.used_count > 0 ? "used" : "unused")) === "unused").length],
    ["bookmarked", "★ Bookmarked", forStatusCounts.filter((s) => state.bookmarks.has(s.id)).length],
  ];

  const forSourceCounts = queryMatched.filter(
    (s) => matchesStatusSet(s, state.skillsStatusSet) && matchesCategorySet(s, state.skillsCategorySet)
  );
  const sourceOrder = ["Personal", "Plugin", "Curated CLI", "Community Pack"];
  const sourceDefs = sourceOrder.map((src) => [
    src,
    src,
    forSourceCounts.filter((s) => s.source === src).length,
  ]);

  const forCatCounts = queryMatched.filter(
    (s) => matchesStatusSet(s, state.skillsStatusSet) && matchesSourceSet(s, state.skillsSourceSet)
  );
  const catMap = new Map();
  allSkills.forEach((s) => {
    if (!catMap.has(s.category)) catMap.set(s.category, 0);
  });
  forCatCounts.forEach((s) => {
    catMap.set(s.category, (catMap.get(s.category) || 0) + 1);
  });
  const catDefs = [...catMap.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));

  const filtered = sortSkills(
    queryMatched.filter(
      (s) =>
        matchesStatusSet(s, state.skillsStatusSet) &&
        matchesSourceSet(s, state.skillsSourceSet) &&
        matchesCategorySet(s, state.skillsCategorySet)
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
          const pluginTag = s.plugin ? ` · ${s.plugin}` : "";
          const usedBadge =
            s.used_count > 0
              ? renderStatusPill("ok", `Used ${s.used_count}×`)
              : `<span class="tag-chip">Unused</span>`;
          return `
            <article class="skill-card" data-skill-card="${esc(s.id)}">
              <div class="skill-card-top">
                <div class="skill-slug">/${esc(s.id)}</div>
                <button type="button" class="star-btn" data-star-id="${esc(s.id)}" aria-pressed="${isStar ? "true" : "false"}" aria-label="Bookmark ${esc(s.id)}">${isStar ? "★" : "☆"}</button>
              </div>
              <p class="skill-desc">${esc(s.desc)}</p>
              <div class="skill-meta-row">
                ${usedBadge}
                <span class="tag-chip">${esc(s.source)}${esc(pluginTag)}</span>
                <span class="tag-chip">${esc(s.category)}</span>
              </div>
              <div class="skill-card-actions">
                <button type="button" class="btn btn-primary btn-sm" data-copy-skill="${esc(s.id)}">Copy Prompt</button>
                <button type="button" class="btn btn-sm" data-open-skill="${esc(s.id)}">Preview SKILL.md</button>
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
        <span class="tag-chip tabular">${fmtNum(state.data.skills_used_count || 0)} of ${fmtNum(allSkills.length)} loaded in recent chats</span>
      </div>
      <p class="so-what" style="margin-bottom:14px;">So what: Skills give Antigravity specialist workflows on demand without bloating every turn. Filter by <strong>My Stack</strong> or <strong>Unused</strong> to uncover tools you already own.</p>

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
          <span>Enable/disable toggles arrive in v3.3</span>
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

  const searchEl = document.getElementById("skillsSearchInput");
  searchEl?.addEventListener("input", (e) => {
    state.skillsQuery = e.target.value;
    state.skillsLimit = PAGE_STEP;
    const caret = e.target.selectionStart;
    renderSkills();
    const nextEl = document.getElementById("skillsSearchInput");
    if (nextEl) {
      nextEl.focus();
      nextEl.setSelectionRange(caret, caret);
    }
  });

  document.getElementById("skillsClearSearchBtn")?.addEventListener("click", () => {
    state.skillsQuery = "";
    state.skillsLimit = PAGE_STEP;
    renderSkills();
    document.getElementById("skillsSearchInput")?.focus();
  });

  document.getElementById("skillsSortSelect")?.addEventListener("change", (e) => {
    state.skillsSort = e.target.value;
    state.skillsLimit = PAGE_STEP;
    renderSkills();
  });

  const resetAll = () => {
    state.skillsQuery = "";
    state.skillsStatusSet.clear();
    state.skillsSourceSet.clear();
    state.skillsCategorySet.clear();
    state.skillsLimit = PAGE_STEP;
    renderSkills();
  };
  document.getElementById("resetSkillFacetsBtn")?.addEventListener("click", resetAll);
  document.getElementById("emptyResetFiltersBtn")?.addEventListener("click", resetAll);

  root.querySelectorAll("[data-facet-status]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetStatus;
      if (cb.checked) state.skillsStatusSet.add(v);
      else state.skillsStatusSet.delete(v);
      state.skillsLimit = PAGE_STEP;
      renderSkills();
    });
  });

  root.querySelectorAll("[data-facet-source]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetSource;
      if (cb.checked) state.skillsSourceSet.add(v);
      else state.skillsSourceSet.delete(v);
      state.skillsLimit = PAGE_STEP;
      renderSkills();
    });
  });

  root.querySelectorAll("[data-facet-cat]").forEach((cb) => {
    cb.addEventListener("change", () => {
      const v = cb.dataset.facetCat;
      if (cb.checked) state.skillsCategorySet.add(v);
      else state.skillsCategorySet.delete(v);
      state.skillsLimit = PAGE_STEP;
      renderSkills();
    });
  });

  document.getElementById("skillsLoadMoreBtn")?.addEventListener("click", () => {
    state.skillsLimit += PAGE_STEP;
    renderSkills();
  });

  document.getElementById("skillsCardsGrid")?.addEventListener("click", (e) => {
    const starBtn = e.target.closest("[data-star-id]");
    if (starBtn) {
      toggleBookmark(starBtn.dataset.starId);
      renderSkills();
      return;
    }
    const copyBtn = e.target.closest("[data-copy-skill]");
    if (copyBtn) {
      const slug = copyBtn.dataset.copySkill;
      copyToClipboard(`Use the ${slug} skill to help me with `, `Copied prompt for ${slug}`);
      return;
    }
    const openBtn = e.target.closest("[data-open-skill]");
    if (openBtn) {
      const sk = allSkills.find((x) => x.id === openBtn.dataset.openSkill);
      if (sk) openSkillModal(sk);
    }
  });
}
