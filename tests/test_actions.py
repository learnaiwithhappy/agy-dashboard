"""Unit and HTTP security gate tests for AGY Dashboard v3.1 actions engine & quota calibration."""

from __future__ import annotations

import datetime
import email
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import actions  # noqa: E402
import agy_dashboard  # noqa: E402
import collectors  # noqa: E402


class _InMemorySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self.wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self.wfile

    def sendall(self, data: bytes) -> None:
        self.wfile.write(data)


def _dispatch(handler_cls, raw_request: bytes, payload: dict | None = None) -> tuple[int, dict[str, str], bytes]:
    sock = _InMemorySocket(raw_request)
    if payload is not None:
        with mock.patch.object(agy_dashboard.collectors, "build_dashboard_payload", return_value=payload):
            handler_cls(sock, ("127.0.0.1", 55000), None)
    else:
        handler_cls(sock, ("127.0.0.1", 55000), None)
    raw_resp = sock.wfile.getvalue()
    head_bytes, body = raw_resp.split(b"\r\n\r\n", 1)
    lines = head_bytes.decode("iso-8859-1").split("\r\n")
    status_code = int(lines[0].split()[1])
    msg = email.message_from_string("\r\n".join(lines[1:]))
    headers = {k.lower(): v for k, v in msg.items()}
    return status_code, headers, body


class ActionEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / ".agy-dashboard"
        self.gemini_md = self.root / "config" / "GEMINI.md"
        self.gemini_md.parent.mkdir(parents=True, exist_ok=True)
        self.skill_roots = {
            "Personal": self.root / "config" / "skills",
            "Plugin": self.root / "config" / "plugins",
            "Curated CLI": self.root / "antigravity-cli" / "skills",
            "Community Pack": self.root / "skills",
        }
        for p in self.skill_roots.values():
            p.mkdir(parents=True, exist_ok=True)

        self.mono_now = 100.0
        self.cards = {
            "rule-err-python-alias": {
                "id": "rule-err-python-alias",
                "kind": "rule",
                "title": "Use real Python on Windows",
                "markdown": "- **Python Path**: Use `& \"$env:LOCALAPPDATA\\Python\\bin\\python.exe\"` on Windows.",
                "already_covered": False,
            },
            "skill-use-docker-expert": {
                "id": "skill-use-docker-expert",
                "kind": "underused_skill",
                "title": "Use docker-expert",
                "markdown": "- **Containers**: Load `docker-expert` before container work.",
                "already_covered": False,
            },
            "skill-new-foo": {
                "id": "skill-new-foo",
                "kind": "new_skill",
                "title": "Create skill",
                "markdown": "---\nname: my-foo\n---\n",
                "already_covered": False,
            },
            "rule-already": {
                "id": "rule-already",
                "kind": "rule",
                "title": "Already covered",
                "markdown": "- **Covered**: Something.",
                "already_covered": True,
            },
        }
        self.usage = {"gemini": {"5h": 13.6, "24h": 20.0, "7d": 100.0}, "claude": {"5h": 25000.0, "7d": 120000.0}}
        self.engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots=self.skill_roots,
            card_lookup=lambda cid: self.cards.get(cid),
            usage_provider=lambda: self.usage,
            clock=lambda: self.mono_now,
            wall_clock=lambda: datetime.datetime(2026, 12, 11, 22, 0, 0, tzinfo=datetime.timezone.utc),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_1_apply_rule_backup_undo_byte_exact(self) -> None:
        original = b"# Global Rules\n- Keep docs updated.\n"
        self.gemini_md.write_bytes(original)

        prev = self.engine.preview("coach.apply_rule", {"card_id": "rule-err-python-alias"})
        self.assertIn("Python Path", prev["diff"])
        self.assertEqual(prev["target_label"], "~/.gemini/config/GEMINI.md")

        res = self.engine.apply(prev["preview_id"])
        self.assertTrue(res["undo_available"])
        self.assertIn("## AGY Dashboard Coach Rules", self.gemini_md.read_text(encoding="utf-8"))

        # Backup must be byte-identical to original
        bak_files = list((self.state_dir / "backups").glob("*.bak"))
        self.assertEqual(len(bak_files), 1)
        self.assertEqual(bak_files[0].read_bytes(), original)

        # Audit log must never expose temp or real unmasked paths
        audit_text = self.engine.audit_log_path.read_text(encoding="utf-8")
        self.assertNotIn(str(self.root), audit_text)

        # Undo restores byte-for-byte
        self.engine.undo(res["action_id"])
        self.assertEqual(self.gemini_md.read_bytes(), original)

    def test_1b_apply_rule_from_absent_file_and_undo_removes(self) -> None:
        self.assertFalse(self.gemini_md.exists())
        prev = self.engine.preview("coach.apply_rule", {"card_id": "rule-err-python-alias"})
        res = self.engine.apply(prev["preview_id"])
        self.assertIsNone(res["backup"])
        self.assertTrue(self.gemini_md.exists())
        self.engine.undo(res["action_id"])
        self.assertFalse(self.gemini_md.exists())

    def test_2_section_insertion_crlf_and_bom_preserved(self) -> None:
        initial = (
            b"\xef\xbb\xbf# Global Rules\r\n"
            b"- Existing rule\r\n\r\n"
            b"## AGY Dashboard Coach Rules\r\n"
            b"- **First**: Existing bullet.\r\n\r\n"
            b"## Next Section\r\n"
            b"- Keep me below.\r\n"
        )
        self.gemini_md.write_bytes(initial)

        prev = self.engine.preview("coach.apply_rule", {"card_id": "skill-use-docker-expert"})
        self.engine.apply(prev["preview_id"])

        updated_raw = self.gemini_md.read_bytes()
        self.assertTrue(updated_raw.startswith(b"\xef\xbb\xbf"))
        updated_str = updated_raw[3:].decode("utf-8")
        # All line endings remain CRLF
        self.assertNotIn("\n", updated_str.replace("\r\n", ""))
        # Inserted inside AGY Dashboard Coach Rules before ## Next Section
        pos_first = updated_str.index("- **First**:")
        pos_new = updated_str.index("- **Containers**:")
        pos_next = updated_str.index("## Next Section")
        self.assertLess(pos_first, pos_new)
        self.assertLess(pos_new, pos_next)

    def test_3_duplicate_rule_and_unsupported_kind(self) -> None:
        with self.assertRaises(actions.ActionError) as ctx1:
            self.engine.preview("coach.apply_rule", {"card_id": "rule-already"})
        self.assertEqual(ctx1.exception.status, 409)
        self.assertEqual(ctx1.exception.code, "already_present")

        with self.assertRaises(actions.ActionError) as ctx2:
            self.engine.preview("coach.apply_rule", {"card_id": "skill-new-foo"})
        self.assertEqual(ctx2.exception.status, 400)

        # Bullet already pasted in file (even with different whitespace) -> 409
        self.gemini_md.write_text("- **Containers**:   Load `docker-expert` before container work.\n", encoding="utf-8")
        with self.assertRaises(actions.ActionError) as ctx3:
            self.engine.preview("coach.apply_rule", {"card_id": "skill-use-docker-expert"})
        self.assertEqual(ctx3.exception.status, 409)

    def test_4_target_changed_before_apply_and_before_undo(self) -> None:
        self.gemini_md.write_text("# Start\n", encoding="utf-8")
        prev = self.engine.preview("coach.apply_rule", {"card_id": "rule-err-python-alias"})
        # External edit before apply
        self.gemini_md.write_text("# Concurrent edit\n", encoding="utf-8")
        with self.assertRaises(actions.ActionError) as ctx1:
            self.engine.apply(prev["preview_id"])
        self.assertEqual(ctx1.exception.status, 409)
        self.assertEqual(ctx1.exception.code, "target_changed")

        # Fresh preview -> apply -> external edit -> undo blocked with 409
        prev2 = self.engine.preview("coach.apply_rule", {"card_id": "rule-err-python-alias"})
        res2 = self.engine.apply(prev2["preview_id"])
        self.gemini_md.write_text(self.gemini_md.read_text(encoding="utf-8") + "\n# User edit\n", encoding="utf-8")
        with self.assertRaises(actions.ActionError) as ctx2:
            self.engine.undo(res2["action_id"])
        self.assertEqual(ctx2.exception.status, 409)
        self.assertEqual(ctx2.exception.code, "target_changed_since_apply")

    def test_5_preview_single_use_and_ttl_expiry(self) -> None:
        self.gemini_md.write_text("# Start\n", encoding="utf-8")
        prev1 = self.engine.preview("coach.apply_rule", {"card_id": "rule-err-python-alias"})
        self.engine.apply(prev1["preview_id"])
        # Re-using the same preview_id fails with 404
        with self.assertRaises(actions.ActionError) as ctx1:
            self.engine.apply(prev1["preview_id"])
        self.assertEqual(ctx1.exception.status, 404)

        # TTL expiration after 301 seconds
        prev2 = self.engine.preview("coach.apply_rule", {"card_id": "skill-use-docker-expert"})
        self.mono_now += 301.0
        with self.assertRaises(actions.ActionError) as ctx2:
            self.engine.apply(prev2["preview_id"])
        self.assertEqual(ctx2.exception.status, 404)

    def test_6_skill_toggle_roundtrip_and_guards(self) -> None:
        # Personal skill
        p_skill = self.skill_roots["Personal"] / "my-skill"
        p_skill.mkdir(parents=True)
        (p_skill / "SKILL.md").write_text("---\nname: my-skill\n---\n", encoding="utf-8")

        # Community skill
        c_skill = self.skill_roots["Community Pack"] / "comm-skill"
        c_skill.mkdir(parents=True)
        (c_skill / "SKILL.md").write_text("---\nname: comm-skill\n---\n", encoding="utf-8")

        # Plugin and Curated skills
        plug_skill = self.skill_roots["Plugin"] / "revcat" / "skills" / "rc-paywall"
        plug_skill.mkdir(parents=True)
        (plug_skill / "SKILL.md").write_text("---\nname: rc-paywall\n---\n", encoding="utf-8")

        cur_skill = self.skill_roots["Curated CLI"] / "frontend-design"
        cur_skill.mkdir(parents=True)
        (cur_skill / "SKILL.md").write_text("---\nname: frontend-design\n---\n", encoding="utf-8")

        # Personal disable includes sync_agy.py warning and moves folder
        prev_dis = self.engine.preview("skill.disable", {"slug": "my-skill"})
        self.assertTrue(any("sync_agy.py" in w for w in prev_dis["warnings"]))
        res_dis = self.engine.apply(prev_dis["preview_id"])
        self.assertFalse(p_skill.exists())
        self.assertTrue((self.root / "config" / "skills-disabled" / "my-skill" / "SKILL.md").exists())

        # Enable brings it back
        prev_en = self.engine.preview("skill.enable", {"slug": "my-skill"})
        self.engine.apply(prev_en["preview_id"])
        self.assertTrue((p_skill / "SKILL.md").exists())

        # Disable Community skill then undo via action_id
        prev_c = self.engine.preview("skill.disable", {"slug": "comm-skill"})
        self.assertEqual(prev_c["warnings"], [])
        res_c = self.engine.apply(prev_c["preview_id"])
        self.assertFalse(c_skill.exists())
        self.engine.undo(res_c["action_id"])
        self.assertTrue((c_skill / "SKILL.md").exists())

        # Plugin / Curated CLI -> 403
        for blocked in ("rc-paywall", "frontend-design"):
            with self.assertRaises(actions.ActionError) as ctx:
                self.engine.preview("skill.disable", {"slug": blocked})
            self.assertEqual(ctx.exception.status, 403, f"Expected 403 for {blocked}")

        # Bad slugs -> 400
        for bad_slug in ("../x", "a/b", ".hidden", "UpperCase", "foo..bar", "a" * 70):
            with self.assertRaises(actions.ActionError) as ctx:
                self.engine.preview("skill.disable", {"slug": bad_slug})
            self.assertEqual(ctx.exception.status, 400, f"Expected 400 for {bad_slug}")

    def test_7_quota_set_calibrate_and_collectors_overlay(self) -> None:
        # Calibration math: used 13.6 cr, agy 62% -> 21.94
        prev_cal = self.engine.preview("quota.calibrate", {"pool": "gemini", "window": "5h", "agy_pct": 62})
        self.engine.apply(prev_cal["preview_id"])
        saved = json.loads(self.engine.quota_config_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["gemini"]["rolling_5h_credit_limit"], 21.94)
        self.assertEqual(len(saved["calibrations"]), 1)

        # Calibrate Claude 7d
        prev_cl = self.engine.preview("quota.calibrate", {"pool": "claude", "window": "7d", "agy_pct": 50})
        self.engine.apply(prev_cl["preview_id"])
        saved2 = json.loads(self.engine.quota_config_path.read_text(encoding="utf-8"))
        self.assertEqual(saved2["claude"]["weekly_7d_token_limit"], 240000)

        # Out of range -> 400
        for bad in (
            {"pool": "gemini", "window": "5h", "agy_pct": 0},
            {"pool": "gemini", "window": "5h", "agy_pct": 105},
            {"pool": "claude", "window": "24h", "agy_pct": 50},
        ):
            with self.assertRaises(actions.ActionError) as ctx:
                self.engine.preview("quota.calibrate", bad)
            self.assertEqual(ctx.exception.status, 400)

        for bad_set in (
            {"pool": "gemini", "preset": "custom", "limits": {"5h": 0}},
            {"pool": "gemini", "preset": "custom", "limits": {"5h": -5}},
            {"pool": "gemini", "preset": "custom", "limits": {"5h": 2e7}},
        ):
            with self.assertRaises(actions.ActionError) as ctx:
                self.engine.preview("quota.set", bad_set)
            self.assertEqual(ctx.exception.status, 400)

        # Verify collectors.load_quota_config overlay priority: DEFAULT < QUOTA_CONFIG_PATH < DASHBOARD_QUOTA_PATH
        knowledge_cfg = self.root / "knowledge_quota.json"
        knowledge_cfg.write_text(json.dumps({"rolling_5h_credit_limit": 30.0, "daily_24h_credit_limit": 99.0}), encoding="utf-8")
        with mock.patch.object(collectors, "QUOTA_CONFIG_PATH", knowledge_cfg), \
             mock.patch.object(collectors, "DASHBOARD_QUOTA_PATH", self.engine.quota_config_path):
            loaded = collectors.load_quota_config()
        self.assertEqual(loaded["rolling_5h_credit_limit"], 21.94)  # dashboard wins over knowledge
        self.assertEqual(loaded["daily_24h_credit_limit"], 99.0)    # knowledge wins over DEFAULT when untouched
        self.assertEqual(loaded["claude_pool"]["weekly_7d_token_limit"], 240000)

    def test_7b_claude_windows_separation(self) -> None:
        brain = self.root / "brain"
        cid = "44444444-4444-4444-4444-444444444444"
        tp = brain / cid / ".system_generated" / "logs" / "transcript.jsonl"
        tp.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.datetime.now(datetime.timezone.utc)
        iso = (now - datetime.timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        events = [
            {"type": "USER_INPUT", "created_at": iso, "content": "<USER_REQUEST>mixed models</USER_REQUEST>"},
            {"type": "PLANNER_RESPONSE", "created_at": iso, "model": "Claude Opus 5.5", "content": "c" * 400},
            {"type": "PLANNER_RESPONSE", "created_at": iso, "model": "Gemini 4 Carbon", "content": "g" * 400},
        ]
        tp.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

        with mock.patch.object(collectors, "BRAIN_DIR", brain):
            telem = collectors.collect_transcript_telemetry()

        self.assertEqual(telem["windows"]["5h"]["turns"], 1)
        self.assertEqual(telem["claude_windows"]["5h"]["turns"], 1)
        self.assertGreater(telem["claude_windows"]["5h"]["tokens"], 0)

    def test_8_unknown_action_and_git_commit_reserved(self) -> None:
        with self.assertRaises(actions.ActionError) as ctx1:
            self.engine.preview("bogus.action", {})
        self.assertEqual(ctx1.exception.status, 400)
        self.assertEqual(ctx1.exception.code, "unknown_action")

        with self.assertRaises(actions.ActionError) as ctx2:
            self.engine.preview("git.commit", {"repo": "agy-dashboard"})
        self.assertEqual(ctx2.exception.status, 501)
        self.assertEqual(ctx2.exception.code, "not_implemented")


class HttpSecurityGateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.state_dir = self.root / ".agy-dashboard"
        self.gemini_md = self.root / "config" / "GEMINI.md"
        self.gemini_md.parent.mkdir(parents=True, exist_ok=True)
        self.gemini_md.write_bytes(b"# Rules\n")
        self.cards = {
            "rule-test": {
                "id": "rule-test",
                "kind": "rule",
                "title": "Test rule",
                "markdown": "- **Test**: Added via HTTP.",
                "already_covered": False,
            }
        }
        self.engine = actions.ActionEngine(
            state_dir=self.state_dir,
            gemini_md_path=self.gemini_md,
            skill_roots={
                "Personal": self.root / "config" / "skills",
                "Community Pack": self.root / "skills",
            },
            card_lookup=lambda cid: self.cards.get(cid),
            usage_provider=lambda: {"gemini": {"5h": 10.0}, "claude": {}},
        )
        self.token = "test-launch-token-123"
        self.handler_cls = agy_dashboard.make_handler(port=8765, token=self.token, engine=self.engine)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _post(
        self,
        path: str,
        body: bytes | dict,
        host: str = "127.0.0.1:8765",
        origin: str | None = "http://127.0.0.1:8765",
        token: str | None = "test-launch-token-123",
        ctype: str = "application/json",
        content_length_override: int | None = None,
    ) -> tuple[int, dict[str, str], dict]:
        raw_body = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body
        clen = content_length_override if content_length_override is not None else len(raw_body)
        lines = [
            f"POST {path} HTTP/1.1",
            f"Host: {host}",
            f"Content-Type: {ctype}",
            f"Content-Length: {clen}",
        ]
        if origin is not None:
            lines.append(f"Origin: {origin}")
        if token is not None:
            lines.append(f"X-AGY-Token: {token}")
        lines.append("Connection: close")
        req = ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8") + raw_body
        code, headers, resp_body = _dispatch(self.handler_cls, req)
        return code, headers, json.loads(resp_body.decode("utf-8"))

    def test_9_security_gate_rejections(self) -> None:
        body = {"action": "coach.apply_rule", "params": {"card_id": "rule-test"}}

        # Missing / wrong token -> 403
        code, _, data = self._post("/api/action/preview", body, token=None)
        self.assertEqual(code, 403)
        self.assertEqual(data["code"], "bad_token")
        code, _, _ = self._post("/api/action/preview", body, token="wrong")
        self.assertEqual(code, 403)

        # Foreign Origin -> 403, missing Origin -> 403
        code, _, data = self._post("/api/action/preview", body, origin="https://evil.com")
        self.assertEqual(code, 403)
        self.assertEqual(data["code"], "bad_origin")
        code, _, _ = self._post("/api/action/preview", body, origin=None)
        self.assertEqual(code, 403)

        # Foreign Host on POST and GET -> 403
        code, _, data = self._post("/api/action/preview", body, host="evil.com:8765")
        self.assertEqual(code, 403)
        self.assertEqual(data["code"], "bad_host")
        raw_get_bad_host = b"GET / HTTP/1.1\r\nHost: evil.com:8765\r\nConnection: close\r\n\r\n"
        gcode, _, gbody = _dispatch(self.handler_cls, raw_get_bad_host)
        self.assertEqual(gcode, 403)
        self.assertEqual(json.loads(gbody)["code"], "bad_host")

        # Content-Type text/plain -> 415
        code, _, _ = self._post("/api/action/preview", body, ctype="text/plain")
        self.assertEqual(code, 415)

        # Oversized body -> 413
        code, _, _ = self._post("/api/action/preview", b"{}", content_length_override=20000)
        self.assertEqual(code, 413)

        # OPTIONS -> 405 with zero Access-Control-* headers
        raw_opt = (
            b"OPTIONS /api/action/preview HTTP/1.1\r\n"
            b"Host: 127.0.0.1:8765\r\n"
            b"Origin: https://evil.com\r\n"
            b"Connection: close\r\n\r\n"
        )
        ocode, oheaders, _ = _dispatch(self.handler_cls, raw_opt)
        self.assertEqual(ocode, 405)
        self.assertFalse(any(k.startswith("access-control-") for k in oheaders))

        # GET /api/action/history without token -> 403
        raw_hist = b"GET /api/action/history HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n"
        hcode, _, _ = _dispatch(self.handler_cls, raw_hist)
        self.assertEqual(hcode, 403)

    def test_11_http_happy_path_preview_apply_history_undo(self) -> None:
        # 1. Preview
        code, _, prev = self._post(
            "/api/action/preview",
            {"action": "coach.apply_rule", "params": {"card_id": "rule-test"}},
        )
        self.assertEqual(code, 200)
        self.assertIn("Added via HTTP", prev["diff"])

        # 2. Apply
        code, _, app = self._post("/api/action/apply", {"preview_id": prev["preview_id"]})
        self.assertEqual(code, 200)
        aid = app["action_id"]
        self.assertIn("Added via HTTP", self.gemini_md.read_text(encoding="utf-8"))

        # 3. History shows can_undo=True
        raw_hist = (
            f"GET /api/action/history HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n"
            f"X-AGY-Token: {self.token}\r\nConnection: close\r\n\r\n"
        ).encode("utf-8")
        hcode, _, hbody = _dispatch(self.handler_cls, raw_hist)
        self.assertEqual(hcode, 200)
        hist = json.loads(hbody)["history"]
        self.assertEqual(len(hist), 1)
        self.assertTrue(hist[0]["can_undo"])
        self.assertFalse(hist[0]["undone"])

        # 4. Undo restores original bytes and updates history
        code, _, undone = self._post("/api/action/undo", {"action_id": aid})
        self.assertEqual(code, 200)
        self.assertEqual(undone["undone_id"], aid)
        self.assertEqual(self.gemini_md.read_bytes(), b"# Rules\n")

        hcode2, _, hbody2 = _dispatch(self.handler_cls, raw_hist)
        self.assertEqual(hcode2, 200)
        hist2 = json.loads(hbody2)["history"]
        self.assertTrue(hist2[0]["undone"])
        self.assertFalse(hist2[0]["can_undo"])


if __name__ == "__main__":
    unittest.main()
