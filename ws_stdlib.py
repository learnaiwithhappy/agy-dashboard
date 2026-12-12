#!/usr/bin/env python3
"""
AGY Dashboard v4.1 — Minimal RFC 6455 WebSocket codec (Python 3 stdlib only).

Scope is deliberately small: it serves exactly one use case, the loopback
terminal stream between the dashboard page and the local PTY bridge.

  - Server-side handshake validation + Sec-WebSocket-Accept computation.
  - Frame encode (server -> client, unmasked) and decode (client -> server,
    masking REQUIRED per RFC 6455 section 5.1).
  - Ping/pong, close handshake, and fragmented message reassembly.
  - Hard caps on frame and message size so a misbehaving client cannot make
    the server buffer unbounded data.

No extensions (permessage-deflate) and no subprotocols are negotiated.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import struct
import threading
from typing import Any, BinaryIO, Mapping

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

CONTROL_OPCODES = {OP_CLOSE, OP_PING, OP_PONG}
DATA_OPCODES = {OP_CONT, OP_TEXT, OP_BINARY}

MAX_WS_FRAME_BYTES = 65536
MAX_WS_MESSAGE_BYTES = 262144

CLOSE_NORMAL = 1000
CLOSE_PROTOCOL_ERROR = 1002
CLOSE_TOO_BIG = 1009


class WsHandshakeError(Exception):
    """Handshake rejected; carries the HTTP status the server should return."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class WsProtocolError(Exception):
    """Peer violated the protocol; carries the close code to send back."""

    def __init__(self, close_code: int, message: str) -> None:
        super().__init__(message)
        self.close_code = close_code


class WsClosed(Exception):
    """The underlying stream ended (EOF) before a full frame was read."""


