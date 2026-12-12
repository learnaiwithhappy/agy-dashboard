// AGY Dashboard v3 — Pro Tab: MCP & Plugins (Sanitized Inventory: Name, Transport & Skill Count Only)

import { state } from "./state.js";
import { esc, fmtNum, renderStatusPill, renderInfoBtn } from "./util.js";

export function renderMcp() {
  const root = document.getElementById("panel-mcp");
  if (!root) return;

  const servers = state.data.mcp_servers || [];
  const plugins = state.data.plugins || [];
  const enabledCount = servers.filter((m) => m.enabled).length;

  const mcpHtml = servers.length
    ? servers
        .map(
          (m) => `
          <div class="action-card">
            <div class="action-head">
              <strong class="mono" style="font-size:14px;">${esc(m.name)}</strong>
              ${m.enabled ? renderStatusPill("ok", "Enabled") : renderStatusPill("warn", "Disabled")}
            </div>
            <div class="meter-caption">Transport: <strong>${esc(m.transport)}</strong></div>
          </div>
        `
        )
        .join("")
    : `<p class="meter-caption">No MCP servers configured in ~/.gemini/config/mcp_config.json.</p>`;

  const pluginsHtml = plugins.length
    ? plugins
        .map(
          (p) => `
          <div class="action-card">
            <div class="action-head">
              <strong class="mono" style="font-size:14px;">${esc(p.name)}</strong>
              <span class="tag-chip tabular">${fmtNum(p.skills)} skill${p.skills === 1 ? "" : "s"}</span>
            </div>
            <div class="meter-caption">${p.has_rules ? "Includes plugin rules · " : ""}Installed in <code>~/.gemini/config/plugins</code></div>
          </div>
        `
        )
        .join("")
    : `<p class="meter-caption">No plugins installed in ~/.gemini/config/plugins.</p>`;

  root.innerHTML = `
    <div class="grid-2">
      <div class="card-panel">
        <div class="panel-head">
          <div class="panel-title-row">
            <h2 class="panel-title">Configured MCP Servers</h2>
            ${renderInfoBtn("mcp_pro")}
          </div>
          <span class="tag-chip tabular">${fmtNum(enabledCount)} / ${fmtNum(servers.length)} active</span>
        </div>
        <p class="so-what">So what: Shows live tool bridges available to Antigravity. Sanitized by design — secrets, env vars, headers, and CLI args are never read.</p>
        <div class="stack-sm">${mcpHtml}</div>
      </div>

      <div class="card-panel">
        <div class="panel-head">
          <div class="panel-title-row">
            <h2 class="panel-title">Installed Skill Plugins</h2>
            ${renderInfoBtn("mcp_pro")}
          </div>
          <span class="tag-chip tabular">${fmtNum(plugins.length)} bundle${plugins.length === 1 ? "" : "s"}</span>
        </div>
        <p class="so-what">So what: Domain skill packs installed under <code>~/.gemini/config/plugins</code>.</p>
        <div class="stack-sm">${pluginsHtml}</div>
      </div>
    </div>
  `;
}
