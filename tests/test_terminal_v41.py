"""AGY Dashboard v4.1 — PTY bridge, RFC 6455 codec, and terminal security gate tests."""

from __future__ import annotations

import email
import io
import json
import os
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import actions  # noqa: E402
import agy_dashboard  # noqa: E402
import pty_bridge  # noqa: E402
import ws_stdlib  # noqa: E402

TOKEN = "test-launch-token-v41"
WS_KEY = "dGhlIHNhbXBsZSBub25jZQ=="
MASK = b"\x11\x22\x33\x44"


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

class FakeProc:
    """Stand-in PTY process: tests push output bytes and inspect writes/resizes."""

    def __init__(self, argv, cwd, cols, rows, initial: bytes = b"") -> None:
        self.argv = argv
        self.cwd = cwd
        self.size = (cols, rows)
        self.writes: list[bytes] = []
        self.pid = 4242
        self.code: int | None = None
        self.terminated = False
        self._q: queue.Queue[bytes] = queue.Queue()
        if initial:
            self._q.put(initial)

    def read(self, n: int = 65536) -> bytes:
        return self._q.get()

    def emit(self, data: bytes) -> None:
        self._q.put(data)

    def exit(self, code: int = 0) -> None:
        self.code = code
        self._q.put(b"")

    def write(self, data: bytes) -> None:
        self.writes.append(data)

    def resize(self, cols: int, rows: int) -> None:
        self.size = (cols, rows)

    def poll(self):
        return self.code

    def terminate(self) -> None:
        self.terminated = True
        if self.code is None:
            self.code = -1
            self._q.put(b"")


class FakeFactory:
    def __init__(self, initial: bytes = b"") -> None:
        self.procs: list[FakeProc] = []
        self.initial = initial

    def __call__(self, argv, cwd, cols, rows):
        proc = FakeProc(argv, cwd, cols, rows, self.initial)
        self.procs.append(proc)
        return proc


class _InMemorySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self.wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):
        return self._rfile if "r" in mode else self.wfile

    def sendall(self, data: bytes) -> None:
        self.wfile.write(data)


LAST_STATUS_LINE: list[str] = [""]


def _dispatch(handler_cls, raw: bytes, client_ip: str = "127.0.0.1") -> tuple[int, dict[str, str], bytes]:
    sock = _InMemorySocket(raw)
    handler_cls(sock, (client_ip, 55001), None)
    head, body = sock.wfile.getvalue().split(b"\r\n\r\n", 1)
    lines = head.decode("iso-8859-1").split("\r\n")
    LAST_STATUS_LINE[0] = lines[0]
    status = int(lines[0].split()[1])
    msg = email.message_from_string("\r\n".join(lines[1:]))
    return status, {k.lower(): v for k, v in msg.items()}, body


def _client_frame(obj: dict) -> bytes:
    return ws_stdlib.encode_frame(ws_stdlib.OP_TEXT, json.dumps(obj).encode("utf-8"), mask_key=MASK)


def _client_close() -> bytes:
    return ws_stdlib.encode_frame(ws_stdlib.OP_CLOSE, ws_stdlib.build_close_payload(1000), mask_key=MASK)


def _server_frames(body: bytes) -> list[tuple[int, bytes]]:
    rf = io.BytesIO(body)
    out: list[tuple[int, bytes]] = []
    while True:
        try:
            _fin, op, payload = ws_stdlib.read_frame(rf, require_mask=False)
        except ws_stdlib.WsClosed:
            return out
        out.append((op, payload))


