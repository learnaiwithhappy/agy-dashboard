#!/usr/bin/env python3
"""
AGY Dashboard v4.3 — Native `agy` CLI Wrapper & Live Quota Cache.
Zero external dependencies (Python 3 stdlib only).

Safely wraps read-only and allowlisted mutating `agy` CLI subcommands:
  - `agy usage --json` (cached via QuotaSyncCache; never blocks /api/refresh)
  - `agy models`
  - `agy conversations list`
  - `agy mcp enable|disable <server>`
  - `agy plugin enable|disable <name>`
  - `agy conversations compact --dry-run|--yes|--undo <id...>`
"""

from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from pty_bridge import CONVERSATION_RE, resolve_agy_binary

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CONV_HEADER_RE = re.compile(
    r"Saved conversations:\s*(\d+)\s*(?:\(\s*total\s+([^)]+?)\s*\))?",
    re.I,
)
_CONV_ROW_RE = re.compile(
    r"^([0-9A-Fa-f][0-9A-Fa-f-]{7,63})\s+([0-9]+(?:\.[0-9]+)?\s*(?:B|KB|MB|GB|TB))\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+(\S+)\s*(.*)$"
)
_SIZE_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(B|KB|MB|GB|TB)\s*$", re.I)
_SIZE_MULTIPLIERS = {
    "B": 1,
    "KB": 1024,
    "MB": 1024 ** 2,
    "GB": 1024 ** 3,
    "TB": 1024 ** 4,
}


