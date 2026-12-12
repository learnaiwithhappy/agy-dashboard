#!/usr/bin/env python3
"""
AGY Dashboard v3 — Local Live Command Center & AI Habit Coach for Antigravity CLI
Zero external dependencies (Python 3 stdlib + plain HTML/CSS/ES modules).

Usage:
  python agy_dashboard.py --serve --open          # Start live dashboard on http://127.0.0.1:8765/
  python agy_dashboard.py --serve --port 8765     # Start live server without auto-opening browser
  python agy_dashboard.py --snapshot              # Write standalone single-file offline HTML snapshot
"""

from __future__ import annotations

import argparse
import base64
import hmac
import json
import re
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "web"
INDEX_PATH = STATIC_DIR / "index.html"
SNAPSHOT_PATH = ROOT / "agy_dashboard_snapshot.html"

STATIC_TYPES: dict[str, str] = {
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
}

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

# Order of plain ES modules when bundling a standalone single-file --snapshot
SNAPSHOT_JS_ORDER = [
    "js/state.js",
    "js/util.js",
    "js/ui.js",
    "js/actions.js",
    "js/home.js",
    "js/usage.js",
    "js/coach.js",
    "js/skills.js",
    "js/repos.js",
    "js/mcp.js",
    "js/main.js",
]

MAX_ACTION_BODY_BYTES = 16384

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actions  # noqa: E402
import collectors  # noqa: E402


def _bundle_inline_js() -> str:
    """Concatenate web/js/*.js into a single offline IIFE, stripping local ES import/export syntax."""
    chunks: list[str] = ["(function() {\n'use strict';"]
    for rel in SNAPSHOT_JS_ORDER:
        src = (STATIC_DIR / rel).read_text(encoding="utf-8")
        # Remove multi-line or single-line import statements
        src = re.sub(r"^\s*import\s+[\s\S]*?from\s+['\"][^'\"]+['\"];?\s*$", "", src, flags=re.MULTILINE)
        # Strip leading `export ` keyword on declarations
        src = re.sub(r"^(\s*)export\s+(async\s+function|function|const|let|var)\b", r"\1\2", src, flags=re.MULTILINE)
        chunks.append(f"// ---- {rel} ----\n{src.strip()}")
    chunks.append("})();")
    return "\n\n".join(chunks).replace("</script", "<\\/script")


def render_page(payload: dict[str, Any], inline: bool = False, token: str = "") -> str:
    tpl = INDEX_PATH.read_text(encoding="utf-8")
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    safe_token = "" if inline else (token or "")
    html = tpl.replace("__AGY_TOKEN__", safe_token).replace("__DATA_JSON__", data_json)

    if not inline:
        return html

    # Inline <link rel="stylesheet" href="/static/..."> for single-file offline snapshot
    def _replace_css(match: re.Match[str]) -> str:
        rel_href = match.group(1)
        css_path = (STATIC_DIR / rel_href).resolve()
        if STATIC_DIR.resolve() in css_path.parents and css_path.is_file():
            css_text = css_path.read_text(encoding="utf-8")
            return f"<style>\n{css_text}\n</style>"
        return match.group(0)

    html = re.sub(
        r'<link\s+rel="stylesheet"\s+href="/static/([^"]+)"\s*/?>',
        _replace_css,
        html,
    )

    # Inline <link rel="icon" type="image/svg+xml" href="/static/..."> as a data URI
    def _replace_svg_icon(match: re.Match[str]) -> str:
        rel_href = match.group(1)
        icon_path = (STATIC_DIR / rel_href).resolve()
        if STATIC_DIR.resolve() in icon_path.parents and icon_path.is_file():
            b64 = base64.b64encode(icon_path.read_bytes()).decode("ascii")
            return f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{b64}" />'
        return match.group(0)

    html = re.sub(
        r'<link\s+rel="icon"\s+type="image/svg\+xml"\s+href="/static/([^"]+)"\s*/?>',
        _replace_svg_icon,
        html,
    )

    # Inline entry module script with concatenated IIFE bundle
    bundled_js = _bundle_inline_js()
    html = re.sub(
        r'<script\s+type="module"\s+src="/static/js/main\.js"\s*>\s*</script>',
        lambda _m: f"<script>\n{bundled_js}\n</script>",
        html,
    )
    return html


