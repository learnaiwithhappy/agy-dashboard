#!/usr/bin/env python3
"""
Smart Rules & Skills Coach for AGY Dashboard.

Pure, zero-dependency heuristics that turn per-session transcript signals into
actionable "Coach Playbook" cards:

  * rule             - a GEMINI.md rule that would prevent recurring friction
  * new_skill        - a recurring workflow with no matching skill -> SKILL.md stub
  * underused_skill  - an installed skill that matches work you did by hand
  * efficiency       - context / model-tier habits that waste quota

Nothing here writes to disk. GEMINI.md text is only used for a local
"already covered" keyword check and is never returned in the payload.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any, Iterable

# --------------------------------------------------------------------------- #
# Signal detection patterns
# --------------------------------------------------------------------------- #

CORRECTION_RE = re.compile(
    r"(^\s*no[\s,.!]|^\s*nope\b|\bdon'?t\b|\bdo not\b|\bthat (didn'?t|did not|isn'?t|is not|doesn'?t) work"
    r"|\bdidn'?t (render|work|load|open)|\bwrong\b|\bactually\b|\bstill (broken|not|failing)\b"
    r"|\binstead\b|\bwhy did you\b|\bnot what i\b|\bstop\b|\bundo\b|\brevert\b)",
    re.I,
)

# theme -> (keywords, rule title, rule markdown, GEMINI.md cover keywords)
CORRECTION_THEMES: list[dict[str, Any]] = [
    {
        "key": "verify-output",
        "kw": ["render", "blank", "link", "browser", "not loading", "doesn't open", "won't open", "404", "localhost", "http"],
        "title": "Verify rendered output before handing it off",
        "rule": "- **Verify Rendered Output**: After building a web page, server, or UI, probe it yourself "
                "(`curl` / `Invoke-WebRequest` / browser snapshot) and hand me a clickable `http://` link — "
                "never a `file://` link to raw HTML or an unverified URL.",
        "cover": ["http", "render"],
    },
    {
        "key": "accuracy",
        "kw": ["wrong", "incorrect", "not true", "made up", "inflated", "doesn't match", "not right", "hallucinat", "off by"],
        "title": "Double-check numbers & facts against the source",
        "rule": "- **Verify Before Reporting**: Before quoting any number, stat, file path, or product name, "
                "re-read the source (code, config, docs, or live API) and show where it came from.",
        "cover": ["verify", "source"],
    },
    {
        "key": "scope",
        "kw": ["didn't ask", "did not ask", "only", "just ", "too much", "scope", "don't change", "leave", "don't touch"],
        "title": "Stay strictly within the requested scope",
        "rule": "- **Stay In Scope**: Change only what I asked for. If you spot other improvements, list them "
                "as suggestions at the end instead of applying them.",
        "cover": ["scope"],
    },
    {
        "key": "sandbox",
        "kw": ["sandbox", "permission", "eperm", "access denied", "bypass", "blocked"],
        "title": "Handle sandbox-blocked commands without guesswork",
        "rule": "- **Sandbox Blocks**: When a command fails with `PermissionError`/`EPERM`/`Access is denied` on a "
                "path I own, rerun only that single command with `BypassSandbox: true` instead of trying workarounds.",
        "cover": ["sandbox", "bypass"],
    },
    {
        "key": "verbosity",
        "kw": ["too long", "wall of", "shorter", "concise", "one step", "one at a time", "tl;dr"],
        "title": "Keep replies short & one step at a time",
        "rule": "- **One Step At A Time**: Keep replies concise. For manual steps, give me one step, wait for "
                "confirmation, then continue.",
        "cover": ["one step"],
    },
    {
        "key": "git",
        "kw": ["commit message", "commit", "push", "branch"],
        "title": "Follow my git commit conventions",
        "rule": "- **Git Commits**: Use a conventional subject (`feat/fix/docs(scope): summary`) plus a multi-line "
                "body with **Why** and bulleted **Changes**. Never push without being asked.",
        "cover": ["commit message"],
    },
]

GENERAL_CORRECTION = {
    "key": "general",
    "title": "Confirm the approach before big changes",
    "rule": "- **Confirm Approach First**: For multi-file or ambiguous changes, restate the plan in 2-3 bullets "
            "and wait for a 'go' before editing.",
    "cover": ["clarif", "confirm"],
}

# error signature -> (regex, title, rule markdown, cover keywords)
ERROR_SIGNATURES: list[dict[str, Any]] = [
    {
        "key": "python-alias",
        "re": re.compile(r"WindowsApps\\+python|cannot be accessed by the system", re.I),
        "title": "Use the real Python path on Windows",
        "rule": "- **Windows Python**: Never call the `WindowsApps\\python.exe` Store alias (it is often first on PATH "
                "and fails). Run `where.exe python` once and always use the first path that is **not** under "
                "`WindowsApps` (e.g. `%LOCALAPPDATA%\\Python\\bin\\python.exe`); `py` may not be installed.",
        "cover": ["windowsapps"],
    },
    {
        "key": "sandbox-permission",
        "re": re.compile(r"PermissionError|EPERM|Access is denied|operation not permitted|UnauthorizedAccess", re.I),
        "title": "Auto-handle sandbox permission errors",
        "rule": "- **Sandbox Permission Errors**: On `PermissionError`/`EPERM`/`Access is denied` for a workspace "
                "path, retry that one command outside the sandbox instead of looping on workarounds.",
        "cover": ["sandbox", "eperm"],
    },
    {
        "key": "command-not-found",
        "re": re.compile(r"is not recognized as (the name|an internal)|command not found|CommandNotFoundException", re.I),
        "title": "Check a tool exists before calling it",
        "rule": "- **Tool Discovery**: Before using a CLI tool, confirm it exists (`Get-Command <tool>` / `where`) "
                "and prefer known absolute paths over guessing.",
        "cover": ["get-command"],
    },
    {
        "key": "git-identity",
        "re": re.compile(r"Author identity unknown|Please tell me who you are", re.I),
        "title": "Set git author identity before committing",
        "rule": "- **Git Identity**: Before the first commit in a new repo, check `git config user.email` and set "
                "the repo-local identity if it is missing.",
        "cover": ["user.email"],
    },
    {
        "key": "traceback",
        "re": re.compile(r"Traceback \(most recent call last\)", re.I),
        "title": "Read the traceback before retrying",
        "rule": "- **Python Tracebacks**: On a traceback, open the exact failing line and fix the root cause "
                "before re-running — never re-run unchanged code.",
        "cover": ["traceback"],
    },
    {
        "key": "nonzero-exit",
        "re": re.compile(r"Command exited with code [1-9]", re.I),
        "title": "Diagnose failed commands before re-running",
        "rule": "- **Failed Commands**: When a command exits non-zero, read its output and state the cause in one "
                "line before trying again. Never re-run the identical command more than once.",
        "cover": ["diagnose"],
    },
]

# workflow theme -> keywords + preferred installed skill slugs
WORKFLOW_THEMES: list[dict[str, Any]] = [
    {"key": "containers", "label": "Containers, Podman & lab environments",
     "kw": ["podman", "docker", "container", "compose", "devcontainer", "codespaces", "kubernetes", "k8s"],
     "skills": ["docker-expert", "devcontainer-setup", "kubernetes-deployment", "podman"], "cmd": True},
    {"key": "git", "label": "Git commits, pushes & GitHub repos",
     "kw": ["git commit", "git push", "gh repo", "pull request", "gh pr", "git add"],
     "skills": ["smart-git-automation", "github", "git-pr-review", "commit", "create-pr"], "cmd": True},
    {"key": "flutter", "label": "Flutter app & Android emulator work",
     "kw": ["flutter", "emulator", "gradle", "adb ", "pubspec", ".dart"],
     "skills": ["flutter-expert", "android_ui_verification", "flutter"], "cmd": True},
    {"key": "supabase", "label": "Supabase / SQL / migrations",
     "kw": ["supabase", "migration", " rls", "postgres", "sql "],
     "skills": ["supabase", "supabase-postgres-best-practices", "postgres-best-practices"], "cmd": True},
    {"key": "video", "label": "Video scripts, storyboards & YouTube",
     "kw": ["video", "storyboard", "youtube", "recording", "thumbnail", "voiceover", "b-roll"],
     "skills": ["youtube-studio-production", "remotion-best-practices", "content-creator"]},
    {"key": "facebook", "label": "Facebook page posts & community replies",
     "kw": ["facebook", "fb post", "fb page", "community page", "homebrew group"],
     "skills": ["fb-community-page", "social-content"]},
    {"key": "wrapup", "label": "Session wrap-up, docs & AGY sync",
     "kw": ["/wrapup", "/update", "sync_agy", "log_model_usage", "handover", "log.md"],
     "skills": ["wrapup", "okf"]},
    {"key": "frontend", "label": "Web pages, dashboards & HTML/CSS",
     "kw": ["dashboard", "webpage", "web page", "html", "css", "frontend", "landing page"],
     "skills": ["frontend-design", "web-design-guidelines", "ui-skills"]},
    {"key": "windows-shell", "label": "PowerShell, winget & Windows setup",
     "kw": ["powershell", "winget", ".bat", "windows terminal", "uac"],
     "skills": ["powershell-windows", "windows-shell-reliability"], "cmd": True},
    {"key": "debugging", "label": "Debugging errors & broken builds",
     "kw": ["error", "bug", "broken", "crash", "fails", "failing", "stack trace"],
     "skills": ["systematic-debugging", "debugger", "debugging-toolkit-smart-debug"]},
    {"key": "research", "label": "Research & tool comparisons",
     "kw": ["research", "compare", "tell me about", "what is", "alternatives", "pros and cons"],
     "skills": ["deep-research", "search-specialist", "go-in-depth"]},
    {"key": "testing", "label": "Writing & running tests",
     "kw": ["unit test", "pytest", "e2e", "test suite", "playwright", "tests pass"],
     "skills": ["test-driven-development", "webapp-testing", "tdd-workflow"]},
]

SOURCE_PRIORITY = {"Personal": 1, "Plugin": 2, "Curated CLI": 3, "Community Pack": 4}

LOOP_RULES = {
    "run_command": ("Stop shell retry loops early",
                    "- **Shell Loops**: If the same shell command fails twice, stop, explain the cause, and change "
                    "approach instead of retrying a third time.",
                    ["retry"]),
    "read_file": ("Batch file reads in parallel",
                  "- **Batch Reads**: Read independent files in one parallel batch, or delegate wide multi-file "
                  "searches to a light read-only research subagent.",
                  ["parallel"]),
}
LOOP_DEFAULT = ("Break long single-tool streaks",
                "- **Tool Streaks**: After 6 consecutive calls to the same tool, pause and re-plan before continuing.",
                ["consecutive"])

LOOP_THRESHOLDS = {"read_file": 10}  # reading many files in a row is often legitimate

CTX_BLOAT_LIMIT = 150_000


# --------------------------------------------------------------------------- #
# Per-signal classifiers (used by collectors.py during the transcript scan)
# --------------------------------------------------------------------------- #

def is_correction(prompt: str) -> bool:
    p = (prompt or "").strip()
    if not p or p.startswith("/"):
        return False
    return bool(CORRECTION_RE.search(p[:400]))


def correction_theme(prompt: str) -> str:
    low = (prompt or "").lower()
    for th in CORRECTION_THEMES:
        if any(k in low for k in th["kw"]):
            return th["key"]
    return "general"


def error_signatures(tool_output: str) -> list[str]:
    """Return matching error signature keys for a command output (most specific first)."""
    text = (tool_output or "")[:6000]
    if "Command exited with code" not in text and "Command output" not in text:
        return []  # only inspect shell outputs, never file contents
    hits = [sig["key"] for sig in ERROR_SIGNATURES if sig["re"].search(text)]
    # A specific signature already explains the non-zero exit
    if len(hits) > 1 and "nonzero-exit" in hits:
        hits.remove("nonzero-exit")
    return hits


def detect_themes(prompt_text: str, command_text: str = "") -> set[str]:
    """Themes from user prompts; shell command lines only count for tool-specific themes
    (containers, git, flutter, ...) so words like 'error' in commands don't create noise."""
    p_low = f" {(prompt_text or '').lower()} "
    c_low = f" {(command_text or '').lower()} "
    found: set[str] = set()
    for th in WORKFLOW_THEMES:
        if any(k in p_low for k in th["kw"]) or (th.get("cmd") and any(k in c_low for k in th["kw"])):
            found.add(th["key"])
    return found


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _covered(gemini_low: str, cover: Iterable[str]) -> bool:
    kws = [c.lower() for c in cover if c]
    return bool(gemini_low) and bool(kws) and all(k in gemini_low for k in kws)


