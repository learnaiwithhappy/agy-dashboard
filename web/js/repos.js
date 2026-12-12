// AGY Dashboard v3 — Pro Tab: Repos (Restyled Workspace Git & Sync Health)

import { state } from "./state.js";
import {
  esc,
  fmtNum,
  maskRepoName,
  maskRepoPath,
  renderStatusPill,
  renderInfoBtn,
  copyToClipboard,
} from "./util.js";

export function renderRepos() {
  const root = document.getElementById("panel-repos");
  if (!root) return;

  const repos = state.data.git_repos || [];
  const dirtyCount = Number(state.data.dirty_repos_count || 0);

  const rowsHtml = repos.length
    ? repos
        .map((r, idx) => {
          let statusBadge = renderStatusPill("ok", "Clean & synced");
          if (r.dirty > 0 && r.ahead > 0) {
            statusBadge = renderStatusPill("warn", `${r.dirty} uncommitted · ↑${r.ahead} unpushed`);
          } else if (r.dirty > 0) {
            statusBadge = renderStatusPill("warn", `${r.dirty} uncommitted`);
          } else if (r.ahead > 0) {
            statusBadge = renderStatusPill("warn", `↑${r.ahead} unpushed`);
          } else if (r.behind > 0) {
            statusBadge = renderStatusPill("warn", `↓${r.behind} behind`);
          }

          const dispName = maskRepoName(r, idx);
          const dispPath = maskRepoPath(r, idx);

          return `
            <tr>
              <td style="font-weight:600;">${esc(dispName)}</td>
              <td class="mono" style="color:var(--accent);">${esc(r.branch)}</td>
              <td>${statusBadge}</td>
              <td class="mono meter-unit">${esc(dispPath)}</td>
              <td>
                <button type="button" class="btn btn-sm" data-copy-repo-path="${esc(dispPath)}">Copy Path</button>
              </td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="5" class="meter-caption">No local Git repositories discovered in ~/knowledge or ~/source/repos.</td></tr>`;

  root.innerHTML = `
    <div class="card-panel">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">Workspace Git &amp; Multi-Repo Sync Health</h2>
          ${renderInfoBtn("repos_pro")}
        </div>
        ${
          dirtyCount > 0
            ? renderStatusPill("warn", `${dirtyCount} need attention`)
            : renderStatusPill("ok", `All ${fmtNum(repos.length)} clean`)
        }
      </div>
      <p class="so-what">So what: Dirty or unpushed repos float to the top so you never switch machines without syncing commits. Local one-click commit arrives in v3.4.</p>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Repository</th>
              <th>Branch</th>
              <th>Sync Status</th>
              <th>Location</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-copy-repo-path]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.copyRepoPath, "Copied repository path");
  });
}
