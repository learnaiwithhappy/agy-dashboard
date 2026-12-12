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
import queue
import re
import secrets
import sys
import threading
import urllib.parse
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
    "media-src 'self'; "
    "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; "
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
    "js/terminal.js",
    "js/home.js",
    "js/usage.js",
    "js/coach.js",
    "js/skills.js",
    "js/repos.js",
    "js/mcp.js",
    "js/main.js",
]

MAX_ACTION_BODY_BYTES = 16384
LOOPBACK_CLIENT_IPS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
TERMINAL_POST_PATHS = ("/api/terminal/session", "/api/terminal/ticket", "/api/terminal/close")

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import actions  # noqa: E402
import agy_cli  # noqa: E402
import audio_briefing  # noqa: E402
import collectors  # noqa: E402
import pty_bridge  # noqa: E402
import sse_watcher  # noqa: E402
import ws_stdlib  # noqa: E402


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

    # Strip live-only vendored terminal assets so offline snapshots stay zero-dep and clean
    html = re.sub(
        r'\s*<link\s+rel="stylesheet"\s+href="/static/vendor/[^"]+"\s*/?>',
        "",
        html,
    )
    html = re.sub(
        r'\s*<script\b[^>]*\bsrc="/static/vendor/[^"]+"[^>]*>\s*</script>',
        "",
        html,
    )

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


def _build_default_engine() -> tuple[
    actions.ActionEngine,
    audio_briefing.AudioBriefingManager,
    actions.GhStatusCache,
    Callable[[], list[dict[str, Any]]],
    Callable[[dict[str, Any]], None],
]:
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

    def used_slugs_provider() -> set[str]:
        pl = get_cached_payload(force_refresh=False)
        return {
            str(s.get("id") or "").lower()
            for s in pl.get("skills", [])
            if int(s.get("used_count") or 0) > 0 and s.get("id")
        }

    def repo_lookup(repo_key: str) -> Path | None:
        key_low = (repo_key or "").strip().lower()
        if not key_low:
            return None
        for force_ref in (False, True):
            pl = get_cached_payload(force_refresh=force_ref)
            for r in pl.get("git_repos", []):
                if str(r.get("name") or "").lower() == key_low or str(r.get("path_masked") or "").lower() == key_low:
                    p = Path(str(r.get("path") or ""))
                    if p.exists() and (p / ".git").exists():
                        return p
        return None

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
        used_slugs_provider=used_slugs_provider,
        repo_lookup=repo_lookup,
    )
    audio_mgr = audio_briefing.AudioBriefingManager(
        state_dir=collectors.AGY_STATE_DIR,
        payload_provider=lambda: get_cached_payload(force_refresh=False),
    )
    gh_cache = actions.GhStatusCache()
    return engine, audio_mgr, gh_cache, lambda: get_cached_payload(False).get("git_repos", []), set_cached_payload


def _default_terminal_roots(repos_fn: Callable[[], list[dict[str, Any]]]) -> Callable[[], list[Path]]:
    """Allowed terminal workspaces: discovered repos plus user-configured scan folders."""

    def provider() -> list[Path]:
        roots: list[Path] = []
        try:
            for r in repos_fn() or []:
                p = str(r.get("path") or "")
                if p:
                    roots.append(Path(p))
        except Exception:
            pass
        try:
            roots.extend(collectors.load_repos_config().get("extra_roots") or [])
        except Exception:
            pass
        return roots

    return provider


