#!/usr/bin/env python3
"""
AGY Dashboard v3.3 — Opt-In Gemini Notebook (nlm) Audio Briefing Pipeline.
Zero external dependencies (Python 3 stdlib only).
Never invokes interactive `nlm login`; only checks `nlm login --check` and
runs notebook/source/audio commands when the user explicitly clicks Generate.
"""

from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

import actions
import collectors

ALLOWED_FORMATS = {"brief", "deep_dive", "critique"}
ALLOWED_LENGTHS = {"short", "default"}
AUDIO_FILE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}\.(m4a|mp3|wav)$")
AUDIO_MIME_TYPES = {
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
}
NOTEBOOK_TITLE = "AGY Skills Briefing"


def resolve_nlm_binary() -> Path | None:
    """Locate the `nlm` CLI binary across PATH, active Python Scripts, or ~/.local/bin."""
    which_hit = shutil.which("nlm")
    if which_hit:
        p = Path(which_hit)
        if p.is_file():
            return p

    py_dir = Path(sys.executable).resolve().parent
    exe_names = ("Scripts/nlm.exe", "nlm.exe") if os.name == "nt" else ("nlm", "bin/nlm")
    for rel in exe_names:
        cand = py_dir / rel
        if cand.is_file():
            return cand

    if os.name == "nt":
        local_py = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Python"
        if local_py.is_dir():
            for cand in sorted(local_py.glob("pythoncore-*/Scripts/nlm.exe"), reverse=True):
                if cand.is_file():
                    return cand

    posix_cand = Path.home() / ".local" / "bin" / ("nlm.exe" if os.name == "nt" else "nlm")
    if posix_cand.is_file():
        return posix_cand
    return None


def _sanitize_error_text(msg: str) -> str:
    return collectors.mask_home(str(msg or "")).strip()[:280]


