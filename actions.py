#!/usr/bin/env python3
"""
AGY Dashboard v3.1 — Safe Local Action Engine.
Implements an allowlisted preview -> apply -> backup -> undo workflow for:
  - coach.apply_rule  (append Coach Playbook rule to GEMINI.md)
  - skill.disable / skill.enable (move Personal or Community Pack skill folders)
  - quota.set / quota.calibrate (manage ~/.agy-dashboard/quota_config.json)
Zero external dependencies (Python 3 stdlib only).
"""

from __future__ import annotations

import copy
import datetime
import difflib
import hashlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

import agy_cli

COACH_RULES_HEADING = "## AGY Dashboard Coach Rules"
CARD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
FOLDER_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
COACH_HEADING_RE = re.compile(r"^##\s+AGY Dashboard Coach Rules\s*$")
ANY_TOP_HEADING_RE = re.compile(r"^#{1,2}\s+\S")

GEMINI_DEFAULTS = {
    "preset": "calibrated-default",
    "rolling_5h_credit_limit": 22.03,
    "daily_24h_credit_limit": 88.12,
    "weekly_7d_credit_limit": 634.4,
}

CLAUDE_DEFAULTS = {
    "preset": "custom",
    "rolling_5h_token_limit": None,
    "weekly_7d_token_limit": None,
}

GEMINI_KEY_MAP = {
    "5h": "rolling_5h_credit_limit",
    "rolling_5h_credit_limit": "rolling_5h_credit_limit",
    "24h": "daily_24h_credit_limit",
    "daily_24h_credit_limit": "daily_24h_credit_limit",
    "7d": "weekly_7d_credit_limit",
    "weekly_7d_credit_limit": "weekly_7d_credit_limit",
}

CLAUDE_KEY_MAP = {
    "5h": "rolling_5h_token_limit",
    "rolling_5h_token_limit": "rolling_5h_token_limit",
    "7d": "weekly_7d_token_limit",
    "weekly_7d_token_limit": "weekly_7d_token_limit",
}