def _impact(occurrences: int, n_sessions: int) -> str:
    if n_sessions >= 3 or occurrences >= 6:
        return "high"
    if n_sessions >= 2:
        return "med"
    return "low"


def _rule_prompt(title: str, why: str, md: str) -> str:
    return (
        "My AGY Dashboard coach flagged recurring friction in my recent sessions.\n"
        f"Issue: {title}\nEvidence: {why}\n\n"
        "Please review this proposed rule, refine the wording if needed, check it doesn't duplicate an existing "
        "rule, and then add it to my global GEMINI.md (use /learn):\n\n"
        f"{md}"
    )


def _skill_index(skills: list[dict[str, Any]], include_disabled: bool = False) -> dict[str, dict[str, Any]]:
    return {
        str(s.get("id", "")).lower(): s
        for s in skills
        if include_disabled or s.get("enabled", True)
    }


def match_installed_skills(theme_key: str, skills_by_id: dict[str, dict[str, Any]], limit: int = 2) -> list[dict[str, Any]]:
    """Preferred slugs first, then keyword hits in skill names (Personal > Plugin > Curated > Community)."""
    theme = next((t for t in WORKFLOW_THEMES if t["key"] == theme_key), None)
    if not theme:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for slug in theme["skills"]:
        sk = skills_by_id.get(slug)
        if sk and sk.get("enabled", True) and slug not in seen:
            out.append(sk)
            seen.add(slug)
    if len(out) < limit:
        name_kws = [k.strip(" ./") for k in theme["kw"] if len(k.strip(" ./")) >= 4 and " " not in k.strip()]
        cands = []
        for slug, sk in skills_by_id.items():
            if slug in seen or not sk.get("enabled", True):
                continue
            if any(k in slug for k in name_kws):
                cands.append((SOURCE_PRIORITY.get(sk.get("source", ""), 9), slug, sk))
        cands.sort(key=lambda x: (x[0], x[1]))
        for _, slug, sk in cands[: limit - len(out)]:
            out.append(sk)
            seen.add(slug)
    return out[:limit]


def _theme_skill_loaded(theme_key: str, loaded: set[str]) -> bool:
    theme = next((t for t in WORKFLOW_THEMES if t["key"] == theme_key), None)
    if not theme or not loaded:
        return False
    if loaded & set(theme["skills"]):
        return True
    name_kws = [k.strip(" ./") for k in theme["kw"] if len(k.strip(" ./")) >= 4 and " " not in k.strip()]
    return any(any(k in sl for k in name_kws) for sl in loaded)


def _skill_stub(theme: dict[str, Any], top_tools: list[str]) -> str:
    slug = f"my-{theme['key']}-workflow"
    steps = "\n".join(f"{i}. Use `{t}` for ..." for i, t in enumerate(top_tools[:5], 1)) or "1. ..."
    return (
        f"---\nname: {slug}\n"
        f"description: My repeatable workflow for {theme['label'].lower()} — conventions, commands, and checks.\n"
        f"---\n\n# {theme['label']} Workflow\n\n"
        f"## When to use\n- Any task involving: {', '.join(theme['kw'][:6])}\n\n"
        f"## Steps (most common tool sequence in your sessions)\n{steps}\n\n"
        "## Gotchas I keep hitting\n- ...\n\n## Done checklist\n- [ ] Verified result\n- [ ] Documented in knowledge/\n"
    )


def _ev(session: dict[str, Any], detail: str) -> dict[str, str]:
    return {"session_id": session.get("id", ""), "title": session.get("title", "")[:90], "detail": detail[:160]}


# --------------------------------------------------------------------------- #
# Playbook builder
# --------------------------------------------------------------------------- #