def _wait_for(pred, timeout: float = 3.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if pred():
            return True
        time.sleep(0.01)
    return pred()


# --------------------------------------------------------------------------- #
# RFC 6455 codec
# --------------------------------------------------------------------------- #

class WebSocketCodecTests(unittest.TestCase):
    def test_accept_key_matches_rfc6455_example(self) -> None:
        self.assertEqual(ws_stdlib.compute_accept(WS_KEY), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_handshake_validation(self) -> None:
        good = {"Upgrade": "websocket", "Connection": "keep-alive, Upgrade",
                "Sec-WebSocket-Version": "13", "Sec-WebSocket-Key": WS_KEY}
        self.assertEqual(ws_stdlib.validate_handshake(good), WS_KEY)
        for bad, code in (
            ({**good, "Upgrade": "h2c"}, "bad_upgrade"),
            ({**good, "Connection": "keep-alive"}, "bad_upgrade"),
            ({**good, "Sec-WebSocket-Version": "8"}, "bad_ws_version"),
            ({**good, "Sec-WebSocket-Key": "c2hvcnQ="}, "bad_ws_key"),
        ):
            with self.assertRaises(ws_stdlib.WsHandshakeError) as ctx:
                ws_stdlib.validate_handshake(bad)
            self.assertEqual(ctx.exception.code, code)

    def test_masked_roundtrip_for_all_length_encodings(self) -> None:
        for size in (0, 5, 125, 126, 4000, 65535, 65536):
            payload = bytes(i % 251 for i in range(size))
            frame = ws_stdlib.encode_frame(ws_stdlib.OP_BINARY, payload, mask_key=MASK)
            fin, op, got = ws_stdlib.read_frame(io.BytesIO(frame), require_mask=True, max_payload=70000)
            self.assertTrue(fin)
            self.assertEqual(op, ws_stdlib.OP_BINARY)
            self.assertEqual(got, payload)

    def test_rejects_unmasked_oversized_and_reserved_bit_frames(self) -> None:
        unmasked = ws_stdlib.encode_frame(ws_stdlib.OP_TEXT, b"hi")
        with self.assertRaises(ws_stdlib.WsProtocolError) as c1:
            ws_stdlib.read_frame(io.BytesIO(unmasked), require_mask=True)
        self.assertEqual(c1.exception.close_code, ws_stdlib.CLOSE_PROTOCOL_ERROR)

        big = ws_stdlib.encode_frame(ws_stdlib.OP_TEXT, b"x" * 70000, mask_key=MASK)
        with self.assertRaises(ws_stdlib.WsProtocolError) as c2:
            ws_stdlib.read_frame(io.BytesIO(big), require_mask=True)
        self.assertEqual(c2.exception.close_code, ws_stdlib.CLOSE_TOO_BIG)

        rsv = bytearray(ws_stdlib.encode_frame(ws_stdlib.OP_TEXT, b"hi", mask_key=MASK))
        rsv[0] |= 0x40
        with self.assertRaises(ws_stdlib.WsProtocolError):
            ws_stdlib.read_frame(io.BytesIO(bytes(rsv)), require_mask=True)

    def test_connection_answers_ping_reassembles_fragments_and_echoes_close(self) -> None:
        stream = (
            ws_stdlib.encode_frame(ws_stdlib.OP_PING, b"p1", mask_key=MASK)
            + ws_stdlib.encode_frame(ws_stdlib.OP_TEXT, b"hello ", mask_key=MASK, fin=False)
            + ws_stdlib.encode_frame(ws_stdlib.OP_CONT, b"world", mask_key=MASK, fin=True)
            + _client_close()
        )
        out = io.BytesIO()
        conn = ws_stdlib.WsConnection(io.BytesIO(stream), out)
        self.assertEqual(conn.recv_message(), (ws_stdlib.OP_TEXT, b"hello world"))
        self.assertIsNone(conn.recv_message())
        frames = _server_frames(out.getvalue())
        self.assertEqual(frames[0], (ws_stdlib.OP_PONG, b"p1"))
        self.assertEqual(frames[-1][0], ws_stdlib.OP_CLOSE)


# --------------------------------------------------------------------------- #
# Launch allowlist & binary resolution
# --------------------------------------------------------------------------- #

class AgyLaunchAllowlistTests(unittest.TestCase):
    def test_builds_expected_argv(self) -> None:
        self.assertEqual(pty_bridge.build_agy_argv("agy", {}), ["agy"])
        self.assertEqual(pty_bridge.build_agy_argv("agy", {"session_mode": "continue"}), ["agy", "--continue"])
        self.assertEqual(
            pty_bridge.build_agy_argv("agy", {
                "session_mode": "resume", "conversation_id": "d6d4a4f9-620c-4997-8194-22298c2f23ed",
                "model": "Orchestrator (Carbon)", "mode": "plan", "effort": "high",
            }),
            ["agy", "--conversation", "d6d4a4f9-620c-4997-8194-22298c2f23ed",
             "--model", "Orchestrator (Carbon)", "--mode", "plan", "--effort", "high"],
        )
        self.assertEqual(pty_bridge.build_agy_argv("agy", {"mode": "default"}), ["agy"])

    def test_rejects_dangerous_unknown_and_malformed_options(self) -> None:
        bad_cases = [
            {"model": "--dangerously-skip-permissions"},
            {"mode": "dangerously-skip-permissions"},
            {"extra_flag": "--dangerously-skip-permissions"},
            {"args": ["--print", "hi"]},
            {"model": "-p evil"},
            {"model": "gemini; rm -rf ~"},
            {"model": "gemini && calc"},
            {"mode": "yolo"},
            {"effort": "ultra"},
            {"session_mode": "shell"},
            {"session_mode": "resume", "conversation_id": "../../etc"},
            {"session_mode": "resume"},
        ]
        for params in bad_cases:
            with self.assertRaises(pty_bridge.TerminalError, msg=str(params)) as ctx:
                pty_bridge.build_agy_argv("agy", params)
            self.assertEqual(ctx.exception.status, 400)

    def test_binary_resolver_only_accepts_agy(self) -> None:
        exe = "agy.exe" if os.name == "nt" else "agy"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "bin" / exe
            real.parent.mkdir()
            real.write_bytes(b"")
            impostor = root / ("python.exe" if os.name == "nt" else "python")
            impostor.write_bytes(b"")
            batch = root / "agy.cmd"
            batch.write_bytes(b"@echo off")
            home = root / "home"
            home.mkdir()

            self.assertEqual(
                pty_bridge.resolve_agy_binary({"AGY_BIN": str(real)}, lambda _n: None, home), str(real)
            )
            self.assertIsNone(pty_bridge.resolve_agy_binary({"AGY_BIN": str(impostor)}, lambda _n: None, home))
            self.assertIsNone(pty_bridge.resolve_agy_binary({}, lambda _n: str(batch), home))
            if os.name == "nt":
                local = root / "local"
                (local / "agy" / "bin").mkdir(parents=True)
                (local / "agy" / "bin" / "agy.exe").write_bytes(b"")
                self.assertEqual(
                    pty_bridge.resolve_agy_binary({"LOCALAPPDATA": str(local)}, lambda _n: None, home),
                    str(local / "agy" / "bin" / "agy.exe"),
                )


# --------------------------------------------------------------------------- #
# Stream-Safe scrubbing
# --------------------------------------------------------------------------- #

class StreamSafeScrubberTests(unittest.TestCase):
    def test_equal_length_masking_keeps_box_borders_aligned(self) -> None:
        names = ["benso"]
        line = "│ Path : C:\\Users\\Benso\\repos   mail: benso@example.com │"
        out = pty_bridge.scrub_text(line, names)
        self.assertEqual(len(out), len(line))
        self.assertNotIn("benso", out.lower())
        self.assertTrue(out.startswith("│") and out.endswith("│"))
        self.assertIn("C:\\Users\\user_\\repos", out)
        self.assertIn("*****@*******.***", out)

    def test_short_names_use_u_mask_and_are_length_safe(self) -> None:
        self.assertEqual(pty_bridge.scrub_text("hi bob!", ["bob"]), "hi uuu!")
        self.assertEqual(pty_bridge.scrub_text("hi al", ["al"]), "hi al")  # < 3 chars ignored

    def test_incremental_holdback_catches_names_split_across_chunks(self) -> None:
        sc = pty_bridge.StreamSafeScrubber(["benso"], enabled=True)
        first = sc.feed("C:\\Users\\Ben")
        self.assertEqual(first, "C:\\Users\\")
        self.assertEqual(sc.pending, "Ben")
        self.assertEqual(sc.feed("so\\x\r\n"), "user_\\x\r\n")
        self.assertEqual(sc.pending, "")
        sc.feed("contact jo@exa")
        self.assertEqual(sc.feed("mple.com ok"), "**@*******.*** ok")

    def test_disabled_scrubber_passes_through(self) -> None:
        sc = pty_bridge.StreamSafeScrubber(["benso"], enabled=False)
        self.assertEqual(sc.feed("C:\\Users\\benso"), "C:\\Users\\benso")
        self.assertEqual(sc.pending, "")

    def test_streamer_flushes_held_tail_after_idle(self) -> None:
        sent: list[str] = []
        st = pty_bridge.TerminalStreamer(sent.append, names=["benso"], stream_safe=True, flush_delay=0.01)
        st.on_output("typed: ben")
        self.assertEqual("".join(sent), "typed: ")
        self.assertTrue(_wait_for(lambda: "".join(sent) == "typed: ben", 1.0))
        st.set_stream_safe(False)
        st.on_output("benso")
        self.assertTrue(_wait_for(lambda: "".join(sent).endswith("benso"), 1.0))
        st.close()


# --------------------------------------------------------------------------- #
# Session manager
# --------------------------------------------------------------------------- #

class _ManagerFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / "home"
        self.repo = self.home / "source" / "repos" / "demo-repo"
        (self.repo / "src").mkdir(parents=True)
        self.outside = self.root / "outside"
        self.outside.mkdir()
        self.now = [1000.0]
        self.factory = FakeFactory(initial=b"agy ready\r\n")
        self.agy_path = "agy.exe"
        self.mgr = pty_bridge.TerminalSessionManager(
            agy_resolver=lambda: self.agy_path,
            allowed_roots_provider=lambda: [self.repo],
            process_factory=self.factory,
            home=self.home,
            clock=lambda: self.now[0],
        )

    def tearDown(self) -> None:
        self.mgr.shutdown_all()
        self._tmp.cleanup()


class TerminalSessionManagerTests(_ManagerFixture):
    def test_workspace_allowlist(self) -> None:
        for ok in (None, "~", str(self.home), str(self.repo), str(self.repo / "src"), "~/source/repos/demo-repo"):
            info = self.mgr.create_session({"cwd": ok})
            self.mgr.close_session(info["session_id"])
        self.assertEqual(self.factory.procs[-1].cwd, str(self.repo))
        for bad in (str(self.outside), str(self.home / "source"), str(self.root / "missing"), "C:\\Windows" if os.name == "nt" else "/etc"):
            with self.assertRaises(pty_bridge.TerminalError, msg=bad) as ctx:
                self.mgr.create_session({"cwd": bad})
            self.assertEqual(ctx.exception.code, "workspace_not_allowed")

    def test_session_cap_is_enforced_and_frees_after_exit(self) -> None:
        infos = [self.mgr.create_session({}) for _ in range(3)]
        with self.assertRaises(pty_bridge.TerminalError) as ctx:
            self.mgr.create_session({})
        self.assertEqual((ctx.exception.status, ctx.exception.code), (409, "max_sessions"))
        self.factory.procs[0].exit(0)
        sess0 = self.mgr._sessions[infos[0]["session_id"]]
        self.assertTrue(_wait_for(lambda: sess0.exited))
        self.mgr.create_session({})

    def test_tickets_are_single_use_bound_and_expire(self) -> None:
        info = self.mgr.create_session({})
        sid, ticket = info["session_id"], info["ws_ticket"]
        other = self.mgr.create_session({})
        with self.assertRaises(pty_bridge.TerminalError):
            self.mgr.redeem_ticket(other["session_id"], ticket)  # wrong session (and consumes it)
        with self.assertRaises(pty_bridge.TerminalError):
            self.mgr.redeem_ticket(sid, ticket)  # already consumed

        fresh = self.mgr.issue_ticket(sid)["ws_ticket"]
        self.assertIs(self.mgr.redeem_ticket(sid, fresh), self.mgr._sessions[sid])
        with self.assertRaises(pty_bridge.TerminalError) as replay:
            self.mgr.redeem_ticket(sid, fresh)
        self.assertEqual(replay.exception.code, "bad_ticket")

        late = self.mgr.issue_ticket(sid)["ws_ticket"]
        self.now[0] += pty_bridge.TICKET_TTL_SEC + 1
        with self.assertRaises(pty_bridge.TerminalError):
            self.mgr.redeem_ticket(sid, late)

    def test_missing_agy_close_and_scrollback(self) -> None:
        self.agy_path = None
        with self.assertRaises(pty_bridge.TerminalError) as ctx:
            self.mgr.create_session({})
        self.assertEqual((ctx.exception.status, ctx.exception.code), (503, "agy_not_found"))
        self.agy_path = "agy.exe"

        info = self.mgr.create_session({"session_mode": "continue"})
        sess = self.mgr._sessions[info["session_id"]]
        self.assertTrue(_wait_for(lambda: "agy ready" in sess.scrollback))
        self.assertEqual(info["args"], ["--continue"])
        self.mgr.close_session(info["session_id"])
        self.assertTrue(self.factory.procs[-1].terminated)
        self.assertEqual(self.mgr.list_sessions(), [])
        with self.assertRaises(pty_bridge.TerminalError):
            self.mgr.close_session(info["session_id"])


# --------------------------------------------------------------------------- #
# HTTP + WebSocket security gate
# --------------------------------------------------------------------------- #

class TerminalHttpGateTests(_ManagerFixture):
    def setUp(self) -> None:
        super().setUp()
        self.engine = actions.ActionEngine(
            state_dir=self.root / ".agy-dashboard",
            gemini_md_path=self.root / "GEMINI.md",
            skill_roots={},
        )
        self.handler = agy_dashboard.make_handler(
            port=8765, token=TOKEN, engine=self.engine, terminal_manager=self.mgr
        )

    def _post(self, path: str, body: dict, *, host="127.0.0.1:8765", origin="http://127.0.0.1:8765",
              token: str | None = TOKEN, handler=None):
        raw = json.dumps(body).encode("utf-8")
        lines = [f"POST {path} HTTP/1.1", f"Host: {host}", "Content-Type: application/json",
                 f"Content-Length: {len(raw)}", "Connection: close"]
        if origin:
            lines.append(f"Origin: {origin}")
        if token:
            lines.append(f"X-AGY-Token: {token}")
        code, headers, resp = _dispatch(handler or self.handler, ("\r\n".join(lines) + "\r\n\r\n").encode() + raw)
        return code, json.loads(resp.decode("utf-8"))

    def _get(self, path: str, token: str | None = None, handler=None):
        lines = [f"GET {path} HTTP/1.1", "Host: 127.0.0.1:8765", "Connection: close"]
        if token:
            lines.append(f"X-AGY-Token: {token}")
        return _dispatch(handler or self.handler, ("\r\n".join(lines) + "\r\n\r\n").encode())

    def _ws(self, query: str, frames: bytes = b"", *, origin="http://127.0.0.1:8765",
            upgrade=True, client_ip="127.0.0.1", handler=None):
        lines = [f"GET /api/terminal/ws?{query} HTTP/1.1", "Host: 127.0.0.1:8765"]
        if upgrade:
            lines += ["Upgrade: websocket", "Connection: Upgrade", "Sec-WebSocket-Version: 13",
                      f"Sec-WebSocket-Key: {WS_KEY}"]
        if origin:
            lines.append(f"Origin: {origin}")
        return _dispatch(handler or self.handler, ("\r\n".join(lines) + "\r\n\r\n").encode() + frames, client_ip)

    def test_kill_switch_blocks_every_terminal_route(self) -> None:
        off = agy_dashboard.make_handler(
            port=8765, token=TOKEN, engine=self.engine, terminal_manager=self.mgr, terminal_enabled=False
        )
        code, data = self._post("/api/terminal/session", {}, handler=off)
        self.assertEqual((code, data["code"]), (403, "terminal_disabled"))
        code, _h, body = self._get("/api/terminal/status", token=TOKEN, handler=off)
        self.assertEqual((code, json.loads(body)["code"]), (403, "terminal_disabled"))
        code, _h, _b = self._ws("session=0123456789abcdef&ticket=x", handler=off)
        self.assertEqual(code, 403)
        self.assertEqual(self.factory.procs, [])

    def test_session_endpoint_enforces_host_origin_token_and_allowlist(self) -> None:
        self.assertEqual(self._post("/api/terminal/session", {}, token=None)[1]["code"], "bad_token")
        self.assertEqual(self._post("/api/terminal/session", {}, origin="https://evil.example")[1]["code"], "bad_origin")
        self.assertEqual(self._post("/api/terminal/session", {}, host="evil.example:8765")[1]["code"], "bad_host")
        code, data = self._post("/api/terminal/session", {"model": "--dangerously-skip-permissions"})
        self.assertEqual((code, data["code"]), (400, "invalid_launch_args"))
        code, data = self._post("/api/terminal/session", {"cwd": str(self.outside)})
        self.assertEqual((code, data["code"]), (403, "workspace_not_allowed"))
        self.assertEqual(self.factory.procs, [])

        code, data = self._post("/api/terminal/session", {"cwd": str(self.repo), "effort": "high"})
        self.assertEqual(code, 201)
        self.assertTrue(data["ws_ticket"])
        self.assertEqual(data["args"], ["--effort", "high"])
        self.assertEqual(data["cwd_masked"], "~/source/repos/demo-repo")

        code, _h, body = self._get("/api/terminal/status")
        self.assertEqual(code, 403)
        code, _h, body = self._get("/api/terminal/status", token=TOKEN)
        status = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual(len(status["sessions"]), 1)
        self.assertEqual(status["max_sessions"], 3)
        self.assertEqual(self._get("/api/terminal/session")[0], 405)

    def test_csp_allows_only_loopback_websockets(self) -> None:
        csp = agy_dashboard.CSP_HEADER
        self.assertIn("connect-src 'self' ws://127.0.0.1:* ws://localhost:*", csp)
        self.assertNotIn("wss://*", csp)
        self.assertNotIn("connect-src *", csp)

    def test_websocket_upgrade_gate_rejections(self) -> None:
        info = self._post("/api/terminal/session", {})[1]
        sid, ticket = info["session_id"], info["ws_ticket"]
        q = f"session={sid}&ticket={ticket}"
        self.assertEqual(self._ws(q, client_ip="192.168.1.50")[0], 403)
        code, _h, body = self._ws(q, origin="https://evil.example")
        self.assertEqual((code, json.loads(body)["code"]), (403, "bad_origin"))
        code, _h, body = self._ws(q, origin=None)
        self.assertEqual(code, 403)
        code, _h, body = self._ws(q, upgrade=False)
        self.assertEqual((code, json.loads(body)["code"]), (400, "bad_upgrade"))
        code, _h, body = self._ws(f"session={sid}&ticket=forged")
        self.assertEqual((code, json.loads(body)["code"]), (403, "bad_ticket"))
        # The genuine ticket was never consumed by the rejected attempts above.
        code, _h, _b = self._ws(q, _client_close())
        self.assertEqual(code, 101)
        code, _h, body = self._ws(q, _client_close())
        self.assertEqual((code, json.loads(body)["code"]), (403, "bad_ticket"))

    def test_full_websocket_roundtrip_with_stream_safe_replay(self) -> None:
        self.factory.initial = b"Signed in as happy@example.com\r\n"
        info = self._post("/api/terminal/session", {})[1]
        sid = info["session_id"]
        sess = self.mgr._sessions[sid]
        proc = self.factory.procs[-1]
        self.assertTrue(_wait_for(lambda: "happy@example.com" in sess.scrollback))

        frames = (
            _client_frame({"type": "input", "data": "/compact"})
            + _client_frame({"type": "resize", "cols": 90, "rows": 25})
            + _client_frame({"type": "ping"})
            + _client_close()
        )
        code, headers, body = self._ws(f"session={sid}&ticket={info['ws_ticket']}&ss=1", frames)
        self.assertEqual(code, 101)
        self.assertTrue(LAST_STATUS_LINE[0].startswith("HTTP/1.1 101"), LAST_STATUS_LINE[0])
        self.assertEqual(headers["sec-websocket-accept"], "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")
        self.assertEqual(headers["upgrade"].lower(), "websocket")

        msgs = [json.loads(p) for op, p in _server_frames(body) if op == ws_stdlib.OP_TEXT]
        output = "".join(m["data"] for m in msgs if m["type"] == "output")
        self.assertIn("Signed in as *****@*******.***", output)
        self.assertNotIn("happy@example.com", output)
        self.assertTrue(any(m["type"] == "meta" and m["stream_safe"] for m in msgs))
        self.assertTrue(any(m["type"] == "pong" for m in msgs))
        self.assertEqual(proc.writes, [b"/compact"])  # staged text, no Enter appended
        self.assertEqual(proc.size, (90, 25))
        self.assertFalse(sess.attached)  # detached cleanly after close

        # Reconnect needs a fresh ticket; the process exits and the viewer is told.
        ticket2 = self._post("/api/terminal/ticket", {"session_id": sid})[1]["ws_ticket"]
        proc.exit(0)
        self.assertTrue(_wait_for(lambda: sess.exited))
        code, _h, body = self._ws(f"session={sid}&ticket={ticket2}")
        self.assertEqual(code, 101)
        frames_out = _server_frames(body)
        texts = [json.loads(p) for op, p in frames_out if op == ws_stdlib.OP_TEXT]
        self.assertIn({"type": "exit", "code": 0}, texts)
        self.assertEqual(frames_out[-1][0], ws_stdlib.OP_CLOSE)

        code, data = self._post("/api/terminal/close", {"session_id": sid})
        self.assertEqual((code, data["closed"]), (200, True))


# --------------------------------------------------------------------------- #
# Real pseudo-terminal smoke test (ConPTY on Windows, pty on POSIX)
# --------------------------------------------------------------------------- #

class RealPtySmokeTests(unittest.TestCase):
    SCRIPT = "print('READY'); import sys; sys.stdout.flush(); x=input(); print('ECHO:'+x)"

    def test_real_pty_session_io_resize_and_exit(self) -> None:
        if not pty_bridge.platform_supported():
            self.skipTest("Pseudo-terminals are not supported on this platform.")
        home = Path(tempfile.mkdtemp()).resolve()

        def factory(_argv, cwd, cols, rows):
            return pty_bridge.default_process_factory([sys.executable, "-c", self.SCRIPT], cwd, cols, rows)

        mgr = pty_bridge.TerminalSessionManager(
            agy_resolver=lambda: "agy", process_factory=factory, home=home,
        )
        try:
            try:
                info = mgr.create_session({"cols": 100, "rows": 30})
            except pty_bridge.TerminalError as exc:
                self.skipTest(f"Could not start a pseudo-terminal here: {exc.message}")
            sess = mgr._sessions[info["session_id"]]
            seen: list[str] = []
            exited = threading.Event()
            self.assertTrue(_wait_for(lambda: "READY" in sess.scrollback, 10.0), sess.scrollback[-300:])
            sess.attach(seen.append, lambda _c: exited.set())
            sess.resize(80, 24)
            sess.write_input("hello\r")
            self.assertTrue(exited.wait(10.0), "child process did not exit")
            self.assertIn("ECHO:hello", sess.scrollback)
            self.assertEqual(sess.exit_code, 0)
            self.assertTrue(any("READY" in s for s in seen))
        finally:
            mgr.shutdown_all()


if __name__ == "__main__":
    unittest.main()