def compute_accept(key: str) -> str:
    digest = hashlib.sha1((key.strip() + WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _header(headers: Mapping[str, str] | Any, name: str) -> str:
    val = headers.get(name) if hasattr(headers, "get") else None
    return str(val or "").strip()


def validate_handshake(headers: Mapping[str, str] | Any) -> str:
    """Validate client upgrade headers and return the Sec-WebSocket-Key."""
    if _header(headers, "Upgrade").lower() != "websocket":
        raise WsHandshakeError(400, "bad_upgrade", "Expected 'Upgrade: websocket'.")
    conn_tokens = {t.strip().lower() for t in _header(headers, "Connection").split(",")}
    if "upgrade" not in conn_tokens:
        raise WsHandshakeError(400, "bad_upgrade", "Expected 'Connection: Upgrade'.")
    if _header(headers, "Sec-WebSocket-Version") != "13":
        raise WsHandshakeError(426, "bad_ws_version", "Only WebSocket version 13 is supported.")
    key = _header(headers, "Sec-WebSocket-Key")
    try:
        raw = base64.b64decode(key, validate=True)
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != 16:
        raise WsHandshakeError(400, "bad_ws_key", "Sec-WebSocket-Key must be 16 base64-encoded bytes.")
    return key


def _apply_mask(payload: bytes, mask_key: bytes) -> bytes:
    if not payload:
        return payload
    # XOR via big-int is far faster than a per-byte Python loop for 64 KB frames.
    n = len(payload)
    full_mask = (mask_key * (n // 4 + 1))[:n]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(full_mask, "big")).to_bytes(n, "big")


def encode_frame(opcode: int, payload: bytes = b"", mask_key: bytes | None = None, fin: bool = True) -> bytes:
    """Encode one frame. Servers send unmasked frames; tests pass mask_key to act as a client."""
    if opcode in CONTROL_OPCODES and len(payload) > 125:
        raise ValueError("Control frame payloads must be <= 125 bytes.")
    first = (0x80 if fin else 0x00) | (opcode & 0x0F)
    mask_bit = 0x80 if mask_key is not None else 0x00
    n = len(payload)
    if n < 126:
        head = struct.pack("!BB", first, mask_bit | n)
    elif n < 65536:
        head = struct.pack("!BBH", first, mask_bit | 126, n)
    else:
        head = struct.pack("!BBQ", first, mask_bit | 127, n)
    if mask_key is not None:
        if len(mask_key) != 4:
            raise ValueError("mask_key must be exactly 4 bytes.")
        return head + mask_key + _apply_mask(payload, mask_key)
    return head + payload


def _read_exact(rfile: BinaryIO, n: int) -> bytes:
    chunks: list[bytes] = []
    remaining = n
    while remaining > 0:
        chunk = rfile.read(remaining)
        if not chunk:
            raise WsClosed("Stream ended mid-frame.")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def read_frame(
    rfile: BinaryIO,
    require_mask: bool = True,
    max_payload: int = MAX_WS_FRAME_BYTES,
) -> tuple[bool, int, bytes]:
    """Read one frame and return (fin, opcode, unmasked_payload)."""
    b1, b2 = _read_exact(rfile, 2)
    fin = bool(b1 & 0x80)
    if b1 & 0x70:
        raise WsProtocolError(CLOSE_PROTOCOL_ERROR, "Reserved bits set without a negotiated extension.")
    opcode = b1 & 0x0F
    if opcode not in CONTROL_OPCODES and opcode not in DATA_OPCODES:
        raise WsProtocolError(CLOSE_PROTOCOL_ERROR, f"Unknown opcode {opcode:#x}.")
    masked = bool(b2 & 0x80)
    if require_mask and not masked:
        raise WsProtocolError(CLOSE_PROTOCOL_ERROR, "Client frames must be masked.")
    length = b2 & 0x7F
    if length == 126:
        (length,) = struct.unpack("!H", _read_exact(rfile, 2))
    elif length == 127:
        (length,) = struct.unpack("!Q", _read_exact(rfile, 8))
        if length & (1 << 63):
            raise WsProtocolError(CLOSE_PROTOCOL_ERROR, "Invalid 64-bit payload length.")
    if opcode in CONTROL_OPCODES and (length > 125 or not fin):
        raise WsProtocolError(CLOSE_PROTOCOL_ERROR, "Control frames must be unfragmented and <= 125 bytes.")
    if length > max_payload:
        raise WsProtocolError(CLOSE_TOO_BIG, f"Frame payload {length} exceeds {max_payload} bytes.")
    mask_key = _read_exact(rfile, 4) if masked else None
    payload = _read_exact(rfile, length) if length else b""
    if mask_key is not None:
        payload = _apply_mask(payload, mask_key)
    return fin, opcode, payload


def build_close_payload(code: int = CLOSE_NORMAL, reason: str = "") -> bytes:
    reason_bytes = reason.encode("utf-8")[:120]
    return struct.pack("!H", code) + reason_bytes


class WsConnection:
    """Thread-safe sender + single-reader message loop over a socket's file objects."""

    def __init__(
        self,
        rfile: BinaryIO,
        wfile: BinaryIO,
        max_frame: int = MAX_WS_FRAME_BYTES,
        max_message: int = MAX_WS_MESSAGE_BYTES,
    ) -> None:
        self.rfile = rfile
        self.wfile = wfile
        self.max_frame = max_frame
        self.max_message = max_message
        self._send_lock = threading.Lock()
        self.closed = False
        self._close_sent = False

    # ---------------------------- sending ---------------------------- #

    def _send_raw(self, data: bytes) -> bool:
        with self._send_lock:
            if self._close_sent and data[:1] and (data[0] & 0x0F) != OP_CLOSE:
                return False
            try:
                self.wfile.write(data)
                flush = getattr(self.wfile, "flush", None)
                if flush is not None:
                    flush()
                return True
            except (OSError, ValueError):
                self.closed = True
                return False

    def send_text(self, text: str) -> bool:
        return self._send_raw(encode_frame(OP_TEXT, text.encode("utf-8")))

    def send_json(self, obj: dict[str, Any]) -> bool:
        return self.send_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))

    def send_close(self, code: int = CLOSE_NORMAL, reason: str = "") -> bool:
        with self._send_lock:
            if self._close_sent:
                return False
            self._close_sent = True
        frame = encode_frame(OP_CLOSE, build_close_payload(code, reason))
        with self._send_lock:
            try:
                self.wfile.write(frame)
                flush = getattr(self.wfile, "flush", None)
                if flush is not None:
                    flush()
                return True
            except (OSError, ValueError):
                self.closed = True
                return False

    # ---------------------------- receiving -------------------------- #

    def recv_message(self) -> tuple[int, bytes] | None:
        """Return (opcode, payload) for the next complete data message, or None once closed."""
        if self.closed:
            return None
        msg_opcode: int | None = None
        parts: list[bytes] = []
        total = 0
        while True:
            try:
                fin, opcode, payload = read_frame(self.rfile, require_mask=True, max_payload=self.max_frame)
            except WsClosed:
                self.closed = True
                return None
            except WsProtocolError as exc:
                self.send_close(exc.close_code, str(exc)[:100])
                self.closed = True
                return None
            except (OSError, ValueError):
                self.closed = True
                return None

            if opcode == OP_PING:
                self._send_raw(encode_frame(OP_PONG, payload))
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                code = CLOSE_NORMAL
                if len(payload) >= 2:
                    (code,) = struct.unpack("!H", payload[:2])
                self.send_close(code if 1000 <= code < 5000 else CLOSE_NORMAL)
                self.closed = True
                return None

            if opcode == OP_CONT:
                if msg_opcode is None:
                    self.send_close(CLOSE_PROTOCOL_ERROR, "Continuation without a starting frame.")
                    self.closed = True
                    return None
            else:
                if msg_opcode is not None:
                    self.send_close(CLOSE_PROTOCOL_ERROR, "New data frame before previous message finished.")
                    self.closed = True
                    return None
                msg_opcode = opcode

            total += len(payload)
            if total > self.max_message:
                self.send_close(CLOSE_TOO_BIG, "Message too large.")
                self.closed = True
                return None
            parts.append(payload)
            if fin:
                return msg_opcode, b"".join(parts)