def build_coach_playbook(
    sessions: list[dict[str, Any]],
    skills: list[dict[str, Any]],
    gemini_md_text: str = "",
    mcp_servers: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """
    sessions: dicts with keys id, title, credits, coach{savings_cr}, and `signals`:
        corrections: [{text, theme}], error_sigs: {sig: count}, max_streak: (tool, n),
        themes: [str], skills_loaded: [str], ctx_peak: int, compacted: bool, top_tools: [str]
    """
    gem = (gemini_md_text or "").lower()
    skills_by_id = _skill_index(skills)
    cards: list[dict[str, Any]] = []

    # ---- 1. Corrections -> rules ------------------------------------------------
    corr_by_theme: dict[str, list[tuple[dict, dict]]] = defaultdict(list)
    for s in sessions:
        for c in s.get("signals", {}).get("corrections", []):
            corr_by_theme[c.get("theme", "general")].append((s, c))
    for theme_key, items in corr_by_theme.items():
        sess_ids = {s["id"] for s, _ in items}
        min_occ, min_sess = (4, 3) if theme_key == "general" else (2, 2)
        if len(items) < min_occ or len(sess_ids) < min_sess:
            continue
        th = next((t for t in CORRECTION_THEMES if t["key"] == theme_key), GENERAL_CORRECTION)
        why = f"You corrected AGY {len(items)}× across {len(sess_ids)} sessions about this."
        cards.append({
            "id": f"rule-corr-{theme_key}",
            "kind": "rule", "signal": "corrections",
            "impact": _impact(len(items), len(sess_ids)),
            "title": th["title"], "why": why,
            "evidence": [_ev(s, f'"{c.get("text", "")}"') for s, c in items[:3]],
            "already_covered": _covered(gem, th["cover"]),
            "markdown": th["rule"],
            "agy_prompt": _rule_prompt(th["title"], why, th["rule"]),
            "skill_slug": None,
        })

    # ---- 2. Error retries -> rules ---------------------------------------------
    err_tot: Counter[str] = Counter()
    err_sess: dict[str, list[dict]] = defaultdict(list)
    for s in sessions:
        for sig, n in (s.get("signals", {}).get("error_sigs") or {}).items():
            err_tot[sig] += n
            err_sess[sig].append(s)
    for sig, total in err_tot.items():
        if total < 3 or len(err_sess[sig]) < 2:
            continue
        spec = next(e for e in ERROR_SIGNATURES if e["key"] == sig)
        why = f"Hit '{sig}' errors {total}× across {len(err_sess[sig])} sessions."
        cards.append({
            "id": f"rule-err-{sig}",
            "kind": "rule", "signal": "retries",
            "impact": _impact(total, len(err_sess[sig])),
            "title": spec["title"], "why": why,
            "evidence": [_ev(s, f"{s['signals']['error_sigs'][sig]}× {sig}") for s in err_sess[sig][:3]],
            "already_covered": _covered(gem, spec["cover"]),
            "markdown": spec["rule"],
            "agy_prompt": _rule_prompt(spec["title"], why, spec["rule"]),
            "skill_slug": None,
        })

    # ---- 3. Tool loops -> rules ------------------------------------------------
    loops: dict[str, list[tuple[dict, int]]] = defaultdict(list)
    for s in sessions:
        tool, n = (s.get("signals", {}).get("max_streak") or ("", 0))
        if tool and n >= LOOP_THRESHOLDS.get(tool, 6):
            loops[tool].append((s, n))
    for tool, items in loops.items():
        if len(items) < 2:
            continue
        title, md, cover = LOOP_RULES.get(tool, LOOP_DEFAULT)
        why = f"`{tool}` ran {LOOP_THRESHOLDS.get(tool, 6)}+ times in a row in {len(items)} sessions (longest streak {max(n for _, n in items)})."
        cards.append({
            "id": f"rule-loop-{tool}",
            "kind": "rule", "signal": "loops",
            "impact": _impact(sum(n for _, n in items) // 3, len(items)),
            "title": title, "why": why,
            "evidence": [_ev(s, f"{n}× consecutive {tool}") for s, n in items[:3]],
            "already_covered": _covered(gem, cover),
            "markdown": md,
            "agy_prompt": _rule_prompt(title, why, md),
            "skill_slug": None,
        })

    # ---- 4. Workflow themes -> underused skills / new skill ideas ------------
    theme_sessions: dict[str, list[dict]] = defaultdict(list)
    for s in sessions:
        for t in s.get("signals", {}).get("themes", []):
            theme_sessions[t].append(s)
    for theme_key, sess in theme_sessions.items():
        if len(sess) < 2:
            continue
        theme = next(t for t in WORKFLOW_THEMES if t["key"] == theme_key)
        unassisted = [s for s in sess if not _theme_skill_loaded(theme_key, set(s["signals"].get("skills_loaded", [])))]
        if len(unassisted) < 2:
            continue
        matches = match_installed_skills(theme_key, skills_by_id, limit=1)
        if matches:
            sk = matches[0]
            slug = str(sk.get("id", ""))
            why = (f"{len(unassisted)} sessions about {theme['label'].lower()} ran without loading a skill — "
                   f"you already have `{slug}` installed ({sk.get('source', '')}).")
            md = (f"- **{theme['label']}**: For any task involving {', '.join(theme['kw'][:4])}, "
                  f"load and follow the `{slug}` skill first.")
            cards.append({
                "id": f"skill-use-{theme_key}-{slug}",
                "kind": "underused_skill", "signal": "matchmaker",
                "impact": _impact(len(unassisted), len(unassisted)),
                "title": f"Use `{slug}` for {theme['label'].lower()}", "why": why,
                "evidence": [_ev(s, "no skill loaded") for s in unassisted[:3]],
                "already_covered": slug.lower() in gem,
                "markdown": md,
                "agy_prompt": (
                    f"I keep doing {theme['label'].lower()} work without a skill. Please read the installed "
                    f"`{slug}` skill (SKILL.md), tell me in 3 bullets how it would have helped my recent sessions, "
                    f"and then add this auto-load rule to my GEMINI.md via /learn:\n\n{md}"
                ),
                "skill_slug": slug,
                "skill_desc": str(sk.get("desc", ""))[:180],
            })
        elif len(unassisted) >= 3:
            tools = Counter()
            for s in unassisted:
                tools.update(s["signals"].get("top_tools", []))
            stub = _skill_stub(theme, [t for t, _ in tools.most_common(5)])
            why = f"{theme['label']} came up in {len(unassisted)} sessions and no installed skill covers it."
            cards.append({
                "id": f"skill-new-{theme_key}",
                "kind": "new_skill", "signal": "workflows",
                "impact": _impact(len(unassisted), len(unassisted)),
                "title": f"Create a personal skill for {theme['label'].lower()}", "why": why,
                "evidence": [_ev(s, "recurring workflow") for s in unassisted[:3]],
                "already_covered": False,
                "markdown": stub,
                "agy_prompt": (
                    f"I keep repeating the same {theme['label'].lower()} workflow. Please look at my recent sessions "
                    f"on this, then create a personal skill at ~/.gemini/config/skills/my-{theme_key}-workflow/SKILL.md "
                    f"using the writing-skills conventions. Starting stub:\n\n{stub}"
                ),
                "skill_slug": None,
            })

    # ---- 5. Efficiency habits -------------------------------------------------
    bloated = [s for s in sessions
               if s.get("signals", {}).get("ctx_peak", 0) >= CTX_BLOAT_LIMIT and not s["signals"].get("compacted")]
    if len(bloated) >= 2:
        md = ("- **Proactive /compact**: When the conversation context passes ~120K tokens, remind me to run "
              "`/compact` at the next natural checkpoint.")
        why = f"{len(bloated)} sessions passed {CTX_BLOAT_LIMIT // 1000}K context tokens without a /compact."
        cards.append({
            "id": "eff-compact",
            "kind": "efficiency", "signal": "context",
            "impact": _impact(len(bloated), len(bloated)),
            "title": "Compact long sessions before they bloat", "why": why,
            "evidence": [_ev(s, f"peak {s['signals']['ctx_peak'] // 1000}K ctx") for s in bloated[:3]],
            "already_covered": _covered(gem, ["/compact", "120k"]),
            "markdown": md, "agy_prompt": _rule_prompt("Context bloat", why, md), "skill_slug": None,
        })
    pricey = [s for s in sessions if float((s.get("coach") or {}).get("savings_cr", 0)) >= 1.0]
    if len(pricey) >= 2:
        saved = round(sum(float(s["coach"]["savings_cr"]) for s in pricey), 2)
        md = ("- **Lighter Default Model**: For pure text/code sessions with no video or audio, start on a lighter "
              "model (e.g. Gemini 4 Carbon) or the separate Claude pool, and save the Pro tier for multimodal work.")
        why = f"{len(pricey)} sessions used a heavier model than needed (~{saved} cr potential savings)."
        cards.append({
            "id": "eff-model-tier",
            "kind": "efficiency", "signal": "model-tier",
            "impact": "high" if saved >= 5 else ("med" if saved >= 2 else "low"),
            "title": "Start text/code sessions on a lighter model", "why": why,
            "evidence": [_ev(s, f"~{s['coach']['savings_cr']} cr savable") for s in pricey[:3]],
            "already_covered": _covered(gem, ["carbon", "pure coding"]),
            "markdown": md, "agy_prompt": _rule_prompt("Model-tier mismatch", why, md), "skill_slug": None,
        })

    hidden_skills = [s for s in skills if s.get("enabled", True) and s.get("hidden_by_budget")]
    if hidden_skills:
        trimmable = sum(
            1 for s in skills
            if s.get("enabled", True) and s.get("source") == "Community Pack" and int(s.get("used_count") or 0) == 0
        )
        cards.append({
            "id": "eff-skill-budget",
            "kind": "efficiency", "signal": "context",
            "impact": "high" if len(hidden_skills) >= 100 else "med",
            "title": f"{len(hidden_skills)} active skills are hidden by the prompt budget",
            "why": (
                f"Antigravity fits ~250 active skills in its prompt block, leaving {len(hidden_skills)} skills excluded. "
                f"Trimming {trimmable} unused Community Pack skills frees slots for your core tools."
            ),
            "evidence": [{"session_id": "skills", "title": "Skills Library", "detail": f"{len(hidden_skills)} active skills beyond 250-skill budget"}],
            "already_covered": False,
            "markdown": "- **Lean Skill Library**: Keep active skills under ~250 by moving unused Community Pack skills to `~/.gemini/skills-disabled/`.",
            "agy_prompt": "Open the AGY Dashboard Skills tab and click 'Trim Unused Community Skills' to move unused Community Pack skills to skills-disabled/.",
            "skill_slug": None,
        })

    unused_mcp = [
        m for m in (mcp_servers or [])
        if m.get("enabled") and int(m.get("calls_30d") or 0) == 0
    ]
    if unused_mcp:
        names = ", ".join(m["name"] for m in unused_mcp[:4])
        cards.append({
            "id": "eff-unused-mcp",
            "kind": "efficiency", "signal": "workflows",
            "impact": "low",
            "title": f"{len(unused_mcp)} configured MCP server{'s' if len(unused_mcp) != 1 else ''} unused in 30 days",
            "why": f"You have {names} enabled with 0 calls in 30 days — use MCP tools for live inspections instead of ad-hoc scripts.",
            "evidence": [{"session_id": "mcp", "title": "MCP & Plugins", "detail": f"0 calls (30d): {names}"}],
            "already_covered": _covered(gem, ["mcp"]),
            "markdown": "- **Prefer Configured MCP Tools**: Use active MCP servers before writing one-off shell inspection scripts.",
            "agy_prompt": unused_mcp[0].get("starter_prompt") or f"Use the {unused_mcp[0]['name']} MCP server to help inspect my current workspace.",
            "skill_slug": None,
        })

    rank = {"high": 0, "med": 1, "low": 2}
    kind_rank = {"rule": 0, "underused_skill": 1, "new_skill": 2, "efficiency": 3}
    cards.sort(key=lambda c: (c["already_covered"], rank[c["impact"]], kind_rank[c["kind"]], c["id"]))
    return cards


def session_skill_hints(session: dict[str, Any], skills: list[dict[str, Any]], limit: int = 2) -> list[dict[str, str]]:
    """Installed skills matching a session's themes that weren't loaded in that session."""
    sig = session.get("signals", {})
    loaded = set(sig.get("skills_loaded", []))
    by_id = _skill_index(skills)
    hints: list[dict[str, str]] = []
    for t in sig.get("themes", []):
        if _theme_skill_loaded(t, loaded):
            continue
        for sk in match_installed_skills(t, by_id, limit=1):
            sid = str(sk.get("id", ""))
            if sid and all(h["slug"] != sid for h in hints):
                hints.append({"slug": sid, "source": str(sk.get("source", ""))})
        if len(hints) >= limit:
            break
    return hints[:limit]


def coach_stats(cards: list[dict[str, Any]]) -> dict[str, int]:
    active = [c for c in cards if not c["already_covered"]]
    return {
        "rules": sum(1 for c in active if c["kind"] == "rule"),
        "new_skills": sum(1 for c in active if c["kind"] == "new_skill"),
        "underused": sum(1 for c in active if c["kind"] == "underused_skill"),
        "efficiency": sum(1 for c in active if c["kind"] == "efficiency"),
        "high": sum(1 for c in active if c["impact"] == "high"),
        "covered_hidden": sum(1 for c in cards if c["already_covered"]),
    }


# --------------------------------------------------------------------------- #
# v3.2 Coach Brain: AI Habits Score, Tool Habits, Tip of the Day, Stories
# --------------------------------------------------------------------------- #

TOOL_FAMILY_MAP: dict[str, str] = {
    "read_file": "Read",
    "view_file": "Read",
    "view_file_outline": "Read",
    "view_code_item": "Read",
    "list_dir": "Read",
    "find_by_name": "Read",
    "grep_search": "Read",
    "search_web": "Read",
    "read_url_content": "Read",
    "edit_file": "Write",
    "write_file": "Write",
    "write_to_file": "Write",
    "replace_file_content": "Write",
    "multi_replace_file_content": "Write",
    "run_command": "Exec",
    "manage_task": "Exec",
    "send_command_input": "Exec",
    "command_status": "Exec",
    "call_mcp_tool": "MCP",
    "read_resource": "MCP",
    "list_resources": "MCP",
    "invoke_subagent": "Agent",
    "send_message": "Agent",
    "swarm": "Agent",
    "run_workflow": "Agent",
    "schedule": "Agent",
    "manage_subagents": "Agent",
    "define_subagent": "Agent",
}


def tool_family(tool_name: str) -> str:
    low = (tool_name or "").strip().lower()
    if low in TOOL_FAMILY_MAP:
        return TOOL_FAMILY_MAP[low]
    if low.startswith("mcp_") or "mcp" in low:
        return "MCP"
    if any(k in low for k in ("read", "list", "find", "grep", "search", "view", "get_")):
        return "Read"
    if any(k in low for k in ("write", "edit", "replace", "patch", "create")):
        return "Write"
    if any(k in low for k in ("command", "exec", "shell", "terminal")):
        return "Exec"
    if any(k in low for k in ("agent", "swarm", "workflow")):
        return "Agent"
    return "Other"


def _score_window(
    sessions: list[dict[str, Any]],
    skills_by_id: dict[str, dict[str, Any]],
    tool_fail_rate_pct: float = 0.0,
    wasted_calls: int = 0,
) -> dict[str, Any]:
    """Compute the 4 × 25-point AI Habits Score pillars for a set of sessions."""
    n = len(sessions)
    if n == 0:
        pillars = [
            {"key": "efficiency", "label": "Efficiency", "score": 25, "max": 25, "status": "healthy",
             "summary": "No sessions in window yet.", "detail": "Start chatting to measure tool retries and loops."},
            {"key": "context", "label": "Context Hygiene", "score": 25, "max": 25, "status": "healthy",
             "summary": "No context bloat detected.", "detail": "Keep chats under 150K or run /compact."},
            {"key": "model_fit", "label": "Model Fit", "score": 25, "max": 25, "status": "healthy",
             "summary": "No overkill model spend yet.", "detail": "Match lighter tiers to routine code/ops."},
            {"key": "skill_reach", "label": "Skill Reach", "score": 20, "max": 25, "status": "healthy",
             "summary": "No themed sessions yet.", "detail": "Skills load on demand for specialized tasks."},
        ]
        return {"score": 95, "pillars": pillars, "sessions": 0}

    # 1. Efficiency (0-25): penalize failed calls, loops, and wasted calls
    loop_sessions = 0
    total_err_sigs = 0
    total_tools = 0
    for s in sessions:
        sig = s.get("signals") or {}
        tool_name, streak = sig.get("max_streak") or ("", 0)
        if tool_name and streak >= LOOP_THRESHOLDS.get(tool_name, 6):
            loop_sessions += 1
        total_err_sigs += sum(int(v) for v in (sig.get("error_sigs") or {}).values())
        total_tools += int(s.get("tools") or 0)

    eff_penalty = 0.0
    eff_penalty += min(10.0, tool_fail_rate_pct * 0.45)
    eff_penalty += min(9.0, loop_sessions * 3.0)
    eff_penalty += min(6.0, wasted_calls * 0.6)
    if tool_fail_rate_pct == 0.0 and total_err_sigs > 0:
        eff_penalty += min(8.0, total_err_sigs * 1.2)
    eff_score = max(0, min(25, int(round(25.0 - eff_penalty))))

    # 2. Context Hygiene (0-25): peak context bloat vs /compact savings
    bloated_uncompacted = 0
    compacted_good = 0
    saved_pcts: list[float] = []
    for s in sessions:
        sig = s.get("signals") or {}
        peak = int(sig.get("ctx_peak") or 0)
        comp = bool(sig.get("compacted"))
        if peak >= CTX_BLOAT_LIMIT and not comp:
            bloated_uncompacted += 1
        elif comp:
            compacted_good += 1
            lc = s.get("last_compaction") or {}
            if float(lc.get("saved_pct") or 0) > 0:
                saved_pcts.append(float(lc["saved_pct"]))

    ctx_penalty = min(20.0, bloated_uncompacted * 6.5)
    ctx_bonus = min(4.0, compacted_good * 1.5)
    ctx_score = max(0, min(25, int(round(25.0 - ctx_penalty + (ctx_bonus if ctx_penalty > 0 else 0.0)))))

    # 3. Model Fit (0-25): credits spent on overkill tiers
    total_cr = sum(float(s.get("credits") or 0.0) for s in sessions)
    savable_cr = sum(float((s.get("coach") or {}).get("savings_cr") or 0.0) for s in sessions)
    overkill_sessions = sum(1 for s in sessions if float((s.get("coach") or {}).get("savings_cr") or 0.0) >= 0.5)
    if total_cr > 0.2:
        waste_ratio = min(1.0, savable_cr / total_cr)
        model_score = max(0, min(25, int(round(25.0 * (1.0 - waste_ratio * 0.85)))))
    else:
        model_score = max(0, min(25, 25 - overkill_sessions * 4))

    # 4. Skill Reach (0-25): matched-but-unloaded skills on themed sessions
    themed_with_skill = 0
    themed_loaded = 0
    missed_pairs = 0
    for s in sessions:
        sig = s.get("signals") or {}
        loaded = set(sig.get("skills_loaded") or [])
        for t in sig.get("themes") or []:
            if not match_installed_skills(t, skills_by_id, limit=1):
                continue
            themed_with_skill += 1
            if _theme_skill_loaded(t, loaded):
                themed_loaded += 1
            else:
                missed_pairs += 1
    if themed_with_skill == 0:
        skill_score = 22
        skill_summary = "No specialized skill themes triggered."
    else:
        hit_rate = themed_loaded / themed_with_skill
        skill_score = max(5, min(25, int(round(5.0 + 20.0 * hit_rate))))
        skill_summary = f"Loaded matching skills in {themed_loaded}/{themed_with_skill} themed tasks."

    def _pstat(sc: int) -> str:
        return "healthy" if sc >= 20 else ("warn" if sc >= 14 else "critical")

    eff_summary = (
        "Clean tool runs — low retries and no runaway loops."
        if eff_score >= 20
        else f"{loop_sessions} loop session(s), {round(tool_fail_rate_pct, 1)}% tool error rate, {wasted_calls} repeated calls."
    )
    ctx_summary = (
        f"Compacted {compacted_good}× cleanly" + (f" (avg {round(sum(saved_pcts)/len(saved_pcts))}% saved)." if saved_pcts else ".")
        if bloated_uncompacted == 0 and compacted_good > 0
        else (
            "Whiteboard stayed lean across all chats."
            if bloated_uncompacted == 0
            else f"{bloated_uncompacted} session(s) passed {CTX_BLOAT_LIMIT // 1000}K tokens without /compact."
        )
    )
    model_summary = (
        "Great model-tier fit across recent chats."
        if savable_cr < 0.5
        else f"~{savable_cr:.2f} cr saveable across {overkill_sessions} session(s) via Carbon / Claude."
    )

    pillars = [
        {
            "key": "efficiency",
            "label": "Efficiency",
            "score": eff_score,
            "max": 25,
            "status": _pstat(eff_score),
            "summary": eff_summary,
            "detail": f"{total_tools} tool calls · {loop_sessions} loops · {wasted_calls} repeated calls",
        },
        {
            "key": "context",
            "label": "Context Hygiene",
            "score": ctx_score,
            "max": 25,
            "status": _pstat(ctx_score),
            "summary": ctx_summary,
            "detail": f"{bloated_uncompacted} bloated un-compacted · {compacted_good} compacted",
        },
        {
            "key": "model_fit",
            "label": "Model Fit",
            "score": model_score,
            "max": 25,
            "status": _pstat(model_score),
            "summary": model_summary,
            "detail": f"{savable_cr:.2f} cr saveable of {total_cr:.2f} cr",
        },
        {
            "key": "skill_reach",
            "label": "Skill Reach",
            "score": skill_score,
            "max": 25,
            "status": _pstat(skill_score),
            "summary": skill_summary,
            "detail": f"{missed_pairs} missed skill match(es)",
        },
    ]
    total = sum(p["score"] for p in pillars)
    return {"score": total, "pillars": pillars, "sessions": n}


def compute_habits_score(
    sessions_7d: list[dict[str, Any]],
    sessions_prev_7d: list[dict[str, Any]],
    skills: list[dict[str, Any]],
    playbook: list[dict[str, Any]],
    tool_habits: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the 0-100 AI Habits Score, WoW delta, North Star verdict, and Top 3 actions."""
    skills_by_id = _skill_index(skills)
    th = tool_habits or {}
    cur = _score_window(
        sessions_7d,
        skills_by_id,
        tool_fail_rate_pct=float(th.get("failure_rate_pct") or 0.0),
        wasted_calls=int(th.get("wasted_calls_7d") or 0),
    )
    prev = _score_window(sessions_prev_7d, skills_by_id) if sessions_prev_7d else None
    score = int(cur["score"])
    prev_score = int(prev["score"]) if prev else None
    delta = (score - prev_score) if prev_score is not None else None

    status = "healthy" if score >= 80 else ("warn" if score >= 60 else "critical")
    if status == "healthy":
        verdict_title = f"Strong AI habits ({score}/100)"
        verdict_sub = "Your model routing, whiteboard hygiene, and tool runs are stretching your subscription well."
    elif status == "warn":
        verdict_title = f"Room to save fuel ({score}/100)"
        verdict_sub = "A few repeatable tweaks below can cut wasted retries and keep your 5-hour tank cooler."
    else:
        verdict_title = f"High fuel leak detected ({score}/100)"
        verdict_sub = "Focus on the top 3 habit fixes below — they will recover the biggest chunk of credits fast."

    # Rank pillars with most room to grow and link to open playbook cards
    open_cards = [c for c in playbook if not c.get("already_covered")]
    pillar_to_signals = {
        "efficiency": {"retries", "loops", "corrections"},
        "context": {"context"},
        "model_fit": {"model-tier"},
        "skill_reach": {"matchmaker", "workflows"},
    }
    top_actions: list[dict[str, Any]] = []
    sorted_pillars = sorted(cur["pillars"], key=lambda p: p["score"])
    for p in sorted_pillars:
        room = p["max"] - p["score"]
        if room <= 1:
            continue
        sigs = pillar_to_signals.get(p["key"], set())
        matched = next((c for c in open_cards if c.get("signal") in sigs), None)
        est_gain = min(room, max(2, int(round(room * 0.7))))
        if matched:
            top_actions.append({
                "pillar": p["label"],
                "pillar_key": p["key"],
                "est_gain": est_gain,
                "title": matched["title"],
                "why": matched["why"],
                "card_id": matched["id"],
                "action_kind": matched["kind"],
            })
        else:
            default_tips = {
                "efficiency": ("Reduce repeated tool errors & loops", "Check Tool Habits on the Usage tab to spot failing commands."),
                "context": ("Run /compact before 150K tokens", "Keep the chat whiteboard lean so every turn stays fast."),
                "model_fit": ("Use Carbon or Orchestrator for routine code", "Save 1.0x Pro tiers for planning and multimodal QA."),
                "skill_reach": ("Load installed skills for recurring workflows", "Open the Skills tab to preview matching playbooks."),
            }
            dt_title, dt_why = default_tips.get(p["key"], (p["label"], p["summary"]))
            top_actions.append({
                "pillar": p["label"],
                "pillar_key": p["key"],
                "est_gain": est_gain,
                "title": dt_title,
                "why": p["summary"] or dt_why,
                "card_id": None,
                "action_kind": "tip",
            })
        if len(top_actions) >= 3:
            break

    return {
        "score": score,
        "prev_score": prev_score,
        "delta": delta,
        "status": status,
        "verdict_title": verdict_title,
        "verdict_sub": verdict_sub,
        "sessions_7d": len(sessions_7d),
        "sessions_prev_7d": len(sessions_prev_7d),
        "pillars": cur["pillars"],
        "top_actions": top_actions,
    }


def build_tool_habits(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Turn raw 7d/prev-7d tool telemetry into all 7 actionable Tool Habits insights:
      1. Failure rate + top error signatures per tool
      2. Wasted-call detector (repeated identical reads / commands)
      3. Estimated token cost per tool family
      4. Better-tool suggestions
      5. Week-over-week trend per tool
      6. Read/Write/Exec/MCP/Agent mix
      7. 7-day tool timeline + raw counts
    """
    counts_7d: Counter[str] = raw.get("counts_7d") or Counter()
    counts_prev: Counter[str] = raw.get("counts_prev") or Counter()
    failures_7d: Counter[str] = raw.get("failures_7d") or Counter()
    tool_err_sigs: dict[str, Counter[str]] = raw.get("tool_err_sigs") or {}
    tool_tokens_7d: Counter[str] = raw.get("tool_tokens_7d") or Counter()
    wasted_events: list[dict[str, Any]] = list(raw.get("wasted_events") or [])
    daily_tools: list[dict[str, Any]] = list(raw.get("daily_tools") or [])
    shell_file_writes: int = int(raw.get("shell_file_writes") or 0)
    full_file_reads: int = int(raw.get("full_file_reads") or 0)

    total_7d = sum(counts_7d.values())
    total_prev = sum(counts_prev.values())
    total_fail = sum(failures_7d.values())
    fail_rate = round((total_fail / total_7d) * 100.0, 1) if total_7d > 0 else 0.0
    wow_pct = (
        round(((total_7d - total_prev) / total_prev) * 100.0, 1)
        if total_prev > 0
        else None
    )

    # Family mix + estimated token cost per family
    fam_calls: Counter[str] = Counter()
    fam_tokens: Counter[str] = Counter()
    for tname, cnt in counts_7d.items():
        fam = tool_family(tname)
        fam_calls[fam] += cnt
        fam_tokens[fam] += int(tool_tokens_7d.get(tname, 0))

    mix: list[dict[str, Any]] = []
    for fam in ("Read", "Write", "Exec", "MCP", "Agent", "Other"):
        c = fam_calls.get(fam, 0)
        if c == 0 and fam == "Other":
            continue
        mix.append({
            "family": fam,
            "calls": c,
            "pct": round((c / total_7d) * 100.0, 1) if total_7d > 0 else 0.0,
            "est_tokens": int(fam_tokens.get(fam, 0)),
        })

    # Per-tool rows (top 10)
    tools_rows: list[dict[str, Any]] = []
    for tname, cnt in counts_7d.most_common(10):
        prev_c = int(counts_prev.get(tname, 0))
        d_pct = round(((cnt - prev_c) / prev_c) * 100.0, 1) if prev_c > 0 else None
        fails = int(failures_7d.get(tname, 0))
        fr = round((fails / cnt) * 100.0, 1) if cnt > 0 else 0.0
        sigs = [k for k, _ in (tool_err_sigs.get(tname) or Counter()).most_common(3)]
        tools_rows.append({
            "tool": tname,
            "family": tool_family(tname),
            "count": cnt,
            "prev_count": prev_c,
            "delta_pct": d_pct,
            "failures": fails,
            "fail_rate_pct": fr,
            "est_tokens": int(tool_tokens_7d.get(tname, 0)),
            "top_errors": sigs,
        })

    # Actionable better-tool suggestions
    suggestions: list[dict[str, Any]] = []
    if fail_rate >= 10.0 and total_fail >= 3:
        top_failing = max(tools_rows, key=lambda r: r["failures"], default=None)
        if top_failing and top_failing["failures"] > 0:
            err_hint = f" (top: {', '.join(top_failing['top_errors'])})" if top_failing["top_errors"] else ""
            suggestions.append({
                "id": "th-fail-rate",
                "impact": "high" if fail_rate >= 18.0 else "med",
                "title": f"Cut {top_failing['tool']} failure rate ({top_failing['fail_rate_pct']}%)",
                "why": f"{top_failing['failures']} of {top_failing['count']} `{top_failing['tool']}` calls failed{err_hint}.",
                "action_hint": "Add a GEMINI.md rule from the Coach Playbook so AGY avoids repeating the same failure.",
            })

    if len(wasted_events) >= 2:
        suggestions.append({
            "id": "th-wasted-calls",
            "impact": "high" if len(wasted_events) >= 6 else "med",
            "title": f"Eliminate {len(wasted_events)} repeated identical tool calls",
            "why": "Re-reading unchanged file ranges or re-running identical commands burns context without new info.",
            "action_hint": "Batch independent reads in parallel and diagnose failed commands before retrying.",
        })

    if shell_file_writes >= 2:
        suggestions.append({
            "id": "th-shell-writes",
            "impact": "med",
            "title": "Use edit_file / write_file instead of shell file writes",
            "why": f"Detected {shell_file_writes} shell commands writing files (Add-Content / Set-Content / echo >).",
            "action_hint": "Built-in file tools are atomic, avoid PowerShell quoting bugs, and stay inside the sandbox.",
        })

    if full_file_reads >= 8 and counts_7d.get("read_file", 0) >= 12:
        suggestions.append({
            "id": "th-ranged-reads",
            "impact": "low",
            "title": "Use StartLine/EndLine or grep_search before full reads",
            "why": f"{full_file_reads} `read_file` calls read from the start without line bounds.",
            "action_hint": "Targeted line ranges keep your chat whiteboard leaner and delay /compact.",
        })

    if counts_7d.get("run_command", 0) >= 20 and fam_calls.get("MCP", 0) == 0:
        suggestions.append({
            "id": "th-use-mcp",
            "impact": "low",
            "title": "Offload inspections to your configured MCP servers",
            "why": f"{counts_7d['run_command']} shell commands ran with 0 MCP tool calls in 7 days.",
            "action_hint": "Use Playwright, Chrome DevTools, Dart-Flutter, or Supabase MCP tools for structured diagnostics.",
        })

    # Week-over-week spike detector
    for row in tools_rows:
        if row["prev_count"] >= 5 and row["delta_pct"] is not None and row["delta_pct"] >= 60.0:
            suggestions.append({
                "id": f"th-spike-{row['tool']}",
                "impact": "med",
                "title": f"{row['tool']} spiked +{int(round(row['delta_pct']))}% vs last week",
                "why": f"Jumped from {row['prev_count']} → {row['count']} calls in 7 days (~{row['est_tokens'] // 1000}K est. tokens).",
                "action_hint": "Check if a new repo or flaky command is causing extra retries.",
            })
            break

    so_what = (
        f"{total_7d} tool calls in 7d ({fail_rate}% error rate, {len(wasted_events)} repeated calls)."
        if total_7d > 0
        else "No tool calls recorded in the last 7 days yet."
    )

    return {
        "total_calls_7d": total_7d,
        "prev_calls_7d": total_prev,
        "wow_pct": wow_pct,
        "total_failures_7d": total_fail,
        "failure_rate_pct": fail_rate,
        "wasted_calls_7d": len(wasted_events),
        "wasted_examples": wasted_events[:6],
        "mix": mix,
        "daily_timeline": daily_tools,
        "tools": tools_rows,
        "suggestions": suggestions[:5],
        "so_what": so_what,
    }


DAILY_TIPS_CATALOG: list[dict[str, Any]] = [
    {
        "id": "tip-cmd-compact",
        "category": "Slash Command",
        "cmd": "/compact",
        "title": "Use /compact before your whiteboard hits 150K",
        "why": "Every turn re-reads your entire chat whiteboard. Compacting at ~120K shrinks context by 60–75% while keeping decisions intact.",
        "how_it_helps": "Cuts per-turn token burn and keeps long coding sessions snappy.",
        "try_prompt": "/compact",
    },
    {
        "id": "tip-cmd-plan",
        "category": "Slash Command",
        "cmd": "/plan",
        "title": "Start multi-file changes with /plan",
        "why": "Writing a quick phased checklist before editing prevents mid-build detours and duplicate rewrites.",
        "how_it_helps": "Tags each phase with the right model tier so you don't burn Pro quota on mechanical edits.",
        "try_prompt": "/plan break this task into small verifiable steps with recommended models",
    },
    {
        "id": "tip-cmd-grill-me",
        "category": "Slash Command",
        "cmd": "/grill-me",
        "title": "Resolve fuzzy requirements fast with /grill-me",
        "why": "Interactive one-question-at-a-time interviews catch wrong assumptions before a single file is touched.",
        "how_it_helps": "Eliminates 'that's not what I meant' correction loops.",
        "try_prompt": "/grill-me let's lock down the requirements before we write code",
    },
    {
        "id": "tip-cmd-learn",
        "category": "Slash Command",
        "cmd": "/learn",
        "title": "Turn any correction into a permanent rule with /learn",
        "why": "If you corrected AGY twice about the same quirk, saving a 1-line rule to GEMINI.md fixes it for every future chat.",
        "how_it_helps": "Compounds your personal setup over time so repeat friction drops to zero.",
        "try_prompt": "/learn remember this preference for future sessions",
    },
    {
        "id": "tip-cmd-boost",
        "category": "Slash Command",
        "cmd": "/boost",
        "title": "Reach for /boost on tricky debugging or audits",
        "why": "Triggers deeper planning, multi-angle checks, and rigorous verification before declaring done.",
        "how_it_helps": "Catches subtle edge cases and security bugs in one pass instead of 5 back-and-forth turns.",
        "try_prompt": "/boost audit this module for edge cases and security issues",
    },
    {
        "id": "tip-cmd-wrapup",
        "category": "Slash Command",
        "cmd": "/wrapup",
        "title": "Close sessions cleanly with /wrapup",
        "why": "Verifies build/tests, updates knowledge/log.md, logs credit usage, and syncs your setup across machines.",
        "how_it_helps": "Makes picking up tomorrow (or on another computer) effortless in 10 seconds.",
        "try_prompt": "/wrapup",
    },
    {
        "id": "tip-cmd-schedule",
        "category": "Slash Command",
        "cmd": "/schedule",
        "title": "Use /schedule instead of manual polling",
        "why": "One-shot timers and recurring checks wake AGY automatically without burning tokens in a wait loop.",
        "how_it_helps": "Keeps long builds or background checks completely hands-free.",
        "try_prompt": "/schedule check the build status in 10 minutes",
    },
    {
        "id": "tip-workflow-dual-pool",
        "category": "Habit",
        "cmd": "",
        "title": "Balance Gemini & Claude pools before hitting 70%",
        "why": "Gemini (Neon/Carbon/Hydrogen/Orchestrator) and Claude (Opus/Sonnet) draw from two independent quota pools.",
        "how_it_helps": "Doubles your effective weekly throughput and avoids mid-sprint cooldowns.",
        "try_prompt": "Check my current workflow and tell me whether Orchestrator (Carbon) or Claude Sonnet fits best next.",
    },
]


def build_tip_of_the_day(
    used_slash_cmds: set[str],
    skills: list[dict[str, Any]],
    tips_state: dict[str, Any] | None = None,
    today_iso: str = "",
) -> dict[str, Any]:
    """
    Pick one bite-sized daily tip targeting untried slash commands or high-fit unused skills.
    Respects completed / skipped / muted flags stored in ~/.agy-dashboard/tips_state.json.
    """
    st = tips_state if isinstance(tips_state, dict) else {}
    completed: set[str] = set(str(x) for x in (st.get("completed") or []))
    muted: set[str] = set(str(x) for x in (st.get("muted") or []))
    skipped_today: set[str] = set(str(x) for x in (st.get("skipped_by_date") or {}).get(today_iso, []))
    muted_all = bool(st.get("muted_all", False))

    candidates: list[dict[str, Any]] = []
    # Prioritize untried slash commands first
    for item in DAILY_TIPS_CATALOG:
        cmd = item.get("cmd", "")
        is_untried = bool(cmd) and (cmd.lower() not in used_slash_cmds)
        candidates.append({
            **item,
            "priority": 0 if is_untried else 2,
            "skill_slug": None,
        })

    # Add up to 4 high-fit unused active Personal / Plugin / Curated CLI skills
    unused_good = [
        s for s in skills
        if s.get("enabled", True)
        and int(s.get("used_count") or 0) == 0
        and s.get("source") in ("Personal", "Plugin", "Curated CLI")
    ][:4]
    for sk in unused_good:
        slug = str(sk.get("id", ""))
        candidates.append({
            "id": f"tip-skill-{slug.lower()}",
            "category": f"Unused {sk.get('source', '')} Skill",
            "cmd": "",
            "title": f"Try the installed /{slug} skill",
            "why": f"You already have `{slug}` installed ({sk.get('source', '')}), but haven't triggered it in recent chats.",
            "how_it_helps": str(sk.get("desc", ""))[:180],
            "try_prompt": f"Use the {slug} skill to help me with my current task",
            "priority": 1,
            "skill_slug": slug,
        })

    candidates.sort(key=lambda x: (x["priority"], x["id"]))
    active_pool = [
        c for c in candidates
        if c["id"] not in completed and c["id"] not in muted and c["id"] not in skipped_today
    ]
    # If all skipped today, allow cycling back through non-completed/non-muted
    if not active_pool:
        active_pool = [c for c in candidates if c["id"] not in completed and c["id"] not in muted]

    day_seed = sum(ord(ch) for ch in (today_iso or "2026-01-01"))
    chosen = None
    if not muted_all and active_pool:
        # Pick deterministically for the day among top-priority tier
        top_prio = active_pool[0]["priority"]
        tier_pool = [c for c in active_pool if c["priority"] == top_prio]
        chosen = dict(tier_pool[day_seed % len(tier_pool)])
        chosen.pop("priority", None)

    return {
        "tip": chosen,
        "muted_all": muted_all,
        "completed_count": len(completed),
        "total_tips": len(candidates),
        "today": today_iso,
    }


def enrich_session_story(
    session: dict[str, Any],
    skills: list[dict[str, Any]],
    playbook: list[dict[str, Any]] | None = None,
) -> None:
    """
    Enrich a session dict in-place with v3.2 3-line story, friction tags,
    improvement_score, needs_attention flag, and rich Try chips (hidden when efficient).
    """
    sig = session.get("signals") or {}
    coach_info = session.get("coach") or {}
    savings = float(coach_info.get("savings_cr") or 0.0)
    err_sigs = sig.get("error_sigs") or {}
    err_total = sum(int(v) for v in err_sigs.values())
    corr_count = len(sig.get("corrections") or [])
    streak_tool, streak_n = sig.get("max_streak") or ("", 0)
    has_loop = bool(streak_tool and streak_n >= LOOP_THRESHOLDS.get(streak_tool, 6))
    ctx_peak = int(sig.get("ctx_peak") or 0)
    compacted = bool(sig.get("compacted"))
    has_bloat = ctx_peak >= CTX_BLOAT_LIMIT and not compacted
    raw_hints = session_skill_hints(session, skills, limit=2)

    friction_tags: list[str] = []
    improvement_score = 0
    if savings >= 0.5:
        friction_tags.append("model-tier")
        improvement_score += int(round(min(30, savings * 6)))
    if has_bloat:
        friction_tags.append("context-bloat")
        improvement_score += 20
    if err_total >= 2:
        friction_tags.append("retries")
        improvement_score += min(20, err_total * 5)
    if has_loop:
        friction_tags.append("loop")
        improvement_score += 18
    if corr_count >= 1:
        friction_tags.append("corrections")
        improvement_score += min(15, corr_count * 7)
    if raw_hints:
        friction_tags.append("missed-skill")
        improvement_score += 8

    needs_attention = improvement_score > 0

    # Build rich Try chips (suppressed completely on already-efficient sessions!)
    playbook_by_slug = {
        str(c.get("skill_slug") or "").lower(): c
        for c in (playbook or [])
        if c.get("kind") == "underused_skill" and c.get("skill_slug")
    }
    by_id = _skill_index(skills)
    rich_hints: list[dict[str, Any]] = []
    if needs_attention and raw_hints:
        themes = sig.get("themes") or []
        for h in raw_hints:
            slug = h["slug"]
            sk = by_id.get(slug.lower()) or {}
            matched_theme = next(
                (t for t in WORKFLOW_THEMES if t["key"] in themes and (slug.lower() in t["skills"] or any(k.strip(" ./") in slug.lower() for k in t["kw"] if len(k.strip(" ./")) >= 4))),
                None,
            )
            theme_lbl = matched_theme["label"].lower() if matched_theme else "this workflow"
            pb_card = playbook_by_slug.get(slug.lower())
            rich_hints.append({
                "slug": slug,
                "source": h["source"],
                "why": f"This session worked on {theme_lbl} without loading an installed skill.",
                "how_it_helps": str(sk.get("desc") or f"Gives AGY proven steps for {theme_lbl}.")[:180],
                "copy_prompt": f"Use the {slug} skill for this {theme_lbl} task and follow its checklist.",
                "card_id": pb_card["id"] if (pb_card and not pb_card.get("already_covered")) else None,
            })

    # 3-line plain-English story: (1) What happened, (2) What stood out, (3) Next move
    turns = int(session.get("turns") or 0)
    tools = int(session.get("tools") or 0)
    credits = float(session.get("credits") or 0.0)
    model = str(session.get("primary_model") or "Unknown")
    line1 = f"Ran {turns} turns ({tools} tools, {credits:.2f} cr) on {model} with {session.get('cache_hit_pct', 0)}% cache reuse."

    standouts: list[str] = []
    if savings >= 0.5:
        standouts.append(f"~{savings:.2f} cr saveable on a lighter tier")
    if has_bloat:
        standouts.append(f"whiteboard peaked at {ctx_peak // 1000}K without /compact")
    if err_total >= 2:
        standouts.append(f"{err_total} shell error retries")
    if has_loop:
        standouts.append(f"{streak_n}× consecutive `{streak_tool}` streak")
    if corr_count >= 1:
        standouts.append(f"{corr_count} user correction(s)")
    if rich_hints:
        standouts.append(f"matching skill `/{rich_hints[0]['slug']}` wasn't loaded")

    if standouts:
        line2 = "Stood out: " + "; ".join(standouts[:3]) + "."
    else:
        line2 = "Stood out: Smooth run — good model fit, lean context, and zero retry loops."

    if savings >= 0.5:
        line3 = f"Next move: Start similar chats on {coach_info.get('recommended', 'a lighter tier')}."
    elif has_bloat:
        line3 = "Next move: Run /compact once the whiteboard crosses 120K."
    elif has_loop or err_total >= 2:
        line3 = "Next move: Apply the matching Coach Playbook rule to GEMINI.md to prevent repeats."
    elif rich_hints:
        line3 = f"Next move: Trigger /{rich_hints[0]['slug']} next time this workflow comes up."
    else:
        line3 = "Next move: Keep this exact workflow — no changes needed."

    session["improvement_score"] = improvement_score
    session["needs_attention"] = needs_attention
    session["friction_tags"] = friction_tags
    session["story_lines"] = [line1, line2, line3]
    session["skill_hints"] = rich_hints


def build_recommended_skills(
    skills: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    git_repos: list[dict[str, Any]] | None = None,
    playbook: list[dict[str, Any]] | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """
    Smart 3-signal match over *unused* active skills:
      1. Recent 14d session prompt/command themes
      2. Discovered local workspace repo stack
      3. Coach Playbook & transcript friction signals (retries/loops)
    Prioritizes Personal / Plugin / Curated CLI first and diversifies across plugins/reasons.
    """
    unused_active = [
        s for s in skills
        if s.get("enabled", True) and int(s.get("used_count") or 0) == 0
    ]
    if not unused_active:
        return []

    theme_counts: Counter[str] = Counter()
    has_err_friction = False
    for sess in sessions or []:
        sig = sess.get("signals") or {}
        for t in sig.get("themes") or []:
            theme_counts[t] += 1
        err_tot = sum(int(v) for v in (sig.get("error_sigs") or {}).values())
        st_tool, st_n = sig.get("max_streak") or ("", 0)
        if err_tot > 0 or (st_tool and st_n >= LOOP_THRESHOLDS.get(st_tool, 6)):
            has_err_friction = True

    playbook_underused = {
        str(c.get("skill_slug") or "").lower()
        for c in (playbook or [])
        if not c.get("already_covered") and c.get("kind") == "underused_skill" and c.get("skill_slug")
    }

    repos = git_repos or []
    repo_blob = " ".join(
        f"{r.get('name', '')} {r.get('path_masked', '')}".lower()
        for r in repos
    )
    repo_theme_reasons: dict[str, str] = {}
    if any(k in repo_blob for k in ("flutter", "beerjudge", "mobile")):
        repo_theme_reasons["flutter"] = "Fits your Flutter & mobile workspace repos"
    if any(k in repo_blob for k in ("dashboard", "portfolio", "website", "web")):
        repo_theme_reasons["frontend"] = "Fits your web & dashboard repos"
        repo_theme_reasons["testing"] = "Fits your web & dashboard repos"
    if any(k in repo_blob for k in ("youtube", "happy", "marketing")):
        repo_theme_reasons["video"] = "Fits your YouTube & content repos"
    repo_cyber = any(k in repo_blob for k in ("caldera", "sec", "cyber"))
    git_okf_slugs = {"okf", "wrapup", "smart-git-automation", "github"}
    debug_friction_slugs = {
        "systematic-debugging",
        "debugger",
        "powershell-windows",
        "windows-shell-reliability",
    }

    themes_by_key = {t["key"]: t for t in WORKFLOW_THEMES}
    scored: list[tuple[int, int, str, dict[str, Any], str]] = []

    for sk in unused_active:
        slug = str(sk.get("id") or "")
        slug_low = slug.lower()
        desc_low = str(sk.get("desc") or "").lower()
        src = str(sk.get("source") or "")
        cat = str(sk.get("category") or "")

        reasons: list[tuple[int, str]] = []
        signal_hits = 0

        # Signal 1: Recent 14d session themes
        for tkey, cnt in theme_counts.items():
            th = themes_by_key.get(tkey)
            if not th:
                continue
            pts = 0
            if slug_low in th["skills"]:
                pts = 34 + 4 * min(4, cnt)
            else:
                name_kws = [k.strip(" ./") for k in th["kw"] if len(k.strip(" ./")) >= 4 and " " not in k.strip()]
                if any(k in slug_low or k in desc_low for k in name_kws):
                    pts = 20 + 3 * min(4, cnt)
            if pts > 0:
                signal_hits += 1
                reasons.append((pts, f"Matches {cnt} recent {th['label'].lower()} chat{'s' if cnt != 1 else ''}"))

        # Signal 2: Repo stack
        repo_pts = 0
        repo_why = ""
        for tkey, rwhy in repo_theme_reasons.items():
            th = themes_by_key.get(tkey)
            if not th:
                continue
            name_kws = [k.strip(" ./") for k in th["kw"] if len(k.strip(" ./")) >= 4 and " " not in k.strip()]
            if slug_low in th["skills"] or any(k in slug_low for k in name_kws):
                repo_pts = 18
                repo_why = rwhy
                break
        if repo_pts == 0 and repo_cyber and cat == "Security & Cyber":
            repo_pts = 18
            repo_why = "Fits your security lab repos"
        elif repo_pts == 0 and repos and slug_low in git_okf_slugs:
            repo_pts = 18
            repo_why = "Fits your multi-repo Git & OKF workflow"
        if repo_pts > 0:
            signal_hits += 1
            reasons.append((repo_pts, repo_why))

        # Signal 3: Coach friction & playbook
        if slug_low in playbook_underused:
            signal_hits += 1
            reasons.append((28, "Flagged by Coach Playbook for unassisted sessions"))
        elif has_err_friction and slug_low in debug_friction_slugs:
            signal_hits += 1
            reasons.append((22, "Helps prevent recent command/debugging retries"))

        if src == "Community Pack" and signal_hits == 0:
            continue

        base_boost = {
            "Personal": 22,
            "Plugin": 15,
            "Curated CLI": 11,
            "Community Pack": 0,
        }.get(src, 0)
        total_score = base_boost + sum(p for p, _ in reasons)

        if reasons:
            reasons.sort(key=lambda r: -r[0])
            why_it_fits = reasons[0][1]
        elif src == "Personal":
            why_it_fits = "Installed in your Personal stack — unused in recent chats"
        elif src == "Plugin":
            plug = str(sk.get("plugin") or "").strip()
            why_it_fits = f"Included in your {plug or 'installed'} plugin — unused so far"
        else:
            why_it_fits = "Curated Antigravity CLI skill you haven't tried yet"

        scored.append((total_score, int(sk.get("priority") or 4), slug_low, sk, why_it_fits))

    scored.sort(key=lambda item: (-item[0], item[1], item[2]))

    selected: list[dict[str, Any]] = []
    plugin_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()

    for total_score, _prio, _slug_low, sk, why_it_fits in scored:
        plug = str(sk.get("plugin") or "").strip()
        if plug and plugin_counts[plug] >= 2:
            continue
        if reason_counts[why_it_fits] >= 2:
            continue
        if plug:
            plugin_counts[plug] += 1
        reason_counts[why_it_fits] += 1
        sid = str(sk.get("id") or "")
        selected.append({
            "id": sid,
            "name": str(sk.get("name") or sid),
            "desc": str(sk.get("desc") or "")[:180],
            "source": str(sk.get("source") or ""),
            "plugin": plug,
            "category": str(sk.get("category") or "Other"),
            "score": total_score,
            "why_it_fits": why_it_fits,
            "starter_prompt": f"Use the {sid} skill to help me with ",
        })
        if len(selected) >= max(1, limit):
            break

    return selected

