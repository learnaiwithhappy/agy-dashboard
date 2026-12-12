#!/usr/bin/env python3
"""
Zero-dependency local telemetry & workspace collectors for AGY Dashboard.
Reads only local Antigravity CLI transcripts, skill manifests, sanitized MCP
server metadata (never secrets/env/headers), and git status across local repos.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

import agy_cli
import coach

HOME = Path.home()
GEMINI_DIR = HOME / ".gemini"
BRAIN_DIR = GEMINI_DIR / "antigravity-cli" / "brain"
CLI_LOG_DIR = GEMINI_DIR / "antigravity-cli" / "log"
MCP_CONFIG_PATH = GEMINI_DIR / "config" / "mcp_config.json"
PLUGINS_DIR = GEMINI_DIR / "config" / "plugins"
KNOWLEDGE_DIR = HOME / "knowledge"
QUOTA_CONFIG_PATH = KNOWLEDGE_DIR / "scripts" / "quota_budget_config.json"
GEMINI_MD_PATH = GEMINI_DIR / "config" / "GEMINI.md"  # read-only, never returned in payload
AGY_STATE_DIR = HOME / ".agy-dashboard"
DASHBOARD_QUOTA_PATH = AGY_STATE_DIR / "quota_config.json"
_ORIG_DASHBOARD_QUOTA_PATH = DASHBOARD_QUOTA_PATH
TIPS_STATE_PATH = AGY_STATE_DIR / "tips_state.json"
_ORIG_TIPS_STATE_PATH = TIPS_STATE_PATH
SKILL_CATEGORIES_PATH = AGY_STATE_DIR / "skill_categories.json"
_ORIG_SKILL_CATEGORIES_PATH = SKILL_CATEGORIES_PATH
REPOS_CONFIG_PATH = AGY_STATE_DIR / "repos_config.json"
_ORIG_REPOS_CONFIG_PATH = REPOS_CONFIG_PATH
MCP_SCHEMAS_DIR = GEMINI_DIR / "antigravity-cli" / "mcp"
_ORIG_MCP_SCHEMAS_DIR = MCP_SCHEMAS_DIR
PLUGINS_CONFIG_PATH = GEMINI_DIR / "config" / "config.json"
_ORIG_PLUGINS_CONFIG_PATH = PLUGINS_CONFIG_PATH
LIVE_QUOTA_SYNC_PATH = AGY_STATE_DIR / "live_quota_sync.json"
_ORIG_LIVE_QUOTA_SYNC_PATH = LIVE_QUOTA_SYNC_PATH
SKILLS_PROMPT_BUDGET = 250
COACH_LOOKBACK_DAYS = 14
CONVENTIONAL_COMMIT_RE = re.compile(
    r"^(feat|fix|refactor|docs|test|chore|perf|style|build|ci|revert)(\([A-Za-z0-9._/-]+\))?!?:\s+\S+",
    re.I,
)
GITHUB_REMOTE_RE = re.compile(r"(?:github\.com|gitlab\.com)[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?$", re.I)

SHELL_FILE_WRITE_RE = re.compile(
    r"\b(Add-Content|Set-Content|Out-File|tee\s+-a)\b|>>\s*['\"]?[\w./\\-]+",
    re.I,
)
TOOL_ERROR_RE = re.compile(
    r"Command exited with code [1-9]|PermissionError|FileNotFoundError|Traceback \(most recent|"
    r"Target not found|Error:|failed with status|Access is denied|EPERM|is not recognized as",
    re.I,
)

TIER_WEIGHTS = {
    "Argon (Pro)": 1.00,
    "Carbon (Flash)": 0.25,
    "Hydrogen (Flash-Lite)": 0.08,
    "Claude / GPT Pool": 0.00,  # Separate quota pool from Gemini
    "Image-Gen": 0.50,
}

DEFAULT_QUOTA = {
    "rolling_5h_credit_limit": 22.03,
    "daily_24h_credit_limit": 88.12,
    "weekly_7d_credit_limit": 634.40,
    "warn_threshold_pct": 70.0,
    "critical_threshold_pct": 85.0,
    "history": [],
}

SLASH_COMMANDS = [
    ("/grill-me", "Interview me through design decisions one question at a time", "/grill-me let's design our v2 architecture"),
    ("/plan", "Create a step-by-step plan before editing any code", "/plan refactor the auth module"),
    ("/boost", "Deep thinking & rigorous verification for hard problems", "/boost audit our database RLS policies"),
    ("/teamwork", "Coordinate parallel agents on a multi-file build", "/teamwork build modules A, B, and C in parallel"),
    ("/goal", "Autonomous run until a clear finish condition is met", "/goal get all unit tests passing"),
    ("/compact", "Summarize conversation context to reduce token bloat", "/compact"),
    ("/learn", "Persist a correction or preference for future sessions", "/learn always run tests before committing"),
    ("/schedule", "Set a one-shot timer or recurring cron prompt", "/schedule check build status in 20 minutes"),
    ("/update", "Update docs/knowledge, log usage & sync settings", "/update"),
    ("/wrapup", "Verify build health, write handover & check git status", "/wrapup"),
]

CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("Security & Cyber", [
        "security", "pentest", "red-team", "audit", "vuln", "xss", "sql-injection",
        "idor", "owasp", "threat", "malware", "reverse-engineer", "firmware",
        "ffuf", "burp", "metasploit", "shodan", "wireshark", "secrets", "gdpr",
        "pci", "compliance", "hardening", "privilege-escalation", "auth", "stride",
        "differential-review", "zeroize", "sast", "semgrep", "mitre", "cve",
    ]),
    ("Flutter & Mobile", [
        "flutter", "dart", "android", "ios", "swift", "xcode", "expo", "react-native",
        "mobile", "revenuecat", "rc-", "app-store", "play-billing", "kotlin", "hig-",
        "adb", "emulator",
    ]),
    ("Cloud, DevOps & Containers", [
        "docker", "podman", "k8s", "kubernetes", "terraform", "aws", "azure", "gcp",
        "cloud", "helm", "istio", "linkerd", "gitops", "prometheus", "grafana",
        "ci-cd", "cicd", "github-actions", "gitlab", "vercel", "cloudflare", "vps",
        "linux", "bash", "powershell", "windows", "tmux", "ssh", "deploy", "devops",
        "observability", "tracing", "nginx", "container",
    ]),
    ("Web & Frontend", [
        "react", "nextjs", "next.js", "svelte", "vue", "angular", "tailwind", "css",
        "html", "frontend", "ui-", "ux-", "shadcn", "radix", "design", "glassmorphism",
        "threejs", "d3", "animation", "gsap", "bento", "a11y", "accessibility",
        "stitch", "figma", "astro", "shopify", "wordpress", "web-", "chrome", "browser",
    ]),
    ("AI, Agents & Prompts", [
        "agent", "llm", "prompt", "rag", "embedding", "vector", "mcp", "claude",
        "gemini", "openai", "huggingface", "hf-", "langchain", "langgraph", "crewai",
        "swarm", "subagent", "memory", "context", "token", "skill", "fal-", "imagen",
        "voice", "eval", "fine-tun", "ml-", "ai-", "deep-research", "notebooklm",
    ]),
    ("Marketing, YouTube & Writing", [
        "marketing", "youtube", "seo", "copy", "blog", "content", "social", "fb-",
        "facebook", "twitter", "linkedin", "instagram", "tiktok", "email", "newsletter",
        "cro", "headline", "pitch", "brand", "writing", "prose", "slide", "ppt",
        "video", "podcast", "remotion", "thumbnail", "geo-", "aeo",
    ]),
    ("Data, Backend & Databases", [
        "sql", "postgres", "supabase", "database", "db", "redis", "mongo", "prisma",
        "drizzle", "graphql", "api", "fastapi", "django", "rails", "dotnet", "golang",
        "rust", "python", "node", "typescript", "java", "kafka", "event", "bigquery",
        "snowflake", "dbt", "airflow", "pandas", "polars", "matplotlib", "warehouse",
        "stripe", "payment", "backend",
    ]),
    ("Testing & QA", [
        "test", "tdd", "playwright", "cypress", "selenium", "pytest", "jest", "vitest",
        "qa", "debug", "e2e", "load-test", "k6", "fuzz", "verification", "benchmark",
        "performance", "profil",
    ]),
    ("Workflow, Git & Docs", [
        "git", "github", "pr-", "commit", "merge", "okf", "doc", "readme", "wiki",
        "plan", "review", "refactor", "clean", "wrapup", "changelog", "issue",
        "jira", "linear", "notion", "obsidian", "slack", "diary", "conductor",
    ]),
]


def mask_home(path_str: str) -> str:
    """Replace local user home directory with '~' for clean cross-platform display."""
    home_fwd = str(HOME).replace("\\", "/")
    s = str(path_str).replace("\\", "/")
    if s.lower().startswith(home_fwd.lower()):
        return "~" + s[len(home_fwd):]
    return s


def parse_iso_ts(ts_str: str) -> datetime.datetime | None:
    if not ts_str:
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def map_model_to_tier(model_name: str) -> str:
    low = (model_name or "").lower()
    if any(k in low for k in ("claude", "sonnet", "opus", "gpt")):
        return "Claude / GPT Pool"
    if "hydrogen" in low or "flash_lite" in low or "flash-lite" in low:
        return "Hydrogen (Flash-Lite)"
    if "carbon" in low or ("flash" in low and "lite" not in low):
        return "Carbon (Flash)"
    if "image" in low:
        return "Image-Gen"
    return "Argon (Pro)"


def pretty_model_name(raw: str) -> str:
    if not raw:
        return "Unknown"
    low = raw.lower()
    if "orchestrator" in low:
        if "carbon" in low:
            return "Orchestrator (Carbon)"
        if "neon" in low:
            return "Orchestrator (Neon)"
        if "argon" in low:
            return "Orchestrator (Argon)"
        return "Orchestrator"
    if "neon" in low:
        return "Gemini 4 Neon"
    if "argon" in low:
        return "Gemini 4 Argon"
    if "carbon" in low:
        return "Gemini 4 Carbon"
    if "hydrogen" in low:
        return "Gemini 4 Hydrogen"
    if "opus" in low:
        return "Claude Opus"
    if "sonnet" in low:
        return "Claude Sonnet"
    return raw


def detect_active_model() -> str:
    if CLI_LOG_DIR.exists():
        logs = sorted(CLI_LOG_DIR.glob("cli-*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for lp in logs[:2]:
            try:
                lines = lp.read_text(encoding="utf-8", errors="ignore").splitlines()
                for line in reversed(lines):
                    m = re.search(r'Propagating selected model override to backend: label="([^"]+)"', line)
                    if m:
                        return m.group(1)
            except Exception:
                pass
    return "Gemini 4 Argon"


def load_quota_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_QUOTA)
    if QUOTA_CONFIG_PATH.exists():
        try:
            data = json.loads(QUOTA_CONFIG_PATH.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass

    cfg["gemini_pool"] = {
        "preset": "calibrated-default",
        "rolling_5h_credit_limit": float(cfg.get("rolling_5h_credit_limit", 22.03)),
        "daily_24h_credit_limit": float(cfg.get("daily_24h_credit_limit", 88.12)),
        "weekly_7d_credit_limit": float(cfg.get("weekly_7d_credit_limit", 634.4)),
    }
    cfg["claude_pool"] = {
        "preset": "custom",
        "rolling_5h_token_limit": None,
        "weekly_7d_token_limit": None,
    }
    cfg["calibrations"] = []

    dash_path = (
        DASHBOARD_QUOTA_PATH
        if DASHBOARD_QUOTA_PATH != _ORIG_DASHBOARD_QUOTA_PATH
        else (AGY_STATE_DIR / "quota_config.json")
    )
    if dash_path.exists():
        try:
            ddata = json.loads(dash_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(ddata, dict):
                g_over = ddata.get("gemini")
                if isinstance(g_over, dict):
                    if isinstance(g_over.get("preset"), str):
                        cfg["gemini_pool"]["preset"] = g_over["preset"]
                    for k in ("rolling_5h_credit_limit", "daily_24h_credit_limit", "weekly_7d_credit_limit"):
                        v = g_over.get(k)
                        if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
                            cfg[k] = float(v)
                            cfg["gemini_pool"][k] = float(v)
                c_over = ddata.get("claude")
                if isinstance(c_over, dict):
                    if isinstance(c_over.get("preset"), str):
                        cfg["claude_pool"]["preset"] = c_over["preset"]
                    for k in ("rolling_5h_token_limit", "weekly_7d_token_limit"):
                        v = c_over.get(k)
                        if v is None:
                            cfg["claude_pool"][k] = None
                        elif isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
                            cfg["claude_pool"][k] = int(round(float(v)))
                if isinstance(ddata.get("calibrations"), list):
                    cfg["calibrations"] = ddata["calibrations"]
        except Exception:
            pass
    return cfg


def extract_user_request(content: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content, re.S)
    text = m.group(1).strip() if m else content.strip()
    text = re.sub(r"\s+", " ", text)
    return text[:110] + ("..." if len(text) > 110 else "")


def recommend_model_for_session(title: str, prompts: list[str], primary_model: str, credits: float, turns: int) -> dict[str, Any]:
    """Efficiency Coach: analyze session workload and estimate potential credit savings."""
    blob = f"{title} {' '.join(prompts)}".lower()
    tier = map_model_to_tier(primary_model)

    if tier in ("Carbon (Flash)", "Hydrogen (Flash-Lite)", "Claude / GPT Pool"):
        return {
            "recommended": f"{pretty_model_name(primary_model)} (already efficient)",
            "reason": "Using a lighter tier or separate quota pool.",
            "savings_cr": 0.0,
            "efficiency": "optimal",
        }

    is_multimodal = any(k in blob for k in ("video", "mp4", "audio", "thumbnail", "storyboard", "screenshot", "image", "visual", "b-roll"))
    is_quick_ops = any(k in blob for k in ("sync", "wrapup", "catch me up", "status", "check", "git status", "compact")) and turns <= 8
    is_pure_code = any(k in blob for k in ("flutter", "dart", "python", "html", "css", "javascript", "typescript", "sql", "refactor", "test", "bug", "fix", "dashboard", "script", "api", "docker", "podman"))
    is_docs = any(k in blob for k in ("docs", "readme", "markdown", "playbook", "guide", "document", "okf", "blog", "copy", "script"))

    if is_multimodal and not is_pure_code:
        return {
            "recommended": "Gemini 4 Argon / Neon (optimal)",
            "reason": "Native multimodal perception is best suited for video/visual QA.",
            "savings_cr": 0.0,
            "efficiency": "optimal",
        }
    if is_quick_ops:
        return {
            "recommended": "Gemini 4 Hydrogen (0.08x)",
            "reason": "Quick sync/ops task — ~12× lighter credit spend.",
            "savings_cr": round(credits * 0.92, 2),
            "efficiency": "save-high",
        }
    if is_pure_code and credits >= 3.0:
        return {
            "recommended": "Gemini 4 Carbon (0.25x) or Claude Sonnet",
            "reason": "Pure code/scripting — 4× lighter on Carbon or offloads to separate Claude pool.",
            "savings_cr": round(credits * 0.75, 2),
            "efficiency": "save-high",
        }
    if is_docs or is_pure_code:
        return {
            "recommended": "Gemini 4 Carbon (0.25x)",
            "reason": "Docs, HTML, or scripting — ~75% fewer Gemini credits.",
            "savings_cr": round(credits * 0.75, 2),
            "efficiency": "save-med",
        }
    if credits >= 5.0:
        return {
            "recommended": "Gemini 4 Carbon (0.25x)",
            "reason": "Long text session — Carbon stretches your 5-hour burst window 4×.",
            "savings_cr": round(credits * 0.75, 2),
            "efficiency": "save-med",
        }
    return {
        "recommended": f"{pretty_model_name(primary_model)} (good fit)",
        "reason": "Short or exploratory session with modest credit footprint.",
        "savings_cr": 0.0,
        "efficiency": "optimal",
    }


def collect_transcript_telemetry() -> dict[str, Any]:
    """
    Single-pass scan over recent Antigravity transcripts to compute:
      - Rolling 5h / 24h / 7d windows
      - 7-day daily bar chart
      - 7-day model breakdown
      - Active session Context Window & /compact meter
      - Last 15 sessions (Recent Tasks Monitor + Efficiency Coach)
      - Top Tools & Loop Detector
      - Skill Usage Analytics (which SKILL.md files were actually read)
    """
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff_5h = now_utc - datetime.timedelta(hours=5)
    cutoff_24h = now_utc - datetime.timedelta(hours=24)
    cutoff_7d = now_utc - datetime.timedelta(days=7)
    cutoff_14d = now_utc - datetime.timedelta(days=14)
    cutoff_30d = now_utc - datetime.timedelta(days=30)
    cutoff_coach = now_utc - datetime.timedelta(days=COACH_LOOKBACK_DAYS)

    today_local = datetime.datetime.now().astimezone().date()
    daily_7d: dict[str, dict[str, Any]] = {}
    daily_tools_7d: dict[str, dict[str, Any]] = {}
    for offset in range(6, -1, -1):
        d = today_local - datetime.timedelta(days=offset)
        daily_7d[d.isoformat()] = {
            "date": d.isoformat(),
            "label": d.strftime("%a %m/%d"),
            "turns": 0,
            "tokens": 0,
            "credits": 0.0,
        }
        daily_tools_7d[d.isoformat()] = {
            "date": d.isoformat(),
            "label": d.strftime("%a %m/%d"),
            "calls": 0,
        }

    windows = {
        "5h": {"turns": 0, "tokens": 0, "credits": 0.0},
        "24h": {"turns": 0, "tokens": 0, "credits": 0.0},
        "7d": {"turns": 0, "tokens": 0, "credits": 0.0},
    }
    claude_windows = {
        "5h": {"turns": 0, "tokens": 0},
        "7d": {"turns": 0, "tokens": 0},
    }

    model_breakdown: dict[str, dict[str, Any]] = {}
    tool_counts_7d: Counter[str] = Counter()
    tool_counts_prev_7d: Counter[str] = Counter()
    tool_failures_7d: Counter[str] = Counter()
    tool_err_sigs_7d: dict[str, Counter[str]] = {}
    tool_tokens_7d: Counter[str] = Counter()
    wasted_events_7d: list[dict[str, Any]] = []
    shell_file_writes_7d = 0
    full_file_reads_7d = 0
    used_slash_cmds: set[str] = set()
    swarm_runs: list[dict[str, Any]] = []
    skill_usage: dict[str, dict[str, Any]] = {}
    mcp_usage: dict[str, dict[str, Any]] = {}
    sessions: list[dict[str, Any]] = []
    loop_alerts: list[dict[str, Any]] = []

    if BRAIN_DIR.exists():
        conv_dirs = [
            d for d in BRAIN_DIR.iterdir()
            if d.is_dir() and len(d.name) == 36
        ]
        # Sort by most recently modified transcript
        scored_convs: list[tuple[float, Path, Path]] = []
        for cdir in conv_dirs:
            tp = cdir / ".system_generated" / "logs" / "transcript.jsonl"
            if not tp.exists():
                tp = cdir / ".system_generated" / "logs" / "transcript_full.jsonl"
            if not tp.exists():
                continue
            try:
                mt = tp.stat().st_mtime
            except Exception:
                continue
            if datetime.datetime.fromtimestamp(mt, tz=datetime.timezone.utc) < cutoff_30d:
                continue
            scored_convs.append((mt, cdir, tp))

        scored_convs.sort(key=lambda x: x[0], reverse=True)

        for mtime, cdir, tp in scored_convs[:40]:
            prompts: list[str] = []
            s_turns = 0
            s_tools = 0
            s_in_tok = 0
            s_cache_tok = 0
            s_out_tok = 0
            s_credits = 0.0
            s_models: Counter[str] = Counter()
            s_first_dt: datetime.datetime | None = None
            s_last_dt: datetime.datetime | None = None
            last_turn_ctx = 0
            last_turn_fresh = 0
            last_turn_cache = 0
            prev_tool = ""
            consec_tool = 0
            max_consec_tool = ("", 0)
            had_7d = False
            had_prev_7d = False
            # v3.2 per-session tool tracking & swarm/subagent traces
            last_tools_called: list[str] = []
            seen_reads: set[tuple[str, Any, Any]] = set()
            last_cmd_str = ""
            s_swarm_calls: list[dict[str, Any]] = []
            s_send_msg_count = 0
            s_consec_send_msg = 0
            s_max_consec_send_msg = 0
            # Coach Playbook signals
            corrections: list[dict[str, str]] = []
            error_sigs: Counter[str] = Counter()
            theme_text: list[str] = []
            cmd_text: list[str] = []
            s_tool_names: Counter[str] = Counter()
            s_skills_loaded: set[str] = set()
            ctx_peak = 0
            compacted = False
            compactions: list[dict[str, Any]] = []
            pending_compact: dict[str, Any] | None = None
            human_prompts = 0

            try:
                with tp.open("r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if not line.strip():
                            continue
                        try:
                            obj = json.loads(line)
                        except Exception:
                            continue

                        dt = parse_iso_ts(str(obj.get("created_at", "")))
                        if dt:
                            if s_first_dt is None or dt < s_first_dt:
                                s_first_dt = dt
                            if s_last_dt is None or dt > s_last_dt:
                                s_last_dt = dt

                        stype = obj.get("type", "")
                        if stype == "CHECKPOINT":
                            compacted = True
                            pending_compact = {"at": dt, "before": last_turn_ctx}
                            continue

                        if stype == "USER_INPUT":
                            raw_content = str(obj.get("content", "") or "")
                            is_human_req = "<USER_REQUEST>" in raw_content
                            if is_human_req:
                                human_prompts += 1
                            req = extract_user_request(raw_content)
                            if req.startswith("/"):
                                cmd_tok = req.split()[0].lower()
                                used_slash_cmds.add(cmd_tok)
                            if req.startswith("/compact"):
                                compacted = True
                            elif req:
                                if prompts and coach.is_correction(req):
                                    corrections.append({
                                        "text": mask_home(re.sub(r"\s+", " ", req))[:160],
                                        "theme": coach.correction_theme(req),
                                    })
                                prompts.append(req)
                                theme_text.append(req[:600])
                            continue

                        if stype == "GENERIC":
                            g_content = str(obj.get("content", "") or "")
                            sigs = coach.error_signatures(g_content)
                            for sig in sigs:
                                error_sigs[sig] += 1
                            if dt and dt >= cutoff_7d:
                                is_err = bool(sigs) or bool(TOOL_ERROR_RE.search(g_content[:3000]))
                                if is_err:
                                    attr_tool = last_tools_called[0] if last_tools_called else "run_command"
                                    tool_failures_7d[attr_tool] += 1
                                    if sigs:
                                        bucket = tool_err_sigs_7d.setdefault(attr_tool, Counter())
                                        for sig in sigs:
                                            bucket[sig] += 1
                            continue

                        if stype != "PLANNER_RESPONSE":
                            continue

                        s_turns += 1
                        raw_model = str(obj.get("model") or "")
                        p_model = pretty_model_name(raw_model) if raw_model else "Gemini 4 Argon"
                        s_models[p_model] += 1
                        tier = map_model_to_tier(raw_model or p_model)
                        weight = TIER_WEIGHTS.get(tier, 1.0)

                        # Real API token counters for accurate token/cache/context breakdown
                        if "input_tokens" in obj or "output_tokens" in obj:
                            in_t = int(obj.get("input_tokens") or 0)
                            cache_t = int(obj.get("cache_read_tokens") or 0)
                            out_t = int(obj.get("output_tokens") or 0)
                            last_turn_ctx = in_t + cache_t
                            ctx_peak = max(ctx_peak, last_turn_ctx)
                            last_turn_fresh = in_t
                            last_turn_cache = cache_t
                            if pending_compact is not None:
                                before_tok = int(pending_compact.get("before") or 0)
                                saved_pct = (
                                    round(((before_tok - last_turn_ctx) / before_tok) * 100.0, 1)
                                    if before_tok > 0 and before_tok > last_turn_ctx
                                    else 0.0
                                )
                                pat = pending_compact.get("at") or dt
                                compactions.append({
                                    "at": pat.astimezone().strftime("%I:%M %p").lstrip("0") if pat else "",
                                    "at_iso": pat.isoformat() if pat else "",
                                    "before": before_tok,
                                    "after": last_turn_ctx,
                                    "saved_pct": saved_pct,
                                })
                                pending_compact = None
                        else:
                            in_t = 0
                            cache_t = 0
                            out_t = 0

                        # Calibrated credit units (matches log_model_usage.py 22.03 / 88.12 / 634.4 ceilings)
                        content = str(obj.get("content", "") or "")
                        thinking = str(obj.get("thinking", "") or "")
                        tcalls_raw = obj.get("tool_calls") or []
                        cal_chars = len(content) + len(thinking) + len(json.dumps(tcalls_raw))
                        cal_toks = int(cal_chars / 4)
                        if in_t == 0 and out_t == 0:
                            out_t = int(len(content) / 4)
                            in_t = max(0, cal_toks - out_t)
                            last_turn_ctx = max(last_turn_ctx, cal_toks)

                        turn_cr = (cal_toks / 10_000.0) * weight
                        eff_tok = cal_toks
                        s_in_tok += in_t
                        s_cache_tok += cache_t
                        s_out_tok += out_t
                        s_credits += turn_cr

                        tcalls = obj.get("tool_calls") or []
                        s_tools += len(tcalls)
                        per_tool_tok = int(eff_tok / len(tcalls)) if tcalls else 0
                        last_tools_called = []
                        in_cur_7d = bool(dt and dt >= cutoff_7d)
                        in_prev_7d = bool(dt and cutoff_14d <= dt < cutoff_7d)
                        if in_prev_7d:
                            had_prev_7d = True
                        for tc in tcalls:
                            fn = str(tc.get("name") or tc.get("function", {}).get("name") or "unknown")
                            last_tools_called.append(fn)
                            raw_args = tc.get("args") or tc.get("arguments") or {}
                            if isinstance(raw_args, str):
                                try:
                                    args_dict = json.loads(raw_args) if raw_args.strip().startswith("{") else {}
                                except Exception:
                                    args_dict = {}
                            elif isinstance(raw_args, dict):
                                args_dict = raw_args
                            else:
                                args_dict = {}

                            if in_cur_7d:
                                tool_counts_7d[fn] += 1
                                tool_tokens_7d[fn] += per_tool_tok
                                lkey_t = dt.astimezone().date().isoformat()
                                if lkey_t in daily_tools_7d:
                                    daily_tools_7d[lkey_t]["calls"] += 1
                            elif in_prev_7d:
                                tool_counts_prev_7d[fn] += 1
                            s_tool_names[fn] += 1

                            if fn == "run_command":
                                cmd_s = str(args_dict.get("CommandLine", "") if args_dict else (raw_args if isinstance(raw_args, str) else ""))
                                cmd_text.append(cmd_s[:300])
                                norm_cmd = re.sub(r"\s+", " ", cmd_s).strip()
                                if in_cur_7d:
                                    if SHELL_FILE_WRITE_RE.search(cmd_s):
                                        shell_file_writes_7d += 1
                                    if norm_cmd and norm_cmd == last_cmd_str:
                                        wasted_events_7d.append({
                                            "tool": "run_command",
                                            "kind": "repeated_command",
                                            "session_id": cdir.name[:8],
                                            "detail": mask_home(norm_cmd)[:100],
                                        })
                                last_cmd_str = norm_cmd
                            else:
                                last_cmd_str = ""

                            if fn in ("edit_file", "write_file", "replace_file_content", "multi_replace_file_content"):
                                wpath = str(args_dict.get("Path") or args_dict.get("TargetFile") or "").lower()
                                if wpath:
                                    seen_reads = {k for k in seen_reads if k[0] != wpath}

                            # Loop detector
                            if fn == prev_tool:
                                consec_tool += 1
                            else:
                                prev_tool = fn
                                consec_tool = 1
                            if consec_tool > max_consec_tool[1]:
                                max_consec_tool = (fn, consec_tool)

                            # Swarm / Subagent trace tracking
                            if fn == "send_message":
                                s_send_msg_count += 1
                                s_consec_send_msg += 1
                                s_max_consec_send_msg = max(s_max_consec_send_msg, s_consec_send_msg)
                            else:
                                s_consec_send_msg = 0
                            if fn in ("invoke_subagent", "swarm", "run_workflow"):
                                s_swarm_calls.append({
                                    "tool": fn,
                                    "role": str(args_dict.get("Role") or args_dict.get("name") or args_dict.get("Description") or fn)[:60],
                                    "type_name": str(args_dict.get("TypeName") or args_dict.get("action") or fn)[:32],
                                    "model": str(args_dict.get("Model") or args_dict.get("model") or "inherit")[:32],
                                    "at": dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else "",
                                    "in_7d": in_cur_7d,
                                })

                            # Detect SKILL.md reads & wasted repeated reads
                            if fn == "read_file":
                                rpath = str(args_dict.get("Path") or "").lower()
                                sline = args_dict.get("StartLine")
                                eline = args_dict.get("EndLine")
                                if in_cur_7d:
                                    if sline is None and eline is None:
                                        full_file_reads_7d += 1
                                    rkey = (rpath, sline, eline)
                                    if rpath and rkey in seen_reads:
                                        wasted_events_7d.append({
                                            "tool": "read_file",
                                            "kind": "duplicate_read",
                                            "session_id": cdir.name[:8],
                                            "detail": mask_home(str(args_dict.get("Path") or ""))[:100],
                                        })
                                    elif rpath:
                                        seen_reads.add(rkey)
                                args_str = json.dumps(raw_args)
                                m_sk = re.search(r"skills[/\\]+([A-Za-z0-9._-]+)[/\\]+SKILL\.md", args_str, re.I)
                                if m_sk:
                                    sk_slug = m_sk.group(1).lower()
                                    s_skills_loaded.add(sk_slug)
                                    rec = skill_usage.setdefault(sk_slug, {"count": 0, "last_used": ""})
                                    rec["count"] += 1
                                    if dt:
                                        iso_d = dt.astimezone().strftime("%Y-%m-%d %H:%M")
                                        if iso_d > rec["last_used"]:
                                            rec["last_used"] = iso_d

                            # Detect MCP server tool calls & last-used telemetry
                            mcp_srv = ""
                            mcp_tool = ""
                            if fn in ("call_mcp_tool", "read_resource", "list_resources"):
                                mcp_srv = str(args_dict.get("ServerName") or "").strip().lower()
                                mcp_tool = str(args_dict.get("ToolName") or fn).strip()
                            elif fn.startswith("mcp_"):
                                parts = fn[4:].split("_", 1)
                                mcp_srv = parts[0].lower()
                                mcp_tool = parts[1] if len(parts) > 1 else fn
                            if mcp_srv:
                                mrec = mcp_usage.setdefault(
                                    mcp_srv,
                                    {"calls_7d": 0, "calls_30d": 0, "last_used": "", "tools": Counter()},
                                )
                                mrec["calls_30d"] += 1
                                if in_cur_7d:
                                    mrec["calls_7d"] += 1
                                if dt:
                                    iso_m = dt.astimezone().strftime("%Y-%m-%d %H:%M")
                                    if iso_m > mrec["last_used"]:
                                        mrec["last_used"] = iso_m
                                if mcp_tool:
                                    mrec["tools"][mcp_tool] += 1

                        # Rolling windows & 7d breakdown
                        if dt and dt >= cutoff_7d:
                            had_7d = True
                            model_breakdown.setdefault(p_model, {
                                "model": p_model,
                                "tier": tier,
                                "turns": 0,
                                "input_tokens": 0,
                                "cache_tokens": 0,
                                "output_tokens": 0,
                                "credits": 0.0,
                            })
                            mb = model_breakdown[p_model]
                            mb["turns"] += 1
                            mb["input_tokens"] += in_t
                            mb["cache_tokens"] += cache_t
                            mb["output_tokens"] += out_t
                            mb["credits"] += turn_cr

                            lkey = dt.astimezone().date().isoformat()
                            if lkey in daily_7d:
                                daily_7d[lkey]["turns"] += 1
                                daily_7d[lkey]["tokens"] += eff_tok
                                daily_7d[lkey]["credits"] += turn_cr

                            if tier == "Claude / GPT Pool":
                                claude_windows["7d"]["turns"] += 1
                                claude_windows["7d"]["tokens"] += eff_tok
                                if dt >= cutoff_5h:
                                    claude_windows["5h"]["turns"] += 1
                                    claude_windows["5h"]["tokens"] += eff_tok
                            else:
                                windows["7d"]["turns"] += 1
                                windows["7d"]["tokens"] += eff_tok
                                windows["7d"]["credits"] += turn_cr
                                if dt >= cutoff_24h:
                                    windows["24h"]["turns"] += 1
                                    windows["24h"]["tokens"] += eff_tok
                                    windows["24h"]["credits"] += turn_cr
                                if dt >= cutoff_5h:
                                    windows["5h"]["turns"] += 1
                                    windows["5h"]["tokens"] += eff_tok
                                    windows["5h"]["credits"] += turn_cr
            except Exception:
                continue

            if s_turns == 0:
                continue

            primary_model = s_models.most_common(1)[0][0] if s_models else "Unknown"
            title = prompts[0] if prompts else f"Session {cdir.name[:8]}"
            latest_prompt = prompts[-1] if prompts else ""
            total_in = s_in_tok + s_cache_tok
            cache_hit_pct = round((s_cache_tok / total_in) * 100.0, 1) if total_in > 0 else 0.0
            is_active = (now_utc - (s_last_dt or now_utc)).total_seconds() <= 600
            age_mins = int((now_utc - (s_last_dt or now_utc)).total_seconds() // 60)

            model_coach = recommend_model_for_session(title, prompts[-4:], primary_model, s_credits, s_turns)

            if max_consec_tool[1] >= 6 and had_7d:
                loop_alerts.append({
                    "session_id": cdir.name[:8],
                    "title": title,
                    "tool": max_consec_tool[0],
                    "streak": max_consec_tool[1],
                })

            pending_at_str = ""
            if pending_compact is not None and pending_compact.get("at"):
                pending_at_str = pending_compact["at"].astimezone().strftime("%I:%M %p").lstrip("0")

            if s_swarm_calls:
                for sc in s_swarm_calls:
                    stall = s_max_consec_send_msg >= 4
                    overkill = sc["tool"] == "invoke_subagent" and sc["type_name"] == "research" and sc["model"] in ("inherit", "pro")
                    swarm_runs.append({
                        "session_id": cdir.name[:8],
                        "session_title": title,
                        "tool": sc["tool"],
                        "role": sc["role"],
                        "type_name": sc["type_name"],
                        "model": sc["model"],
                        "at": sc["at"],
                        "in_7d": sc["in_7d"],
                        "handoffs": s_send_msg_count,
                        "stall": stall,
                        "overkill_model": overkill,
                    })

            sessions.append({
                "id": cdir.name[:8],
                "conversation_id": cdir.name,
                "title": title,
                "latest_prompt": latest_prompt,
                "active": is_active,
                "age_mins": age_mins,
                "updated_at": (s_last_dt or now_utc).astimezone().strftime("%Y-%m-%d %H:%M"),
                "last_event_ts": (s_last_dt or datetime.datetime.fromtimestamp(mtime, tz=datetime.timezone.utc)).timestamp(),
                "human_prompts": human_prompts,
                "primary_model": primary_model,
                "tier": map_model_to_tier(primary_model),
                "turns": s_turns,
                "tools": s_tools,
                "input_tokens": s_in_tok,
                "cache_tokens": s_cache_tok,
                "output_tokens": s_out_tok,
                "cache_hit_pct": cache_hit_pct,
                "credits": round(s_credits, 2),
                "last_turn_ctx": last_turn_ctx,
                "last_turn_fresh": last_turn_fresh,
                "last_turn_cache": last_turn_cache,
                "ctx_state": "compacted_pending" if pending_compact is not None else "measured",
                "compacted_at": pending_at_str,
                "compacted_before": int(pending_compact.get("before") or 0) if pending_compact is not None else 0,
                "last_compaction": compactions[-1] if compactions else None,
                "compactions_count": len(compactions),
                "coach": model_coach,
                "had_7d": had_7d,
                "had_prev_7d": had_prev_7d,
                "in_coach_window": bool(s_last_dt and s_last_dt >= cutoff_coach),
                "signals": {
                    "corrections": corrections,
                    "error_sigs": dict(error_sigs),
                    "max_streak": max_consec_tool,
                    "themes": sorted(coach.detect_themes("\n".join(theme_text), "\n".join(cmd_text))),
                    "skills_loaded": sorted(s_skills_loaded),
                    "ctx_peak": ctx_peak,
                    "compacted": compacted,
                    "top_tools": [t for t, _ in s_tool_names.most_common(5)],
                },
            })

    # Order sessions by latest event timestamp (preferring human conversations when tied)
    sessions.sort(key=lambda s: (s["last_event_ts"], 1 if s["human_prompts"] > 0 else 0), reverse=True)

    for k in windows:
        windows[k]["credits"] = round(windows[k]["credits"], 2)

    daily_list = []
    for d in daily_7d.values():
        d["credits"] = round(d["credits"], 2)
        daily_list.append(d)

    model_list = []
    for m in model_breakdown.values():
        m["credits"] = round(m["credits"], 2)
        model_list.append(m)
    model_list.sort(key=lambda x: x["credits"], reverse=True)

    # Context /compact meter from latest session that has human prompts (fallback to sessions[0])
    active_ctx = None
    if sessions:
        human_sessions = [s for s in sessions if s["human_prompts"] > 0]
        top_s = (
            max(human_sessions, key=lambda s: s["last_event_ts"])
            if human_sessions
            else sessions[0]
        )
        ctx_tok = top_s["last_turn_ctx"]
        # Soft practical threshold where /compact pays off strongly (~120K-150K)
        soft_limit = 150_000
        pct = min(100.0, round((ctx_tok / soft_limit) * 100.0, 1)) if soft_limit else 0.0
        state = top_s["ctx_state"]
        if state == "compacted_pending":
            status = "healthy"
            at_lbl = f" at {top_s['compacted_at']}" if top_s["compacted_at"] else ""
            advice = f"Compacted{at_lbl} — new whiteboard size will appear after your next message."
        else:
            status = "critical" if ctx_tok >= 127_500 else ("warn" if ctx_tok >= 105_000 else "healthy")
            advice = (
                "Run /compact now — whiteboard is past 85% and inflating every turn."
                if status == "critical"
                else (
                    "Approaching 70%+ — consider /compact after your current step."
                    if status == "warn"
                    else "Plenty of room on the whiteboard before /compact is needed."
                )
            )
        active_ctx = {
            "session_id": top_s["id"],
            "title": top_s["title"],
            "context_tokens": ctx_tok,
            "fresh_tokens": top_s["last_turn_fresh"],
            "cache_tokens": top_s["last_turn_cache"],
            "soft_limit": soft_limit,
            "pct": pct,
            "status": status,
            "state": state,
            "compacted_at": top_s["compacted_at"],
            "compacted_before": top_s["compacted_before"],
            "last_compaction": top_s["last_compaction"],
            "compactions_count": top_s["compactions_count"],
            "advice": advice,
        }

    total_potential_savings = round(
        sum(s["coach"]["savings_cr"] for s in sessions if s["had_7d"]), 2
    )

    swarm_runs.sort(key=lambda r: r.get("at", ""), reverse=True)
    swarm_by_model: Counter[str] = Counter(r["model"] for r in swarm_runs if r.get("in_7d"))
    swarm_traces = {
        "total_runs_7d": sum(1 for r in swarm_runs if r.get("in_7d")),
        "total_runs_14d": len(swarm_runs),
        "stalls_count": sum(1 for r in swarm_runs if r.get("stall")),
        "overkill_count": sum(1 for r in swarm_runs if r.get("overkill_model")),
        "by_model": dict(swarm_by_model),
        "runs": swarm_runs[:20],
    }

    tool_habits_raw = {
        "counts_7d": tool_counts_7d,
        "counts_prev": tool_counts_prev_7d,
        "failures_7d": tool_failures_7d,
        "tool_err_sigs": tool_err_sigs_7d,
        "tool_tokens_7d": tool_tokens_7d,
        "wasted_events": wasted_events_7d,
        "daily_tools": list(daily_tools_7d.values()),
        "shell_file_writes": shell_file_writes_7d,
        "full_file_reads": full_file_reads_7d,
    }

    return {
        "windows": windows,
        "claude_windows": claude_windows,
        "daily_7d": daily_list,
        "model_breakdown": model_list,
        "sessions": sessions[:25],
        "sessions_7d": [s for s in sessions if s["had_7d"]],
        "sessions_prev_7d": [s for s in sessions if s["had_prev_7d"] and not s["had_7d"]],
        "coach_sessions": [s for s in sessions if s["in_coach_window"]],
        "active_convs_7d": sum(1 for s in sessions if s["had_7d"]),
        "active_ctx": active_ctx,
        "total_potential_savings_7d": total_potential_savings,
        "top_tools": [{"tool": k, "count": v} for k, v in tool_counts_7d.most_common(12)],
        "tool_habits_raw": tool_habits_raw,
        "used_slash_cmds": used_slash_cmds,
        "swarm_traces": swarm_traces,
        "loop_alerts": loop_alerts[:5],
        "skill_usage": skill_usage,
        "mcp_usage": mcp_usage,
    }


def parse_history_rows(raw_rows: list[str]) -> list[dict[str, Any]]:
    parsed: list[dict[str, Any]] = []
    for row in raw_rows:
        parts = [p.strip() for p in row.strip().strip("|").split("|")]
        if len(parts) < 8:
            continue

        def clean(s: str) -> str:
            return re.sub(r"[`*]", "", s).strip()

        m_cr = re.search(r"([0-9]+(?:\.[0-9]+)?)", clean(parts[7]))
        parsed.append({
            "timestamp": clean(parts[0]),
            "task": clean(parts[1]),
            "model": clean(parts[2]),
            "tier": clean(parts[3]),
            "turns": int(re.sub(r"[^0-9]", "", clean(parts[4])) or "0"),
            "tools": int(re.sub(r"[^0-9]", "", clean(parts[5])) or "0"),
            "tokens": int(re.sub(r"[^0-9]", "", clean(parts[6])) or "0"),
            "credits": float(m_cr.group(1)) if m_cr else 0.0,
            "recommended": clean(parts[9]) if len(parts) > 9 else "",
        })
    parsed.reverse()
    return parsed


def parse_skill_md(path: Path) -> tuple[dict[str, str], str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    except Exception:
        return {}, ""
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        lines = text.splitlines()
        end_idx = next((i for i in range(1, min(len(lines), 80)) if lines[i].strip() == "---"), None)
        if end_idx is not None:
            body = "\n".join(lines[end_idx + 1:]).strip()
            cur_k = None
            cur_v: list[str] = []
            for raw in lines[1:end_idx]:
                m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", raw)
                if m and not raw.startswith((" ", "\t")):
                    if cur_k:
                        meta[cur_k] = " ".join(cur_v).strip().strip('"').strip("'")
                    cur_k = m.group(1).lower()
                    v = m.group(2).strip()
                    cur_v = [] if v in ("|", ">", "|-", ">-") else [v]
                elif cur_k and raw.startswith((" ", "\t")):
                    cur_v.append(raw.strip())
            if cur_k:
                meta[cur_k] = " ".join(cur_v).strip().strip('"').strip("'")
    return meta, body


def all_skill_categories() -> list[str]:
    return [cat for cat, _ in CATEGORY_RULES] + ["Other"]


def load_skill_category_overrides() -> dict[str, str]:
    override_path = (
        SKILL_CATEGORIES_PATH
        if SKILL_CATEGORIES_PATH != _ORIG_SKILL_CATEGORIES_PATH
        else (AGY_STATE_DIR / "skill_categories.json")
    )
    if not override_path.exists():
        return {}
    try:
        raw = json.loads(override_path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(raw, dict):
            return {
                str(k).strip().lower(): str(v).strip()
                for k, v in raw.items()
                if str(k).strip() and isinstance(v, str) and str(v).strip()
            }
    except Exception:
        pass
    return {}


def categorize_skill(name: str, desc: str, plugin: str = "", slug: str = "", overrides: dict[str, str] | None = None) -> str:
    if overrides:
        key = (slug or name).lower()
        if key in overrides:
            return overrides[key]
    hay = f"{name} {desc} {plugin}".lower()
    for cat, kws in CATEGORY_RULES:
        if any(kw in hay for kw in kws):
            return cat
    return "Other"


def collect_skills(skill_usage: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    cat_overrides = load_skill_category_overrides()
    sources = [
        ("Personal", 1, GEMINI_DIR / "config" / "skills", "flat", True),
        ("Plugin", 2, PLUGINS_DIR, "plugin", True),
        ("Curated CLI", 3, GEMINI_DIR / "antigravity-cli" / "skills", "flat", True),
        ("Community Pack", 4, GEMINI_DIR / "skills", "flat", True),
        ("Personal", 1, Path(str(GEMINI_DIR / "config" / "skills") + "-disabled"), "flat", False),
        ("Community Pack", 4, Path(str(GEMINI_DIR / "skills") + "-disabled"), "flat", False),
    ]
    by_id: dict[str, dict[str, Any]] = {}

    for src_label, prio, base_dir, mode, is_enabled in sources:
        if not base_dir.exists():
            continue
        files: list[tuple[Path, str]] = []
        if mode == "flat":
            for c in sorted(base_dir.iterdir()):
                if c.is_dir() and (c / "SKILL.md").exists():
                    files.append((c / "SKILL.md", ""))
        else:
            for pdir in sorted(base_dir.iterdir()):
                if not pdir.is_dir():
                    continue
                sub = pdir / "skills"
                if sub.exists():
                    for c in sorted(sub.iterdir()):
                        if c.is_dir() and (c / "SKILL.md").exists():
                            files.append((c / "SKILL.md", pdir.name))
                if (pdir / "SKILL.md").exists():
                    files.append((pdir / "SKILL.md", pdir.name))

        for md_path, plugin_name in files:
            folder = md_path.parent.name
            slug = folder.lower()
            meta, body = parse_skill_md(md_path)
            name = meta.get("name") or folder
            desc = meta.get("description", "").strip()
            if not desc:
                for para in body.split("\n\n"):
                    p = para.strip()
                    if p and not p.startswith("#") and not p.startswith("```"):
                        desc = re.sub(r"\s+", " ", p)[:220]
                        break
            desc = desc or "No description provided in SKILL.md."

            headings = []
            for ln in body.splitlines():
                mh = re.match(r"^#{1,3}\s+(.+)$", ln.strip())
                if mh:
                    h = re.sub(r"[`*_\[\]]", "", mh.group(1)).strip()
                    if h and len(h) <= 70 and h not in headings:
                        headings.append(h)
                if len(headings) >= 8:
                    break

            preview = re.sub(r"\n{3,}", "\n\n", body.strip())
            if len(preview) > 850:
                preview = preview[:850].rsplit(" ", 1)[0] + "..."

            uinfo = skill_usage.get(slug, {"count": 0, "last_used": ""})
            used_cnt = int(uinfo.get("count") or 0)
            rec = {
                "id": folder,
                "name": name,
                "desc": desc,
                "source": src_label,
                "plugin": plugin_name,
                "priority": prio,
                "enabled": is_enabled,
                "toggleable": src_label in ("Personal", "Community Pack"),
                "status": "disabled" if not is_enabled else ("used" if used_cnt > 0 else "unused"),
                "recommended": is_enabled and (src_label in ("Personal", "Plugin", "Curated CLI") or used_cnt > 0),
                "category": categorize_skill(name, desc, plugin_name, slug=slug, overrides=cat_overrides),
                "category_overridden": slug in cat_overrides,
                "hidden_by_budget": False,
                "headings": headings,
                "preview": preview,
                "path": str(md_path).replace("\\", "/"),
                "path_masked": mask_home(str(md_path)),
                "used_count": used_cnt,
                "last_used": uinfo["last_used"],
            }
            if slug not in by_id:
                by_id[slug] = rec

    items = list(by_id.values())
    enabled_items = [x for x in items if x["enabled"]]
    enabled_items.sort(key=lambda x: (0 if x["priority"] <= 3 else 1, x["id"].lower()))
    for idx, item in enumerate(enabled_items):
        item["hidden_by_budget"] = idx >= SKILLS_PROMPT_BUDGET

    items.sort(key=lambda x: (0 if x["enabled"] else 1, -x["used_count"], x["priority"], x["name"].lower()))
    return items


def compute_skills_budget_meta(skills: list[dict[str, Any]]) -> dict[str, Any]:
    cats = all_skill_categories()
    pack_categories: list[dict[str, Any]] = []
    for cat in cats:
        comm = [s for s in skills if s.get("source") == "Community Pack" and s.get("category") == cat]
        if not comm:
            continue
        en_cnt = sum(1 for s in comm if s.get("enabled", True))
        dis_cnt = sum(1 for s in comm if not s.get("enabled", True))
        unused_en_cnt = sum(
            1 for s in comm if s.get("enabled", True) and int(s.get("used_count") or 0) == 0
        )
        pack_categories.append({
            "category": cat,
            "enabled_count": en_cnt,
            "disabled_count": dis_cnt,
            "unused_enabled_count": unused_en_cnt,
            "total_count": len(comm),
        })

    return {
        "total_count": len(skills),
        "enabled_count": sum(1 for s in skills if s.get("enabled", True)),
        "disabled_count": sum(1 for s in skills if not s.get("enabled", True)),
        "budget_limit": SKILLS_PROMPT_BUDGET,
        "hidden_count": sum(1 for s in skills if s.get("enabled", True) and s.get("hidden_by_budget")),
        "unused_community_trim_count": sum(
            1 for s in skills
            if s.get("enabled", True) and s.get("source") == "Community Pack" and int(s.get("used_count") or 0) == 0
        ),
        "categories": cats,
        "category_packs": pack_categories,
    }


def _load_mcp_server_tools(server_name: str) -> list[dict[str, Any]]:
    schemas_root = (
        MCP_SCHEMAS_DIR
        if MCP_SCHEMAS_DIR != _ORIG_MCP_SCHEMAS_DIR
        else (GEMINI_DIR / "antigravity-cli" / "mcp")
    )
    if not schemas_root.is_dir():
        return []
    candidates = [server_name, server_name.replace("-", "_"), server_name.replace("_", "-")]
    srv_dir = next((schemas_root / c for c in candidates if (schemas_root / c).is_dir()), None)
    if not srv_dir:
        return []
    tools: list[dict[str, Any]] = []
    for p in sorted(srv_dir.glob("*.json"))[:60]:
        try:
            raw = json.loads(p.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(raw, dict):
                continue
            tname = str(raw.get("name") or p.stem)
            tdesc = str(raw.get("description") or "").strip()[:180]
            props = (raw.get("parameters") or {}).get("properties") if isinstance(raw.get("parameters"), dict) else {}
            params = sorted(str(k) for k in props.keys())[:8] if isinstance(props, dict) else []
            tools.append({"name": tname, "description": tdesc, "params": params})
        except Exception:
            continue
    return tools


def collect_mcp_and_plugins(
    mcp_usage: dict[str, dict[str, Any]] | None = None,
    skill_usage: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    usage_map = mcp_usage or {}
    sk_usage = skill_usage or {}
    mcp_servers: list[dict[str, Any]] = []
    if MCP_CONFIG_PATH.exists():
        try:
            data = json.loads(MCP_CONFIG_PATH.read_text(encoding="utf-8", errors="replace"))
            for name, cfg in sorted(data.get("mcpServers", {}).items()):
                if not isinstance(cfg, dict):
                    continue
                disabled = bool(cfg.get("disabled", False))
                if "url" in cfg or "serverUrl" in cfg:
                    transport = "HTTP / Remote MCP"
                elif "command" in cfg:
                    transport = f"Local CLI ({Path(str(cfg.get('command', ''))).name})"
                else:
                    transport = "Configured"
                tools = _load_mcp_server_tools(name)
                m_keys = [name.lower(), name.lower().replace("-", "_"), name.lower().replace("_", "-")]
                u_rec = next((usage_map[k] for k in m_keys if k in usage_map), None)
                c7 = int(u_rec.get("calls_7d") or 0) if u_rec else 0
                c30 = int(u_rec.get("calls_30d") or 0) if u_rec else 0
                last_u = str(u_rec.get("last_used") or "") if u_rec else ""
                sample_tool = tools[0]["name"] if tools else ""
                starter = (
                    f"Use the {name} MCP server (`{sample_tool}`) to inspect my current workspace."
                    if sample_tool
                    else f"Use the {name} MCP server tools to help with my current task."
                )
                mcp_servers.append({
                    "name": name,
                    "enabled": not disabled,
                    "transport": transport,
                    "tools_count": len(tools),
                    "tools": tools,
                    "calls_7d": c7,
                    "calls_30d": c30,
                    "last_used": last_u,
                    "starter_prompt": starter,
                })
        except Exception:
            pass

    plugins_state: dict[str, Any] = {}
    plugins_cfg_path = (
        PLUGINS_CONFIG_PATH
        if PLUGINS_CONFIG_PATH != _ORIG_PLUGINS_CONFIG_PATH
        else (PLUGINS_DIR.parent / "config.json")
    )
    if plugins_cfg_path.is_file():
        try:
            cfg_doc = json.loads(plugins_cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(cfg_doc, dict) and isinstance(cfg_doc.get("plugins"), dict):
                plugins_state = cfg_doc["plugins"]
        except Exception:
            plugins_state = {}

    plugins: list[dict[str, Any]] = []
    if PLUGINS_DIR.exists():
        for pdir in sorted(PLUGINS_DIR.iterdir()):
            if not pdir.is_dir():
                continue
            slugs: list[str] = []
            sub = pdir / "skills"
            if sub.exists():
                for c in sorted(sub.iterdir()):
                    if c.is_dir() and (c / "SKILL.md").exists():
                        slugs.append(c.name)
            if (pdir / "SKILL.md").exists():
                slugs.append(pdir.name)
            used_30 = 0
            last_u = ""
            for sl in slugs:
                sr = sk_usage.get(sl.lower())
                if sr:
                    used_30 += int(sr.get("count") or 0)
                    lu = str(sr.get("last_used") or "")
                    if lu > last_u:
                        last_u = lu
            first_sl = slugs[0] if slugs else pdir.name
            starter = (
                f"Use the {first_sl} skill from the {pdir.name} plugin to help me with "
                if slugs
                else f"Review the {pdir.name} plugin rules and help me with "
            )
            p_cfg = plugins_state.get(pdir.name)
            p_enabled = bool(p_cfg.get("enabled", True)) if isinstance(p_cfg, dict) else True
            plugins.append({
                "name": pdir.name,
                "enabled": p_enabled,
                "skills": len(slugs),
                "skill_slugs": slugs[:12],
                "has_rules": (pdir / "rules").exists(),
                "used_count_30d": used_30,
                "last_used": last_u,
                "starter_prompt": starter,
            })
    return {"mcp_servers": mcp_servers, "plugins": plugins}


def load_repos_config() -> dict[str, Any]:
    cfg_path = (
        REPOS_CONFIG_PATH
        if REPOS_CONFIG_PATH != _ORIG_REPOS_CONFIG_PATH
        else (AGY_STATE_DIR / "repos_config.json")
    )
    extra_roots: list[Path] = []
    masked: list[str] = []
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            items = raw.get("extra_roots") if isinstance(raw, dict) else []
            if isinstance(items, list):
                for entry in items[:20]:
                    if not isinstance(entry, str) or not entry.strip():
                        continue
                    s = entry.strip()
                    p = Path(str(HOME) + s[1:]) if s.startswith("~/") or s.startswith("~\\") else Path(s).expanduser()
                    if p.exists() and p.is_dir():
                        extra_roots.append(p)
                        masked.append(mask_home(str(p)))
        except Exception:
            pass
    return {"extra_roots": extra_roots, "extra_roots_masked": masked}


def evaluate_commit_quality(subject: str, body: str = "") -> dict[str, Any]:
    subj = (subject or "").strip()
    has_conv = bool(CONVENTIONAL_COMMIT_RE.match(subj))
    body_lines = [ln for ln in (body or "").splitlines() if ln.strip()]
    has_body = len(body_lines) >= 2
    if has_conv and has_body:
        return {"tier": "good", "label": "Conventional + Body", "conventional": True, "has_body": True}
    if has_conv:
        return {"tier": "partial", "label": "Subject only", "conventional": True, "has_body": False}
    return {"tier": "terse", "label": "Non-conventional", "conventional": False, "has_body": has_body}


def _extract_remote_account(remote_url: str) -> tuple[str, str]:
    url = (remote_url or "").strip()
    if not url:
        return "Local-only", ""
    m = GITHUB_REMOTE_RE.search(url)
    if m:
        owner = m.group(1).strip()
        repo = m.group(2).strip()
        return owner or "Local-only", f"{owner}/{repo}" if owner and repo else ""
    return "Other remote", ""


def check_git_repo(repo_dir: Path) -> dict[str, Any] | None:
    if not (repo_dir / ".git").exists():
        return None
    try:
        res = subprocess.run(
            ["git", "-C", str(repo_dir), "status", "--porcelain", "--branch"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
        )
        if res.returncode != 0:
            return None
        lines = res.stdout.splitlines()
        branch = "unknown"
        ahead = 0
        behind = 0
        if lines and lines[0].startswith("##"):
            bline = lines[0][2:].strip()
            branch = bline.split("...")[0].strip()
            m_ah = re.search(r"ahead (\d+)", bline)
            m_bh = re.search(r"behind (\d+)", bline)
            if m_ah:
                ahead = int(m_ah.group(1))
            if m_bh:
                behind = int(m_bh.group(1))
        changed_files: list[dict[str, str]] = []
        for ln in lines[1:]:
            if not ln.strip():
                continue
            st_code = ln[:2].strip() or "M"
            fpath = ln[3:].strip().strip('"')
            if " -> " in fpath:
                fpath = fpath.split(" -> ", 1)[1].strip().strip('"')
            if len(changed_files) < 40:
                changed_files.append({"status": st_code, "path": fpath})
        dirty = sum(1 for ln in lines[1:] if ln.strip())

        # Remote origin & account
        rem_url = ""
        try:
            r_rem = subprocess.run(
                ["git", "-C", str(repo_dir), "config", "--get", "remote.origin.url"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1.5,
            )
            if r_rem.returncode == 0:
                rem_url = (r_rem.stdout or "").strip()
        except Exception:
            pass
        account, remote_slug = _extract_remote_account(rem_url)
        has_remote = bool(rem_url)

        # Effective author identity (honoring includeIf + useConfigOnly)
        author_name = ""
        author_email = ""
        try:
            r_id = subprocess.run(
                ["git", "-C", str(repo_dir), "config", "--get-regexp", r"^user\.(name|email)$"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1.5,
            )
            if r_id.returncode == 0:
                for cfg_ln in (r_id.stdout or "").splitlines():
                    if cfg_ln.startswith("user.name "):
                        author_name = cfg_ln[len("user.name "):].strip()
                    elif cfg_ln.startswith("user.email "):
                        author_email = cfg_ln[len("user.email "):].strip()
        except Exception:
            pass
        identity_ok = bool(author_name and author_email)

        # Recent commits (last 4) + conventional quality check
        recent_commits: list[dict[str, Any]] = []
        try:
            r_log = subprocess.run(
                ["git", "-C", str(repo_dir), "log", "-n", "4", "--format=%H%x1f%h%x1f%an%x1f%aI%x1f%s%x1f%b%x1e"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=2.0,
            )
            if r_log.returncode == 0 and r_log.stdout:
                for rec_raw in r_log.stdout.split("\x1e"):
                    rec_clean = rec_raw.strip("\r\n")
                    if not rec_clean:
                        continue
                    parts = rec_clean.split("\x1f")
                    if len(parts) < 5:
                        continue
                    c_sha = parts[0].strip()
                    c_short = parts[1].strip()
                    c_author = parts[2].strip()
                    c_iso = parts[3].strip()
                    c_subj = parts[4].strip()
                    c_body = parts[5].strip() if len(parts) > 5 else ""
                    dt_c = parse_iso_ts(c_iso)
                    c_disp = dt_c.astimezone().strftime("%Y-%m-%d %H:%M") if dt_c else c_iso[:16].replace("T", " ")
                    recent_commits.append({
                        "repo": repo_dir.name,
                        "account": account,
                        "sha": c_sha,
                        "short_sha": c_short,
                        "author": c_author,
                        "date_iso": c_iso,
                        "date_display": c_disp,
                        "subject": c_subj,
                        "quality": evaluate_commit_quality(c_subj, c_body),
                    })
        except Exception:
            pass

        last_commit = recent_commits[0] if recent_commits else None
        warnings: list[str] = []
        if not has_remote:
            warnings.append("No origin remote configured")
        if not identity_ok:
            warnings.append("Missing git author identity (user.name/email)")
        if dirty > 0:
            warnings.append(f"{dirty} uncommitted change{'s' if dirty != 1 else ''}")
        if ahead > 0:
            warnings.append(f"{ahead} unpushed commit{'s' if ahead != 1 else ''}")
        if behind > 0:
            warnings.append(f"{behind} commit{'s' if behind != 1 else ''} behind remote")
        if last_commit and last_commit["quality"]["tier"] == "terse":
            warnings.append("Last commit wasn't conventional")

        return {
            "name": repo_dir.name,
            "path": str(repo_dir).replace("\\", "/"),
            "path_masked": mask_home(str(repo_dir)),
            "branch": branch,
            "dirty": dirty,
            "ahead": ahead,
            "behind": behind,
            "clean": dirty == 0 and ahead == 0,
            "account": account,
            "remote_slug": remote_slug,
            "has_remote": has_remote,
            "author_name": author_name,
            "author_email": author_email,
            "identity_ok": identity_ok,
            "changed_files": changed_files,
            "last_commit": last_commit,
            "recent_commits": recent_commits,
            "warnings": warnings,
        }
    except Exception:
        return None


def collect_git_health() -> list[dict[str, Any]]:
    repos_cfg = load_repos_config()
    candidates: list[Path] = []
    for root in [KNOWLEDGE_DIR, HOME / "agy-workspace"]:
        if root.exists() and (root / ".git").exists():
            candidates.append(root)

    scan_parents = [HOME / "source" / "repos", HOME / "repos", HOME / "projects", HOME / "dev"]
    for extra in repos_cfg["extra_roots"]:
        if (extra / ".git").exists():
            candidates.append(extra)
        elif extra not in scan_parents:
            scan_parents.append(extra)

    for parent in scan_parents:
        if parent.exists() and parent.is_dir():
            for child in sorted(parent.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if child.is_dir() and (child / ".git").exists():
                    candidates.append(child)
                if len(candidates) >= 36:
                    break

    seen: set[str] = set()
    results: list[dict[str, Any]] = []
    for c in candidates:
        key = str(c.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        info = check_git_repo(c)
        if info:
            results.append(info)

    # Sort dirty / unpushed repos first so action items float to top
    results.sort(key=lambda r: (0 if r["dirty"] > 0 else (1 if r["ahead"] > 0 else 2), r["name"].lower()))
    return results


def build_repos_meta(git_repos: list[dict[str, Any]]) -> dict[str, Any]:
    repos_cfg = load_repos_config()
    acc_counts: dict[str, dict[str, int]] = {}
    feed: list[dict[str, Any]] = []
    for r in git_repos or []:
        acc = str(r.get("account") or "Local-only")
        slot = acc_counts.setdefault(acc, {"count": 0, "dirty_count": 0})
        slot["count"] += 1
        if r.get("dirty", 0) > 0:
            slot["dirty_count"] += 1
        for c in r.get("recent_commits") or []:
            feed.append(c)

    accounts = [
        {"account": acc, "count": info["count"], "dirty_count": info["dirty_count"]}
        for acc, info in sorted(acc_counts.items(), key=lambda x: (-x[1]["count"], x[0].lower()))
    ]
    feed.sort(key=lambda c: str(c.get("date_iso") or ""), reverse=True)
    return {
        "accounts": accounts,
        "recent_commits_feed": feed[:25],
        "extra_roots_masked": repos_cfg["extra_roots_masked"],
        "default_roots": ["~/knowledge", "~/agy-workspace", "~/source/repos", "~/repos", "~/projects", "~/dev"],
        "gh_installed": bool(shutil.which("gh")),
    }


def load_tips_state() -> dict[str, Any]:
    path = (
        TIPS_STATE_PATH
        if TIPS_STATE_PATH != _ORIG_TIPS_STATE_PATH
        else (AGY_STATE_DIR / "tips_state.json")
    )
    if not path.exists():
        return {"completed": [], "muted": [], "skipped_by_date": {}, "muted_all": False}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(data, dict):
            return {
                "completed": list(data.get("completed") or []),
                "muted": list(data.get("muted") or []),
                "skipped_by_date": dict(data.get("skipped_by_date") or {}),
                "muted_all": bool(data.get("muted_all", False)),
            }
    except Exception:
        pass
    return {"completed": [], "muted": [], "skipped_by_date": {}, "muted_all": False}


def load_live_quota_sync() -> dict[str, Any] | None:
    """Read cached `agy usage --json` snapshot from disk (never runs a subprocess)."""
    sync_path = (
        LIVE_QUOTA_SYNC_PATH
        if LIVE_QUOTA_SYNC_PATH != _ORIG_LIVE_QUOTA_SYNC_PATH
        else (AGY_STATE_DIR / "live_quota_sync.json")
    )
    if not sync_path.is_file():
        return None
    try:
        doc = json.loads(sync_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("pools"), dict) else None


def build_dashboard_payload() -> dict[str, Any]:
    cfg = load_quota_config()
    active_model = detect_active_model()
    telem = collect_transcript_telemetry()
    skills = collect_skills(telem["skill_usage"])
    mcp_plugins = collect_mcp_and_plugins(telem.get("mcp_usage"), telem.get("skill_usage"))
    git_repos = collect_git_health()
    repos_meta = build_repos_meta(git_repos)
    history = parse_history_rows(cfg.get("history", []))
    tips_state = load_tips_state()

    # ---- Smart Rules & Skills Coach (local heuristics, GEMINI.md read-only) ----
    gemini_md_text = ""
    try:
        if GEMINI_MD_PATH.exists():
            gemini_md_text = GEMINI_MD_PATH.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        gemini_md_text = ""
    playbook = coach.build_coach_playbook(
        telem["coach_sessions"],
        skills,
        gemini_md_text,
        mcp_servers=mcp_plugins["mcp_servers"],
    )
    tool_habits = coach.build_tool_habits(telem.get("tool_habits_raw") or {})
    habits_score = coach.compute_habits_score(
        telem.get("sessions_7d") or [],
        telem.get("sessions_prev_7d") or [],
        skills,
        playbook,
        tool_habits=tool_habits,
    )
    today_iso = datetime.datetime.now().astimezone().date().isoformat()
    tip_of_the_day = coach.build_tip_of_the_day(
        telem.get("used_slash_cmds") or set(),
        skills,
        tips_state=tips_state,
        today_iso=today_iso,
    )
    for s in telem["sessions"]:
        coach.enrich_session_story(s, skills, playbook)
    skills_budget_meta = compute_skills_budget_meta(skills)
    recommended_skills = coach.build_recommended_skills(
        skills,
        telem["coach_sessions"],
        git_repos,
        playbook,
        limit=6,
    )
    for s in telem["sessions"]:
        s.pop("signals", None)  # raw signals stay server-side
    del gemini_md_text

    limits = {
        "5h": float(cfg.get("rolling_5h_credit_limit", 22.03)),
        "24h": float(cfg.get("daily_24h_credit_limit", 88.12)),
        "7d": float(cfg.get("weekly_7d_credit_limit", 634.4)),
    }
    warn_pct = float(cfg.get("warn_threshold_pct", 70.0))
    crit_pct = float(cfg.get("critical_threshold_pct", 85.0))

    window_cards = []
    for key, label, sub in [
        ("5h", "Rolling 5-Hour Window", "Burst Quota"),
        ("24h", "Rolling 24-Hour Window", "Daily Quota"),
        ("7d", "Rolling 7-Day Window", "Weekly Quota"),
    ]:
        used = float(telem["windows"][key]["credits"])
        lim = limits[key]
        pct = round((used / lim) * 100.0, 1) if lim > 0 else 0.0
        status = "critical" if pct >= crit_pct else ("warn" if pct >= warn_pct else "healthy")
        window_cards.append({
            "key": key,
            "label": label,
            "sub": sub,
            "used": round(used, 2),
            "limit": round(lim, 2),
            "remaining": round(max(0.0, lim - used), 2),
            "pct": pct,
            "turns": telem["windows"][key]["turns"],
            "tokens": telem["windows"][key]["tokens"],
            "status": status,
        })

    claude_pool_cfg = cfg.get("claude_pool") or {}
    claude_raw = telem.get("claude_windows") or {"5h": {"turns": 0, "tokens": 0}, "7d": {"turns": 0, "tokens": 0}}
    claude_window_cards = []
    for key, label, sub, cfg_key in [
        ("5h", "Claude 5-Hour Window", "Burst Pool (Est. Tokens)", "rolling_5h_token_limit"),
        ("7d", "Claude 7-Day Window", "Weekly Pool (Est. Tokens)", "weekly_7d_token_limit"),
    ]:
        used_tok = int(claude_raw.get(key, {}).get("tokens", 0) or 0)
        lim_tok = claude_pool_cfg.get(cfg_key)
        if lim_tok is not None and float(lim_tok) > 0:
            lim_int = int(round(float(lim_tok)))
            pct = round((used_tok / lim_int) * 100.0, 1)
            rem_tok: int | None = max(0, lim_int - used_tok)
            status = "critical" if pct >= crit_pct else ("warn" if pct >= warn_pct else "healthy")
        else:
            lim_int = None
            pct = None
            rem_tok = None
            status = "uncalibrated"
        claude_window_cards.append({
            "key": key,
            "label": label,
            "sub": sub,
            "used_tokens": used_tok,
            "limit_tokens": lim_int,
            "remaining_tokens": rem_tok,
            "pct": pct,
            "turns": int(claude_raw.get(key, {}).get("turns", 0) or 0),
            "status": status,
        })

    calibrations = cfg.get("calibrations") or []
    quota_meta = {
        "gemini_preset": str((cfg.get("gemini_pool") or {}).get("preset", "calibrated-default")),
        "claude_preset": str(claude_pool_cfg.get("preset", "custom")),
        "calibrations_count": len(calibrations),
        "last_calibration": calibrations[-1] if calibrations else None,
        "live_sync": None,
    }
    agy_cli.overlay_live_quota(
        window_cards,
        claude_window_cards,
        quota_meta,
        load_live_quota_sync(),
        warn_pct=warn_pct,
        crit_pct=crit_pct,
    )

    return {
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "active_model": active_model,
        "active_tier": map_model_to_tier(active_model),
        "warn_pct": warn_pct,
        "windows": window_cards,
        "claude_windows": claude_window_cards,
        "quota_meta": quota_meta,
        "daily_7d": telem["daily_7d"],
        "model_breakdown": telem["model_breakdown"],
        "sessions": telem["sessions"],
        "active_convs_7d": telem["active_convs_7d"],
        "active_ctx": telem["active_ctx"],
        "total_potential_savings_7d": telem["total_potential_savings_7d"],
        "top_tools": telem["top_tools"],
        "tool_habits": tool_habits,
        "habits_score": habits_score,
        "tip_of_the_day": tip_of_the_day,
        "swarm_traces": telem["swarm_traces"],
        "loop_alerts": telem["loop_alerts"],
        "coach_playbook": playbook,
        "coach_stats": coach.coach_stats(playbook),
        "coach_lookback_days": COACH_LOOKBACK_DAYS,
        "coach_sessions_scanned": len(telem["coach_sessions"]),
        "history": history,
        "skills": skills,
        "skills_used_count": sum(1 for s in skills if s["used_count"] > 0),
        "skills_budget_meta": skills_budget_meta,
        "recommended_skills": recommended_skills,
        "slash_commands": SLASH_COMMANDS,
        "mcp_servers": mcp_plugins["mcp_servers"],
        "plugins": mcp_plugins["plugins"],
        "git_repos": git_repos,
        "repos_meta": repos_meta,
        "dirty_repos_count": sum(1 for r in git_repos if not r["clean"]),
    }
