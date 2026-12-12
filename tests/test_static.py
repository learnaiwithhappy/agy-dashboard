"""Unit tests for static asset allowlisting, path traversal blocks, CSP headers, and --snapshot bundling."""

from __future__ import annotations

import email
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agy_dashboard  # noqa: E402


FAKE_PAYLOAD = {
    "generated_at": "2026-12-11 21:00:00",
    "active_model": "Gemini 4 Carbon",
    "active_tier": "Carbon (Flash)",
    "warn_pct": 70.0,
    "windows": [
        {"key": "5h", "label": "Rolling 5-Hour Window", "sub": "Burst Quota", "used": 1.5, "limit": 22.03, "remaining": 20.53, "pct": 6.8, "turns": 12, "tokens": 45000, "status": "healthy"},
        {"key": "24h", "label": "Rolling 24-Hour Window", "sub": "Daily Quota", "used": 3.0, "limit": 88.12, "remaining": 85.12, "pct": 3.4, "turns": 24, "tokens": 90000, "status": "healthy"},
        {"key": "7d", "label": "Rolling 7-Day Window", "sub": "Weekly Quota", "used": 22.0, "limit": 634.4, "remaining": 612.4, "pct": 3.5, "turns": 120, "tokens": 480000, "status": "healthy"},
    ],
    "daily_7d": [],
    "model_breakdown": [],
    "sessions": [],
    "active_convs_7d": 1,
    "active_ctx": None,
    "total_potential_savings_7d": 0.0,
    "top_tools": [],
    "loop_alerts": [],
    "coach_playbook": [],
    "coach_stats": {},
    "coach_lookback_days": 14,
    "coach_sessions_scanned": 0,
    "history": [],
    "skills": [],
    "skills_used_count": 0,
    "slash_commands": [],
    "mcp_servers": [],
    "plugins": [],
    "git_repos": [],
    "dirty_repos_count": 0,
}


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


class StaticServerAndBundleTests(unittest.TestCase):
    def _dispatch_get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        handler_cls = agy_dashboard.make_handler()
        raw_req = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n".encode("utf-8")
        sock = _InMemorySocket(raw_req)
        with mock.patch.object(agy_dashboard.collectors, "build_dashboard_payload", return_value=FAKE_PAYLOAD):
            handler_cls(sock, ("127.0.0.1", 55000), None)
        raw_resp = sock.wfile.getvalue()
        head_bytes, body = raw_resp.split(b"\r\n\r\n", 1)
        lines = head_bytes.decode("iso-8859-1").split("\r\n")
        status_code = int(lines[0].split()[1])
        msg = email.message_from_string("\r\n".join(lines[1:]))
        headers = {k.lower(): v for k, v in msg.items()}
        return status_code, headers, body

    def test_root_serves_html_with_csp_and_nosniff(self) -> None:
        code, headers, body = self._dispatch_get("/")
        self.assertEqual(code, 200)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        csp = headers.get("content-security-policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("script-src 'self'", csp)
        text = body.decode("utf-8")
        self.assertIn("AGY Dashboard", text)
        self.assertIn("Gemini 4 Carbon", text)
        self.assertNotIn("__DATA_JSON__", text)

    def test_valid_static_js_and_css_assets(self) -> None:
        code_js, headers_js, body_js = self._dispatch_get("/static/js/main.js")
        self.assertEqual(code_js, 200)
        self.assertIn("javascript", headers_js.get("content-type", ""))
        self.assertIn(b"renderAll", body_js)

        code_css, headers_css, body_css = self._dispatch_get("/static/css/tokens.css")
        self.assertEqual(code_css, 200)
        self.assertIn("text/css", headers_css.get("content-type", ""))
        self.assertIn(b"--accent: #6366F1", body_css)

    def test_path_traversal_is_blocked_with_404(self) -> None:
        for bad_path in (
            "/static/../collectors.py",
            "/static/../../README.md",
            "/static/js/../../agy_dashboard.py",
            "/static/..\\collectors.py",
        ):
            code, headers, _ = self._dispatch_get(bad_path)
            self.assertEqual(code, 404, f"Expected 404 for {bad_path}")
            self.assertEqual(headers.get("x-content-type-options"), "nosniff")

    def test_disallowed_extension_returns_404(self) -> None:
        # index.html sits inside web/, but .html is NOT in STATIC_TYPES for /static/*
        code, _, _ = self._dispatch_get("/static/index.html")
        self.assertEqual(code, 404)

    def test_snapshot_inline_mode_bundles_css_and_js(self) -> None:
        snap = agy_dashboard.render_page(FAKE_PAYLOAD, inline=True, token="secret-live-token-never-in-snapshot")
        self.assertNotIn('href="/static/', snap)
        self.assertNotIn('src="/static/', snap)
        self.assertNotIn("__DATA_JSON__", snap)
        self.assertNotIn("__AGY_TOKEN__", snap)
        self.assertNotIn("secret-live-token-never-in-snapshot", snap)
        self.assertIn('<meta name="agy-action-token" content=""', snap)
        self.assertIn("--accent: #6366F1", snap)
        self.assertIn("function renderHome", snap)
        self.assertIn("function renderSkills", snap)
        self.assertIn("function actionsEnabled", snap)
        self.assertNotRegex(snap, r"(?m)^\s*import\s+.*from\s+['\"]")
        self.assertNotRegex(snap, r"(?m)^\s*export\s+(function|const|let|async)")


if __name__ == "__main__":
    unittest.main()
