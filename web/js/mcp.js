// AGY Dashboard v3.4 — Pro Tab: Sanitized MCP & Plugins (Telemetry, Tool Drawer & Starter Prompts)

import { state } from "./state.js";
import {
  esc,
  fmtNum,
  renderStatusPill,
  renderInfoBtn,
  copyToClipboard,
} from "./util.js";
import { openSkillModalBySlug } from "./ui.js";
import { tmStagePrompt } from "./terminal.js";
import { actionsEnabled, previewAndApplyAction } from "./actions.js";

function mpRenderToolDrawer(server) {
  if (state.expandedMcpServer !== server.name) return "";
  const tools = server.tools || [];
  if (!tools.length) {
    return `
      <div class="mcp-tool-drawer">
        <span class="meter-caption">No local schema files found under <code>~/.gemini/antigravity-cli/mcp/${esc(server.name)}/</code>.</span>
      </div>
    `;
  }
  const rows = tools
    .map((t) => {
      const prompt = `Use the ${server.name} MCP tool '${t.name}' to help me with `;
      const paramsTxt = (t.params || []).length ? `Params: ${t.params.join(", ")}` : "No required params";
      return `
        <div class="mcp-tool-row">
          <div style="min-width:0;">
            <div class="mono" style="font-size:12px;font-weight:600;color:var(--text);">${esc(t.name)}</div>
            <div class="meter-caption">${esc(t.description || paramsTxt)}</div>
            ${t.description && (t.params || []).length ? `<div class="meter-unit mono">${esc(paramsTxt)}</div>` : ""}
          </div>
          <div style="display:flex;gap:6px;flex-shrink:0;">
            <button type="button" class="btn btn-primary btn-sm tm-live-only" data-mcp-stage="${esc(prompt)}">▶ Stage</button>
            <button type="button" class="btn btn-sm" data-mcp-copy="${esc(prompt)}">Copy</button>
          </div>
        </div>
      `;
    })
    .join("");

  return `<div class="mcp-tool-drawer">${rows}</div>`;
}

