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


def _skill_index(skills: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(s.get("id", "")).lower(): s for s in skills}


def match_installed_skills(theme_key: str, skills_by_id: dict[str, dict[str, Any]], limit: int = 2) -> list[dict[str, Any]]:
    """Preferred slugs first, then keyword hits in skill names (Personal > Plugin > Curated > Community)."""
    theme = next((t for t in WORKFLOW_THEMES if t["key"] == theme_key), None)
    if not theme:
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for slug in theme["skills"]:
        sk = skills_by_id.get(slug)
        if sk and slug not in seen:
            out.append(sk)
            seen.add(slug)
    if len(out) < limit:
        name_kws = [k.strip(" ./") for k in theme["kw"] if len(k.strip(" ./")) >= 4 and " " not in k.strip()]
        cands = []
        for slug, sk in skills_by_id.items():
            if slug in seen:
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
