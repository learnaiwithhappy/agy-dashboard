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
import json
import re
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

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
    "js/home.js",
    "js/usage.js",
    "js/coach.js",
    "js/skills.js",
    "js/repos.js",
    "js/mcp.js",
    "js/main.js",
]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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


def render_page(payload: dict[str, Any], inline: bool = False) -> str:
    tpl = INDEX_PATH.read_text(encoding="utf-8")
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = tpl.replace("__DATA_JSON__", data_json)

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


def make_handler():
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

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]

            if path.startswith("/static/"):
                asset = resolve_static_asset(path)
                if asset is None:
                    self._send(404, "text/plain; charset=utf-8", b"Not Found")
                else:
                    self._send(200, asset[0], asset[1])
                return

            if path == "/api/refresh":
                payload = collectors.build_dashboard_payload()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send(200, "application/json; charset=utf-8", body)
                return

            if path in ("/", "/index.html", "/agy_dashboard.html", "/skills_explorer.html"):
                payload = collectors.build_dashboard_payload()
                page = render_page(payload, inline=False).encode("utf-8")
                self._send(200, "text/html; charset=utf-8", page)
                return

            self._send(404, "text/plain; charset=utf-8", b"Not Found")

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
        SNAPSHOT_PATH.write_text(render_page(payload, inline=True), encoding="utf-8")
        print(f"Snapshot written: {SNAPSHOT_PATH} ({SNAPSHOT_PATH.stat().st_size / 1024:.1f} KB)")
        if args.open and not args.serve:
            webbrowser.open(SNAPSHOT_PATH.resolve().as_uri())

    if args.serve:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"AGY Dashboard v3 live at {url} (Press Ctrl+C to stop)")
        if args.open:
            webbrowser.open(url)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler())
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
