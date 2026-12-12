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
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

COACH_RULES_HEADING = "## AGY Dashboard Coach Rules"
CARD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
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
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime.datetime] | None = None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.gemini_md_path = Path(gemini_md_path)
        self.skill_roots = {k: Path(v) for k, v in skill_roots.items()}
        self.card_lookup = card_lookup or (lambda _cid: None)
        self.usage_provider = usage_provider or (lambda: {"gemini": {}, "claude": {}})
        self.clock = clock
        self.wall_clock = wall_clock or _default_wall_clock

        self.quota_config_path = self.state_dir / "quota_config.json"
        self.tips_state_path = self.state_dir / "tips_state.json"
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

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def preview(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(action, str) or not action.strip():
            raise ActionError(400, "invalid_params", "action must be a non-empty string.")
        if not isinstance(params, dict):
            raise ActionError(400, "invalid_params", "params must be a JSON object.")

        if action == "git.commit":
            raise ActionError(501, "not_implemented", "git.commit is reserved for v3.4.")
        if action == "coach.apply_rule":
            record = self._preview_apply_rule(params)
        elif action in ("skill.disable", "skill.enable"):
            record = self._preview_skill_toggle(action, params)
        elif action == "quota.set":
            record = self._preview_quota_set(params)
        elif action == "quota.calibrate":
            record = self._preview_quota_calibrate(params)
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
        raise ActionError(400, "unsupported_undo", f"Unsupported file action '{act}'.")

    def _resolve_move_dirs(self, entry: dict[str, Any]) -> tuple[Path, Path]:
        meta = entry.get("meta") or {}
        source = meta.get("source")
        slug = meta.get("slug")
        if source not in ("Personal", "Community Pack") or not isinstance(slug, str) or ".." in slug or not SLUG_RE.match(slug):
            raise ActionError(400, "unsupported_undo", "Invalid skill move metadata in audit log.")
        active_dir = self.skill_roots[source] / slug
        disabled_dir = Path(str(self.skill_roots[source]) + "-disabled") / slug
        if entry.get("action") == "skill.disable":
            return active_dir, disabled_dir
        if entry.get("action") == "skill.enable":
            return disabled_dir, active_dir
        raise ActionError(400, "unsupported_undo", f"Unsupported move action '{entry.get('action')}'.")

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
            if kind == "file_write":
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
                        if entry.get("kind") == "file_write":
                            tpath = self._resolve_file_target(entry)
                            cur_sha = _sha256_bytes(tpath.read_bytes()) if tpath.is_file() else "absent"
                            can_undo = cur_sha == entry.get("after_sha")
                        elif entry.get("kind") == "folder_move":
                            src_dir, dst_dir = self._resolve_move_dirs(entry)
                            can_undo = dst_dir.is_dir() and not src_dir.exists()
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