export function renderMcp(onRefresh) {
  const root = document.getElementById("panel-mcp");
  if (!root) return;
  const canAct = actionsEnabled();

  const servers = state.data.mcp_servers || [];
  const plugins = state.data.plugins || [];
  const enabledCount = servers.filter((m) => m.enabled).length;
  const unusedEnabledCount = servers.filter((m) => m.enabled && Number(m.calls_30d || 0) === 0).length;

  const mcpHtml = servers.length
    ? servers
        .map((m) => {
          const isOpen = state.expandedMcpServer === m.name;
          const c7 = Number(m.calls_7d || 0);
          const c30 = Number(m.calls_30d || 0);
          const usageChip =
            c30 > 0
              ? renderStatusPill("ok", `${fmtNum(c30)} calls (30d)`)
              : m.enabled
              ? renderStatusPill("warn", "0 calls (30d)")
              : `<span class="tag-chip">Disabled</span>`;

          return `
            <div class="action-card">
              <div class="action-head">
                <div>
                  <strong class="mono" style="font-size:14px;">${esc(m.name)}</strong>
                  <div class="meter-caption">Transport: <strong>${esc(m.transport)}</strong> · Tools: <strong>${fmtNum(m.tools_count || 0)}</strong></div>
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                  ${usageChip}
                  ${m.enabled ? renderStatusPill("ok", "Enabled") : renderStatusPill("warn", "Disabled")}
                </div>
              </div>
              <div class="meter-caption tabular">
                Last 7d: <strong>${fmtNum(c7)} calls</strong> · Last 30d: <strong>${fmtNum(c30)} calls</strong>${m.last_used ? ` · Last used: ${esc(m.last_used)}` : ""}
              </div>
              <div class="action-foot">
                <button type="button" class="btn btn-primary btn-sm tm-live-only" data-mcp-stage="${esc(m.starter_prompt || `Use the ${m.name} MCP server`)}">▶ Send to Terminal</button>
                <button type="button" class="btn btn-sm" data-mcp-copy="${esc(m.starter_prompt || `Use the ${m.name} MCP server`)}">Copy Starter Prompt</button>
                <button type="button" class="btn btn-sm" data-mcp-toggle="${esc(m.name)}" aria-expanded="${isOpen ? "true" : "false"}">
                  ${isOpen ? "Hide Tools" : `Inspect Tools (${fmtNum(m.tools_count || 0)})`}
                </button>
                <button type="button" class="btn btn-sm tm-live-only" data-mcp-power="${esc(m.name)}" data-mcp-next="${m.enabled ? "0" : "1"}" ${canAct ? "" : "disabled"}>
                  ${m.enabled ? "Disable Server" : "Enable Server"}
                </button>
              </div>
              ${mpRenderToolDrawer(m)}
            </div>
          `;
        })
        .join("")
    : `<p class="meter-caption">No MCP servers configured in ~/.gemini/config/mcp_config.json.</p>`;

  const pluginsHtml = plugins.length
    ? plugins
        .map((p) => {
          const slugs = p.skill_slugs || [];
          const pEnabled = p.enabled !== false;
          const chips = slugs
            .slice(0, 6)
            .map((sl) => `<button type="button" class="try-chip" data-plugin-skill="${esc(sl)}">/${esc(sl)}</button>`)
            .join("");
          return `
            <div class="action-card">
              <div class="action-head">
                <strong class="mono" style="font-size:14px;">${esc(p.name)}</strong>
                <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                  <span class="tag-chip tabular">${fmtNum(p.skills)} skill${p.skills === 1 ? "" : "s"}</span>
                  <span class="tag-chip tabular">${fmtNum(p.used_count_30d || 0)} loads (30d)</span>
                  ${pEnabled ? renderStatusPill("ok", "Enabled") : renderStatusPill("warn", "Disabled")}
                </div>
              </div>
              <div class="meter-caption">${p.has_rules ? "Includes plugin rules · " : ""}Installed in <code>~/.gemini/config/plugins</code>${p.last_used ? ` · Last used: ${esc(p.last_used)}` : ""}</div>
              ${chips ? `<div class="try-row">${chips}</div>` : ""}
              <div class="action-foot">
                <button type="button" class="btn btn-primary btn-sm tm-live-only" data-mcp-stage="${esc(p.starter_prompt || `Use the ${p.name} plugin`)}">▶ Send to Terminal</button>
                <button type="button" class="btn btn-sm" data-mcp-copy="${esc(p.starter_prompt || `Use the ${p.name} plugin`)}">Copy Starter Prompt</button>
                <button type="button" class="btn btn-sm tm-live-only" data-plugin-power="${esc(p.name)}" data-plugin-next="${pEnabled ? "0" : "1"}" ${canAct ? "" : "disabled"}>
                  ${pEnabled ? "Disable Plugin" : "Enable Plugin"}
                </button>
              </div>
            </div>
          `;
        })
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
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <span class="tag-chip tabular">${fmtNum(enabledCount)} / ${fmtNum(servers.length)} active</span>
            ${unusedEnabledCount > 0 ? renderStatusPill("warn", `${unusedEnabledCount} unused 30d`) : ""}
          </div>
        </div>
        <p class="so-what">So what: Inspect sanitized tool schemas and spot MCP servers sitting idle so you use live bridges instead of brittle scripts. Secrets, env vars, headers, and args are never read.</p>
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
        <p class="so-what">So what: Click any plugin skill chip to preview its playbook or copy a starter prompt into Antigravity.</p>
        <div class="stack-sm">${pluginsHtml}</div>
      </div>
    </div>
  `;

  root.querySelectorAll("[data-mcp-toggle]").forEach((btn) => {
    btn.onclick = () => {
      const nm = btn.dataset.mcpToggle;
      state.expandedMcpServer = state.expandedMcpServer === nm ? "" : nm;
      renderMcp();
    };
  });
  root.querySelectorAll("[data-mcp-stage]").forEach((btn) => {
    btn.onclick = () => tmStagePrompt(btn.dataset.mcpStage);
  });
  root.querySelectorAll("[data-mcp-copy]").forEach((btn) => {
    btn.onclick = () => copyToClipboard(btn.dataset.mcpCopy, "Copied starter prompt — paste into Antigravity");
  });
  root.querySelectorAll("[data-plugin-skill]").forEach((btn) => {
    btn.onclick = () => openSkillModalBySlug(btn.dataset.pluginSkill);
  });
  root.querySelectorAll("[data-mcp-power]").forEach((btn) => {
    btn.onclick = () =>
      previewAndApplyAction(
        "mcp.toggle",
        { server: btn.dataset.mcpPower, enabled: btn.dataset.mcpNext === "1" },
        "Updated MCP config",
        onRefresh
      );
  });
  root.querySelectorAll("[data-plugin-power]").forEach((btn) => {
    btn.onclick = () =>
      previewAndApplyAction(
        "plugin.toggle",
        { plugin: btn.dataset.pluginPower, enabled: btn.dataset.pluginNext === "1" },
        "Updated plugin config",
        onRefresh
      );
  });
}