def resolve_static_asset(request_path: str) -> tuple[str, bytes] | None:
    """Safely resolve /static/* against STATIC_DIR with traversal protection and extension allowlist."""
    if not request_path.startswith("/static/"):
        return None
    rel_part = request_path[len("/static/"):]
    if not rel_part or "\\" in rel_part:
        return None
    static_root = STATIC_DIR.resolve()
    try:
        target = (static_root / rel_part).resolve()
    except Exception:
        return None
    if static_root not in target.parents:
        return None
    if target.suffix.lower() not in STATIC_TYPES or not target.is_file():
        return None
    return STATIC_TYPES[target.suffix.lower()], target.read_bytes()


def _build_default_engine() -> tuple[actions.ActionEngine, Callable[[dict[str, Any]], None]]:
    cache_lock = threading.Lock()
    cache: dict[str, dict[str, Any] | None] = {"payload": None}

    def set_cached_payload(payload: dict[str, Any]) -> None:
        with cache_lock:
            cache["payload"] = payload

    def get_cached_payload(force_refresh: bool = False) -> dict[str, Any]:
        with cache_lock:
            if force_refresh or cache["payload"] is None:
                cache["payload"] = collectors.build_dashboard_payload()
            return cache["payload"]  # type: ignore[return-value]

    def card_lookup(card_id: str) -> dict[str, Any] | None:
        pl = get_cached_payload(force_refresh=False)
        card = next((c for c in pl.get("coach_playbook", []) if c.get("id") == card_id), None)
        if card is None or card.get("already_covered"):
            pl = get_cached_payload(force_refresh=True)
            card = next((c for c in pl.get("coach_playbook", []) if c.get("id") == card_id), None)
        return card

    def usage_provider() -> dict[str, dict[str, float]]:
        pl = get_cached_payload(force_refresh=False)
        return {
            "gemini": {
                str(w.get("key")): float(w.get("used") or 0.0)
                for w in pl.get("windows", [])
                if w.get("key")
            },
            "claude": {
                str(w.get("key")): float(w.get("used_tokens") or 0)
                for w in pl.get("claude_windows", [])
                if w.get("key")
            },
        }

    skill_roots = {
        "Personal": collectors.GEMINI_DIR / "config" / "skills",
        "Plugin": collectors.PLUGINS_DIR,
        "Curated CLI": collectors.GEMINI_DIR / "antigravity-cli" / "skills",
        "Community Pack": collectors.GEMINI_DIR / "skills",
    }
    engine = actions.ActionEngine(
        state_dir=collectors.AGY_STATE_DIR,
        gemini_md_path=collectors.GEMINI_MD_PATH,
        skill_roots=skill_roots,
        card_lookup=card_lookup,
        usage_provider=usage_provider,
    )
    return engine, set_cached_payload


