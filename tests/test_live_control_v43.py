"""Unit and HTTP security tests for AGY Dashboard v4.3 (Native `agy` CLI Live Control & SSE Watcher)."""

from __future__ import annotations

import datetime
import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import actions  # noqa: E402
import agy_cli  # noqa: E402
import agy_dashboard  # noqa: E402
import collectors  # noqa: E402
import sse_watcher  # noqa: E402
from test_actions import _dispatch  # noqa: E402


SAMPLE_USAGE_JSON = json.dumps({
    "conversation_id": "",
    "status": "SUCCESS",
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "window": "weekly",
                            "remaining_fraction": 0.43,
                            "reset_time": "2026-12-12T21:53:25Z",
                        },
                        {
                            "id": "gemini-5h",
                            "window": "5h",
                            "remaining_fraction": 0.76,
                            "reset_time": "2026-12-12T19:58:42Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "buckets": [
                        {
                            "id": "3p-weekly",
                            "window": "weekly",
                            "remaining_fraction": 0.12,
                            "reset_time": "2026-12-18T05:55:54Z",
                        },
                        {
                            "id": "3p-5h",
                            "window": "5h",
                            "remaining_fraction": 0.37,
                            "reset_time": "2026-12-12T21:30:03Z",
                        },
                    ],
                },
            ]
        },
    },
})

SAMPLE_MODELS_OUT = (
    "Fetching available models...\n"
    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
    "gemini-pro-orchestrator\tOrchestrator (Carbon)\n"
    "claude-sonnet-5-5-medium\tClaude Sonnet 5.5 (Medium)\n"
)

SAMPLE_CONV_LIST_OUT = (
    "Saved conversations: 683 (total 4.34 GB)\n\n"
    "ID                                    SIZE      MODIFIED          STATUS  TITLE\n"
    "ca250516-ac2b-4729-973c-73044ca19fd5  201.8 MB  2026-09-20 21:58  idle    Resuming App Development\n"
    "e342ab41-6cfa-4008-88e4-5d4b21bf7a08  161.5 MB  2026-12-01 02:43  active  (untitled)\n"
)


class AgyCliQuotaAndParsingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / ".agy-dashboard"
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_parse_usage_json_with_banner_and_format_countdown(self) -> None:
        noisy_stdout = "I1212 server started\n" + SAMPLE_USAGE_JSON
        pools = agy_cli.parse_usage_json(noisy_stdout)
        self.assertEqual(pools["gemini"]["5h"]["remaining_pct"], 76.0)
        self.assertEqual(pools["gemini"]["5h"]["used_pct"], 24.0)
        self.assertEqual(pools["gemini"]["7d"]["used_pct"], 57.0)
        self.assertEqual(pools["claude"]["7d"]["remaining_pct"], 12.0)
        self.assertEqual(pools["claude"]["7d"]["used_pct"], 88.0)

        now = datetime.datetime(2026, 12, 12, 17, 16, 0, tzinfo=datetime.timezone.utc)
        self.assertEqual(agy_cli.format_reset_countdown("2026-12-12T19:58:42Z", now_utc=now), "2h 42m")
        self.assertEqual(agy_cli.format_reset_countdown("2026-12-18T05:55:54Z", now_utc=now), "5d 12h")
        self.assertEqual(agy_cli.format_reset_countdown("2026-12-12T17:10:00Z", now_utc=now), "Resetting soon")

    def test_quota_sync_cache_ttl_force_timeout_and_missing_binary(self) -> None:
        calls: list[list[str]] = []
        now_m = [100.0]
        now_dt = datetime.datetime(2026, 12, 12, 17, 0, 0, tzinfo=datetime.timezone.utc)

        def fake_runner(cmd, **_kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, SAMPLE_USAGE_JSON, "")

        cache = agy_cli.QuotaSyncCache(
            state_dir=self.state_dir,
            runner=fake_runner,
            agy_resolver=lambda: "C:/agy/agy.exe",
            clock=lambda: now_m[0],
            wall_clock=lambda: now_dt,
        )
        first = cache.sync(force=False)
        self.assertTrue(first["ok"])
        self.assertFalse(first["cached"])
        self.assertEqual(len(calls), 1)
        self.assertTrue((self.state_dir / "live_quota_sync.json").is_file())

        # Within 10-min TTL -> cache hit, no extra CLI invocation
        now_m[0] = 350.0
        second = cache.sync(force=False)
        self.assertTrue(second["cached"])
        self.assertEqual(len(calls), 1)

        # Force bypasses cache
        third = cache.sync(force=True)
        self.assertFalse(third["cached"])
        self.assertEqual(len(calls), 2)

        # Missing binary -> 503
        missing = agy_cli.QuotaSyncCache(self.state_dir / "other", agy_resolver=lambda: None)
        with self.assertRaises(agy_cli.AgyCliError) as ctx_miss:
            missing.sync(force=True)
        self.assertEqual(ctx_miss.exception.status, 503)

        # Timeout -> 504
        def slow_runner(cmd, **_kw):
            raise subprocess.TimeoutExpired(cmd, 25.0)

        timed = agy_cli.QuotaSyncCache(
            self.state_dir / "other2",
            runner=slow_runner,
            agy_resolver=lambda: "C:/agy/agy.exe",
        )
        with self.assertRaises(agy_cli.AgyCliError) as ctx_to:
            timed.sync(force=True)
        self.assertEqual(ctx_to.exception.status, 504)

    def test_overlay_live_quota_stale_expired_and_non_blocking_refresh(self) -> None:
        now = datetime.datetime(2026, 12, 12, 17, 16, 0, tzinfo=datetime.timezone.utc)
        live_doc = {
            "version": 1,
            "source": "agy usage --json",
            "synced_at": "2026-12-12T17:10:00Z",
            "pools": agy_cli.parse_usage_json(SAMPLE_USAGE_JSON),
        }
        win_cards = [
            {"key": "5h", "used": 4.2, "limit": 22.03, "remaining": 17.83, "pct": 19.1, "status": "healthy"},
            {"key": "24h", "used": 9.0, "limit": 88.12, "remaining": 79.12, "pct": 10.2, "status": "healthy"},
            {"key": "7d", "used": 200.0, "limit": 634.4, "remaining": 434.4, "pct": 31.5, "status": "healthy"},
        ]
        claude_cards = [
            {"key": "5h", "used_tokens": 1200, "limit_tokens": None, "remaining_tokens": None, "pct": None, "status": "uncalibrated"},
            {"key": "7d", "used_tokens": 9000, "limit_tokens": None, "remaining_tokens": None, "pct": None, "status": "uncalibrated"},
        ]
        qmeta: dict = {}
        agy_cli.overlay_live_quota(win_cards, claude_cards, qmeta, live_doc, now_utc=now)
        self.assertEqual(win_cards[0]["pct"], 24.0)
        self.assertEqual(win_cards[0]["reset_in"], "2h 42m")
        self.assertTrue(win_cards[0]["live_synced"])
        self.assertEqual(win_cards[1]["pct"], 10.2)  # 24h stays transcript-based
        self.assertEqual(claude_cards[1]["pct"], 88.0)
        self.assertEqual(claude_cards[1]["status"], "critical")
        self.assertEqual(claude_cards[1]["limit_tokens"], None)

        # Past-reset bucket is ignored
        expired_doc = {
            "version": 1,
            "synced_at": "2026-12-12T17:15:00Z",
            "pools": {"gemini": {"5h": {"used_pct": 99.0, "remaining_pct": 1.0, "reset_time": "2026-12-12T17:00:00Z"}}},
        }
        fresh_cards = [{"key": "5h", "pct": 15.0, "status": "healthy"}]
        agy_cli.overlay_live_quota(fresh_cards, [], {}, expired_doc, now_utc=now)
        self.assertNotIn("live_synced", fresh_cards[0])
        self.assertEqual(fresh_cards[0]["pct"], 15.0)

        # Stale (>6h) snapshot does not overwrite window cards
        stale_doc = {
            "version": 1,
            "synced_at": "2026-12-12T08:00:00Z",
            "pools": live_doc["pools"],
        }
        stale_meta: dict = {}
        agy_cli.overlay_live_quota(fresh_cards, [], stale_meta, stale_doc, now_utc=now)
        self.assertTrue(stale_meta["live_sync"]["stale"])
        self.assertEqual(fresh_cards[0]["pct"], 15.0)

        # /api/refresh reads cached file only and never runs subprocess.run for agy usage
        sync_file = self.state_dir / "live_quota_sync.json"
        sync_file.write_text(
            json.dumps({
                "version": 1,
                "source": "agy usage --json",
                "synced_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "pools": {
                    "gemini": {
                        "5h": {"used_pct": 33.0, "remaining_pct": 67.0, "reset_time": ""},
                    }
                },
            }),
            encoding="utf-8",
        )
        with mock.patch.object(collectors, "HOME", self.root), \
             mock.patch.object(collectors, "AGY_STATE_DIR", self.state_dir), \
             mock.patch.object(collectors, "BRAIN_DIR", self.root / "brain"), \
             mock.patch.object(collectors, "CLI_LOG_DIR", self.root / "log"), \
             mock.patch.object(collectors, "QUOTA_CONFIG_PATH", self.root / "no_q.json"), \
             mock.patch.object(collectors, "MCP_CONFIG_PATH", self.root / "no_mcp.json"), \
             mock.patch.object(collectors, "PLUGINS_DIR", self.root / "plugins"), \
             mock.patch.object(collectors, "LIVE_QUOTA_SYNC_PATH", sync_file), \
             mock.patch.object(collectors, "collect_git_health", return_value=[]):
            handler_cls = agy_dashboard.make_handler(port=8765, token="t-v43")
            with mock.patch("subprocess.run") as sub_mock:
                code, _hdrs, body = _dispatch(
                    handler_cls,
                    b"GET /api/refresh HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n",
                )
            sub_mock.assert_not_called()
        self.assertEqual(code, 200)
        pl = json.loads(body)
        w5 = next(w for w in pl["windows"] if w["key"] == "5h")
        self.assertTrue(w5["live_synced"])
        self.assertEqual(w5["pct"], 33.0)

    def test_models_and_idle_conversations_parsing_and_gates(self) -> None:
        models = agy_cli.parse_models_output(SAMPLE_MODELS_OUT)
        self.assertEqual(len(models), 3)
        self.assertEqual(models[1], {"id": "gemini-pro-orchestrator", "label": "Orchestrator (Carbon)"})

        parsed_convs = agy_cli.parse_conversations_list(SAMPLE_CONV_LIST_OUT)
        self.assertEqual(parsed_convs["total_count"], 683)
        self.assertEqual(parsed_convs["total_size"], "4.34 GB")
        self.assertTrue(parsed_convs["conversations"][0]["compactable"])
        self.assertFalse(parsed_convs["conversations"][1]["compactable"])

        fake_convs = lambda limit=20, sort="size": {"ok": True, "agy_available": True, "limit": limit, "sort": sort, **parsed_convs}
        fake_qcache = mock.Mock()
        fake_qcache.sync.return_value = {"ok": True, "cached": False, "pools": {}}
        engine = actions.ActionEngine(self.state_dir, self.root / "GEMINI.md", {})
        token = "v43-gate-tok"
        handler_cls = agy_dashboard.make_handler(
            port=8765,
            token=token,
            engine=engine,
            quota_syncer=fake_qcache,
            conversations_lister=fake_convs,
        )

        # GET /api/conversations/idle requires X-AGY-Token
        c_unauth, _, _ = _dispatch(
            handler_cls,
            b"GET /api/conversations/idle HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(c_unauth, 403)

        c_ok, _, b_ok = _dispatch(
            handler_cls,
            f"GET /api/conversations/idle?limit=5&sort=age HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nX-AGY-Token: {token}\r\nConnection: close\r\n\r\n".encode(),
        )
        self.assertEqual(c_ok, 200)
        self.assertEqual(json.loads(b_ok)["sort"], "age")

        # POST /api/quota/sync gate
        c_get, _, _ = _dispatch(
            handler_cls,
            b"GET /api/quota/sync HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(c_get, 405)

        c_bad_orig, _, _ = _dispatch(
            handler_cls,
            f"POST /api/quota/sync HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nOrigin: https://evil.test\r\nContent-Type: application/json\r\nContent-Length: 2\r\nX-AGY-Token: {token}\r\nConnection: close\r\n\r\n{{}}".encode(),
        )
        self.assertEqual(c_bad_orig, 403)

        c_sync, _, b_sync = _dispatch(
            handler_cls,
            f"POST /api/quota/sync HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nOrigin: http://127.0.0.1:8765\r\nContent-Type: application/json\r\nContent-Length: 14\r\nX-AGY-Token: {token}\r\nConnection: close\r\n\r\n{{\"force\":true}}".encode(),
        )
        self.assertEqual(c_sync, 200)
        self.assertTrue(json.loads(b_sync)["ok"])
        fake_qcache.sync.assert_called_once_with(force=True)


class ActionEngineV43Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / ".agy-dashboard"
        self.cfg_dir = self.root / ".gemini" / "config"
        self.plugins_dir = self.cfg_dir / "plugins"
        (self.plugins_dir / "stitch").mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.gemini_md = self.cfg_dir / "GEMINI.md"
        self.gemini_md.write_text("# Rules\n", encoding="utf-8")

        self.secret = "TOP_SECRET_MCP_TOKEN_9876"
        self.mcp_cfg = self.cfg_dir / "mcp_config.json"
        self.mcp_cfg.write_text(
            json.dumps({
                "mcpServers": {
                    "playwright": {
                        "command": "npx",
                        "args": ["-y", "@playwright/mcp@latest", f"--token={self.secret}"],
                        "env": {"API_SECRET": self.secret},
                        "headers": {"Authorization": f"Bearer {self.secret}"},
                    }
                }
            }, indent=2),
            encoding="utf-8",
        )
        (self.cfg_dir / ".mcp_secrets.json").write_text(json.dumps({"key": self.secret}), encoding="utf-8")
        self.cfg_json = self.cfg_dir / "config.json"
        self.cfg_json.write_text(
            json.dumps({"permissions": {"secretUserSetting": self.secret}, "plugins": {"stitch": {"enabled": True}}}, indent=2),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_mcp_and_plugin_toggle_zero_secrets_backup_and_undo(self) -> None:
        def fake_mcp_toggle(server: str, enabled: bool) -> str:
            doc = json.loads(self.mcp_cfg.read_text(encoding="utf-8"))
            doc["mcpServers"][server]["disabled"] = not enabled
            self.mcp_cfg.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            return f"Updated {server}"

        def fake_plugin_toggle(plugin: str, enabled: bool) -> str:
            doc = json.loads(self.cfg_json.read_text(encoding="utf-8"))
            doc["plugins"][plugin]["enabled"] = enabled
            self.cfg_json.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            return f"Updated {plugin}"

        engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots={"Personal": self.cfg_dir / "skills"},
            mcp_config_path=self.mcp_cfg,
            plugins_config_path=self.cfg_json,
            plugins_dir=self.plugins_dir,
            mcp_toggler=fake_mcp_toggle,
            plugin_toggler=fake_plugin_toggle,
        )

        # Bad slugs rejected with 400
        for bad_slug in ("../evil", "bad space", "srv;rm"):
            with self.assertRaises(actions.ActionError) as ctx:
                engine.preview("mcp.toggle", {"server": bad_slug, "enabled": False})
            self.assertEqual(ctx.exception.status, 400)

        # Preview/apply/undo mcp.toggle with zero secret exposure
        orig_mcp_bytes = self.mcp_cfg.read_bytes()
        prev_mcp = engine.preview("mcp.toggle", {"server": "playwright", "enabled": False})
        self.assertNotIn(self.secret, json.dumps(prev_mcp))
        self.assertIn("mcpServers.playwright.disabled: true (Disabled)", prev_mcp["diff"])

        res_mcp = engine.apply(prev_mcp["preview_id"])
        self.assertTrue(json.loads(self.mcp_cfg.read_text(encoding="utf-8"))["mcpServers"]["playwright"]["disabled"])
        self.assertNotIn(self.secret, (self.state_dir / "actions.jsonl").read_text(encoding="utf-8"))
        engine.undo(res_mcp["action_id"])
        self.assertEqual(self.mcp_cfg.read_bytes(), orig_mcp_bytes)

        # External edit after apply blocks undo with 409
        prev_mcp2 = engine.preview("mcp.toggle", {"server": "playwright", "enabled": False})
        res_mcp2 = engine.apply(prev_mcp2["preview_id"])
        self.mcp_cfg.write_text(self.mcp_cfg.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with self.assertRaises(actions.ActionError) as ctx_mod:
            engine.undo(res_mcp2["action_id"])
        self.assertEqual(ctx_mod.exception.status, 409)

        # Preview/apply/undo plugin.toggle with zero secret exposure
        orig_cfg_bytes = self.cfg_json.read_bytes()
        prev_plg = engine.preview("plugin.toggle", {"plugin": "stitch", "enabled": False})
        self.assertNotIn(self.secret, json.dumps(prev_plg))
        self.assertIn("plugins.stitch.enabled: false", prev_plg["diff"])
        res_plg = engine.apply(prev_plg["preview_id"])
        self.assertFalse(json.loads(self.cfg_json.read_text(encoding="utf-8"))["plugins"]["stitch"]["enabled"])
        engine.undo(res_plg["action_id"])
        self.assertEqual(self.cfg_json.read_bytes(), orig_cfg_bytes)

    def test_conversations_compact_validation_preview_apply_undo(self) -> None:
        compact_calls: list[tuple[list[str], bool, bool]] = []

        def fake_compactor(ids: list[str], dry_run: bool = False, undo: bool = False) -> str:
            compact_calls.append((ids, dry_run, undo))
            return (
                f"Matched 1 conversation(s) to compact:\n  {ids[0]}  201.8 MB  Demo\n"
                f"Backups in {self.root}\\conversations_precompact\n"
            )

        engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots={},
            conversations_compactor=fake_compactor,
        )

        for bad_ids in ([], ["../escape"], ["--yes"]):
            with self.assertRaises(actions.ActionError) as ctx:
                engine.preview("conversations.compact", {"ids": bad_ids})
            self.assertEqual(ctx.exception.status, 400)

        cid = "ca250516-ac2b-4729-973c-73044ca19fd5"
        with mock.patch.object(collectors, "HOME", self.root):
            prev = engine.preview("conversations.compact", {"ids": [cid]})
        self.assertEqual(compact_calls[-1], ([cid], True, False))
        self.assertIn("~/conversations_precompact", prev["diff"])
        self.assertNotIn(str(self.root), prev["diff"])

        res = engine.apply(prev["preview_id"])
        self.assertEqual(compact_calls[-1], ([cid], False, False))

        engine.undo(res["action_id"])
        self.assertEqual(compact_calls[-1], ([cid], False, True))


class SseWatcherAndSnapshotV43Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.brain = self.root / "brain"
        self.state_dir = self.root / ".agy-dashboard"
        (self.brain / "11111111-2222-3333-4444-555555555555" / ".system_generated" / "logs").mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.tp = self.brain / "11111111-2222-3333-4444-555555555555" / ".system_generated" / "logs" / "transcript.jsonl"
        self.tp.write_text('{"type":"USER_INPUT"}\n', encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sse_hub_poll_detects_transcript_and_state_without_paths(self) -> None:
        hub = sse_watcher.TranscriptSseHub(self.brain, self.state_dir, poll_interval_sec=0.2, keepalive_sec=5.0)
        self.assertIsNone(hub.poll_once())

        time.sleep(0.02)
        self.tp.write_text('{"type":"USER_INPUT"}\n{"type":"PLANNER_RESPONSE"}\n', encoding="utf-8")
        evt = hub.poll_once()
        self.assertIsNotNone(evt)
        self.assertEqual(evt["reason"], "transcript")
        self.assertEqual(evt["changed"], ["transcript:11111111"])
        self.assertNotIn(str(self.root), json.dumps(evt))

        (self.state_dir / "quota_config.json").write_text("{}", encoding="utf-8")
        evt2 = hub.poll_once()
        self.assertIsNotNone(evt2)
        self.assertEqual(evt2["reason"], "state")
        self.assertEqual(evt2["changed"], ["state:quota_config.json"])

    def test_sse_endpoint_security_gates_and_live_stream(self) -> None:
        hub = sse_watcher.TranscriptSseHub(self.brain, self.state_dir, poll_interval_sec=5.0, keepalive_sec=1.0)
        engine = actions.ActionEngine(self.state_dir, self.root / "GEMINI.md", {})
        handler_cls = agy_dashboard.make_handler(port=8765, token="sse-tok", engine=engine, sse_hub=hub)

        # Bad host -> 403
        c_host, _, _ = _dispatch(
            handler_cls,
            b"GET /api/events HTTP/1.1\r\nHost: evil.example:8765\r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(c_host, 403)

        # Cross-site fetch -> 403
        c_site, _, _ = _dispatch(
            handler_cls,
            b"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nSec-Fetch-Site: cross-site\r\nConnection: close\r\n\r\n",
        )
        self.assertEqual(c_site, 403)

        # In-memory live SSE stream test: ready -> update -> shutdown exit (sandbox-safe)
        class _StreamingWfile:
            def __init__(self) -> None:
                self.lock = threading.Lock()
                self.buf = bytearray()

            def write(self, data: bytes) -> int:
                with self.lock:
                    self.buf.extend(data)
                return len(data)

            def flush(self) -> None:
                pass

            def text(self) -> str:
                with self.lock:
                    return bytes(self.buf).decode("utf-8", errors="replace")

        class _StreamingSocket:
            def __init__(self, raw_request: bytes) -> None:
                self._rfile = io.BytesIO(raw_request)
                self.wfile = _StreamingWfile()

            def makefile(self, mode: str, *args, **kwargs):
                return self._rfile if "r" in mode else self.wfile

            def sendall(self, data: bytes) -> None:
                self.wfile.write(data)

        sse_req = (
            b"GET /api/events HTTP/1.1\r\n"
            b"Host: 127.0.0.1:8765\r\n"
            b"Accept: text/event-stream\r\n\r\n"
        )
        sock = _StreamingSocket(sse_req)
        worker = threading.Thread(
            target=handler_cls,
            args=(sock, ("127.0.0.1", 55001), None),
            daemon=True,
        )
        worker.start()
        try:
            deadline = time.monotonic() + 3.0
            sent_update = False
            while time.monotonic() < deadline:
                cur = sock.wfile.text()
                if "event: ready" in cur and not sent_update:
                    hub.broadcast("transcript", ["transcript:11111111"])
                    sent_update = True
                if "event: update" in cur:
                    break
                time.sleep(0.02)
            hub.shutdown()
            worker.join(timeout=2.0)

            text = sock.wfile.text()
            self.assertIn("200 OK", text)
            self.assertIn("text/event-stream", text)
            self.assertIn("event: ready", text)
            self.assertIn("event: update", text)
            self.assertIn("transcript:11111111", text)
        finally:
            hub.shutdown()

    def test_v43_snapshot_has_no_duplicate_functions_or_static_links(self) -> None:
        html = agy_dashboard.render_page(
            {"skills": [], "windows": [], "claude_windows": [], "git_repos": [], "mcp_servers": [], "plugins": []},
            inline=True,
            token="secret-v43",
        )
        self.assertNotIn("secret-v43", html)
        self.assertNotIn('href="/static/', html)
        self.assertNotIn('src="/static/', html)
        self.assertIn("Idle Conversation Disk Compactor", html)
        self.assertIn("Sync Live Quota", html)

        bundled = agy_dashboard._bundle_inline_js()
        fn_names = re.findall(r"(?m)^(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(", bundled)
        dups = {name: c for name, c in Counter(fn_names).items() if c > 1}
        self.assertEqual(dups, {}, f"Duplicate top-level functions: {dups}")


if __name__ == "__main__":
    unittest.main()
