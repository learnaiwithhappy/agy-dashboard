#!/usr/bin/env python3
"""
AGY Dashboard — Local Live Command Center for Antigravity CLI
Zero external dependencies (Python 3 stdlib only).

Usage:
  python agy_dashboard.py --serve --open          # Start live dashboard on http://127.0.0.1:8765/
  python agy_dashboard.py --serve --port 8765     # Start live server without auto-opening browser
  python agy_dashboard.py --snapshot              # Write standalone offline HTML snapshot
"""

from __future__ import annotations

import argparse
import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
TEMPLATE_PATH = ROOT / "template.html"
SNAPSHOT_PATH = ROOT / "agy_dashboard_snapshot.html"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import collectors  # noqa: E402


def render_page(payload: dict[str, Any]) -> str:
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    data_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return tpl.replace("__DATA_JSON__", data_json)


def make_handler():
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send(self, code: int, ctype: str, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/api/refresh":
                payload = collectors.build_dashboard_payload()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send(200, "application/json; charset=utf-8", body)
                return

            if path in ("/", "/index.html", "/agy_dashboard.html", "/skills_explorer.html"):
                payload = collectors.build_dashboard_payload()
                page = render_page(payload).encode("utf-8")
                self._send(200, "text/html; charset=utf-8", page)
                return

            self._send(404, "text/plain; charset=utf-8", b"Not Found")

    return DashboardHandler


def main() -> int:
    parser = argparse.ArgumentParser(description="AGY Dashboard — Live Telemetry, Efficiency Coach & Skills")
    parser.add_argument("--serve", action="store_true", help="Run live HTTP server on localhost")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument("--open", action="store_true", help="Open dashboard in your default browser")
    parser.add_argument("--snapshot", action="store_true", help="Generate offline HTML snapshot file")
    args = parser.parse_args()

    if args.snapshot or not args.serve:
        payload = collectors.build_dashboard_payload()
        SNAPSHOT_PATH.write_text(render_page(payload), encoding="utf-8")
        print(f"Snapshot written: {SNAPSHOT_PATH} ({SNAPSHOT_PATH.stat().st_size / 1024:.1f} KB)")
        if args.open and not args.serve:
            webbrowser.open(SNAPSHOT_PATH.resolve().as_uri())

    if args.serve:
        url = f"http://127.0.0.1:{args.port}/"
        print(f"AGY Dashboard live at {url} (Press Ctrl+C to stop)")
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