def make_handler(
    port: int = 8765,
    token: str | None = None,
    engine: actions.ActionEngine | None = None,
):
    allowed_port = int(port)
    expected_token = secrets.token_urlsafe(32) if token is None else token
    allowed_hosts = {f"127.0.0.1:{allowed_port}", f"localhost:{allowed_port}"}
    allowed_origins = {f"http://127.0.0.1:{allowed_port}", f"http://localhost:{allowed_port}"}

    if engine is None:
        action_engine, update_payload_cache = _build_default_engine()
    else:
        action_engine = engine
        update_payload_cache = lambda _pl: None  # noqa: E731

    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send(self, code: int, ctype: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(code, "application/json; charset=utf-8", body)

        def _send_err(self, code: int, err_code: str, message: str) -> None:
            self._send_json(code, {"error": message, "code": err_code})

        def _check_host(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            if host not in allowed_hosts:
                self._send_err(403, "bad_host", "Forbidden Host header.")
                return False
            return True

        def _check_token(self) -> bool:
            provided = (self.headers.get("X-AGY-Token") or "").strip()
            if not expected_token or not provided or not hmac.compare_digest(provided, expected_token):
                self._send_err(403, "bad_token", "Invalid or missing X-AGY-Token.")
                return False
            return True

        def do_OPTIONS(self) -> None:
            if not self._check_host():
                return
            self._send_err(405, "method_not_allowed", "OPTIONS is not allowed.")

        def do_GET(self) -> None:
            if not self._check_host():
                return
            path = self.path.split("?", 1)[0]

            if path == "/api/action/history":
                if not self._check_token():
                    return
                self._send_json(200, {"history": action_engine.history(50)})
                return

            if path in ("/api/action/preview", "/api/action/apply", "/api/action/undo", "/api/action/tip"):
                self._send_err(405, "method_not_allowed", "Use POST for action endpoints.")
                return

            if path.startswith("/static/"):
                asset = resolve_static_asset(path)
                if asset is None:
                    self._send(404, "text/plain; charset=utf-8", b"Not Found")
                else:
                    self._send(200, asset[0], asset[1])
                return

            if path == "/api/refresh":
                payload = collectors.build_dashboard_payload()
                update_payload_cache(payload)
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send(200, "application/json; charset=utf-8", body)
                return

            if path in ("/", "/index.html", "/agy_dashboard.html", "/skills_explorer.html"):
                payload = collectors.build_dashboard_payload()
                update_payload_cache(payload)
                page = render_page(payload, inline=False, token=expected_token).encode("utf-8")
                self._send(200, "text/html; charset=utf-8", page)
                return

            self._send(404, "text/plain; charset=utf-8", b"Not Found")

        def do_POST(self) -> None:
            if not self._check_host():
                return

            path = self.path.split("?", 1)[0]
            if path not in ("/api/action/preview", "/api/action/apply", "/api/action/undo", "/api/action/tip"):
                self._send_err(404, "not_found", "Unknown POST endpoint.")
                return

            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin not in allowed_origins:
                self._send_err(403, "bad_origin", "Invalid or missing Origin header.")
                return

            ctype = (self.headers.get("Content-Type") or "").strip().lower()
            if not ctype.startswith("application/json"):
                self._send_err(415, "unsupported_media_type", "Content-Type must be application/json.")
                return

            raw_len = self.headers.get("Content-Length")
            try:
                content_len = int(raw_len) if raw_len is not None else -1
            except ValueError:
                content_len = -1
            if content_len < 0:
                self._send_err(400, "bad_content_length", "Valid Content-Length header required.")
                return
            if content_len > MAX_ACTION_BODY_BYTES:
                self._send_err(413, "payload_too_large", f"Request body exceeds {MAX_ACTION_BODY_BYTES} bytes.")
                return

            if not self._check_token():
                return

            raw_body = self.rfile.read(content_len)
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_err(400, "bad_json", "Request body must be valid UTF-8 JSON.")
                return
            if not isinstance(body, dict):
                self._send_err(400, "bad_json", "Request JSON must be an object.")
                return

            try:
                if path == "/api/action/preview":
                    act = body.get("action")
                    params = body.get("params")
                    if not isinstance(act, str) or not isinstance(params, dict):
                        self._send_err(400, "invalid_params", "Preview requires 'action' string and 'params' object.")
                        return
                    res = action_engine.preview(act, params)
                    self._send_json(200, res)
                elif path == "/api/action/apply":
                    pid = body.get("preview_id")
                    if not isinstance(pid, str):
                        self._send_err(400, "invalid_params", "Apply requires 'preview_id' string.")
                        return
                    res = action_engine.apply(pid)
                    self._send_json(200, res)
                elif path == "/api/action/tip":
                    op = body.get("op")
                    tid = body.get("tip_id") or ""
                    day = body.get("today") or ""
                    if not isinstance(op, str):
                        self._send_err(400, "invalid_params", "Tip update requires 'op' string.")
                        return
                    res = action_engine.update_tip_state(op, str(tid), str(day))
                    self._send_json(200, res)
                else:
                    aid = body.get("action_id")
                    if not isinstance(aid, str):
                        self._send_err(400, "invalid_params", "Undo requires 'action_id' string.")
                        return
                    res = action_engine.undo(aid)
                    self._send_json(200, res)
            except actions.ActionError as exc:
                self._send_err(exc.status, exc.code, exc.message)

    return DashboardHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="AGY Dashboard v3 — Live Telemetry, Habit Coach & Skills")
    parser.add_argument("--serve", action="store_true", help="Run live HTTP server on localhost")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument("--open", action="store_true", help="Open dashboard in your default browser")
    parser.add_argument("--snapshot", action="store_true", help="Generate offline single-file HTML snapshot")
    args = parser.parse_args()

    if args.snapshot or not args.serve:
        payload = collectors.build_dashboard_payload()
        SNAPSHOT_PATH.write_text(render_page(payload, inline=True, token=""), encoding="utf-8")
        print(f"Snapshot written: {SNAPSHOT_PATH} ({SNAPSHOT_PATH.stat().st_size / 1024:.1f} KB)")
        if args.open and not args.serve:
            webbrowser.open(SNAPSHOT_PATH.resolve().as_uri())

    if args.serve:
        launch_token = secrets.token_urlsafe(32)
        url = f"http://127.0.0.1:{args.port}/"
        print(f"AGY Dashboard v3 live at {url} (Press Ctrl+C to stop)")
        if args.open:
            webbrowser.open(url)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(port=args.port, token=launch_token))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