class ActionError(Exception):
    """Structured error mapped to an HTTP status code and JSON body."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _default_wall_clock() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _skill_masked_root(source: str, disabled: bool = False) -> str:
    suffix = "-disabled" if disabled else ""
    if source == "Personal":
        return f"~/.gemini/config/skills{suffix}"
    return f"~/.gemini/skills{suffix}"


class ActionEngine:
    """Thread-safe local write orchestrator with single-use previews, backups, and undo."""

    PREVIEW_TTL_SEC = 300.0
    MAX_PREVIEWS = 20

    def __init__(
        self,
        state_dir: Path,
        gemini_md_path: Path,
        skill_roots: dict[str, Path],
        card_lookup: Callable[[str], dict[str, Any] | None] | None = None,
        usage_provider: Callable[[], dict[str, dict[str, float]]] | None = None,
        used_slugs_provider: Callable[[], set[str]] | None = None,
        repo_lookup: Callable[[str], Path | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime.datetime] | None = None,
        mcp_config_path: Path | None = None,
        plugins_config_path: Path | None = None,
        plugins_dir: Path | None = None,
        mcp_toggler: Callable[[str, bool], str] | None = None,
        plugin_toggler: Callable[[str, bool], str] | None = None,
        conversations_compactor: Callable[..., str] | None = None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.gemini_md_path = Path(gemini_md_path)
        self.skill_roots = {k: Path(v) for k, v in skill_roots.items()}
        self.card_lookup = card_lookup or (lambda _cid: None)
        self.usage_provider = usage_provider or (lambda: {"gemini": {}, "claude": {}})
        self.used_slugs_provider = used_slugs_provider or (lambda: set())
        self.repo_lookup = repo_lookup
        self.clock = clock
        self.wall_clock = wall_clock or _default_wall_clock
        self._mcp_config_path_override = Path(mcp_config_path) if mcp_config_path is not None else None
        self._plugins_config_path_override = Path(plugins_config_path) if plugins_config_path is not None else None
        self._plugins_dir_override = Path(plugins_dir) if plugins_dir is not None else None
        self.mcp_toggler = mcp_toggler or agy_cli.run_mcp_toggle
        self.plugin_toggler = plugin_toggler or agy_cli.run_plugin_toggle
        self.conversations_compactor = conversations_compactor or agy_cli.run_conversations_compact

        self.quota_config_path = self.state_dir / "quota_config.json"
        self.tips_state_path = self.state_dir / "tips_state.json"
        self.skill_categories_path = self.state_dir / "skill_categories.json"
        self.repos_config_path = self.state_dir / "repos_config.json"
        self.backups_dir = self.state_dir / "backups"
        self.audit_log_path = self.state_dir / "actions.jsonl"

        self._lock = threading.Lock()
        self._previews: dict[str, dict[str, Any]] = {}

    def _now_iso(self) -> str:
        dt = self.wall_clock()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now_ts_slug(self) -> str:
        dt = self.wall_clock()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def _prune_previews_locked(self) -> None:
        now_m = self.clock()
        expired = [
            pid for pid, rec in self._previews.items()
            if (now_m - rec["created_mono"]) > self.PREVIEW_TTL_SEC
        ]
        for pid in expired:
            self._previews.pop(pid, None)
        while len(self._previews) >= self.MAX_PREVIEWS:
            oldest_id = min(self._previews, key=lambda k: self._previews[k]["created_mono"])
            self._previews.pop(oldest_id, None)

    def _store_preview_locked(self, record: dict[str, Any]) -> dict[str, Any]:
        self._prune_previews_locked()
        preview_id = secrets.token_urlsafe(16)
        record["preview_id"] = preview_id
        record["created_mono"] = self.clock()
        self._previews[preview_id] = record
        return {
            "preview_id": preview_id,
            "action": record["action"],
            "summary": record["summary"],
            "target_label": record["target_label"],
            "diff": record["diff"],
            "warnings": list(record.get("warnings", [])),
        }

    # ------------------------------------------------------------------ #
    # Skill helpers
    # ------------------------------------------------------------------ #

    def _is_in_plugin_or_curated(self, slug: str) -> bool:
        plugin_root = self.skill_roots.get("Plugin")
        if plugin_root and plugin_root.is_dir():
            try:
                for pdir in plugin_root.iterdir():
                    if not pdir.is_dir():
                        continue
                    if (pdir / "skills" / slug / "SKILL.md").exists():
                        return True
                    if pdir.name.lower() == slug and (pdir / "SKILL.md").exists():
                        return True
            except OSError:
                pass
        curated_root = self.skill_roots.get("Curated CLI")
        if curated_root and (curated_root / slug / "SKILL.md").exists():
            return True
        return False

    # ------------------------------------------------------------------ #
    # Quota config helpers
    # ------------------------------------------------------------------ #

    def _load_quota_doc(self) -> tuple[dict[str, Any], bytes | None, str]:
        base_doc: dict[str, Any] = {
            "version": 1,
            "gemini": {
                "preset": "calibrated-default",
                "rolling_5h_credit_limit": None,
                "daily_24h_credit_limit": None,
                "weekly_7d_credit_limit": None,
            },
            "claude": dict(CLAUDE_DEFAULTS),
            "calibrations": [],
        }
        if not self.quota_config_path.exists():
            return base_doc, None, "absent"

        raw = self.quota_config_path.read_bytes()
        sha = _sha256_bytes(raw)
        try:
            loaded = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ActionError(400, "corrupt_quota_config", f"Existing quota_config.json is invalid JSON: {exc}") from exc

        if not isinstance(loaded, dict):
            return base_doc, raw, sha

        if isinstance(loaded.get("gemini"), dict):
            for k in ("preset", "rolling_5h_credit_limit", "daily_24h_credit_limit", "weekly_7d_credit_limit"):
                if k in loaded["gemini"]:
                    base_doc["gemini"][k] = loaded["gemini"][k]
        if isinstance(loaded.get("claude"), dict):
            for k in ("preset", "rolling_5h_token_limit", "weekly_7d_token_limit"):
                if k in loaded["claude"]:
                    base_doc["claude"][k] = loaded["claude"][k]
        if isinstance(loaded.get("calibrations"), list):
            base_doc["calibrations"] = copy.deepcopy(loaded["calibrations"])
        return base_doc, raw, sha

    # ------------------------------------------------------------------ #
    # Preview generators
    # ------------------------------------------------------------------ #

    def _preview_apply_rule(self, params: dict[str, Any]) -> dict[str, Any]:
        card_id = params.get("card_id")
        if not isinstance(card_id, str) or not CARD_ID_RE.match(card_id):
            raise ActionError(400, "invalid_params", "card_id must match ^[a-z0-9][a-z0-9._-]{0,80}$.")

        card = self.card_lookup(card_id)
        if not card:
            raise ActionError(404, "card_not_found", f"Coach card '{card_id}' not found.")

        kind = card.get("kind")
        if kind not in ("rule", "underused_skill"):
            raise ActionError(400, "unsupported_card_kind", f"Card kind '{kind}' cannot be appended to GEMINI.md.")

        if card.get("already_covered"):
            raise ActionError(409, "already_present", "This rule is already covered in GEMINI.md.")

        bullet = str(card.get("markdown") or "").strip()
        if not bullet:
            raise ActionError(400, "empty_rule", "Coach card has no markdown rule to apply.")

        if self.gemini_md_path.exists():
            raw = self.gemini_md_path.read_bytes()
            base_sha = _sha256_bytes(raw)
        else:
            raw = b""
            base_sha = "absent"

        has_bom = raw.startswith(b"\xef\xbb\xbf")
        body_bytes = raw[3:] if has_bom else raw
        decoded = body_bytes.decode("utf-8", errors="replace")
        newline = "\r\n" if "\r\n" in decoded else "\n"
        norm_text = decoded.replace("\r\n", "\n").replace("\r", "\n")

        norm_bullet = re.sub(r"\s+", " ", bullet).strip().lower()
        norm_doc = re.sub(r"\s+", " ", norm_text).strip().lower()
        if norm_bullet and norm_bullet in norm_doc:
            raise ActionError(409, "already_present", "Rule text already exists in GEMINI.md.")

        bullet_lines = [ln.rstrip() for ln in bullet.replace("\r\n", "\n").splitlines()]
        lines = norm_text.splitlines()
        h_idx = next((i for i, ln in enumerate(lines) if COACH_HEADING_RE.match(ln)), None)

        if h_idx is not None:
            sec_end = len(lines)
            for i in range(h_idx + 1, len(lines)):
                if ANY_TOP_HEADING_RE.match(lines[i]):
                    sec_end = i
                    break
            insert_at = h_idx + 1
            for i in range(sec_end - 1, h_idx, -1):
                if lines[i].strip():
                    insert_at = i + 1
                    break
            updated_lines = lines[:insert_at] + bullet_lines + lines[insert_at:]
            new_norm = "\n".join(updated_lines).rstrip("\n") + "\n"
        else:
            if not norm_text.strip():
                new_norm = f"{COACH_RULES_HEADING}\n" + "\n".join(bullet_lines) + "\n"
            else:
                trimmed = norm_text.rstrip("\n")
                new_norm = f"{trimmed}\n\n{COACH_RULES_HEADING}\n" + "\n".join(bullet_lines) + "\n"

        new_encoded_str = new_norm.replace("\n", newline)
        new_bytes = (b"\xef\xbb\xbf" if has_bom else b"") + new_encoded_str.encode("utf-8")
        target_label = "~/.gemini/config/GEMINI.md"
        diff = "".join(
            difflib.unified_diff(
                norm_text.splitlines(keepends=True),
                new_norm.splitlines(keepends=True),
                fromfile=f"a/{target_label}",
                tofile=f"b/{target_label}",
                n=3,
            )
        )

        title = str(card.get("title") or card_id)
        return {
            "kind": "file_write",
            "action": "coach.apply_rule",
            "summary": f"Add coach rule: {title}",
            "target_path": self.gemini_md_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "after_sha256": _sha256_bytes(new_bytes),
            "orig_bytes": raw if base_sha != "absent" else None,
            "new_bytes": new_bytes,
            "diff": diff,
            "warnings": [],
            "meta": {"card_id": card_id},
        }

    def _preview_skill_toggle(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        slug = params.get("slug")
        if not isinstance(slug, str) or ".." in slug or not SLUG_RE.match(slug):
            raise ActionError(400, "invalid_slug", "Skill slug must match ^[a-z0-9][a-z0-9._-]{0,63}$ without '..'.")

        personal_root = self.skill_roots.get("Personal")
        community_root = self.skill_roots.get("Community Pack")

        if action == "skill.disable":
            source: str | None = None
            if personal_root and (personal_root / slug / "SKILL.md").exists():
                source = "Personal"
            elif self._is_in_plugin_or_curated(slug):
                raise ActionError(403, "forbidden_skill_source", "Plugin and Curated CLI skills cannot be disabled.")
            elif community_root and (community_root / slug / "SKILL.md").exists():
                source = "Community Pack"
            else:
                raise ActionError(404, "skill_not_found", f"Skill '{slug}' was not found in Personal or Community Pack roots.")

            src_dir = self.skill_roots[source] / slug
            dst_dir = Path(str(self.skill_roots[source]) + "-disabled") / slug
            if dst_dir.exists():
                raise ActionError(409, "destination_exists", f"Disabled folder already exists for '{slug}'.")

            src_label = f"{_skill_masked_root(source, disabled=False)}/{slug}"
            dst_label = f"{_skill_masked_root(source, disabled=True)}/{slug}"
            diff = f"--- active: {src_label}\n+++ disabled: {dst_label}\n"
            warnings = []
            if source == "Personal":
                warnings.append(
                    "Disabling a Personal skill moves it outside ~/.gemini/config/skills, so sync_agy.py will not sync it while disabled."
                )
            summary = f"Disable {source} skill '{slug}'"
            target_label = src_label
            state_tag = "disabled"
        else:
            source = None
            if personal_root and (Path(str(personal_root) + "-disabled") / slug / "SKILL.md").exists():
                source = "Personal"
            elif community_root and (Path(str(community_root) + "-disabled") / slug / "SKILL.md").exists():
                source = "Community Pack"
            elif self._is_in_plugin_or_curated(slug):
                raise ActionError(403, "forbidden_skill_source", "Plugin and Curated CLI skills cannot be toggled.")
            else:
                raise ActionError(404, "skill_not_found", f"Disabled skill '{slug}' not found.")

            src_dir = Path(str(self.skill_roots[source]) + "-disabled") / slug
            dst_dir = self.skill_roots[source] / slug
            if dst_dir.exists():
                raise ActionError(409, "destination_exists", f"Active skill folder already exists for '{slug}'.")

            src_label = f"{_skill_masked_root(source, disabled=True)}/{slug}"
            dst_label = f"{_skill_masked_root(source, disabled=False)}/{slug}"
            diff = f"--- disabled: {src_label}\n+++ active: {dst_label}\n"
            warnings = []
            summary = f"Enable {source} skill '{slug}'"
            target_label = dst_label
            state_tag = "enabled"

        return {
            "kind": "folder_move",
            "action": action,
            "summary": summary,
            "src_dir": src_dir,
            "dst_dir": dst_dir,
            "target_label": target_label,
            "base_sha256": f"ready:{src_dir.name}",
            "after_sha256": f"moved:{state_tag}:{dst_dir.name}",
            "diff": diff,
            "warnings": warnings,
            "meta": {"slug": slug, "source": source},
        }

    def _preview_quota_set(self, params: dict[str, Any]) -> dict[str, Any]:
        pool = params.get("pool")
        preset = params.get("preset")
        if pool not in ("gemini", "claude"):
            raise ActionError(400, "invalid_params", "pool must be 'gemini' or 'claude'.")
        if preset not in ("calibrated-default", "custom"):
            raise ActionError(400, "invalid_params", "preset must be 'calibrated-default' or 'custom'.")

        cur_doc, orig_raw, base_sha = self._load_quota_doc()
        old_str = orig_raw.decode("utf-8", errors="replace") if orig_raw is not None else ""
        new_doc = copy.deepcopy(cur_doc)

        if preset == "calibrated-default":
            if pool == "gemini":
                new_doc["gemini"] = dict(GEMINI_DEFAULTS)
                summary = "Reset Gemini quota limits to calibrated default (22.03 / 88.12 / 634.4 cr)"
            else:
                new_doc["claude"] = dict(CLAUDE_DEFAULTS)
                summary = "Reset Claude quota limits to uncalibrated default"
        else:
            limits = params.get("limits")
            if not isinstance(limits, dict) or not limits:
                raise ActionError(400, "invalid_limits", "limits must be a non-empty object when preset is 'custom'.")
            key_map = GEMINI_KEY_MAP if pool == "gemini" else CLAUDE_KEY_MAP
            new_doc[pool]["preset"] = "custom"
            for raw_k, raw_v in limits.items():
                if raw_k not in key_map:
                    raise ActionError(400, "invalid_limits", f"Unsupported limit key '{raw_k}' for pool '{pool}'.")
                if isinstance(raw_v, bool) or not isinstance(raw_v, (int, float)):
                    raise ActionError(400, "invalid_limits", f"Limit '{raw_k}' must be a positive number.")
                val = float(raw_v)
                if not math.isfinite(val) or val <= 0 or val > 1e7:
                    raise ActionError(400, "invalid_limits", f"Limit '{raw_k}' must be in (0, 1e7].")
                dest_k = key_map[raw_k]
                new_doc[pool][dest_k] = int(round(val)) if pool == "claude" else round(val, 2)
            summary = f"Set custom {pool} quota limits"

        new_str = json.dumps(new_doc, indent=2) + "\n"
        new_bytes = new_str.encode("utf-8")
        target_label = "~/.agy-dashboard/quota_config.json"
        diff = "".join(
            difflib.unified_diff(
                old_str.splitlines(keepends=True),
                new_str.splitlines(keepends=True),
                fromfile=f"a/{target_label}",
                tofile=f"b/{target_label}",
                n=3,
            )
        )
        return {
            "kind": "file_write",
            "action": "quota.set",
            "summary": summary,
            "target_path": self.quota_config_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "after_sha256": _sha256_bytes(new_bytes),
            "orig_bytes": orig_raw,
            "new_bytes": new_bytes,
            "diff": diff,
            "warnings": [],
            "meta": {"pool": pool, "preset": preset},
        }

    def _preview_quota_calibrate(self, params: dict[str, Any]) -> dict[str, Any]:
        pool = params.get("pool")
        window = params.get("window")
        agy_pct = params.get("agy_pct")

        if pool not in ("gemini", "claude"):
            raise ActionError(400, "invalid_params", "pool must be 'gemini' or 'claude'.")
        allowed_windows = ("5h", "24h", "7d") if pool == "gemini" else ("5h", "7d")
        if window not in allowed_windows:
            raise ActionError(400, "invalid_params", f"window must be one of {allowed_windows} for pool '{pool}'.")
        if isinstance(agy_pct, bool) or not isinstance(agy_pct, (int, float)):
            raise ActionError(400, "invalid_params", "agy_pct must be a number in [1, 100].")
        pct_val = float(agy_pct)
        if not math.isfinite(pct_val) or pct_val < 1.0 or pct_val > 100.0:
            raise ActionError(400, "invalid_params", "agy_pct must be between 1 and 100.")

        usage_map = self.usage_provider() or {}
        pool_usage = usage_map.get(pool) or {}
        used = float(pool_usage.get(window, 0.0) or 0.0)
        if not math.isfinite(used) or used <= 0.0:
            raise ActionError(
                400,
                "zero_usage",
                f"Recorded {pool} {window} usage is 0; calibrate when usage > 0 or enter a custom limit instead.",
            )

        ratio = pct_val / 100.0
        if pool == "gemini":
            new_limit: float | int = round(used / ratio, 2)
            est_used: float | int = round(used, 2)
            dest_key = GEMINI_KEY_MAP[window]
            unit = "cr"
        else:
            new_limit = int(round(used / ratio))
            est_used = int(round(used))
            dest_key = CLAUDE_KEY_MAP[window]
            unit = "tok"

        if new_limit <= 0 or new_limit > 1e9:
            raise ActionError(400, "invalid_limits", "Calculated ceiling is out of range (0, 1e9].")

        cur_doc, orig_raw, base_sha = self._load_quota_doc()
        old_str = orig_raw.decode("utf-8", errors="replace") if orig_raw is not None else ""
        new_doc = copy.deepcopy(cur_doc)
        new_doc[pool]["preset"] = "custom"
        new_doc[pool][dest_key] = new_limit
        cal_list = list(new_doc.get("calibrations") or [])
        cal_list.append({
            "ts": self._now_iso(),
            "pool": pool,
            "window": window,
            "agy_pct": round(pct_val, 2),
            "est_used": est_used,
            "new_limit": new_limit,
        })
        new_doc["calibrations"] = cal_list[-50:]

        new_str = json.dumps(new_doc, indent=2) + "\n"
        new_bytes = new_str.encode("utf-8")
        target_label = "~/.agy-dashboard/quota_config.json"
        diff = "".join(
            difflib.unified_diff(
                old_str.splitlines(keepends=True),
                new_str.splitlines(keepends=True),
                fromfile=f"a/{target_label}",
                tofile=f"b/{target_label}",
                n=3,
            )
        )
        return {
            "kind": "file_write",
            "action": "quota.calibrate",
            "summary": f"Calibrate {pool} {window} estimated ceiling to {new_limit} {unit} (AGY {round(pct_val, 1)}% used)",
            "target_path": self.quota_config_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "after_sha256": _sha256_bytes(new_bytes),
            "orig_bytes": orig_raw,
            "new_bytes": new_bytes,
            "diff": diff,
            "warnings": [],
            "meta": {"pool": pool, "window": window, "agy_pct": pct_val, "new_limit": new_limit},
        }

    def _load_skill_categories_doc(self) -> tuple[dict[str, str], bytes | None, str]:
        if not self.skill_categories_path.exists():
            return {}, None, "absent"
        raw = self.skill_categories_path.read_bytes()
        sha = _sha256_bytes(raw)
        try:
            loaded = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ActionError(400, "corrupt_skill_categories", f"Existing skill_categories.json is invalid JSON: {exc}") from exc
        if not isinstance(loaded, dict):
            return {}, raw, sha
        clean = {
            str(k).strip().lower(): str(v).strip()
            for k, v in loaded.items()
            if str(k).strip() and isinstance(v, str) and str(v).strip()
        }
        return clean, raw, sha

    def _preview_skill_set_category(self, params: dict[str, Any]) -> dict[str, Any]:
        import collectors

        raw_slug = params.get("slug")
        if not isinstance(raw_slug, str):
            raise ActionError(400, "invalid_slug", "Skill slug must be a string.")
        slug = raw_slug.strip().lower()
        if ".." in slug or not SLUG_RE.match(slug):
            raise ActionError(400, "invalid_slug", "Skill slug must match ^[a-z0-9][a-z0-9._-]{0,63}$ without '..'.")

        category = str(params.get("category") or "").strip()
        allowed = set(collectors.all_skill_categories())
        if category != "reset" and category not in allowed:
            raise ActionError(400, "invalid_category", f"Unsupported category '{category}'.")

        cur_doc, orig_raw, base_sha = self._load_skill_categories_doc()
        old_str = orig_raw.decode("utf-8", errors="replace") if orig_raw is not None else ""
        new_doc = dict(cur_doc)
        if category == "reset":
            if slug not in new_doc:
                raise ActionError(409, "no_change", f"No custom category override exists for '{slug}'.")
            new_doc.pop(slug, None)
            summary = f"Reset category override for '{slug}'"
        else:
            if new_doc.get(slug) == category:
                raise ActionError(409, "no_change", f"'{slug}' already uses category '{category}'.")
            new_doc[slug] = category
            summary = f"Categorize '{slug}' under '{category}'"

        new_str = json.dumps(dict(sorted(new_doc.items())), indent=2) + "\n"
        new_bytes = new_str.encode("utf-8")
        target_label = "~/.agy-dashboard/skill_categories.json"
        diff = "".join(
            difflib.unified_diff(
                old_str.splitlines(keepends=True),
                new_str.splitlines(keepends=True),
                fromfile=f"a/{target_label}",
                tofile=f"b/{target_label}",
                n=3,
            )
        )
        return {
            "kind": "file_write",
            "action": "skill.set_category",
            "summary": summary,
            "target_path": self.skill_categories_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "after_sha256": _sha256_bytes(new_bytes),
            "orig_bytes": orig_raw,
            "new_bytes": new_bytes,
            "diff": diff,
            "warnings": [],
            "meta": {"slug": slug, "category": category},
        }

    def _preview_skill_batch_toggle(self, params: dict[str, Any]) -> dict[str, Any]:
        import collectors

        mode = params.get("mode")
        op = params.get("op")
        if mode not in ("trim_unused", "category_pack"):
            raise ActionError(400, "invalid_params", "mode must be 'trim_unused' or 'category_pack'.")
        if op not in ("disable", "enable"):
            raise ActionError(400, "invalid_params", "op must be 'disable' or 'enable'.")
        if mode == "trim_unused" and op != "disable":
            raise ActionError(400, "invalid_params", "trim_unused only supports op='disable'.")

        community_root = self.skill_roots.get("Community Pack")
        if not community_root:
            raise ActionError(404, "skill_root_missing", "Community Pack skill root is not configured.")
        disabled_root = Path(str(community_root) + "-disabled")

        raw_prot = params.get("protected_slugs")
        client_prot: set[str] = set()
        if raw_prot is not None:
            if not isinstance(raw_prot, list) or len(raw_prot) > 5000:
                raise ActionError(400, "invalid_params", "protected_slugs must be a list of strings (max 5000).")
            for item in raw_prot:
                if isinstance(item, str) and item.strip():
                    client_prot.add(item.strip().lower())

        used_slugs = {str(s).strip().lower() for s in (self.used_slugs_provider() or set())}
        protected = client_prot | used_slugs

        category = ""
        cat_overrides: dict[str, str] = {}
        if mode == "category_pack":
            category = str(params.get("category") or "").strip()
            if category not in set(collectors.all_skill_categories()):
                raise ActionError(400, "invalid_category", f"Unsupported category '{category}'.")
            if self.skill_categories_path.exists():
                try:
                    cat_overrides, _, _ = self._load_skill_categories_doc()
                except ActionError:
                    cat_overrides = {}

        src_root = community_root if op == "disable" else disabled_root
        dst_root = disabled_root if op == "disable" else community_root

        folder_names: list[str] = []
        if src_root.is_dir():
            for d in sorted(src_root.iterdir(), key=lambda p: p.name.lower()):
                if not d.is_dir():
                    continue
                if ".." in d.name or not FOLDER_SLUG_RE.match(d.name):
                    continue
                if not (d / "SKILL.md").exists():
                    continue
                if (dst_root / d.name).exists():
                    continue
                slug_low = d.name.lower()
                if op == "disable" and slug_low in protected:
                    continue
                if mode == "category_pack":
                    meta, body = collectors.parse_skill_md(d / "SKILL.md")
                    name = meta.get("name") or d.name
                    desc = meta.get("description", "").strip()
                    if not desc:
                        for para in body.split("\n\n"):
                            p = para.strip()
                            if p and not p.startswith("#") and not p.startswith("```"):
                                desc = re.sub(r"\s+", " ", p)[:220]
                                break
                    sk_cat = collectors.categorize_skill(
                        name, desc or "", "", slug=slug_low, overrides=cat_overrides
                    )
                    if sk_cat != category:
                        continue
                folder_names.append(d.name)

        if not folder_names:
            raise ActionError(
                409,
                "nothing_to_move",
                "No eligible Community Pack skills need moving (Personal, Plugin, Curated CLI, Used, and ★ Bookmarked skills stay untouched).",
            )

        from_label = _skill_masked_root("Community Pack", disabled=(op == "enable"))
        to_label = _skill_masked_root("Community Pack", disabled=(op == "disable"))
        listed = folder_names[:40]
        prefix = "-" if op == "disable" else "+"
        diff_lines = [
            f"--- from: {from_label} ({len(folder_names)} folders)",
            f"+++ to:   {to_label} ({len(folder_names)} folders)",
            *[f"{prefix} {from_label}/{nm} -> {to_label}/{nm}" for nm in listed],
        ]
        if len(folder_names) > len(listed):
            diff_lines.append(f"... (+{len(folder_names) - len(listed)} more Community Pack skills)")
        diff = "\n".join(diff_lines) + "\n"

        if mode == "trim_unused":
            summary = f"Trim {len(folder_names)} unused Community Pack skills to skills-disabled/"
        else:
            verb = "Disable unused" if op == "disable" else "Enable"
            summary = f"{verb} '{category}' Community Pack ({len(folder_names)} skills)"

        warnings = [
            "Only Community Pack skills are moved. Personal, Plugin, Curated CLI, Used, and ★ Bookmarked skills stay active and untouched."
        ]
        return {
            "kind": "batch_folder_move",
            "action": "skill.batch_toggle",
            "summary": summary,
            "src_root": src_root,
            "dst_root": dst_root,
            "folder_names": folder_names,
            "target_label": "~/.gemini/skills",
            "base_sha256": f"batch_ready:{len(folder_names)}",
            "after_sha256": f"batch_moved:{op}:{len(folder_names)}",
            "diff": diff,
            "warnings": warnings,
            "meta": {
                "source": "Community Pack",
                "mode": mode,
                "op": op,
                "category": category,
                "slugs": folder_names,
                "count": len(folder_names),
            },
        }

    # ------------------------------------------------------------------ #
    # Multi-Repo Scan Roots & Local Git Commit Helpers (v3.4)
    # ------------------------------------------------------------------ #

    def _run_git(self, repo_dir: Path, args: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )

    def _read_repo_identity(self, repo_dir: Path) -> tuple[str, str, bool]:
        aname = ""
        aemail = ""
        res = self._run_git(repo_dir, ["config", "--get-regexp", r"^user\.(name|email)$"], timeout=2.0)
        if res.returncode == 0:
            for ln in (res.stdout or "").splitlines():
                if ln.startswith("user.name "):
                    aname = ln[len("user.name "):].strip()
                elif ln.startswith("user.email "):
                    aemail = ln[len("user.email "):].strip()
        return aname, aemail, bool(aname and aemail)

    def _read_repo_head(self, repo_dir: Path) -> str:
        res = self._run_git(repo_dir, ["rev-parse", "--verify", "HEAD"], timeout=2.0)
        if res.returncode == 0:
            return (res.stdout or "").strip()
        return "root"

    def _parse_porcelain_files(self, repo_dir: Path) -> list[dict[str, str]]:
        res = self._run_git(repo_dir, ["status", "--porcelain", "-uall"], timeout=4.0)
        if res.returncode != 0:
            raise ActionError(500, "git_status_failed", "Failed to read git repository status.")
        out: list[dict[str, str]] = []
        for ln in (res.stdout or "").splitlines():
            if not ln.strip():
                continue
            st = ln[:2].strip() or "M"
            raw_p = ln[3:].strip().strip('"')
            if " -> " in raw_p:
                raw_p = raw_p.split(" -> ", 1)[1].strip().strip('"')
            if raw_p:
                out.append({"status": st, "path": raw_p})
        return out

    def _single_file_diff_preview(self, repo_dir: Path, rel_path: str, status: str) -> str:
        import collectors

        repo_root = repo_dir.resolve()
        try:
            cand = (repo_root / rel_path).resolve()
        except Exception:
            return ""
        if repo_root not in cand.parents and cand != repo_root:
            return ""

        text = ""
        if status == "??":
            if cand.is_file():
                try:
                    raw = cand.read_bytes()
                    if b"\x00" in raw[:1024]:
                        text = f"+++ new binary file: {rel_path} ({len(raw)} bytes)"
                    else:
                        lines = raw.decode("utf-8", errors="replace").splitlines()[:50]
                        text = f"+++ untracked: {rel_path}\n" + "\n".join(f"+ {ln}" for ln in lines)
                except OSError:
                    text = f"+++ untracked: {rel_path}"
        else:
            d_res = self._run_git(repo_dir, ["diff", "HEAD", "--", rel_path], timeout=3.0)
            if d_res.returncode != 0 or not (d_res.stdout or "").strip():
                d_res = self._run_git(repo_dir, ["diff", "--", rel_path], timeout=3.0)
            text = (d_res.stdout or "").strip()
            if not text:
                text = f"({status} {rel_path})"

        masked = collectors.mask_home(text)
        if len(masked) > 3500:
            masked = masked[:3500] + "\n... (diff truncated)"
        return masked

    def inspect_repo_for_commit(self, repo_key: str) -> dict[str, Any]:
        import collectors

        if self.repo_lookup is None:
            raise ActionError(501, "not_implemented", "Repository inspection is not configured.")
        if not isinstance(repo_key, str) or not repo_key.strip():
            raise ActionError(400, "invalid_params", "repo parameter is required.")
        repo_dir = self.repo_lookup(repo_key.strip())
        if not repo_dir or not (repo_dir / ".git").exists():
            raise ActionError(404, "repo_not_found", f"Repository '{repo_key}' not found.")

        br_res = self._run_git(repo_dir, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=2.0)
        branch = (br_res.stdout or "").strip() if br_res.returncode == 0 else "HEAD"
        aname, aemail, id_ok = self._read_repo_identity(repo_dir)
        files_raw = self._parse_porcelain_files(repo_dir)[:30]
        files_out: list[dict[str, str]] = []
        for f in files_raw:
            files_out.append({
                "path": f["path"],
                "status": f["status"],
                "diff": self._single_file_diff_preview(repo_dir, f["path"], f["status"]),
            })

        first_name = Path(files_out[0]["path"]).name if files_out else "changes"
        default_subject = (
            f"chore({repo_dir.name}): update {first_name}"
            if len(files_out) == 1
            else f"chore({repo_dir.name}): update {len(files_out)} files"
        )
        changes_bullets = "\n".join(f"- Update {f['path']}" for f in files_out[:6]) or "- Update workspace files"
        default_body = f"Why:\n- Explain why these changes are needed.\n\nChanges:\n{changes_bullets}"

        return {
            "repo": repo_dir.name,
            "path_masked": collectors.mask_home(str(repo_dir)),
            "branch": branch,
            "author_name": aname,
            "author_email": aemail,
            "identity_ok": id_ok,
            "files": files_out,
            "default_subject": default_subject,
            "default_body": default_body,
        }

    def _load_repos_config_doc(self) -> tuple[dict[str, Any], bytes | None, str]:
        if not self.repos_config_path.exists():
            return {"extra_roots": []}, None, "absent"
        raw = self.repos_config_path.read_bytes()
        sha = _sha256_bytes(raw)
        try:
            loaded = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ActionError(400, "corrupt_repos_config", f"Existing repos_config.json is invalid JSON: {exc}") from exc
        roots = loaded.get("extra_roots") if isinstance(loaded, dict) else []
        if not isinstance(roots, list):
            roots = []
        return {"extra_roots": [str(x) for x in roots if isinstance(x, str)]}, raw, sha

    def _preview_repos_set_roots(self, params: dict[str, Any]) -> dict[str, Any]:
        import collectors

        raw_roots = params.get("extra_roots")
        if not isinstance(raw_roots, list) or len(raw_roots) > 20:
            raise ActionError(400, "invalid_params", "extra_roots must be a list of directory strings (max 20).")

        clean_roots: list[str] = []
        seen: set[str] = set()
        for item in raw_roots:
            if not isinstance(item, str):
                raise ActionError(400, "invalid_params", "Each extra root must be a string path.")
            s = item.strip()
            if not s:
                continue
            p = (
                Path(str(collectors.HOME) + s[1:])
                if s.startswith("~/") or s.startswith("~\\")
                else Path(s).expanduser()
            )
            if not p.exists() or not p.is_dir():
                raise ActionError(400, "invalid_repo_root", f"Directory not found: {collectors.mask_home(s)}")
            masked = collectors.mask_home(str(p.resolve()))
            key = masked.lower()
            if key not in seen:
                seen.add(key)
                clean_roots.append(masked)

        cur_doc, orig_raw, base_sha = self._load_repos_config_doc()
        old_str = orig_raw.decode("utf-8", errors="replace") if orig_raw is not None else ""
        new_doc = {"extra_roots": clean_roots}
        new_str = json.dumps(new_doc, indent=2) + "\n"
        new_bytes = new_str.encode("utf-8")
        target_label = "~/.agy-dashboard/repos_config.json"
        diff = "".join(
            difflib.unified_diff(
                old_str.splitlines(keepends=True),
                new_str.splitlines(keepends=True),
                fromfile=f"a/{target_label}",
                tofile=f"b/{target_label}",
                n=3,
            )
        )
        return {
            "kind": "file_write",
            "action": "repos.set_roots",
            "summary": f"Configure {len(clean_roots)} extra repo scan folder{'s' if len(clean_roots) != 1 else ''}",
            "target_path": self.repos_config_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "after_sha256": _sha256_bytes(new_bytes),
            "orig_bytes": orig_raw,
            "new_bytes": new_bytes,
            "diff": diff,
            "warnings": [],
            "meta": {"count": len(clean_roots)},
        }

    def _preview_git_commit(self, params: dict[str, Any]) -> dict[str, Any]:
        import collectors

        repo_key = str(params.get("repo") or "").strip()
        if not repo_key:
            raise ActionError(400, "invalid_params", "repo must be a non-empty string.")
        repo_dir = self.repo_lookup(repo_key) if self.repo_lookup else None
        if not repo_dir or not (repo_dir / ".git").exists():
            raise ActionError(404, "repo_not_found", f"Repository '{repo_key}' not found.")

        aname, aemail, id_ok = self._read_repo_identity(repo_dir)
        if not id_ok:
            raise ActionError(
                412,
                "missing_git_identity",
                f"Git author identity (user.name / user.email) is missing for '{repo_dir.name}'. Add an origin remote matching ~/.gitconfig includeIf first.",
            )

        raw_files = params.get("files")
        if not isinstance(raw_files, list) or not (1 <= len(raw_files) <= 50):
            raise ActionError(400, "invalid_params", "Select between 1 and 50 files to commit.")
        dirty_set = {f["path"] for f in self._parse_porcelain_files(repo_dir)}
        files: list[str] = []
        seen_f: set[str] = set()
        for raw_f in raw_files:
            if not isinstance(raw_f, str) or not raw_f.strip():
                raise ActionError(400, "invalid_params", "Invalid file path in commit selection.")
            fp = raw_f.strip()
            if fp.startswith(("/", "\\", "-")) or ".." in Path(fp).parts or ":" in fp:
                raise ActionError(400, "invalid_params", f"Unsafe file path '{fp}'.")
            if fp not in dirty_set:
                raise ActionError(409, "file_not_dirty", f"File '{fp}' has no uncommitted changes in '{repo_dir.name}'.")
            if fp not in seen_f:
                seen_f.add(fp)
                files.append(fp)

        subject = str(params.get("subject") or "").strip()
        body = str(params.get("body") or "").strip()
        if not collectors.CONVENTIONAL_COMMIT_RE.match(subject) or len(subject) > 120:
            raise ActionError(
                400,
                "invalid_commit_subject",
                "Commit subject must follow conventional format, e.g. 'feat(ui): summary' (<=120 chars).",
            )
        if len(re.sub(r"\s+", "", body)) < 10:
            raise ActionError(
                400,
                "invalid_commit_body",
                "Commit body must explain Why / Changes (at least 10 non-space characters).",
            )

        head_before = self._read_repo_head(repo_dir)
        target_label = collectors.mask_home(str(repo_dir))
        diff_lines = [
            f"--- repo: {target_label} (author: {aname} <{aemail}>)",
            f"+++ local commit ({len(files)} file{'s' if len(files) != 1 else ''})",
            f"+ {subject}",
            *[f"+   {ln}" for ln in body.splitlines()],
            *[f"+ stage: {fp}" for fp in files],
        ]
        return {
            "kind": "git_commit",
            "action": "git.commit",
            "summary": f"Commit {len(files)} file{'s' if len(files) != 1 else ''} in {repo_dir.name}: {subject}",
            "repo_dir": repo_dir,
            "repo_key": repo_key,
            "files": files,
            "subject": subject,
            "body": body,
            "head_before": head_before,
            "target_label": target_label,
            "base_sha256": head_before,
            "after_sha256": f"commit:{len(files)}",
            "diff": "\n".join(diff_lines) + "\n",
            "warnings": ["Local commit only — AGY Dashboard never pushes to remotes automatically."],
            "meta": {
                "repo": repo_dir.name,
                "repo_key": repo_key,
                "subject": subject,
                "files": files,
                "parent_sha": head_before,
                "author": f"{aname} <{aemail}>",
            },
        }

    def _can_undo_git_commit(self, entry: dict[str, Any]) -> tuple[bool, Path | None, str]:
        if self.repo_lookup is None:
            return False, None, "Repo lookup unavailable."
        meta = entry.get("meta") or {}
        rkey = str(meta.get("repo_key") or meta.get("repo") or "").strip()
        commit_sha = str(meta.get("commit_sha") or entry.get("after_sha") or "").strip()
        parent_sha = str(meta.get("parent_sha") or entry.get("before_sha") or "").strip()
        if not rkey or not commit_sha or parent_sha in ("", "root"):
            return False, None, "Initial root commit cannot be soft-reset."
        repo_dir = self.repo_lookup(rkey)
        if not repo_dir or not (repo_dir / ".git").exists():
            return False, None, f"Repository '{rkey}' not found."
        cur_head = self._read_repo_head(repo_dir)
        if cur_head != commit_sha:
            return False, repo_dir, "Repository HEAD moved after this commit."
        r_rem = self._run_git(repo_dir, ["branch", "-r", "--contains", commit_sha], timeout=2.5)
        if r_rem.returncode == 0 and (r_rem.stdout or "").strip():
            return False, repo_dir, "Commit has already been pushed to a remote branch."
        return True, repo_dir, ""

    # ------------------------------------------------------------------ #
    # Native `agy` CLI Toggles & Conversation Compactor (v4.3)
    # ------------------------------------------------------------------ #

    def _get_mcp_config_path(self) -> Path:
        if self._mcp_config_path_override is not None:
            return self._mcp_config_path_override
        import collectors
        return Path(collectors.MCP_CONFIG_PATH)

    def _get_plugins_config_path(self) -> Path:
        if self._plugins_config_path_override is not None:
            return self._plugins_config_path_override
        import collectors
        if collectors.PLUGINS_CONFIG_PATH != collectors._ORIG_PLUGINS_CONFIG_PATH:
            return Path(collectors.PLUGINS_CONFIG_PATH)
        return self._get_plugins_dir().parent / "config.json"

    def _get_plugins_dir(self) -> Path:
        if self._plugins_dir_override is not None:
            return self._plugins_dir_override
        import collectors
        return Path(collectors.PLUGINS_DIR)

    def _preview_mcp_toggle(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            server = agy_cli.validate_slug(params.get("server"), "server")
        except agy_cli.AgyCliError as exc:
            raise ActionError(exc.status, exc.code, exc.message) from exc

        enabled = params.get("enabled")
        if not isinstance(enabled, bool):
            raise ActionError(400, "invalid_params", "enabled must be a boolean.")

        mcp_cfg_path = self._get_mcp_config_path()
        if not mcp_cfg_path.is_file():
            raise ActionError(404, "mcp_config_missing", "Configured MCP file ~/.gemini/config/mcp_config.json not found.")

        raw = mcp_cfg_path.read_bytes()
        base_sha = _sha256_bytes(raw)
        try:
            doc = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ActionError(400, "corrupt_mcp_config", f"mcp_config.json is invalid JSON: {exc}") from exc

        servers = doc.get("mcpServers") if isinstance(doc, dict) else None
        srv_cfg = servers.get(server) if isinstance(servers, dict) else None
        if not isinstance(srv_cfg, dict):
            raise ActionError(404, "mcp_not_found", f"MCP server '{server}' not found in mcp_config.json.")

        # Never read .mcp_secrets.json or inspect/copy env, headers, args, url, or command.
        cur_disabled = bool(srv_cfg.get("disabled", False))
        cur_enabled = not cur_disabled
        if cur_enabled == enabled:
            state_lbl = "enabled" if enabled else "disabled"
            raise ActionError(409, "no_change", f"MCP server '{server}' is already {state_lbl}.")

        new_disabled = not enabled
        old_lbl = "Enabled" if cur_enabled else "Disabled"
        new_lbl = "Enabled" if enabled else "Disabled"
        target_label = "~/.gemini/config/mcp_config.json"
        diff = (
            f"--- a/{target_label}\n"
            f"+++ b/{target_label}\n"
            f"- mcpServers.{server}.disabled: {str(cur_disabled).lower()} ({old_lbl})\n"
            f"+ mcpServers.{server}.disabled: {str(new_disabled).lower()} ({new_lbl})\n"
        )
        verb = "Enable" if enabled else "Disable"
        return {
            "kind": "mcp_toggle",
            "action": "mcp.toggle",
            "summary": f"{verb} MCP server '{server}'",
            "target_path": mcp_cfg_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "orig_bytes": raw,
            "diff": diff,
            "warnings": [],
            "meta": {"server": server, "enabled": enabled},
        }

    def _preview_plugin_toggle(self, params: dict[str, Any]) -> dict[str, Any]:
        try:
            plugin = agy_cli.validate_slug(params.get("plugin"), "plugin")
        except agy_cli.AgyCliError as exc:
            raise ActionError(exc.status, exc.code, exc.message) from exc

        enabled = params.get("enabled")
        if not isinstance(enabled, bool):
            raise ActionError(400, "invalid_params", "enabled must be a boolean.")

        cfg_path = self._get_plugins_config_path()
        plugins_dir = self._get_plugins_dir()

        if cfg_path.is_file():
            raw: bytes | None = cfg_path.read_bytes()
            base_sha = _sha256_bytes(raw)
            try:
                doc = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise ActionError(400, "corrupt_config", f"config.json is invalid JSON: {exc}") from exc
        else:
            raw = None
            base_sha = "absent"
            doc = {}

        plugins_map = doc.get("plugins") if isinstance(doc, dict) else None
        in_cfg = isinstance(plugins_map, dict) and plugin in plugins_map
        in_dir = plugins_dir.is_dir() and (plugins_dir / plugin).is_dir()
        if not in_cfg and not in_dir:
            raise ActionError(404, "plugin_not_found", f"Plugin '{plugin}' not found.")

        p_entry = plugins_map.get(plugin) if isinstance(plugins_map, dict) else None
        cur_enabled = bool(p_entry.get("enabled", True)) if isinstance(p_entry, dict) else True
        if cur_enabled == enabled:
            state_lbl = "enabled" if enabled else "disabled"
            raise ActionError(409, "no_change", f"Plugin '{plugin}' is already {state_lbl}.")

        target_label = "~/.gemini/config/config.json"
        diff = (
            f"--- a/{target_label}\n"
            f"+++ b/{target_label}\n"
            f"- plugins.{plugin}.enabled: {str(cur_enabled).lower()}\n"
            f"+ plugins.{plugin}.enabled: {str(enabled).lower()}\n"
        )
        verb = "Enable" if enabled else "Disable"
        return {
            "kind": "plugin_toggle",
            "action": "plugin.toggle",
            "summary": f"{verb} plugin '{plugin}'",
            "target_path": cfg_path,
            "target_label": target_label,
            "base_sha256": base_sha,
            "orig_bytes": raw,
            "diff": diff,
            "warnings": [],
            "meta": {"plugin": plugin, "enabled": enabled},
        }

    def _preview_conversations_compact(self, params: dict[str, Any]) -> dict[str, Any]:
        import collectors

        try:
            ids = agy_cli.validate_conversation_ids(params.get("ids"))
        except agy_cli.AgyCliError as exc:
            raise ActionError(exc.status, exc.code, exc.message) from exc

        try:
            dry_out = self.conversations_compactor(ids, dry_run=True, undo=False)
        except agy_cli.AgyCliError as exc:
            raise ActionError(exc.status, exc.code, exc.message) from exc

        if re.search(r"\bMatched\s+0\b|no\s+matching\s+conversations", dry_out or "", re.I):
            raise ActionError(409, "nothing_to_compact", "No eligible idle conversations matched for compaction.")

        norm_out = (dry_out or "").replace("\\", "/")
        home_fwd = str(collectors.HOME).replace("\\", "/")
        masked_out = re.sub(re.escape(home_fwd), "~", norm_out, flags=re.I) if home_fwd else norm_out
        target_label = "~/.gemini/antigravity-cli/conversations"
        diff_lines = [
            f"--- preview: `agy conversations compact --dry-run` ({len(ids)} id{'s' if len(ids) != 1 else ''})",
            f"+++ target:  {target_label}",
            *[f"+ {ln}" for ln in masked_out.splitlines() if ln.strip()],
        ]
        return {
            "kind": "conversations_compact",
            "action": "conversations.compact",
            "summary": f"Compact {len(ids)} idle conversation{'s' if len(ids) != 1 else ''}",
            "target_label": target_label,
            "ids": ids,
            "base_sha256": f"ready:{len(ids)}",
            "after_sha256": f"compacted:{len(ids)}",
            "diff": "\n".join(diff_lines) + "\n",
            "warnings": [
                "Originals are kept in ~/.gemini/antigravity-cli/conversations_precompact and can be restored with 1-click Undo."
            ],
            "meta": {"ids": ids, "count": len(ids)},
        }

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def preview(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(action, str) or not action.strip():
            raise ActionError(400, "invalid_params", "action must be a non-empty string.")
        if not isinstance(params, dict):
            raise ActionError(400, "invalid_params", "params must be a JSON object.")

        if action == "git.commit":
            if self.repo_lookup is None:
                raise ActionError(501, "not_implemented", "git.commit is reserved for v3.4.")
            record = self._preview_git_commit(params)
        elif action == "coach.apply_rule":
            record = self._preview_apply_rule(params)
        elif action in ("skill.disable", "skill.enable"):
            record = self._preview_skill_toggle(action, params)
        elif action == "skill.set_category":
            record = self._preview_skill_set_category(params)
        elif action == "skill.batch_toggle":
            record = self._preview_skill_batch_toggle(params)
        elif action == "repos.set_roots":
            record = self._preview_repos_set_roots(params)
        elif action == "quota.set":
            record = self._preview_quota_set(params)
        elif action == "quota.calibrate":
            record = self._preview_quota_calibrate(params)
        elif action == "mcp.toggle":
            record = self._preview_mcp_toggle(params)
        elif action == "plugin.toggle":
            record = self._preview_plugin_toggle(params)
        elif action == "conversations.compact":
            record = self._preview_conversations_compact(params)
        else:
            raise ActionError(400, "unknown_action", f"Unknown action: {action}")

        with self._lock:
            return self._store_preview_locked(record)

    def _resolve_file_target(self, entry: dict[str, Any]) -> Path:
        act = entry.get("action")
        if act == "coach.apply_rule":
            return self.gemini_md_path
        if act in ("quota.set", "quota.calibrate"):
            return self.quota_config_path
        if act == "skill.set_category":
            return self.skill_categories_path
        if act == "repos.set_roots":
            return self.repos_config_path
        if act == "mcp.toggle":
            return self._get_mcp_config_path()
        if act == "plugin.toggle":
            return self._get_plugins_config_path()
        raise ActionError(400, "unsupported_undo", f"Unsupported file action '{act}'.")

    def _resolve_move_dirs(self, entry: dict[str, Any]) -> tuple[Path, Path]:
        meta = entry.get("meta") or {}
        source = meta.get("source")
        slug = meta.get("slug")
        if source not in ("Personal", "Community Pack") or not isinstance(slug, str) or ".." in slug or not FOLDER_SLUG_RE.match(slug):
            raise ActionError(400, "unsupported_undo", "Invalid skill move metadata in audit log.")
        active_dir = self.skill_roots[source] / slug
        disabled_dir = Path(str(self.skill_roots[source]) + "-disabled") / slug
        if entry.get("action") == "skill.disable":
            return active_dir, disabled_dir
        if entry.get("action") == "skill.enable":
            return disabled_dir, active_dir
        raise ActionError(400, "unsupported_undo", f"Unsupported move action '{entry.get('action')}'.")

    def _resolve_batch_move_dirs(self, entry: dict[str, Any]) -> tuple[Path, Path, list[str]]:
        meta = entry.get("meta") or {}
        source = meta.get("source")
        op = meta.get("op")
        slugs = meta.get("slugs")
        if source != "Community Pack" or op not in ("disable", "enable") or not isinstance(slugs, list) or not slugs:
            raise ActionError(400, "unsupported_undo", "Invalid batch skill move metadata in audit log.")
        clean_slugs: list[str] = []
        for s in slugs:
            if not isinstance(s, str) or ".." in s or not FOLDER_SLUG_RE.match(s):
                raise ActionError(400, "unsupported_undo", "Invalid skill slug in batch audit metadata.")
            clean_slugs.append(s)
        active_root = self.skill_roots["Community Pack"]
        disabled_root = Path(str(active_root) + "-disabled")
        if op == "disable":
            return active_root, disabled_root, clean_slugs
        return disabled_root, active_root, clean_slugs

    def apply(self, preview_id: str) -> dict[str, Any]:
        if not isinstance(preview_id, str) or not preview_id.strip():
            raise ActionError(400, "invalid_params", "preview_id must be a non-empty string.")

        with self._lock:
            self._prune_previews_locked()
            record = self._previews.pop(preview_id, None)
            if record is None:
                raise ActionError(404, "preview_not_found", "Preview expired, already used, or unknown.")

            action_id = secrets.token_hex(6)
            ts_iso = self._now_iso()
            ts_slug = self._now_ts_slug()
            backup_masked: str | None = None

            if record["kind"] == "file_write":
                target: Path = record["target_path"]
                current_sha = _sha256_bytes(target.read_bytes()) if target.exists() else "absent"
                if current_sha != record["base_sha256"]:
                    raise ActionError(
                        409,
                        "target_changed",
                        f"Target {record['target_label']} changed since preview. Please preview again.",
                    )

                if record["orig_bytes"] is not None:
                    self.backups_dir.mkdir(parents=True, exist_ok=True)
                    bak_name = f"{ts_slug}-{action_id}-{target.name}.bak"
                    bak_path = self.backups_dir / bak_name
                    _atomic_write_bytes(bak_path, record["orig_bytes"])
                    backup_masked = f"~/.agy-dashboard/backups/{bak_name}"

                _atomic_write_bytes(target, record["new_bytes"])

                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": "file_write",
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["base_sha256"],
                    "after_sha": record["after_sha256"],
                    "backup": backup_masked,
                    "summary": record["summary"],
                    "meta": record.get("meta", {}),
                }
            elif record["kind"] == "batch_folder_move":
                src_root: Path = record["src_root"]
                dst_root: Path = record["dst_root"]
                folder_names: list[str] = list(record["folder_names"])
                for fname in folder_names:
                    sdir = src_root / fname
                    ddir = dst_root / fname
                    if not sdir.is_dir() or ddir.exists():
                        raise ActionError(
                            409,
                            "target_changed",
                            f"Skill folder state for '{fname}' changed since preview.",
                        )
                dst_root.mkdir(parents=True, exist_ok=True)
                moved_pairs: list[tuple[Path, Path]] = []
                try:
                    for fname in folder_names:
                        sdir = src_root / fname
                        ddir = dst_root / fname
                        try:
                            os.replace(sdir, ddir)
                        except OSError:
                            shutil.move(str(sdir), str(ddir))
                        moved_pairs.append((sdir, ddir))
                except OSError as exc:
                    for sdir, ddir in reversed(moved_pairs):
                        try:
                            if ddir.is_dir() and not sdir.exists():
                                shutil.move(str(ddir), str(sdir))
                        except OSError:
                            pass
                    raise ActionError(500, "batch_move_failed", f"Batch skill move failed: {exc}") from exc

                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": "batch_folder_move",
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["base_sha256"],
                    "after_sha": record["after_sha256"],
                    "backup": None,
                    "summary": record["summary"],
                    "meta": record.get("meta", {}),
                }
            elif record["kind"] in ("mcp_toggle", "plugin_toggle"):
                target: Path = record["target_path"]
                current_sha = _sha256_bytes(target.read_bytes()) if target.exists() else "absent"
                if current_sha != record["base_sha256"]:
                    raise ActionError(
                        409,
                        "target_changed",
                        f"Target {record['target_label']} changed since preview. Please preview again.",
                    )

                if record.get("orig_bytes") is not None:
                    self.backups_dir.mkdir(parents=True, exist_ok=True)
                    bak_name = f"{ts_slug}-{action_id}-{target.name}.bak"
                    bak_path = self.backups_dir / bak_name
                    _atomic_write_bytes(bak_path, record["orig_bytes"])
                    backup_masked = f"~/.agy-dashboard/backups/{bak_name}"

                meta = dict(record.get("meta") or {})
                try:
                    if record["kind"] == "mcp_toggle":
                        self.mcp_toggler(str(meta["server"]), bool(meta["enabled"]))
                    else:
                        self.plugin_toggler(str(meta["plugin"]), bool(meta["enabled"]))
                except agy_cli.AgyCliError as exc:
                    raise ActionError(exc.status, exc.code, exc.message) from exc

                after_sha = _sha256_bytes(target.read_bytes()) if target.exists() else "absent"
                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": record["kind"],
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["base_sha256"],
                    "after_sha": after_sha,
                    "backup": backup_masked,
                    "summary": record["summary"],
                    "meta": meta,
                }
            elif record["kind"] == "conversations_compact":
                ids = list(record["ids"])
                try:
                    self.conversations_compactor(ids, dry_run=False, undo=False)
                except agy_cli.AgyCliError as exc:
                    raise ActionError(exc.status, exc.code, exc.message) from exc
                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": "conversations_compact",
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["base_sha256"],
                    "after_sha": record["after_sha256"],
                    "backup": None,
                    "summary": record["summary"],
                    "meta": dict(record.get("meta") or {}),
                }
            elif record["kind"] == "git_commit":
                repo_dir: Path = record["repo_dir"]
                files = list(record["files"])
                if self._read_repo_head(repo_dir) != record["head_before"]:
                    raise ActionError(409, "target_changed", "Repository HEAD changed since preview. Please preview again.")
                if record["head_before"] != "root":
                    self._run_git(repo_dir, ["reset", "--quiet"], timeout=4.0)
                r_add = self._run_git(repo_dir, ["add", "--", *files], timeout=6.0)
                if r_add.returncode != 0:
                    raise ActionError(500, "git_add_failed", f"git add failed: {(r_add.stderr or r_add.stdout).strip()[:200]}")
                r_com = self._run_git(repo_dir, ["commit", "-m", record["subject"], "-m", record["body"]], timeout=8.0)
                if r_com.returncode != 0:
                    raise ActionError(500, "git_commit_failed", f"git commit failed: {(r_com.stderr or r_com.stdout).strip()[:200]}")
                head_after = self._read_repo_head(repo_dir)
                meta = dict(record.get("meta") or {})
                meta["commit_sha"] = head_after
                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": "git_commit",
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["head_before"],
                    "after_sha": head_after,
                    "backup": None,
                    "summary": record["summary"],
                    "meta": meta,
                }
            else:
                src_dir: Path = record["src_dir"]
                dst_dir: Path = record["dst_dir"]
                if not src_dir.is_dir() or dst_dir.exists():
                    raise ActionError(
                        409,
                        "target_changed",
                        f"Skill folder state for {record['target_label']} changed since preview.",
                    )
                dst_dir.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(src_dir, dst_dir)
                except OSError:
                    shutil.move(str(src_dir), str(dst_dir))

                entry = {
                    "id": action_id,
                    "ts": ts_iso,
                    "kind": "folder_move",
                    "action": record["action"],
                    "target_label": record["target_label"],
                    "before_sha": record["base_sha256"],
                    "after_sha": record["after_sha256"],
                    "backup": None,
                    "summary": record["summary"],
                    "meta": record.get("meta", {}),
                }

            self._append_audit_locked(entry)
            return {
                "action_id": action_id,
                "summary": record["summary"],
                "target_label": record["target_label"],
                "backup": backup_masked,
                "undo_available": True,
            }

    def undo(self, action_id: str) -> dict[str, Any]:
        if not isinstance(action_id, str) or not action_id.strip():
            raise ActionError(400, "invalid_params", "action_id must be a non-empty string.")

        with self._lock:
            entries, undone_ids = self._read_audit_locked()
            target_entry = next((e for e in entries if e.get("id") == action_id), None)
            if target_entry is None:
                raise ActionError(404, "action_not_found", f"Action '{action_id}' not found in history.")
            if action_id in undone_ids:
                raise ActionError(409, "already_undone", f"Action '{action_id}' has already been undone.")

            kind = target_entry.get("kind")
            if kind in ("file_write", "mcp_toggle", "plugin_toggle"):
                target = self._resolve_file_target(target_entry)
                current_sha = _sha256_bytes(target.read_bytes()) if target.exists() else "absent"
                if current_sha != target_entry.get("after_sha"):
                    bak_note = f" Backup preserved at {target_entry['backup']}." if target_entry.get("backup") else ""
                    raise ActionError(
                        409,
                        "target_changed_since_apply",
                        f"Cannot undo automatically because {target_entry['target_label']} was modified after apply.{bak_note}",
                    )
                if target_entry.get("before_sha") == "absent":
                    if target.exists():
                        target.unlink()
                else:
                    bak_masked = target_entry.get("backup") or ""
                    bak_name = Path(bak_masked).name
                    bak_path = self.backups_dir / bak_name
                    if not bak_name or not bak_path.is_file():
                        raise ActionError(404, "backup_missing", f"Backup file missing for action '{action_id}'.")
                    _atomic_write_bytes(target, bak_path.read_bytes())
            elif kind == "folder_move":
                src_dir, dst_dir = self._resolve_move_dirs(target_entry)
                if not dst_dir.is_dir() or src_dir.exists():
                    raise ActionError(
                        409,
                        "target_changed_since_apply",
                        f"Cannot undo move for {target_entry['target_label']}: folder state changed after apply.",
                    )
                src_dir.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.replace(dst_dir, src_dir)
                except OSError:
                    shutil.move(str(dst_dir), str(src_dir))
            elif kind == "batch_folder_move":
                orig_src_root, orig_dst_root, slugs = self._resolve_batch_move_dirs(target_entry)
                for fname in slugs:
                    sdir = orig_src_root / fname
                    ddir = orig_dst_root / fname
                    if not ddir.is_dir() or sdir.exists():
                        raise ActionError(
                            409,
                            "target_changed_since_apply",
                            f"Cannot undo batch move: folder state for '{fname}' changed after apply.",
                        )
                orig_src_root.mkdir(parents=True, exist_ok=True)
                reverted: list[tuple[Path, Path]] = []
                try:
                    for fname in slugs:
                        sdir = orig_src_root / fname
                        ddir = orig_dst_root / fname
                        try:
                            os.replace(ddir, sdir)
                        except OSError:
                            shutil.move(str(ddir), str(sdir))
                        reverted.append((sdir, ddir))
                except OSError as exc:
                    for sdir, ddir in reversed(reverted):
                        try:
                            if sdir.is_dir() and not ddir.exists():
                                shutil.move(str(sdir), str(ddir))
                        except OSError:
                            pass
                    raise ActionError(500, "batch_undo_failed", f"Failed to undo batch move: {exc}") from exc
            elif kind == "conversations_compact":
                meta = target_entry.get("meta") or {}
                try:
                    ids = agy_cli.validate_conversation_ids(meta.get("ids"))
                    self.conversations_compactor(ids, dry_run=False, undo=True)
                except agy_cli.AgyCliError as exc:
                    raise ActionError(exc.status, exc.code, exc.message) from exc
            elif kind == "git_commit":
                ok_undo, repo_dir, reason = self._can_undo_git_commit(target_entry)
                if not ok_undo or not repo_dir:
                    raise ActionError(409, "cannot_undo_commit", reason or "Commit cannot be undone safely.")
                r_rst = self._run_git(repo_dir, ["reset", "--soft", "HEAD~1"], timeout=6.0)
                if r_rst.returncode != 0:
                    raise ActionError(500, "git_reset_failed", f"git reset --soft HEAD~1 failed: {(r_rst.stderr or '').strip()[:200]}")
            else:
                raise ActionError(400, "unsupported_undo", f"Unknown action kind '{kind}'.")

            self._append_audit_locked({"undo_of": action_id, "ts": self._now_iso()})
            return {
                "undone_id": action_id,
                "summary": f"Undid: {target_entry.get('summary', action_id)}",
                "target_label": target_entry.get("target_label", ""),
            }

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            entries, undone_ids = self._read_audit_locked()
            out: list[dict[str, Any]] = []
            for entry in reversed(entries[-limit:]):
                eid = entry["id"]
                is_undone = eid in undone_ids
                can_undo = False
                if not is_undone:
                    try:
                        if entry.get("kind") in ("file_write", "mcp_toggle", "plugin_toggle"):
                            tpath = self._resolve_file_target(entry)
                            cur_sha = _sha256_bytes(tpath.read_bytes()) if tpath.is_file() else "absent"
                            can_undo = cur_sha == entry.get("after_sha")
                        elif entry.get("kind") == "conversations_compact":
                            meta = entry.get("meta") or {}
                            can_undo = isinstance(meta.get("ids"), list) and len(meta.get("ids")) > 0
                        elif entry.get("kind") == "folder_move":
                            src_dir, dst_dir = self._resolve_move_dirs(entry)
                            can_undo = dst_dir.is_dir() and not src_dir.exists()
                        elif entry.get("kind") == "batch_folder_move":
                            orig_src_root, orig_dst_root, slugs = self._resolve_batch_move_dirs(entry)
                            can_undo = all(
                                (orig_dst_root / n).is_dir() and not (orig_src_root / n).exists()
                                for n in slugs
                            )
                        elif entry.get("kind") == "git_commit":
                            can_undo, _rd, _rsn = self._can_undo_git_commit(entry)
                    except ActionError:
                        can_undo = False
                out.append({
                    "id": eid,
                    "ts": entry.get("ts", ""),
                    "action": entry.get("action", ""),
                    "target_label": entry.get("target_label", ""),
                    "summary": entry.get("summary", ""),
                    "backup": entry.get("backup"),
                    "undone": is_undone,
                    "can_undo": can_undo,
                })
            return out

    def update_tip_state(self, op: str, tip_id: str = "", today_iso: str = "") -> dict[str, Any]:
        """Allowlisted state update for Guided Tip of the Day (~/.agy-dashboard/tips_state.json)."""
        if op not in ("complete", "skip", "mute", "mute_all", "unmute_all", "reset"):
            raise ActionError(400, "invalid_params", f"Unsupported tip operation '{op}'.")
        if op in ("complete", "skip", "mute"):
            if not isinstance(tip_id, str) or not CARD_ID_RE.match(tip_id):
                raise ActionError(400, "invalid_params", "tip_id must match ^[a-z0-9][a-z0-9._-]{0,80}$.")

        day_key = (
            today_iso
            if isinstance(today_iso, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", today_iso)
            else self.wall_clock().astimezone().date().isoformat()
        )

        with self._lock:
            doc: dict[str, Any] = {"completed": [], "muted": [], "skipped_by_date": {}, "muted_all": False}
            if self.tips_state_path.exists():
                try:
                    loaded = json.loads(self.tips_state_path.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(loaded, dict):
                        doc["completed"] = list(loaded.get("completed") or [])
                        doc["muted"] = list(loaded.get("muted") or [])
                        doc["skipped_by_date"] = dict(loaded.get("skipped_by_date") or {})
                        doc["muted_all"] = bool(loaded.get("muted_all", False))
                except Exception:
                    pass

            if op == "complete":
                if tip_id not in doc["completed"]:
                    doc["completed"].append(tip_id)
            elif op == "mute":
                if tip_id not in doc["muted"]:
                    doc["muted"].append(tip_id)
            elif op == "skip":
                sk = list(doc["skipped_by_date"].get(day_key) or [])
                if tip_id not in sk:
                    sk.append(tip_id)
                # Keep only recent 7 date keys to avoid unbounded growth
                doc["skipped_by_date"][day_key] = sk
                keys = sorted(doc["skipped_by_date"].keys())[-7:]
                doc["skipped_by_date"] = {k: doc["skipped_by_date"][k] for k in keys}
            elif op == "mute_all":
                doc["muted_all"] = True
            elif op == "unmute_all":
                doc["muted_all"] = False
            elif op == "reset":
                doc = {"completed": [], "muted": [], "skipped_by_date": {}, "muted_all": False}

            data = (json.dumps(doc, indent=2) + "\n").encode("utf-8")
            _atomic_write_bytes(self.tips_state_path, data)
            return {
                "ok": True,
                "op": op,
                "tip_id": tip_id,
                "muted_all": doc["muted_all"],
                "completed_count": len(doc["completed"]),
            }

    # ------------------------------------------------------------------ #
    # Audit log I/O (private; never leak internal paths on read)
    # ------------------------------------------------------------------ #

    def _append_audit_locked(self, record: dict[str, Any]) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        # Never write raw filesystem paths under user's home if avoidable; keep target_label/backup masked.
        # For internal undo fidelity of temp-dir tests and real paths, resolve via target_path_rel or internal mapping:
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self.audit_log_path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def _read_audit_locked(self) -> tuple[list[dict[str, Any]], set[str]]:
        if not self.audit_log_path.exists():
            return [], set()
        entries: list[dict[str, Any]] = []
        undone_ids: set[str] = set()
        for line in self.audit_log_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            if "undo_of" in obj:
                undone_ids.add(str(obj["undo_of"]))
            elif "id" in obj:
                entries.append(obj)
        return entries, undone_ids


class GhStatusCache:
    """Opt-in 5-minute cached GitHub CLI PR & CI checker for v3.4 Repos tab."""

    TTL_SEC = 300.0

    def __init__(
        self,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        gh_resolver: Callable[[], str | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.runner = runner
        self.gh_resolver = gh_resolver or (lambda: shutil.which("gh"))
        self.clock = clock
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def check(self, git_repos: list[dict[str, Any]], force: bool = False) -> dict[str, Any]:
        gh_bin = self.gh_resolver()
        if not gh_bin:
            return {
                "gh_available": False,
                "repos": {},
                "message": "GitHub CLI (gh) not found on PATH.",
                "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
            }

        now_m = self.clock()
        out_repos: dict[str, Any] = {}
        for r in git_repos or []:
            slug = str(r.get("remote_slug") or "").strip()
            rname = str(r.get("name") or "")
            if not slug or not rname:
                continue
            with self._lock:
                cached = self._cache.get(slug)
            if cached and not force and (now_m - cached[0]) < self.TTL_SEC:
                out_repos[rname] = {**cached[1], "cached": True}
                continue

            prs: list[dict[str, Any]] = []
            ci: dict[str, Any] | None = None
            err = ""
            try:
                rp = self.runner(
                    [gh_bin, "pr", "list", "--repo", slug, "--state", "open", "--limit", "5", "--json", "number,title,headRefName,url"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5.0,
                )
                if rp.returncode == 0:
                    parsed = json.loads(rp.stdout or "[]")
                    if isinstance(parsed, list):
                        prs = parsed[:5]
                else:
                    err = (rp.stderr or rp.stdout or "gh error").strip()[:120]

                rr = self.runner(
                    [gh_bin, "run", "list", "--repo", slug, "--limit", "1", "--json", "status,conclusion,name,headBranch,url"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5.0,
                )
                if rr.returncode == 0:
                    r_parsed = json.loads(rr.stdout or "[]")
                    if isinstance(r_parsed, list) and r_parsed:
                        ci = r_parsed[0]
            except Exception as exc:
                err = str(exc)[:120]

            entry = {
                "remote_slug": slug,
                "open_prs": len(prs),
                "prs": prs,
                "ci": ci,
                "error": err,
                "cached": False,
            }
            with self._lock:
                self._cache[slug] = (self.clock(), entry)
            out_repos[rname] = entry

        return {
            "gh_available": True,
            "repos": out_repos,
            "checked_at": datetime.datetime.now().strftime("%H:%M:%S"),
        }