def make_handler(
    port: int = 8765,
    token: str | None = None,
    engine: actions.ActionEngine | None = None,
    audio_manager: audio_briefing.AudioBriefingManager | None = None,
    gh_checker: actions.GhStatusCache | None = None,
    repos_provider: Callable[[], list[dict[str, Any]]] | None = None,
    terminal_enabled: bool = True,
    terminal_manager: pty_bridge.TerminalSessionManager | None = None,
    quota_syncer: agy_cli.QuotaSyncCache | None = None,
    sse_hub: sse_watcher.TranscriptSseHub | None = None,
    conversations_lister: Callable[..., dict[str, Any]] | None = None,
):
    allowed_port = int(port)
    expected_token = secrets.token_urlsafe(32) if token is None else token
    allowed_hosts = {f"127.0.0.1:{allowed_port}", f"localhost:{allowed_port}"}
    allowed_origins = {f"http://127.0.0.1:{allowed_port}", f"http://localhost:{allowed_port}"}

    if engine is None:
        action_engine, default_audio_mgr, default_gh_cache, default_repos_fn, update_payload_cache = _build_default_engine()
        audio_mgr = audio_manager or default_audio_mgr
        gh_mgr = gh_checker or default_gh_cache
        repos_fn = repos_provider or default_repos_fn
    else:
        action_engine = engine
        audio_mgr = audio_manager or audio_briefing.AudioBriefingManager(
            state_dir=action_engine.state_dir,
            payload_provider=lambda: {},
        )
        gh_mgr = gh_checker or actions.GhStatusCache()
        repos_fn = repos_provider or (lambda: [])
        update_payload_cache = lambda _pl: None  # noqa: E731

    term_mgr = terminal_manager or pty_bridge.TerminalSessionManager(
        allowed_roots_provider=_default_terminal_roots(repos_fn),
    )
    quota_mgr = quota_syncer or agy_cli.QuotaSyncCache(state_dir=action_engine.state_dir)
    active_sse_hub = sse_hub or sse_watcher.TranscriptSseHub(
        brain_dir=collectors.BRAIN_DIR,
        state_dir=action_engine.state_dir,
    )
    convs_lister = conversations_lister or agy_cli.list_idle_conversations

    class DashboardHandler(BaseHTTPRequestHandler):
        terminal_manager = term_mgr
        sse_hub = active_sse_hub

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

        def _handle_terminal_ws(self, qparams: dict[str, list[str]]) -> None:
            """Loopback-only WebSocket bridge between the page and one PTY session (8-step gate)."""
            client_ip = str(self.client_address[0] if self.client_address else "")
            if client_ip not in LOOPBACK_CLIENT_IPS:
                self._send_err(403, "not_loopback", "Terminal connections are only accepted from this machine.")
                return
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin not in allowed_origins:
                self._send_err(403, "bad_origin", "Invalid or missing Origin header.")
                return
            try:
                ws_key = ws_stdlib.validate_handshake(self.headers)
            except ws_stdlib.WsHandshakeError as exc:
                self._send_err(exc.status, exc.code, exc.message)
                return
            session_id = str((qparams.get("session") or [""])[0])
            ticket = str((qparams.get("ticket") or [""])[0])
            stream_safe = str((qparams.get("ss") or ["0"])[0]) == "1"
            try:
                session = term_mgr.redeem_ticket(session_id, ticket)
            except pty_bridge.TerminalError as exc:
                self._send_err(exc.status, exc.code, exc.message)
                return

            self.close_connection = True
            # Browsers reject a WebSocket upgrade answered with HTTP/1.0 (the stdlib default).
            self.protocol_version = "HTTP/1.1"
            self.send_response(101, "Switching Protocols")
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            self.send_header("Sec-WebSocket-Accept", ws_stdlib.compute_accept(ws_key))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()

            conn = ws_stdlib.WsConnection(self.rfile, self.wfile)
            streamer = pty_bridge.TerminalStreamer(
                lambda text: conn.send_json({"type": "output", "data": text}),
                stream_safe=stream_safe,
            )

            def on_exit(code: int | None) -> None:
                streamer.flush()
                conn.send_json({"type": "exit", "code": code})
                conn.send_close(ws_stdlib.CLOSE_NORMAL, "agy exited")

            try:
                session.attach(streamer.on_output, on_exit)
            except pty_bridge.TerminalError as exc:
                conn.send_json({"type": "error", "code": exc.code, "message": exc.message})
                conn.send_close(ws_stdlib.CLOSE_NORMAL, exc.code)
                return

            conn.send_json({"type": "meta", "session": session.describe(term_mgr.home), "stream_safe": stream_safe})
            try:
                while True:
                    msg = conn.recv_message()
                    if msg is None:
                        break
                    opcode, payload = msg
                    if opcode != ws_stdlib.OP_TEXT:
                        continue
                    try:
                        data = json.loads(payload.decode("utf-8", errors="replace"))
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    mtype = data.get("type")
                    try:
                        if mtype == "input" and isinstance(data.get("data"), str):
                            session.write_input(data["data"])
                        elif mtype == "resize":
                            session.resize(data.get("cols"), data.get("rows"))
                        elif mtype == "stream_safe":
                            streamer.set_stream_safe(bool(data.get("enabled")))
                        elif mtype == "ping":
                            conn.send_json({"type": "pong"})
                    except pty_bridge.TerminalError as exc:
                        conn.send_json({"type": "error", "code": exc.code, "message": exc.message})
                    except OSError:
                        conn.send_json({"type": "error", "code": "write_failed", "message": "Terminal is no longer accepting input."})
            finally:
                session.detach()
                streamer.close()

        def _handle_sse_events(self) -> None:
            """Stream debounced local transcript & state updates over loopback-gated SSE."""
            client_ip = str(self.client_address[0] if self.client_address else "")
            if client_ip not in LOOPBACK_CLIENT_IPS:
                self._send_err(403, "not_loopback", "SSE connections are only accepted from this machine.")
                return
            sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sec_site == "cross-site":
                self._send_err(403, "cross_site_blocked", "Cross-site event stream requests are forbidden.")
                return
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin and origin not in allowed_origins:
                self._send_err(403, "bad_origin", "Invalid Origin header.")
                return

            self.close_connection = True
            self.protocol_version = "HTTP/1.1"
            self.send_response(200, "OK")
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.end_headers()

            q = active_sse_hub.subscribe()
            try:
                self.wfile.write(sse_watcher.format_sse_event("ready", {"ok": True}))
                self.wfile.flush()
                while True:
                    try:
                        evt = q.get(timeout=active_sse_hub.keepalive_sec)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if evt is None:
                        break
                    self.wfile.write(sse_watcher.format_sse_event("update", evt))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                active_sse_hub.unsubscribe(q)

        def do_OPTIONS(self) -> None:
            if not self._check_host():
                return
            self._send_err(405, "method_not_allowed", "OPTIONS is not allowed.")

        def do_GET(self) -> None:
            if not self._check_host():
                return
            path = self.path.split("?", 1)[0]

            if path.startswith("/api/terminal/"):
                if not terminal_enabled:
                    self._send_err(403, "terminal_disabled", "Embedded terminal is disabled (--no-terminal).")
                    return
                qs_raw = self.path.split("?", 1)[1] if "?" in self.path else ""
                if path == "/api/terminal/ws":
                    self._handle_terminal_ws(urllib.parse.parse_qs(qs_raw))
                    return
                if path == "/api/terminal/status":
                    if not self._check_token():
                        return
                    self._send_json(200, {
                        "enabled": True,
                        "platform_supported": pty_bridge.platform_supported(),
                        "agy_available": term_mgr.agy_available(),
                        "max_sessions": term_mgr.max_sessions,
                        "sessions": term_mgr.list_sessions(),
                    })
                    return
                if path in TERMINAL_POST_PATHS:
                    self._send_err(405, "method_not_allowed", "Use POST for terminal session endpoints.")
                    return
                self._send_err(404, "not_found", "Unknown terminal endpoint.")
                return

            if path == "/api/events":
                self._handle_sse_events()
                return

            if path == "/api/conversations/idle":
                if not self._check_token():
                    return
                qs_raw = self.path.split("?", 1)[1] if "?" in self.path else ""
                qparams = urllib.parse.parse_qs(qs_raw)
                raw_lim = (qparams.get("limit") or ["20"])[0]
                try:
                    lim = int(raw_lim)
                except ValueError:
                    lim = 20
                sort_key = str((qparams.get("sort") or ["size"])[0])
                try:
                    self._send_json(200, convs_lister(limit=lim, sort=sort_key))
                except agy_cli.AgyCliError as exc:
                    self._send_err(exc.status, exc.code, exc.message)
                return

            if path == "/api/action/history":
                if not self._check_token():
                    return
                self._send_json(200, {"history": action_engine.history(50)})
                return

            if path == "/api/repos/inspect":
                if not self._check_token():
                    return
                qs_raw = self.path.split("?", 1)[1] if "?" in self.path else ""
                qparams = urllib.parse.parse_qs(qs_raw)
                repo_key = str((qparams.get("repo") or [""])[0])
                try:
                    self._send_json(200, action_engine.inspect_repo_for_commit(repo_key))
                except actions.ActionError as exc:
                    self._send_err(exc.status, exc.code, exc.message)
                return

            if path == "/api/audio/status":
                if not self._check_token():
                    return
                qs = self.path.split("?", 1)[1] if "?" in self.path else ""
                force_chk = "check=1" in qs
                self._send_json(200, audio_mgr.status(force_auth_check=force_chk))
                return

            if path.startswith("/api/audio/file/"):
                sec_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
                if sec_site == "cross-site":
                    self._send_err(403, "cross_site_blocked", "Cross-site media requests are forbidden.")
                    return
                fname = path[len("/api/audio/file/"):]
                audio_asset = audio_mgr.read_audio_file(fname)
                if audio_asset is None:
                    self._send(404, "text/plain; charset=utf-8", b"Not Found")
                else:
                    self._send(200, audio_asset[0], audio_asset[1])
                return

            if path in (
                "/api/action/preview",
                "/api/action/apply",
                "/api/action/undo",
                "/api/action/tip",
                "/api/audio/generate",
                "/api/repos/gh_status",
                "/api/quota/sync",
            ):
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
            if path.startswith("/api/terminal/") and not terminal_enabled:
                self._send_err(403, "terminal_disabled", "Embedded terminal is disabled (--no-terminal).")
                return
            if path not in (
                "/api/action/preview",
                "/api/action/apply",
                "/api/action/undo",
                "/api/action/tip",
                "/api/audio/generate",
                "/api/repos/gh_status",
                "/api/quota/sync",
                *TERMINAL_POST_PATHS,
            ):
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
                if path == "/api/terminal/session":
                    res = term_mgr.create_session(body)
                    self._send_json(201, res)
                    return
                if path == "/api/terminal/ticket":
                    self._send_json(200, term_mgr.issue_ticket(body.get("session_id")))
                    return
                if path == "/api/terminal/close":
                    self._send_json(200, term_mgr.close_session(body.get("session_id")))
                    return
            except pty_bridge.TerminalError as exc:
                self._send_err(exc.status, exc.code, exc.message)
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
                    active_sse_hub.broadcast("action_applied", [f"action:{res.get('action_id', '')}"])
                    self._send_json(200, res)
                elif path == "/api/quota/sync":
                    try:
                        res = quota_mgr.sync(force=bool(body.get("force", False)))
                    except agy_cli.AgyCliError as exc:
                        self._send_err(exc.status, exc.code, exc.message)
                        return
                    active_sse_hub.broadcast("quota_synced", ["state:live_quota_sync.json"])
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
                elif path == "/api/audio/generate":
                    fmt = str(body.get("format") or "brief")
                    length = str(body.get("length") or "short")
                    res = audio_mgr.start_generation(fmt=fmt, length=length)
                    self._send_json(202, res)
                elif path == "/api/repos/gh_status":
                    force_gh = bool(body.get("force", False))
                    res = gh_mgr.check(repos_fn(), force=force_gh)
                    self._send_json(200, res)
                else:
                    aid = body.get("action_id")
                    if not isinstance(aid, str):
                        self._send_err(400, "invalid_params", "Undo requires 'action_id' string.")
                        return
                    res = action_engine.undo(aid)
                    active_sse_hub.broadcast("action_undone", [f"undo:{aid}"])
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
    parser.add_argument(
        "--no-terminal",
        action="store_true",
        help="Disable the embedded AGY terminal (all /api/terminal/* routes return 403)",
    )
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
        term_note = "terminal disabled" if args.no_terminal else "embedded terminal available"
        print(f"AGY Dashboard live at {url} ({term_note}; press Ctrl+C to stop)")
        if args.open:
            webbrowser.open(url)
        handler_cls = make_handler(port=args.port, token=launch_token, terminal_enabled=not args.no_terminal)
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler_cls)
        server.daemon_threads = True
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            handler_cls.sse_hub.shutdown()
            handler_cls.terminal_manager.shutdown_all()
            server.server_close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
