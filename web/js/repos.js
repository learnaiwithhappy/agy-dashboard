// AGY Dashboard v3.4 — Pro Tab: Multi-Account Repos Hub, Scan Folders, GH PR/CI & Local Commit

import { state } from "./state.js";
import {
  esc,
  fmtNum,
  maskRepoName,
  maskRepoPath,
  maskBranchName,
  renderStatusPill,
  renderInfoBtn,
  copyToClipboard,
  showToast,
} from "./util.js";
import {
  actionsEnabled,
  closeActionOverlays,
  fetchWithToken,
  postAction,
  previewAndApplyAction,
} from "./actions.js";

const RP_CONVENTIONAL_RE = /^(feat|fix|refactor|docs|test|chore|perf|style|build|ci|revert)(\([A-Za-z0-9._/-]+\))?!?:\s+\S+/i;
let rpLastRefreshCb = null;

function rpMaskAccount(acc, index) {
  if (!state.streamSafe || acc === "Local-only") return acc;
  return `account-${index + 1}`;
}

function rpQualityPill(q) {
  if (!q) return `<span class="tag-chip">No commits</span>`;
  if (q.tier === "good") return renderStatusPill("ok", q.label || "Conventional + Body");
  if (q.tier === "partial") return renderStatusPill("warn", q.label || "Subject only");
  return renderStatusPill("crit", q.label || "Non-conventional");
}

function rpRenderDiffLinesInto(preEl, diffText) {
  preEl.replaceChildren();
  const lines = String(diffText || "").split(/\r?\n/);
  for (const ln of lines) {
    const row = document.createElement("div");
    row.className = "diff-line";
    if (ln.startsWith("+++") || ln.startsWith("---")) row.classList.add("diff-file");
    else if (ln.startsWith("@@")) row.classList.add("diff-hunk");
    else if (ln.startsWith("+")) row.classList.add("diff-add");
    else if (ln.startsWith("-")) row.classList.add("diff-del");
    row.textContent = ln;
    preEl.appendChild(row);
  }
}

function rpValidateCommitInputs() {
  const subj = (document.getElementById("commitSubjectInput")?.value || "").trim();
  const body = (document.getElementById("commitBodyInput")?.value || "").trim();
  const hint = document.getElementById("commitQualityHint");
  const btn = document.getElementById("commitPreviewBtn");
  const hasConv = RP_CONVENTIONAL_RE.test(subj);
  const bodyChars = body.replace(/\s+/g, "").length;
  const checkedCount = document.querySelectorAll("#commitFilesList input[type='checkbox']:checked").length;

  if (hint) {
    if (!subj) hint.textContent = "Required: feat/fix/chore(scope): summary";
    else if (!hasConv) hint.textContent = "▲ Use conventional format (e.g. feat(ui): summary)";
    else if (bodyChars < 10) hint.textContent = "▲ Add at least 10 chars in body explaining Why & Changes";
    else hint.textContent = "✓ Conventional subject + body ready";
  }
  if (btn) {
    btn.disabled = !(hasConv && bodyChars >= 10 && checkedCount > 0);
  }
}

