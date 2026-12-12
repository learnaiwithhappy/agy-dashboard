"""Automated unit and HTTP checks for AGY Dashboard v4.2 embedded terminal UI & Cockpit."""

from __future__ import annotations

import datetime
import email
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import agy_dashboard  # noqa: E402
import collectors  # noqa: E402


class _MemSock:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self.wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        if "r" in mode:
            return self._rfile
        return self.wfile

    def sendall(self, data: bytes) -> None:
        self.wfile.write(data)


class TerminalUiV42Tests(unittest.TestCase):
    def _dispatch_get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        handler_cls = agy_dashboard.make_handler()
        raw_req = f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n".encode("utf-8")
        sock = _MemSock(raw_req)
        with mock.patch.object(agy_dashboard.collectors, "build_dashboard_payload", return_value={}):
            handler_cls(sock, ("127.0.0.1", 55100), None)
        head_bytes, body = sock.wfile.getvalue().split(b"\r\n\r\n", 1)
        lines = head_bytes.decode("iso-8859-1").split("\r\n")
        status_code = int(lines[0].split()[1])
        headers = {k.lower(): v for k, v in email.message_from_string("\r\n".join(lines[1:])).items()}
        return status_code, headers, body

    def test_vendored_xterm_assets_served_and_license_blocked(self) -> None:
        for path, ctype_sub, snippet in (
            ("/static/vendor/xterm.js", "javascript", b"Terminal"),
            ("/static/vendor/xterm-addon-fit.js", "javascript", b"FitAddon"),
            ("/static/vendor/xterm.css", "text/css", b".xterm"),
        ):
            code, headers, body = self._dispatch_get(path)
            self.assertEqual(code, 200, f"Expected 200 for {path}")
            self.assertIn(ctype_sub, headers.get("content-type", ""))
            self.assertEqual(headers.get("x-content-type-options"), "nosniff")
            self.assertIn(snippet, body)

        code_lic, _, _ = self._dispatch_get("/static/vendor/XTERM_LICENSE.txt")
        self.assertEqual(code_lic, 404)

        code_trav, _, _ = self._dispatch_get("/static/vendor/../../agy_dashboard.py")
        self.assertEqual(code_trav, 404)

    def test_live_page_contains_terminal_cockpit_and_ws_csp(self) -> None:
        code, headers, body = self._dispatch_get("/")
        self.assertEqual(code, 200)
        csp = headers.get("content-security-policy", "")
        self.assertIn("ws://127.0.0.1:*", csp)
        self.assertIn("ws://localhost:*", csp)

        html = body.decode("utf-8")
        for expected in (
            "/static/vendor/xterm.js",
            "/static/vendor/xterm-addon-fit.js",
            "/static/vendor/xterm.css",
            'id="terminalToggleBtn"',
            'id="cockpitToggleBtn"',
            'id="cockpitLeftRail"',
            'id="cockpitRightRail"',
            'id="terminalPane"',
            'id="tmLaunchBar"',
            'id="tmCopilotBar"',
            'id="tmBlurBtn"',
        ):
            self.assertIn(expected, html)

    def test_snapshot_strips_vendor_scripts_and_keeps_unique_functions(self) -> None:
        snap = agy_dashboard.render_page(
            {"skills": [], "windows": [], "git_repos": [], "mcp_servers": [], "plugins": []},
            inline=True,
            token="secret-v42-tok",
        )
        self.assertNotIn("secret-v42-tok", snap)
        self.assertNotIn('href="/static/', snap)
        self.assertNotIn('src="/static/', snap)
        self.assertNotIn("xterm-addon-fit.js", snap)
        self.assertIn("Welcome to AGY Dashboard v3", snap)
        self.assertIn("tmStagePrompt", snap)
        self.assertIn("maskBranchName", snap)
        self.assertNotRegex(snap, r"(?m)^\s*import\s+[\s\S]*?from\s+['\"]")
        self.assertNotRegex(snap, r"(?m)^\s*export\s+(?:async\s+)?function\b")

        bundled = agy_dashboard._bundle_inline_js()
        fn_names = re.findall(r"(?m)^(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(", bundled)
        dups = {name: c for name, c in Counter(fn_names).items() if c > 1}
        self.assertEqual(dups, {}, f"Duplicate top-level functions in snapshot IIFE bundle: {dups}")

    def test_collect_telemetry_emits_full_conversation_id(self) -> None:
        conv_uuid = "11223344-5566-7788-99aa-bbccddeeff00"
        now = datetime.datetime.now(datetime.timezone.utc)
        t0 = (now - datetime.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
        t1 = (now - datetime.timedelta(minutes=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = root / conv_uuid / ".system_generated" / "logs"
            cdir.mkdir(parents=True)
            lines = [
                {
                    "type": "USER_INPUT",
                    "created_at": t0,
                    "content": "<USER_REQUEST>hello world</USER_REQUEST>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": t1,
                    "model": "gemini-4-carbon",
                    "content": "hi there",
                    "input_tokens": 1000,
                    "cache_read_tokens": 2000,
                    "output_tokens": 200,
                },
            ]
            (cdir / "transcript.jsonl").write_text(
                "\n".join(json.dumps(x) for x in lines) + "\n",
                encoding="utf-8",
            )
            with mock.patch.object(collectors, "BRAIN_DIR", root):
                telem = collectors.collect_transcript_telemetry()
        sessions = telem["sessions"]
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0]["id"], conv_uuid[:8])
        self.assertEqual(sessions[0]["conversation_id"], conv_uuid)

    def test_js_mask_branch_name_and_stage_sanitization(self) -> None:
        node = shutil.which("node")
        if node is None:
            util_src = (agy_dashboard.STATIC_DIR / "js" / "util.js").read_text(encoding="utf-8")
            term_src = (agy_dashboard.STATIC_DIR / "js" / "terminal.js").read_text(encoding="utf-8")
            self.assertIn("maskBranchName", util_src)
            self.assertIn("feature/branch-", util_src)
            self.assertIn("tmSanitizeStageText", term_src)
            return

        root = agy_dashboard.STATIC_DIR.resolve().as_posix()
        script = f"""
        globalThis.localStorage = {{ getItem: () => null, setItem: () => {{}}, removeItem: () => {{}} }};
        globalThis.document = {{ getElementById: () => null, querySelector: () => null }};
        const {{ state, setStreamSafe }} = await import("file://{root}/js/state.js");
        const {{ maskBranchName }} = await import("file://{root}/js/util.js");
        const {{ tmSanitizeStageText }} = await import("file://{root}/js/terminal.js");
        setStreamSafe(false);
        const off = maskBranchName("feat/secret-client", 2);
        setStreamSafe(true);
        const keepMain = maskBranchName("main", 0);
        const keepMaster = maskBranchName("master", 1);
        const keepHead = maskBranchName("HEAD", 2);
        const masked = maskBranchName("feat/secret-client", 2);
        const staged = tmSanitizeStageText("run /compact\\r\\nnow\\n");
        console.log(JSON.stringify({{ off, keepMain, keepMaster, keepHead, masked, staged }}));
        """
        proc = subprocess.run(
            [node, "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["off"], "feat/secret-client")
        self.assertEqual(out["keepMain"], "main")
        self.assertEqual(out["keepMaster"], "master")
        self.assertEqual(out["keepHead"], "HEAD")
        self.assertEqual(out["masked"], "feature/branch-3")
        self.assertEqual(out["staged"], "run /compact now")
        self.assertNotIn("\r", out["staged"])
        self.assertNotIn("\n", out["staged"])


if __name__ == "__main__":
    unittest.main()