def check_nlm_auth(
    nlm_path: Path | None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[bool, str]:
    """Run read-only `nlm login --check` without ever launching an interactive login."""
    if not nlm_path or not Path(nlm_path).is_file():
        return False, "nlm CLI binary not found on PATH or Python Scripts."
    try:
        res = runner(
            [str(nlm_path), "login", "--check"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=6.0,
        )
        out = f"{res.stdout or ''} {res.stderr or ''}".strip()
        if res.returncode == 0:
            return True, "Authenticated"
        return False, _sanitize_error_text(out or "Run nlm login to authenticate Gemini Notebook.")
    except Exception as exc:
        return False, _sanitize_error_text(str(exc))


def build_login_bat_content() -> str:
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        "for /f \"delims=\" %%I in ('where nlm 2^>nul') do (\r\n"
        "  \"%%I\" login\r\n"
        "  goto :done\r\n"
        ")\r\n"
        "for /d %%D in (\"%LOCALAPPDATA%\\Python\\pythoncore-*\") do (\r\n"
        "  if exist \"%%D\\Scripts\\nlm.exe\" (\r\n"
        "    \"%%D\\Scripts\\nlm.exe\" login\r\n"
        "    goto :done\r\n"
        "  )\r\n"
        ")\r\n"
        "echo Could not find nlm.exe automatically. Install notebooklm-mcp-cli and run: nlm login\r\n"
        ":done\r\n"
        "pause\r\n"
    )


def generate_underused_skills_markdown(
    recommended_skills: list[dict[str, Any]],
    budget_meta: dict[str, Any],
    skills: list[dict[str, Any]],
) -> str:
    """Create a plain-English, Stream-Safe Markdown briefing spotlighting top unused skills."""
    top_picks = list(recommended_skills or [])[:8]
    if len(top_picks) < 5:
        seen_ids = {str(x.get("id", "")).lower() for x in top_picks}
        for s in skills or []:
            if not s.get("enabled", True) or int(s.get("used_count") or 0) > 0:
                continue
            sid = str(s.get("id", ""))
            if not sid or sid.lower() in seen_ids:
                continue
            top_picks.append({
                "id": sid,
                "name": s.get("name") or sid,
                "desc": s.get("desc") or "",
                "source": s.get("source") or "",
                "plugin": s.get("plugin") or "",
                "category": s.get("category") or "Other",
                "why_it_fits": f"Unused {s.get('source', 'installed')} skill in your library.",
                "starter_prompt": f"Use the {sid} skill to help me with ",
            })
            seen_ids.add(sid.lower())
            if len(top_picks) >= 8:
                break

    enabled_cnt = int((budget_meta or {}).get("enabled_count") or 0)
    budget_lim = int((budget_meta or {}).get("budget_limit") or 250)
    hidden_cnt = int((budget_meta or {}).get("hidden_count") or 0)
    trim_cnt = int((budget_meta or {}).get("unused_community_trim_count") or 0)
    today_str = datetime.datetime.now().strftime("%Y-%m-%d")

    lines = [
        f"# AGY Underused Skills Tactical Briefing ({today_str})",
        "",
        "## Why This Briefing Exists",
        f"- **Active Skills:** {enabled_cnt} active ({hidden_cnt} currently hidden beyond the ~{budget_lim}-skill prompt budget).",
        f"- **Cleanup Opportunity:** {trim_cnt} unused Community Pack skills can be parked in `~/.gemini/skills-disabled/` without touching Personal, Plugin, or Used tools.",
        "",
        "## Top Unused Skills Matching Your Work",
        "",
    ]

    if not top_picks:
        lines.append("All active skills matching your recent sessions have already been used.")
    else:
        for idx, pick in enumerate(top_picks, 1):
            sid = str(pick.get("id") or "")
            src = str(pick.get("source") or "")
            plug = f" ({pick['plugin']})" if pick.get("plugin") else ""
            cat = str(pick.get("category") or "Other")
            why = _sanitize_error_text(str(pick.get("why_it_fits") or ""))
            desc = _sanitize_error_text(str(pick.get("desc") or ""))
            prompt = str(pick.get("starter_prompt") or f"Use the {sid} skill to help me with ")
            lines.extend([
                f"### {idx}. `/{sid}` — {src}{plug} [{cat}]",
                f"- **What it does:** {desc}",
                f"- **Why it fits now:** {why}",
                f"- **Exact prompt to try:** `{prompt}<your current task>`",
                "",
            ])

    return "\n".join(lines).strip() + "\n"


def _extract_json_payload(raw_text: str) -> Any:
    text = (raw_text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except Exception:
                continue
    return None


def _find_notebook_id(data: Any, target_title: str) -> str:
    items = data if isinstance(data, list) else (data.get("notebooks") if isinstance(data, dict) else None)
    if not isinstance(items, list):
        return ""
    for item in items:
        if isinstance(item, dict) and str(item.get("title") or "").strip().lower() == target_title.lower():
            nb_id = str(item.get("id") or item.get("notebook_id") or "").strip()
            if nb_id:
                return nb_id
    return ""


def _extract_id(data: Any, *keys: str) -> str:
    if isinstance(data, dict):
        for k in (*keys, "id", "notebook_id", "artifact_id"):
            val = data.get(k)
            if isinstance(val, str) and val.strip():
                return val.strip()
        for sub_k in ("notebook", "artifact", "data", "result"):
            if isinstance(data.get(sub_k), dict):
                found = _extract_id(data[sub_k], *keys)
                if found:
                    return found
    return ""


def _studio_audio_ready(data: Any, artifact_id: str = "") -> tuple[str, str]:
    """Return (state: 'completed'|'failed'|'running', artifact_id)."""
    items = data if isinstance(data, list) else (
        data.get("artifacts") or data.get("items") or ([data] if isinstance(data, dict) else [])
    )
    if not isinstance(items, list):
        return "running", artifact_id
    matched: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("artifact_id") or item.get("id") or "")
        if artifact_id and aid == artifact_id:
            matched.insert(0, item)
        elif str(item.get("type") or item.get("kind") or "audio").lower() in ("audio", "audio_overview", ""):
            matched.append(item)
    for item in matched:
        st = str(item.get("status") or item.get("state") or "").strip().lower()
        aid = str(item.get("artifact_id") or item.get("id") or artifact_id or "")
        if st in ("completed", "complete", "ready", "done", "succeeded"):
            return "completed", aid
        if st in ("failed", "error"):
            return "failed", aid
    return "running", artifact_id


class AudioBriefingManager:
    """Thread-safe async Gemini Notebook (`nlm`) audio briefing orchestrator & file server."""

    def __init__(
        self,
        state_dir: Path,
        payload_provider: Callable[[], dict[str, Any]],
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        binary_resolver: Callable[[], Path | None] = resolve_nlm_binary,
        poll_interval_sec: float = 4.0,
        max_poll_attempts: int = 45,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.audio_dir = self.state_dir / "audio"
        self.notebook_state_path = self.audio_dir / "notebook_state.json"
        self.payload_provider = payload_provider
        self.runner = runner
        self.binary_resolver = binary_resolver
        self.poll_interval_sec = float(poll_interval_sec)
        self.max_poll_attempts = int(max_poll_attempts)
        self._lock = threading.Lock()
        self._auth_cache: tuple[bool, bool, str] | None = None
        self._job: dict[str, Any] = {
            "state": "idle",
            "step": 0,
            "total_steps": 4,
            "message": "Ready to generate an Underused Skills audio briefing.",
            "format": "brief",
            "length": "short",
            "filename": "",
            "notebook_url": "",
            "error": "",
            "started_at": "",
            "finished_at": "",
        }
        self._worker: threading.Thread | None = None

    def _load_notebook_state(self) -> dict[str, str]:
        if not self.notebook_state_path.is_file():
            return {}
        try:
            raw = json.loads(self.notebook_state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}
        except Exception:
            pass
        return {}

    def _save_notebook_state(self, notebook_id: str) -> None:
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".nb_state.", suffix=".tmp", dir=str(self.audio_dir))
        try:
            data = json.dumps({"notebook_id": notebook_id, "title": NOTEBOOK_TITLE}, indent=2) + "\n"
            with os.fdopen(fd, "wb") as fh:
                fh.write(data.encode("utf-8"))
            os.replace(tmp, self.notebook_state_path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass

    def _list_briefings(self) -> list[dict[str, Any]]:
        if not self.audio_dir.is_dir():
            return []
        files: list[tuple[float, Path]] = []
        for p in self.audio_dir.iterdir():
            if p.is_file() and AUDIO_FILE_RE.match(p.name):
                try:
                    files.append((p.stat().st_mtime, p))
                except OSError:
                    continue
        files.sort(key=lambda x: x[0], reverse=True)
        out: list[dict[str, Any]] = []
        for mtime, p in files[:12]:
            fmt = "brief"
            for cand_fmt in ("deep_dive", "critique", "brief"):
                if f"-{cand_fmt}" in p.name:
                    fmt = cand_fmt
                    break
            out.append({
                "filename": p.name,
                "url": f"/api/audio/file/{p.name}",
                "format": fmt,
                "size_bytes": p.stat().st_size,
                "created_at": datetime.datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M"),
            })
        return out

    def _detect_nlm(self, force_check: bool = False) -> tuple[bool, bool, Path | None, str]:
        nlm_path = self.binary_resolver()
        if not nlm_path or not Path(nlm_path).is_file():
            self._auth_cache = (False, False, "nlm CLI binary not found.")
            return False, False, None, "nlm CLI binary not found."
        if self._auth_cache is not None and not force_check and self._auth_cache[0]:
            return self._auth_cache[0], self._auth_cache[1], nlm_path, self._auth_cache[2]
        authed, msg = check_nlm_auth(nlm_path, runner=self.runner)
        self._auth_cache = (True, authed, msg)
        return True, authed, nlm_path, msg

    def status(self, force_auth_check: bool = False) -> dict[str, Any]:
        nlm_found, nlm_authed, _nlm_path, auth_msg = self._detect_nlm(force_check=force_auth_check)
        payload = self.payload_provider() or {}
        md_report = generate_underused_skills_markdown(
            payload.get("recommended_skills") or [],
            payload.get("skills_budget_meta") or {},
            payload.get("skills") or [],
        )
        nb_state = self._load_notebook_state()
        nb_id = nb_state.get("notebook_id", "")
        with self._lock:
            job_copy = dict(self._job)
            if not job_copy.get("notebook_url") and nb_id:
                job_copy["notebook_url"] = f"https://notebooklm.google.com/notebook/{nb_id}"
        return {
            "nlm_found": nlm_found,
            "nlm_authenticated": nlm_authed,
            "auth_message": auth_msg,
            "notebook_url": job_copy.get("notebook_url") or (f"https://notebooklm.google.com/notebook/{nb_id}" if nb_id else "https://notebooklm.google.com/"),
            "job": job_copy,
            "briefings": self._list_briefings(),
            "login_bat_content": build_login_bat_content(),
            "markdown_report": md_report,
        }

    def read_audio_file(self, filename: str) -> tuple[str, bytes] | None:
        if not isinstance(filename, str) or "/" in filename or "\\" in filename or ".." in filename:
            return None
        if not AUDIO_FILE_RE.match(filename):
            return None
        audio_root = self.audio_dir.resolve()
        try:
            target = (audio_root / filename).resolve()
        except Exception:
            return None
        if audio_root not in target.parents or not target.is_file():
            return None
        mime = AUDIO_MIME_TYPES.get(target.suffix.lower())
        if not mime:
            return None
        return mime, target.read_bytes()

    def _run_nlm(self, nlm_path: Path, args: list[str], timeout: float = 120.0) -> str:
        res = self.runner(
            [str(nlm_path), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout or f"nlm exited with code {res.returncode}").strip()
            raise RuntimeError(_sanitize_error_text(err))
        return res.stdout or ""

    def _set_job(self, **updates: Any) -> None:
        with self._lock:
            self._job.update(updates)

    def _execute_pipeline(self, nlm_path: Path, fmt: str, length: str, md_report: str) -> None:
        try:
            # Step 1: Summarized report already built
            self._set_job(step=1, message="1/4 · Summarizing your top unused skills...")

            # Step 2: Reuse or create 'AGY Skills Briefing' notebook + upload source
            self._set_job(step=2, message=f"2/4 · Syncing '{NOTEBOOK_TITLE}' notebook...")
            nb_id = self._load_notebook_state().get("notebook_id", "")
            if not nb_id:
                list_out = self._run_nlm(nlm_path, ["notebook", "list", "--json"], timeout=30.0)
                nb_id = _find_notebook_id(_extract_json_payload(list_out), NOTEBOOK_TITLE)
            if not nb_id:
                create_out = self._run_nlm(nlm_path, ["notebook", "create", NOTEBOOK_TITLE, "--json"], timeout=30.0)
                nb_id = _extract_id(_extract_json_payload(create_out), "notebook_id", "id")
            if not nb_id:
                raise RuntimeError("Could not determine NotebookLM notebook ID.")
            self._save_notebook_state(nb_id)
            nb_url = f"https://notebooklm.google.com/notebook/{nb_id}"
            self._set_job(notebook_url=nb_url)

            src_title = f"Underused Skills ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M')})"
            self._run_nlm(
                nlm_path,
                ["source", "add", nb_id, "--text", md_report, "--title", src_title, "--wait", "--json"],
                timeout=120.0,
            )

            # Step 3: Trigger audio generation and wait until studio artifact completes
            self._set_job(step=3, message=f"3/4 · Generating Gemini Notebook {fmt.replace('_', ' ')} audio...")
            audio_out = self._run_nlm(
                nlm_path,
                ["audio", "create", nb_id, "--format", fmt, "--length", length, "--confirm", "--json"],
                timeout=120.0,
            )
            artifact_id = _extract_id(_extract_json_payload(audio_out), "artifact_id", "id")
            for _ in range(max(1, self.max_poll_attempts)):
                st_out = self._run_nlm(nlm_path, ["studio", "status", nb_id, "--json"], timeout=30.0)
                st_state, found_id = _studio_audio_ready(_extract_json_payload(st_out), artifact_id)
                if found_id and not artifact_id:
                    artifact_id = found_id
                if st_state == "completed":
                    break
                if st_state == "failed":
                    raise RuntimeError("Gemini Notebook audio generation reported failure.")
                if self.poll_interval_sec > 0:
                    time.sleep(self.poll_interval_sec)
            else:
                raise RuntimeError("Audio generation is still processing in Gemini Notebook; open notebook link or retry status.")

            # Step 4: Download .m4a into ~/.agy-dashboard/audio/
            self._set_job(step=4, message="4/4 · Caching audio for inline playback...")
            self.audio_dir.mkdir(parents=True, exist_ok=True)
            ts_slug = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            dest_name = f"skills-{fmt}-{ts_slug}.m4a"
            dest_path = self.audio_dir / dest_name
            dl_args = ["download", "audio", nb_id, "--output", str(dest_path), "--no-progress"]
            if artifact_id:
                dl_args.extend(["--id", artifact_id])
            self._run_nlm(nlm_path, dl_args, timeout=120.0)
            if not dest_path.is_file() or dest_path.stat().st_size == 0:
                raise RuntimeError("Downloaded audio file was missing or empty.")

            self._set_job(
                state="done",
                step=4,
                message="Audio briefing ready to play.",
                filename=dest_name,
                notebook_url=nb_url,
                error="",
                finished_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )
        except Exception as exc:
            self._set_job(
                state="error",
                message="Audio generation did not finish.",
                error=_sanitize_error_text(str(exc)),
                finished_at=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            )

    def start_generation(self, fmt: str = "brief", length: str = "short", async_run: bool = True) -> dict[str, Any]:
        if fmt not in ALLOWED_FORMATS:
            raise actions.ActionError(400, "invalid_params", f"format must be one of {sorted(ALLOWED_FORMATS)}.")
        if length not in ALLOWED_LENGTHS:
            raise actions.ActionError(400, "invalid_params", f"length must be one of {sorted(ALLOWED_LENGTHS)}.")

        nlm_found, nlm_authed, nlm_path, auth_msg = self._detect_nlm(force_check=True)
        if not nlm_found or not nlm_authed or not nlm_path:
            raise actions.ActionError(
                412,
                "nlm_not_ready",
                auth_msg or "Gemini Notebook CLI (`nlm`) is not installed or not authenticated. Run nlm login manually.",
            )

        payload = self.payload_provider() or {}
        md_report = generate_underused_skills_markdown(
            payload.get("recommended_skills") or [],
            payload.get("skills_budget_meta") or {},
            payload.get("skills") or [],
        )

        with self._lock:
            if self._job.get("state") == "running":
                raise actions.ActionError(409, "job_already_running", "An audio briefing job is already running.")
            self._job = {
                "state": "running",
                "step": 1,
                "total_steps": 4,
                "message": "1/4 · Summarizing your top unused skills...",
                "format": fmt,
                "length": length,
                "filename": "",
                "notebook_url": self._job.get("notebook_url", ""),
                "error": "",
                "started_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": "",
            }
            job_snap = dict(self._job)

        if async_run:
            t = threading.Thread(
                target=self._execute_pipeline,
                args=(nlm_path, fmt, length, md_report),
                daemon=True,
            )
            self._worker = t
            t.start()
        else:
            self._execute_pipeline(nlm_path, fmt, length, md_report)
            with self._lock:
                job_snap = dict(self._job)

        return {"ok": True, "job": job_snap}