async function rpOpenCommitModal(repoKey, refreshFn) {
  const modal = document.getElementById("repoCommitModal");
  if (!modal) return;
  const metaEl = document.getElementById("commitModalMeta");
  const idBanner = document.getElementById("commitIdentityBanner");
  const filesList = document.getElementById("commitFilesList");
  const subjEl = document.getElementById("commitSubjectInput");
  const bodyEl = document.getElementById("commitBodyInput");
  const previewBtn = document.getElementById("commitPreviewBtn");

  if (metaEl) metaEl.textContent = `Inspecting ${repoKey}...`;
  if (idBanner) idBanner.innerHTML = `<span class="meter-caption">Checking git author identity and file diffs...</span>`;
  if (filesList) filesList.innerHTML = "";
  modal.hidden = false;

  const closeModal = () => {
    modal.hidden = true;
  };
  document.getElementById("commitCloseBtn").onclick = closeModal;
  document.getElementById("commitCancelBtn").onclick = closeModal;
  modal.onclick = (e) => {
    if (e.target === modal) closeModal();
  };

  try {
    const info = await fetchWithToken(`/api/repos/inspect?repo=${encodeURIComponent(repoKey)}`);
    if (metaEl) {
      const dispBranch = state.streamSafe ? maskBranchName(info.branch, 0) : info.branch;
      const dispRepo = state.streamSafe ? "workspace-repo" : info.repo;
      metaEl.textContent = `${dispRepo} · branch ${dispBranch} · ${info.path_masked}`;
    }
    if (idBanner) {
      if (info.identity_ok) {
        idBanner.innerHTML = `
          <span>✓ Author identity: <strong>${esc(info.author_name)}</strong> &lt;${esc(info.author_email)}&gt;</span>
          <span class="tag-chip">includeIf verified</span>
        `;
      } else {
        idBanner.innerHTML = `
          <span>◆ <strong>Missing git author identity (user.name / user.email)</strong> — add origin remote matching ~/.gitconfig includeIf first. Commits are blocked until fixed.</span>
        `;
      }
    }

    const files = info.files || [];
    if (filesList) {
      if (!files.length) {
        filesList.innerHTML = `<p class="meter-caption">Working tree is clean — no changed files to commit.</p>`;
      } else {
        filesList.innerHTML = files
          .map(
            (f, idx) => `
            <div class="commit-file-item">
              <label style="display:flex;align-items:center;justify-content:space-between;gap:8px;cursor:pointer;">
                <span style="display:flex;align-items:center;gap:8px;min-width:0;">
                  <input type="checkbox" class="commit-file-cb" value="${esc(f.path)}" checked />
                  <span class="tag-chip mono">${esc(f.status)}</span>
                  <span class="mono" style="font-size:12px;word-break:break-all;">${esc(f.path)}</span>
                </span>
              </label>
              <details style="margin-top:6px;">
                <summary class="meter-caption" style="cursor:pointer;">Show diff preview</summary>
                <div class="diff-box" data-commit-diff-idx="${idx}" style="margin-top:6px;max-height:180px;"></div>
              </details>
            </div>
          `
          )
          .join("");
        files.forEach((f, idx) => {
          const box = filesList.querySelector(`[data-commit-diff-idx="${idx}"]`);
          if (box) rpRenderDiffLinesInto(box, f.diff || "(No diff preview)");
        });
      }
    }

    if (subjEl) subjEl.value = info.default_subject || "";
    if (bodyEl) bodyEl.value = info.default_body || "";

    document.getElementById("commitSelectAllBtn").onclick = () => {
      filesList?.querySelectorAll(".commit-file-cb").forEach((cb) => {
        cb.checked = true;
      });
      rpValidateCommitInputs();
    };
    document.getElementById("commitSelectNoneBtn").onclick = () => {
      filesList?.querySelectorAll(".commit-file-cb").forEach((cb) => {
        cb.checked = false;
      });
      rpValidateCommitInputs();
    };

    filesList?.querySelectorAll(".commit-file-cb").forEach((cb) => {
      cb.addEventListener("change", rpValidateCommitInputs);
    });
    if (subjEl) subjEl.oninput = rpValidateCommitInputs;
    if (bodyEl) bodyEl.oninput = rpValidateCommitInputs;
    rpValidateCommitInputs();

    if (previewBtn) {
      if (!info.identity_ok) previewBtn.disabled = true;
      previewBtn.onclick = () => {
        const chosenFiles = [...(filesList?.querySelectorAll(".commit-file-cb:checked") || [])].map((cb) => cb.value);
        const subject = (subjEl?.value || "").trim();
        const body = (bodyEl?.value || "").trim();
        closeModal();
        previewAndApplyAction(
          "git.commit",
          { repo: info.repo, files: chosenFiles, subject, body },
          "Committed locally",
          refreshFn
        );
      };
    }
  } catch (err) {
    if (idBanner) {
      idBanner.innerHTML = `<span>▲ ${esc(err.message || "Could not inspect repository")}</span>`;
    }
    if (previewBtn) previewBtn.disabled = true;
  }
}

function rpOpenRootsModal(meta, refreshFn) {
  const modal = document.getElementById("repoRootsModal");
  if (!modal) return;
  const defList = document.getElementById("rootsDefaultList");
  const ta = document.getElementById("rootsExtraTextarea");

  const defaults = meta?.default_roots || ["~/knowledge", "~/agy-workspace", "~/source/repos"];
  if (defList) {
    defList.innerHTML = defaults.map((d) => `<span class="tag-chip mono">${esc(d)}</span>`).join("");
  }
  if (ta) {
    ta.value = (meta?.extra_roots_masked || []).join("\n");
  }

  const closeModal = () => {
    modal.hidden = true;
  };
  document.getElementById("rootsCloseBtn").onclick = closeModal;
  document.getElementById("rootsCancelBtn").onclick = closeModal;
  modal.onclick = (e) => {
    if (e.target === modal) closeModal();
  };

  document.getElementById("rootsSaveBtn").onclick = () => {
    const lines = String(ta?.value || "")
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    closeModal();
    previewAndApplyAction(
      "repos.set_roots",
      { extra_roots: lines },
      "Updated repo scan folders",
      refreshFn
    );
  };

  modal.hidden = false;
  ta?.focus();
}