class AgyCliError(Exception):
    """Structured CLI error mapped to an HTTP status code and JSON body."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _parse_iso_utc(ts_str: str) -> datetime.datetime | None:
    if not isinstance(ts_str, str) or not ts_str.strip():
        return None
    try:
        dt = datetime.datetime.fromisoformat(ts_str.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        return None


def _size_to_bytes(size_str: str) -> int:
    m = _SIZE_RE.match(size_str or "")
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2).upper()
    return int(round(val * _SIZE_MULTIPLIERS.get(unit, 1)))


def validate_slug(name: Any, field: str = "name") -> str:
    """Validate an MCP server or plugin identifier strictly."""
    if not isinstance(name, str) or ".." in name or not SLUG_RE.match(name):
        raise AgyCliError(
            400,
            f"invalid_{field}",
            f"{field} must match ^[A-Za-z0-9][A-Za-z0-9._-]{{0,63}}$ without '..'.",
        )
    return name


def validate_conversation_ids(ids: Any) -> list[str]:
    """Validate a list of 1..20 unique conversation UUIDs."""
    if not isinstance(ids, list) or not (1 <= len(ids) <= 20):
        raise AgyCliError(400, "invalid_params", "ids must be a list of 1 to 20 conversation IDs.")
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in ids:
        if not isinstance(raw, str):
            raise AgyCliError(400, "invalid_params", "Each conversation ID must be a string.")
        cid = raw.strip()
        if not cid or cid.startswith("-") or not CONVERSATION_RE.match(cid):
            raise AgyCliError(400, "invalid_conversation_id", f"Invalid conversation ID '{cid}'.")
        key = cid.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(cid)
    return cleaned


def format_reset_countdown(reset_time_iso: str, now_utc: datetime.datetime | None = None) -> str:
    """Format a compact countdown string from an ISO UTC reset timestamp."""
    dt = _parse_iso_utc(reset_time_iso)
    if dt is None:
        return ""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    delta_sec = int((dt - now.astimezone(datetime.timezone.utc)).total_seconds())
    if delta_sec <= 0:
        return "Resetting soon"
    if delta_sec >= 86400:
        days = delta_sec // 86400
        hours = (delta_sec % 86400) // 3600
        return f"{days}d {hours}h"
    if delta_sec >= 3600:
        hours = delta_sec // 3600
        mins = (delta_sec % 3600) // 60
        return f"{hours}h {mins}m"
    mins = max(1, delta_sec // 60)
    return f"{mins}m"


def parse_usage_json(raw_stdout: str) -> dict[str, dict[str, Any]]:
    """Parse `agy usage --json` stdout into sanitized Gemini and Claude quota buckets."""
    text = (raw_stdout or "").strip()
    if not text:
        raise AgyCliError(502, "quota_parse_failed", "Empty response from `agy usage --json`.")

    doc: Any = None
    try:
        doc = json.loads(text)
    except ValueError:
        brace_idx = text.find("{")
        if brace_idx != -1:
            try:
                doc = json.loads(text[brace_idx:])
            except ValueError:
                doc = None
    if not isinstance(doc, dict):
        raise AgyCliError(502, "quota_parse_failed", "Could not parse JSON output from `agy usage --json`.")

    groups = ((doc.get("command") or {}).get("data") or {}).get("groups")
    if not isinstance(groups, list):
        raise AgyCliError(502, "quota_parse_failed", "Missing command.data.groups in `agy usage --json` output.")

    pools: dict[str, dict[str, Any]] = {"gemini": {}, "claude": {}}
    bucket_count = 0

    for grp in groups:
        if not isinstance(grp, dict):
            continue
        gname = str(grp.get("name") or "").lower()
        buckets = grp.get("buckets")
        if not isinstance(buckets, list):
            continue

        for bkt in buckets:
            if not isinstance(bkt, dict):
                continue
            bid = str(bkt.get("id") or "").strip()
            bid_low = bid.lower()
            win_raw = str(bkt.get("window") or "").strip().lower()

            if "gemini" in gname or bid_low.startswith("gemini"):
                pool_key = "gemini"
            elif "claude" in gname or "gpt" in gname or bid_low.startswith("3p-"):
                pool_key = "claude"
            else:
                continue

            if win_raw == "5h" or "5h" in bid_low:
                win_key = "5h"
            elif win_raw in ("weekly", "7d") or "weekly" in bid_low:
                win_key = "7d"
            else:
                continue

            try:
                rem_frac = float(bkt.get("remaining_fraction"))
            except (TypeError, ValueError):
                continue
            rem_clamped = max(0.0, min(1.0, rem_frac))
            rem_pct = round(rem_clamped * 100.0, 1)
            used_pct = round((1.0 - rem_clamped) * 100.0, 1)
            reset_time = str(bkt.get("reset_time") or "").strip()

            pools[pool_key][win_key] = {
                "bucket_id": bid or f"{pool_key}-{win_key}",
                "remaining_pct": rem_pct,
                "used_pct": used_pct,
                "reset_time": reset_time,
            }
            bucket_count += 1

    if bucket_count == 0:
        raise AgyCliError(502, "quota_parse_failed", "No recognized quota buckets found in `agy usage --json`.")
    return pools


class QuotaSyncCache:
    """Thread-safe 10-minute cache for `agy usage --json` (never called during /api/refresh)."""

    TTL_SEC = 600.0
    DEFAULT_TIMEOUT_SEC = 25.0

    def __init__(
        self,
        state_dir: Path,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        agy_resolver: Callable[[], str | None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], datetime.datetime] | None = None,
        timeout: float = DEFAULT_TIMEOUT_SEC,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.cache_path = self.state_dir / "live_quota_sync.json"
        self.runner = runner
        self.agy_resolver = agy_resolver or resolve_agy_binary
        self.clock = clock
        self.wall_clock = wall_clock or (lambda: datetime.datetime.now(datetime.timezone.utc))
        self.timeout = float(timeout)
        self._lock = threading.Lock()
        self._mem_mono: float | None = None
        self._mem_doc: dict[str, Any] | None = None

    def _now_utc(self) -> datetime.datetime:
        dt = self.wall_clock()
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)

    def load_cached(self) -> dict[str, Any] | None:
        if not self.cache_path.is_file():
            return None
        try:
            doc = json.loads(self.cache_path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return None
        if not isinstance(doc, dict) or not isinstance(doc.get("pools"), dict):
            return None
        return doc

    def sync(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            now_m = self.clock()
            if not force:
                if self._mem_doc is not None and self._mem_mono is not None and (now_m - self._mem_mono) < self.TTL_SEC:
                    return {**self._mem_doc, "cached": True, "ok": True}
                disk_doc = self.load_cached()
                if disk_doc is not None:
                    synced_dt = _parse_iso_utc(str(disk_doc.get("synced_at") or ""))
                    if synced_dt is not None:
                        age_sec = (self._now_utc() - synced_dt).total_seconds()
                        if 0.0 <= age_sec < self.TTL_SEC:
                            self._mem_doc = disk_doc
                            self._mem_mono = now_m
                            return {**disk_doc, "cached": True, "ok": True}

            agy_bin = self.agy_resolver()
            if not agy_bin:
                raise AgyCliError(
                    503,
                    "agy_unavailable",
                    "Antigravity CLI (agy) not found on PATH or LocalAppData.",
                )

            try:
                res = self.runner(
                    [agy_bin, "usage", "--json"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise AgyCliError(
                    504,
                    "quota_sync_timeout",
                    f"`agy usage --json` timed out after {int(self.timeout)}s.",
                ) from exc
            except OSError as exc:
                raise AgyCliError(502, "quota_sync_failed", f"Failed to run `agy usage --json`: {exc}") from exc

            if res.returncode != 0:
                msg = (res.stderr or res.stdout or "agy usage failed").strip()[:220]
                raise AgyCliError(502, "quota_sync_failed", msg)

            pools = parse_usage_json(res.stdout or "")
            synced_at = self._now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
            doc = {
                "version": 1,
                "source": "agy usage --json",
                "synced_at": synced_at,
                "pools": pools,
            }
            _atomic_write_json(self.cache_path, doc)
            self._mem_doc = doc
            self._mem_mono = self.clock()
            return {**doc, "cached": False, "ok": True}


def overlay_live_quota(
    window_cards: list[dict[str, Any]],
    claude_window_cards: list[dict[str, Any]],
    quota_meta: dict[str, Any],
    live_doc: dict[str, Any] | None,
    warn_pct: float = 70.0,
    crit_pct: float = 85.0,
    now_utc: datetime.datetime | None = None,
) -> None:
    """Overlay cached `live_quota_sync.json` onto window cards without running subprocesses."""
    if not isinstance(live_doc, dict) or not isinstance(live_doc.get("pools"), dict):
        quota_meta["live_sync"] = None
        return

    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    now = now.astimezone(datetime.timezone.utc)

    synced_at = str(live_doc.get("synced_at") or "").strip()
    synced_dt = _parse_iso_utc(synced_at)
    if synced_dt is None:
        quota_meta["live_sync"] = None
        return

    age_mins = max(0, int((now - synced_dt).total_seconds() // 60))
    stale = age_mins > 360
    quota_meta["live_sync"] = {
        "synced_at": synced_at,
        "age_mins": age_mins,
        "stale": stale,
        "source": str(live_doc.get("source") or "agy usage --json"),
    }
    if stale:
        return

    pools = live_doc["pools"]
    for cards, pool_key in ((window_cards, "gemini"), (claude_window_cards, "claude")):
        pool_buckets = pools.get(pool_key)
        if not isinstance(pool_buckets, dict):
            continue
        for card in cards:
            win_key = str(card.get("key") or "")
            bucket = pool_buckets.get(win_key)
            if not isinstance(bucket, dict):
                continue
            reset_time = str(bucket.get("reset_time") or "").strip()
            if reset_time:
                reset_dt = _parse_iso_utc(reset_time)
                if reset_dt is not None and reset_dt <= now:
                    continue
            used_pct = float(bucket.get("used_pct", 0.0))
            rem_pct = float(bucket.get("remaining_pct", max(0.0, 100.0 - used_pct)))
            card["pct"] = round(used_pct, 1)
            card["live_synced"] = True
            card["live_remaining_pct"] = round(rem_pct, 1)
            card["reset_time"] = reset_time
            card["reset_in"] = format_reset_countdown(reset_time, now_utc=now)
            card["status"] = (
                "critical"
                if used_pct >= crit_pct
                else ("warn" if used_pct >= warn_pct else "healthy")
            )


def parse_models_output(raw_stdout: str) -> list[dict[str, str]]:
    """Parse tab-separated model lines from `agy models`."""
    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in (raw_stdout or "").splitlines():
        if "\t" not in line:
            continue
        raw_id, raw_label = line.split("\t", 1)
        mid = raw_id.strip()
        label = raw_label.strip()
        if not mid or not label or mid in seen:
            continue
        seen.add(mid)
        models.append({"id": mid, "label": label})
    return models


def list_agy_models(
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    agy_resolver: Callable[[], str | None] | None = None,
    timeout: float = 15.0,
) -> list[dict[str, str]]:
    """Run `agy models` on demand and return the parsed allowlist."""
    resolve_fn = agy_resolver or resolve_agy_binary
    agy_bin = resolve_fn()
    if not agy_bin:
        raise AgyCliError(503, "agy_unavailable", "Antigravity CLI (agy) not found on PATH or LocalAppData.")
    try:
        res = runner(
            [agy_bin, "models"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise AgyCliError(504, "models_timeout", f"`agy models` timed out after {int(timeout)}s.") from exc
    except OSError as exc:
        raise AgyCliError(502, "models_failed", f"Failed to run `agy models`: {exc}") from exc
    if res.returncode != 0:
        msg = (res.stderr or res.stdout or "agy models failed").strip()[:200]
        raise AgyCliError(502, "models_failed", msg)
    return parse_models_output(res.stdout or "")


def parse_conversations_list(raw_stdout: str) -> dict[str, Any]:
    """Parse `agy conversations list` output into structured entries."""
    lines = (raw_stdout or "").splitlines()
    total_count = 0
    total_size = "0 B"
    conversations: list[dict[str, Any]] = []

    for line in lines:
        s = line.strip()
        if not s:
            continue
        hm = _CONV_HEADER_RE.search(s)
        if hm:
            total_count = int(hm.group(1))
            if hm.group(2):
                total_size = hm.group(2).strip()
            continue
        rm = _CONV_ROW_RE.match(s)
        if not rm:
            continue
        cid = rm.group(1).strip()
        size_str = re.sub(r"\s+", " ", rm.group(2).strip())
        modified = rm.group(3).strip()
        status = rm.group(4).strip()
        title = rm.group(5).strip() or "(untitled)"
        conversations.append({
            "id": cid,
            "short_id": cid[:8],
            "size": size_str,
            "size_bytes": _size_to_bytes(size_str),
            "modified": modified,
            "status": status,
            "title": title,
            "compactable": status.lower() == "idle",
        })

    if total_count == 0 and conversations:
        total_count = len(conversations)
    return {
        "total_count": total_count,
        "total_size": total_size,
        "conversations": conversations,
    }


def list_idle_conversations(
    limit: int = 20,
    sort: str = "size",
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    agy_resolver: Callable[[], str | None] | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """List saved Antigravity conversations sorted by size or age."""
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        lim = 20
    lim = max(1, min(100, lim))
    sort_key = sort if sort in ("size", "age") else "size"

    resolve_fn = agy_resolver or resolve_agy_binary
    agy_bin = resolve_fn()
    if not agy_bin:
        return {
            "ok": False,
            "agy_available": False,
            "total_count": 0,
            "total_size": "0 B",
            "conversations": [],
            "message": "Antigravity CLI (agy) not found on PATH or LocalAppData.",
        }

    try:
        res = runner(
            [agy_bin, "conversations", "list", "--limit", str(lim), "--sort", sort_key],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise AgyCliError(
            504,
            "conversations_list_timeout",
            f"`agy conversations list` timed out after {int(timeout)}s.",
        ) from exc
    except OSError as exc:
        raise AgyCliError(
            502,
            "conversations_list_failed",
            f"Failed to run `agy conversations list`: {exc}",
        ) from exc

    if res.returncode != 0:
        msg = (res.stderr or res.stdout or "agy conversations list failed").strip()[:200]
        raise AgyCliError(502, "conversations_list_failed", msg)

    parsed = parse_conversations_list(res.stdout or "")
    return {
        "ok": True,
        "agy_available": True,
        "limit": lim,
        "sort": sort_key,
        **parsed,
    }


def _run_validated_subcmd(
    argv: list[str],
    runner: Callable[..., subprocess.CompletedProcess[str]],
    err_code: str,
    timeout: float,
) -> str:
    try:
        res = runner(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise AgyCliError(504, f"{err_code}_timeout", f"Command timed out after {int(timeout)}s.") from exc
    except OSError as exc:
        raise AgyCliError(502, err_code, f"Failed to execute command: {exc}") from exc

    combined = "\n".join(part for part in ((res.stdout or "").strip(), (res.stderr or "").strip()) if part)
    if res.returncode != 0:
        raise AgyCliError(502, err_code, (combined or f"Command exited with code {res.returncode}")[:240])
    return combined


def run_mcp_toggle(
    server: str,
    enabled: bool,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    agy_resolver: Callable[[], str | None] | None = None,
    timeout: float = 10.0,
) -> str:
    srv = validate_slug(server, "server")
    resolve_fn = agy_resolver or resolve_agy_binary
    agy_bin = resolve_fn()
    if not agy_bin:
        raise AgyCliError(503, "agy_unavailable", "Antigravity CLI (agy) not found on PATH or LocalAppData.")
    verb = "enable" if enabled else "disable"
    return _run_validated_subcmd([agy_bin, "mcp", verb, srv], runner, f"mcp_{verb}_failed", timeout)


def run_plugin_toggle(
    plugin: str,
    enabled: bool,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    agy_resolver: Callable[[], str | None] | None = None,
    timeout: float = 10.0,
) -> str:
    plug = validate_slug(plugin, "plugin")
    resolve_fn = agy_resolver or resolve_agy_binary
    agy_bin = resolve_fn()
    if not agy_bin:
        raise AgyCliError(503, "agy_unavailable", "Antigravity CLI (agy) not found on PATH or LocalAppData.")
    verb = "enable" if enabled else "disable"
    return _run_validated_subcmd([agy_bin, "plugin", verb, plug], runner, f"plugin_{verb}_failed", timeout)


def run_conversations_compact(
    ids: list[str],
    dry_run: bool = False,
    undo: bool = False,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    agy_resolver: Callable[[], str | None] | None = None,
    timeout: float = 30.0,
) -> str:
    clean_ids = validate_conversation_ids(ids)
    resolve_fn = agy_resolver or resolve_agy_binary
    agy_bin = resolve_fn()
    if not agy_bin:
        raise AgyCliError(503, "agy_unavailable", "Antigravity CLI (agy) not found on PATH or LocalAppData.")
    if dry_run and undo:
        raise AgyCliError(400, "invalid_params", "dry_run and undo cannot both be True.")
    flag = "--dry-run" if dry_run else ("--undo" if undo else "--yes")
    return _run_validated_subcmd(
        [agy_bin, "conversations", "compact", flag, *clean_ids],
        runner,
        "conversations_compact_failed",
        timeout,
    )