async function rpCheckGhStatus(force = false) {
  if (!actionsEnabled()) return;
  state.reposGhLoading = true;
  renderRepos(rpLastRefreshCb);
  try {
    const res = await postAction("/api/repos/gh_status", { force });
    state.reposGhStatus = res;
    if (!res.gh_available) {
      showToast(res.message || "GitHub CLI (gh) is not installed");
    } else {
      showToast("Updated GitHub PRs & CI status ✓");
    }
  } catch (err) {
    showToast(err.message || "Failed to check GitHub PRs & CI");
  } finally {
    state.reposGhLoading = false;
    renderRepos(rpLastRefreshCb);
  }
}

export function renderRepos(onRefresh = null) {
  const root = document.getElementById("panel-repos");
  if (!root) return;
  rpLastRefreshCb = onRefresh || rpLastRefreshCb;
  const canAct = actionsEnabled();

  const repos = state.data.git_repos || [];
  const meta = state.data.repos_meta || {};
  const accounts = meta.accounts || [];
  const feed = meta.recent_commits_feed || [];
  const dirtyCount = Number(state.data.dirty_repos_count || 0);
  const ghMap = state.reposGhStatus?.repos || {};

  // Keep account filter valid if repos changed
  const accountNames = accounts.map((a) => a.account);
  if (state.reposAccountFilter !== "all" && !accountNames.includes(state.reposAccountFilter)) {
    state.reposAccountFilter = "all";
  }

  const accIndexMap = new Map(accountNames.map((a, i) => [a, i]));
  const showAccountPills = accounts.length > 1;

  const accountPillsHtml = showAccountPills
    ? `
      <div class="pill-bar" role="group" aria-label="Filter repositories by GitHub account" style="margin-bottom:14px;">
        <button type="button" class="pill-btn" data-repo-acc="all" aria-pressed="${state.reposAccountFilter === "all" ? "true" : "false"}">
          All (${fmtNum(repos.length)})
        </button>
        ${accounts
          .map((a, idx) => {
            const dispAcc = rpMaskAccount(a.account, idx);
            return `
              <button type="button" class="pill-btn" data-repo-acc="${esc(a.account)}" aria-pressed="${state.reposAccountFilter === a.account ? "true" : "false"}">
                ${esc(dispAcc)} (${fmtNum(a.count)})
              </button>
            `;
          })
          .join("")}
      </div>
    `
    : "";

  const visibleRepos =
    state.reposAccountFilter === "all"
      ? repos
      : repos.filter((r) => (r.account || "Local-only") === state.reposAccountFilter);

  const visibleFeed =
    state.reposAccountFilter === "all"
      ? feed
      : feed.filter((c) => (c.account || "Local-only") === state.reposAccountFilter);

  const rowsHtml = visibleRepos.length
    ? visibleRepos
        .map((r, idx) => {
          const dispName = maskRepoName(r, idx);
          const dispPath = maskRepoPath(r, idx);
          const accIdx = accIndexMap.get(r.account || "Local-only") || 0;
          const dispAcc = rpMaskAccount(r.account || "Local-only", accIdx);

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

          const idHtml = r.identity_ok
            ? `<span class="tag-chip">${esc(state.streamSafe ? "stream-safe@local" : r.author_email)}</span>`
            : renderStatusPill("crit", "Missing identity");

          const ghInfo = ghMap[r.name];
          let ghHtml = "";
          if (ghInfo) {
            if (ghInfo.error) {
              ghHtml = `<div class="meter-caption">PR/CI: ${esc(ghInfo.error)}</div>`;
            } else {
              const prTxt = `${ghInfo.open_prs} open PR${ghInfo.open_prs === 1 ? "" : "s"}`;
              const ciConc = ghInfo.ci?.conclusion || ghInfo.ci?.status || "no runs";
              ghHtml = `<div class="meter-caption">GitHub: ${esc(prTxt)} · CI: <strong>${esc(ciConc)}</strong></div>`;
            }
          }

          const lc = r.last_commit;
          const lcHtml = lc
            ? `<div>${rpQualityPill(lc.quality)}</div>
               <div class="meter-caption">${esc(state.streamSafe ? `Commit recorded (${lc.quality?.label || ""})` : `${lc.short_sha} · ${lc.subject}`)}</div>`
            : `<span class="meter-caption">No commits</span>`;

          const warnNotes = (r.warnings || []).filter((w) => !w.includes("uncommitted"));
          const warnHtml = warnNotes.length
            ? `<div class="repo-warn-list">${warnNotes.map((w) => `<span class="tag-chip">▲ ${esc(w)}</span>`).join("")}</div>`
            : "";

          const commitBtn =
            r.dirty > 0
              ? `<button type="button" class="btn btn-primary btn-sm" data-commit-repo="${esc(r.name)}" ${canAct ? "" : 'disabled title="Live mode only"'}>Commit (${fmtNum(r.dirty)})</button>`
              : "";

          return `
            <tr>
              <td>
                <div style="font-weight:600;">${esc(dispName)}</div>
                <div class="meter-caption mono">${esc(dispAcc)} · ${esc(dispPath)}</div>
              </td>
              <td>
                <div class="mono" style="color:var(--accent);font-weight:600;">${esc(maskBranchName(r.branch, idx))}</div>
                <div style="margin-top:4px;">${idHtml}</div>
              </td>
              <td>
                ${statusBadge}
                ${ghHtml}
                ${warnHtml}
              </td>
              <td>${lcHtml}</td>
              <td>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                  ${commitBtn}
                  <button type="button" class="btn btn-sm" data-copy-repo-path="${esc(dispPath)}">Copy Path</button>
                </div>
              </td>
            </tr>
          `;
        })
        .join("")
    : `<tr><td colspan="5" class="meter-caption">No local Git repositories match this filter.</td></tr>`;

  const feedHtml = visibleFeed.length
    ? visibleFeed
        .slice(0, 12)
        .map((c, idx) => {
          const rLabel = state.streamSafe ? `workspace-repo` : c.repo;
          const accLabel = rpMaskAccount(c.account || "Local-only", accIndexMap.get(c.account || "Local-only") || 0);
          const subj = state.streamSafe
            ? `Commit #${idx + 1} (${c.quality?.label || "recorded"})`
            : `${c.short_sha} · ${c.subject}`;
          return `
            <div class="history-entry" style="flex-direction:row;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
              <div>
                <div style="font-size:13px;font-weight:600;">${esc(subj)}</div>
                <div class="meter-caption mono">${esc(rLabel)} (${esc(accLabel)}) · ${esc(c.date_display)}</div>
              </div>
              ${rpQualityPill(c.quality)}
            </div>
          `;
        })
        .join("")
    : `<p class="meter-caption">No recent commits found across matching repositories.</p>`;

  root.innerHTML = `
    <div class="card-panel" style="margin-bottom:16px;">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">Workspace Git &amp; Multi-Account Sync Health</h2>
          ${renderInfoBtn("repos_pro")}
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
          ${
            dirtyCount > 0
              ? renderStatusPill("warn", `${dirtyCount} need attention`)
              : renderStatusPill("ok", `All ${fmtNum(repos.length)} clean`)
          }
          <button type="button" class="btn btn-sm" id="reposCheckGhBtn" ${canAct && !state.reposGhLoading ? "" : "disabled"}>
            ${state.reposGhLoading ? "Checking GitHub..." : "Check GitHub PRs & CI"}
          </button>
          <button type="button" class="btn btn-sm" id="reposManageRootsBtn" ${canAct ? "" : 'disabled title="Live mode only"'}>
            Manage Scan Folders
          </button>
        </div>
      </div>
      <p class="so-what">So what: Keeps multi-account Git identities clean, flags dirty or unpushed work before you switch machines, and lets you make local-only conventional commits with per-file diff inspection.</p>

      ${accountPillsHtml}

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Repository &amp; Account</th>
              <th>Branch &amp; Identity</th>
              <th>Sync &amp; Warnings</th>
              <th>Last Commit Quality</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
    </div>

    <div class="card-panel">
      <div class="panel-head">
        <div class="panel-title-row">
          <h2 class="panel-title">Recent Commits &amp; Hygiene Feed</h2>
          ${renderInfoBtn("repos_commits_feed")}
        </div>
        <span class="tag-chip tabular">${fmtNum(visibleFeed.length)} recent commits</span>
      </div>
      <p class="so-what">Checks whether recent commits include a conventional subject and multi-line Why/Changes body.</p>
      <div class="stack-sm">${feedHtml}</div>
    </div>
  `;

  root.querySelectorAll("[data-repo-acc]").forEach((btn) => {
    btn.onclick = () => {
      state.reposAccountFilter = btn.dataset.repoAcc;
      renderRepos(rpLastRefreshCb);
    };
  });
  root.querySelectorAll("[data-copy-repo-path]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.copyRepoPath, "Copied repository path");
  });
  root.querySelectorAll("[data-commit-repo]").forEach((btn) => {
    btn.onclick = () => rpOpenCommitModal(btn.dataset.commitRepo, rpLastRefreshCb);
  });
  document.getElementById("reposCheckGhBtn")?.addEventListener("click", () => rpCheckGhStatus(false));
  document.getElementById("reposManageRootsBtn")?.addEventListener("click", () => rpOpenRootsModal(meta, rpLastRefreshCb));
}
