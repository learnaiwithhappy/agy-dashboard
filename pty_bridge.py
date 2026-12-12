#!/usr/bin/env python3
"""
AGY Dashboard v4.1 — Zero-dependency PTY bridge for the embedded AGY terminal.

Security model (see ~/knowledge/agy-dashboard/v4_implementation_plan.md, Q3):
  - Only the resolved `agy` binary is ever spawned. No shells, no arbitrary
    commands, and `--dangerously-skip-permissions` can never be passed.
  - Launch arguments come from a closed allowlist of enums / strict regexes.
  - The working directory must be the user's home or a discovered/configured
    repository root (or a folder inside one).
  - At most MAX_TERMINAL_SESSIONS processes run at once, and nothing starts
    until the user explicitly asks for a session.
  - WebSocket attachment requires a single-use ticket that expires after
    TICKET_TTL_SEC seconds.

Platforms:
  - Windows 10 1809+: ConPTY (CreatePseudoConsole) through ctypes.
  - macOS / Linux: stdlib `pty.openpty()`.
"""

from __future__ import annotations

import codecs
import getpass
import hmac
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

MAX_TERMINAL_SESSIONS = 3
TICKET_TTL_SEC = 30.0
SCROLLBACK_MAX_CHARS = 200_000
MAX_INPUT_CHARS = 8192
DEFAULT_COLS = 120
DEFAULT_ROWS = 32
HOLDBACK_FLUSH_SEC = 0.06

SESSION_MODES = ("new", "continue", "resume")
EXEC_MODES = ("default", "plan", "accept-edits", "auto")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
ALLOWED_LAUNCH_KEYS = {"cwd", "session_mode", "conversation_id", "model", "mode", "effort", "cols", "rows"}

MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ ()-]{0,63}$")
CONVERSATION_RE = re.compile(r"^[0-9A-Fa-f][0-9A-Fa-f-]{7,63}$")
SESSION_ID_RE = re.compile(r"^[0-9a-f]{16}$")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMAIL_TAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]*$")
FORBIDDEN_FLAG_FRAGMENT = "dangerously"


class TerminalError(Exception):
    """Structured terminal error mapped to an HTTP status code and JSON body."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# --------------------------------------------------------------------------- #
# Binary resolution & argv allowlist
# --------------------------------------------------------------------------- #

def _is_agy_executable_name(path: Path) -> bool:
    name = path.name.lower()
    if os.name == "nt":
        return name == "agy.exe"
    return name == "agy"


def resolve_agy_binary(
    env: Mapping[str, str] | None = None,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
) -> str | None:
    """Locate the Antigravity CLI. Anything not literally named `agy`/`agy.exe` is refused."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    candidates: list[Path] = []

    override = str(env.get("AGY_BIN") or "").strip()
    if override:
        candidates.append(Path(override))
    found = which("agy")
    if found:
        candidates.append(Path(found))
    local_app = str(env.get("LOCALAPPDATA") or "").strip()
    if local_app:
        candidates.append(Path(local_app) / "agy" / "bin" / "agy.exe")
    candidates.append(home / ".local" / "bin" / "agy")
    candidates.append(home / "AppData" / "Local" / "agy" / "bin" / "agy.exe")

    for cand in candidates:
        try:
            if _is_agy_executable_name(cand) and cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def _clamp_dim(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, num))


def build_agy_argv(agy_bin: str, params: Mapping[str, Any]) -> list[str]:
    """Translate validated launch options into an argv list for `agy` (never a shell string)."""
    if not isinstance(params, Mapping):
        raise TerminalError(400, "invalid_launch_args", "Launch parameters must be an object.")
    unknown = set(params.keys()) - ALLOWED_LAUNCH_KEYS
    if unknown:
        raise TerminalError(400, "invalid_launch_args", f"Unknown launch option(s): {', '.join(sorted(unknown))}.")
    for key, val in params.items():
        if isinstance(val, str) and FORBIDDEN_FLAG_FRAGMENT in val.lower():
            raise TerminalError(400, "invalid_launch_args", f"Option '{key}' contains a forbidden flag.")

    argv = [agy_bin]
    mode = params.get("session_mode") or "new"
    if mode not in SESSION_MODES:
        raise TerminalError(400, "invalid_launch_args", f"session_mode must be one of {SESSION_MODES}.")
    if mode == "continue":
        argv.append("--continue")
    elif mode == "resume":
        conv = params.get("conversation_id")
        if not isinstance(conv, str) or not CONVERSATION_RE.match(conv):
            raise TerminalError(400, "invalid_launch_args", "conversation_id must be a hex conversation ID.")
        argv += ["--conversation", conv]

    model = params.get("model")
    if model not in (None, ""):
        if not isinstance(model, str) or not MODEL_RE.match(model):
            raise TerminalError(400, "invalid_launch_args", "model contains unsupported characters.")
        argv += ["--model", model]

    exec_mode = params.get("mode")
    if exec_mode not in (None, "", "default"):
        if exec_mode not in EXEC_MODES:
            raise TerminalError(400, "invalid_launch_args", f"mode must be one of {EXEC_MODES}.")
        argv += ["--mode", str(exec_mode)]

    effort = params.get("effort")
    if effort not in (None, ""):
        if effort not in EFFORT_LEVELS:
            raise TerminalError(400, "invalid_launch_args", f"effort must be one of {EFFORT_LEVELS}.")
        argv += ["--effort", str(effort)]

    return argv


# --------------------------------------------------------------------------- #
# Stream-Safe scrubbing (column-preserving)
# --------------------------------------------------------------------------- #

def default_private_names() -> list[str]:
    names: list[str] = []
    for cand in (Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("USER", "")):
        if cand and cand not in names:
            names.append(cand)
    try:
        gu = getpass.getuser()
        if gu and gu not in names:
            names.append(gu)
    except Exception:
        pass
    return [n for n in names if len(n) >= 3]


def _mask_for(name: str) -> str:
    n = len(name)
    if n >= 4:
        return ("user" + "_" * n)[:n]
    return "u" * n


def scrub_text(text: str, names: Iterable[str]) -> str:
    """Replace private names and emails with masks of the SAME length so TUI borders stay aligned."""
    for name in sorted({n for n in names if len(n) >= 3}, key=len, reverse=True):
        text = re.sub(re.escape(name), _mask_for(name), text, flags=re.IGNORECASE)

    def _mask_email(m: re.Match[str]) -> str:
        raw = m.group(0)
        at = raw.find("@")
        return "*" * at + "@" + "".join("." if ch == "." else "*" for ch in raw[at + 1:])

    return EMAIL_RE.sub(_mask_email, text)


class StreamSafeScrubber:
    """Incremental scrubber that holds back a short tail which might be the start of a private token."""

    def __init__(self, names: Iterable[str], enabled: bool = False) -> None:
        self.names = [n for n in names if len(n) >= 3]
        self.enabled = enabled
        self._pending = ""

    @property
    def pending(self) -> str:
        return self._pending

    def _holdback_len(self, text: str) -> int:
        hold = 0
        low = text.lower()
        for name in self.names:
            nl = name.lower()
            for k in range(min(len(nl) - 1, len(low)), 0, -1):
                if low.endswith(nl[:k]):
                    hold = max(hold, k)
                    break
        m = EMAIL_TAIL_RE.search(text[-128:])
        if m:
            hold = max(hold, len(m.group(0)))
        return min(hold, len(text))

    def feed(self, text: str) -> str:
        combined = self._pending + text
        if not self.enabled:
            self._pending = ""
            return combined
        hold = self._holdback_len(combined)
        if hold:
            emit, self._pending = combined[:-hold], combined[-hold:]
        else:
            emit, self._pending = combined, ""
        return scrub_text(emit, self.names)

    def flush(self) -> str:
        out, self._pending = self._pending, ""
        return scrub_text(out, self.names) if self.enabled else out


class TerminalStreamer:
    """Per-connection output path: scrub (when Stream-Safe) and flush held-back tails after a short idle."""

    def __init__(
        self,
        send_output: Callable[[str], Any],
        names: Iterable[str] | None = None,
        stream_safe: bool = False,
        flush_delay: float = HOLDBACK_FLUSH_SEC,
    ) -> None:
        self._send = send_output
        self._scrubber = StreamSafeScrubber(default_private_names() if names is None else names, stream_safe)
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._flush_delay = flush_delay
        self._closed = False

    @property
    def stream_safe(self) -> bool:
        return self._scrubber.enabled

    def set_stream_safe(self, enabled: bool) -> None:
        with self._lock:
            out = self._scrubber.flush()
            self._scrubber.enabled = bool(enabled)
        if out:
            self._send(out)

    def on_output(self, text: str) -> None:
        with self._lock:
            if self._closed:
                return
            out = self._scrubber.feed(text)
            has_pending = bool(self._scrubber.pending)
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if has_pending:
                self._timer = threading.Timer(self._flush_delay, self.flush)
                self._timer.daemon = True
                self._timer.start()
        if out:
            self._send(out)

    def flush(self) -> None:
        with self._lock:
            out = self._scrubber.flush()
            self._timer = None
        if out:
            self._send(out)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None


# --------------------------------------------------------------------------- #
# PTY processes
# --------------------------------------------------------------------------- #

class PtyProcess(Protocol):
    pid: int

    def read(self, n: int = 65536) -> bytes: ...
    def write(self, data: bytes) -> None: ...
    def resize(self, cols: int, rows: int) -> None: ...
    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...


class PosixPtyProcess:
    """macOS / Linux pseudo-terminal using the stdlib `pty` module."""

    def __init__(self, argv: list[str], cwd: str, cols: int = DEFAULT_COLS, rows: int = DEFAULT_ROWS) -> None:
        import fcntl  # noqa: F401  (POSIX-only, imported lazily)
        import pty
        import termios  # noqa: F401

        master, slave = pty.openpty()
        self._master = master
        self._set_size(master, cols, rows)
        env = dict(os.environ)
        env.setdefault("TERM", "xterm-256color")
        env.setdefault("COLORTERM", "truecolor")
        try:
            self._proc = subprocess.Popen(
                argv,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=cwd,
                env=env,
                close_fds=True,
                start_new_session=True,
            )
        finally:
            os.close(slave)
        self.pid = self._proc.pid
        self._closed = False

    @staticmethod
    def _set_size(fd: int, cols: int, rows: int) -> None:
        import fcntl
        import struct
        import termios

        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def read(self, n: int = 65536) -> bytes:
        try:
            return os.read(self._master, n)
        except OSError:
            return b""

    def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            written = os.write(self._master, view)
            view = view[written:]

    def resize(self, cols: int, rows: int) -> None:
        try:
            self._set_size(self._master, cols, rows)
        except OSError:
            pass

    def poll(self) -> int | None:
        return self._proc.poll()

    def terminate(self) -> None:
        if self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
        if not self._closed:
            self._closed = True
            try:
                os.close(self._master)
            except OSError:
                pass


class ConPtyProcess:
    """Windows ConPTY pseudo-console (Windows 10 1809+) driven through ctypes."""

    PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
    EXTENDED_STARTUPINFO_PRESENT = 0x00080000
    CREATE_UNICODE_ENVIRONMENT = 0x00000400
    STARTF_USESTDHANDLES = 0x00000100
    WAIT_OBJECT_0 = 0x00000000
    STILL_ACTIVE = 259

    def __init__(self, argv: list[str], cwd: str, cols: int = DEFAULT_COLS, rows: int = DEFAULT_ROWS) -> None:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        self._ctypes = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32 = k32

        class COORD(ctypes.Structure):
            _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD),
                ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD),
                ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE),
            ]

        class STARTUPINFOEXW(ctypes.Structure):
            _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]

        class PROCESS_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("hProcess", wintypes.HANDLE),
                ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD),
            ]

        self._COORD = COORD
        HRESULT = ctypes.c_long
        PHANDLE = ctypes.POINTER(wintypes.HANDLE)

        k32.CreatePipe.argtypes = [PHANDLE, PHANDLE, ctypes.c_void_p, wintypes.DWORD]
        k32.CreatePipe.restype = wintypes.BOOL
        k32.CreatePseudoConsole.argtypes = [COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, PHANDLE]
        k32.CreatePseudoConsole.restype = HRESULT
        k32.ResizePseudoConsole.argtypes = [wintypes.HANDLE, COORD]
        k32.ResizePseudoConsole.restype = HRESULT
        k32.ClosePseudoConsole.argtypes = [wintypes.HANDLE]
        k32.ClosePseudoConsole.restype = None
        k32.InitializeProcThreadAttributeList.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)
        ]
        k32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
        k32.UpdateProcThreadAttribute.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
            ctypes.c_void_p, ctypes.c_void_p,
        ]
        k32.UpdateProcThreadAttribute.restype = wintypes.BOOL
        k32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
        k32.DeleteProcThreadAttributeList.restype = None
        k32.CreateProcessW.argtypes = [
            wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
            wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_void_p,
            ctypes.POINTER(PROCESS_INFORMATION),
        ]
        k32.CreateProcessW.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.GetExitCodeProcess.restype = wintypes.BOOL
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL

        def _winerr(what: str) -> OSError:
            err = ctypes.get_last_error()
            return OSError(err, f"{what} failed (WinError {err}).")

        in_read, in_write = wintypes.HANDLE(), wintypes.HANDLE()
        out_read, out_write = wintypes.HANDLE(), wintypes.HANDLE()
        if not k32.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), None, 0):
            raise _winerr("CreatePipe(input)")
        if not k32.CreatePipe(ctypes.byref(out_read), ctypes.byref(out_write), None, 0):
            k32.CloseHandle(in_read)
            k32.CloseHandle(in_write)
            raise _winerr("CreatePipe(output)")

        hpc = wintypes.HANDLE()
        hr = k32.CreatePseudoConsole(COORD(cols, rows), in_read, out_write, 0, ctypes.byref(hpc))
        # The pseudoconsole duplicates its ends of the pipes; ours can be closed right away.
        k32.CloseHandle(in_read)
        k32.CloseHandle(out_write)
        if hr != 0:
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise OSError(hr, f"CreatePseudoConsole failed (HRESULT {hr & 0xFFFFFFFF:#010x}).")
        self._hpc = hpc

        attr_size = ctypes.c_size_t(0)
        k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(attr_size))
        attr_buf = ctypes.create_string_buffer(attr_size.value)
        try:
            if not k32.InitializeProcThreadAttributeList(attr_buf, 1, 0, ctypes.byref(attr_size)):
                raise _winerr("InitializeProcThreadAttributeList")
            try:
                if not k32.UpdateProcThreadAttribute(
                    attr_buf, 0, self.PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE, hpc.value,
                    ctypes.sizeof(wintypes.HANDLE), None, None,
                ):
                    raise _winerr("UpdateProcThreadAttribute")

                siex = STARTUPINFOEXW()
                siex.StartupInfo.cb = ctypes.sizeof(STARTUPINFOEXW)
                # Without STARTF_USESTDHANDLES a child can bind to the dashboard's own
                # (possibly redirected) std handles instead of the pseudoconsole.
                siex.StartupInfo.dwFlags = self.STARTF_USESTDHANDLES
                siex.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)

                pinfo = PROCESS_INFORMATION()
                cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
                ok = k32.CreateProcessW(
                    None, cmdline, None, None, False,
                    self.EXTENDED_STARTUPINFO_PRESENT | self.CREATE_UNICODE_ENVIRONMENT,
                    None, cwd, ctypes.byref(siex), ctypes.byref(pinfo),
                )
                if not ok:
                    raise _winerr("CreateProcessW")
            finally:
                k32.DeleteProcThreadAttributeList(attr_buf)
        except Exception:
            k32.ClosePseudoConsole(hpc)
            k32.CloseHandle(in_write)
            k32.CloseHandle(out_read)
            raise

        k32.CloseHandle(pinfo.hThread)
        self._hproc = pinfo.hProcess
        self.pid = int(pinfo.dwProcessId)
        self._in_fd = msvcrt.open_osfhandle(int(in_write.value), 0)
        self._out_fd = msvcrt.open_osfhandle(int(out_read.value), 0)
        self._lock = threading.Lock()
        self._closed = False
        self._console_closed = False
        self._exit_code: int | None = None
        # ConPTY keeps the output pipe open after the child exits until the console is
        # closed, so a watcher closes it on natural exit to let the reader see EOF.
        self._watcher = threading.Thread(target=self._watch_exit, name=f"conpty-wait-{self.pid}", daemon=True)
        self._watcher.start()

    def _watch_exit(self) -> None:
        hproc = self._hproc
        if hproc:
            self._k32.WaitForSingleObject(hproc, 0xFFFFFFFF)
        self.poll()
        self._close_console()

    def _close_console(self) -> None:
        with self._lock:
            if self._console_closed:
                return
            self._console_closed = True
            hpc = self._hpc
        # ClosePseudoConsole can block until its output is drained on older builds,
        # so run it off-thread while the session reader keeps draining the pipe.
        closer = threading.Thread(target=self._k32.ClosePseudoConsole, args=(hpc,), daemon=True)
        closer.start()
        closer.join(timeout=3.0)

    def read(self, n: int = 65536) -> bytes:
        try:
            return os.read(self._out_fd, n)
        except OSError:
            return b""

    def write(self, data: bytes) -> None:
        view = memoryview(data)
        while view:
            written = os.write(self._in_fd, view)
            view = view[written:]

    def resize(self, cols: int, rows: int) -> None:
        with self._lock:
            if not self._closed and not self._console_closed:
                self._k32.ResizePseudoConsole(self._hpc, self._COORD(cols, rows))

    def poll(self) -> int | None:
        if self._exit_code is not None:
            return self._exit_code
        with self._lock:
            if self._hproc is None:
                return self._exit_code
            if self._k32.WaitForSingleObject(self._hproc, 0) != self.WAIT_OBJECT_0:
                return None
            from ctypes import wintypes

            code = wintypes.DWORD(0)
            self._k32.GetExitCodeProcess(self._hproc, self._ctypes.byref(code))
            self._exit_code = int(code.value)
            return self._exit_code

    def terminate(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            hproc = self._hproc
        if self.poll() is None and hproc:
            self._k32.TerminateProcess(hproc, 1)
            self._k32.WaitForSingleObject(hproc, 2000)
        self._close_console()
        self._watcher.join(timeout=3.0)
        for fd in (self._in_fd, self._out_fd):
            try:
                os.close(fd)
            except OSError:
                pass
        with self._lock:
            if self._hproc:
                self._k32.CloseHandle(self._hproc)
                self._hproc = None


def default_process_factory(argv: list[str], cwd: str, cols: int, rows: int) -> PtyProcess:
    if os.name == "nt":
        return ConPtyProcess(argv, cwd, cols, rows)
    return PosixPtyProcess(argv, cwd, cols, rows)


def platform_supported() -> bool:
    if os.name == "nt":
        return sys.getwindowsversion().build >= 17763  # type: ignore[attr-defined]
    try:
        import pty  # noqa: F401
        return True
    except ImportError:
        return False


# --------------------------------------------------------------------------- #
# Sessions
# --------------------------------------------------------------------------- #

class TerminalSession:
    """One running `agy` process plus its scrollback and (at most one) attached viewer."""

    def __init__(self, session_id: str, proc: PtyProcess, argv: list[str], cwd: Path, label: str) -> None:
        self.id = session_id
        self.proc = proc
        self.argv = argv
        self.cwd = cwd
        self.label = label
        self.created_at = time.time()
        self.lock = threading.Lock()
        self.scrollback = ""
        self.exit_code: int | None = None
        self.exited = False
        self._on_output: Callable[[str], None] | None = None
        self._on_exit: Callable[[int | None], None] | None = None
        self._reader = threading.Thread(target=self._read_loop, name=f"agy-pty-{session_id}", daemon=True)
        self._reader.start()

    @property
    def attached(self) -> bool:
        return self._on_output is not None

    def _read_loop(self) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            data = self.proc.read(65536)
            if not data:
                break
            text = decoder.decode(data)
            if not text:
                continue
            with self.lock:
                self.scrollback = (self.scrollback + text)[-SCROLLBACK_MAX_CHARS:]
                cb = self._on_output
                if cb is not None:
                    try:
                        cb(text)
                    except Exception:
                        pass
        tail = decoder.decode(b"", final=True)
        code = None
        for _ in range(20):
            code = self.proc.poll()
            if code is not None:
                break
            time.sleep(0.05)
        with self.lock:
            if tail:
                self.scrollback = (self.scrollback + tail)[-SCROLLBACK_MAX_CHARS:]
                if self._on_output is not None:
                    try:
                        self._on_output(tail)
                    except Exception:
                        pass
            self.exited = True
            self.exit_code = code
            exit_cb = self._on_exit
        if exit_cb is not None:
            try:
                exit_cb(code)
            except Exception:
                pass

    def attach(self, on_output: Callable[[str], None], on_exit: Callable[[int | None], None]) -> None:
        """Register the viewer and replay scrollback atomically (no output can slip in between)."""
        with self.lock:
            if self._on_output is not None:
                raise TerminalError(409, "already_attached", "This session is already open in another view.")
            if self.scrollback:
                on_output(self.scrollback)
            self._on_output = on_output
            self._on_exit = on_exit
            already_exited, code = self.exited, self.exit_code
        if already_exited:
            on_exit(code)

    def detach(self) -> None:
        with self.lock:
            self._on_output = None
            self._on_exit = None

    def write_input(self, text: str) -> None:
        if self.exited:
            return
        if len(text) > MAX_INPUT_CHARS:
            raise TerminalError(413, "input_too_large", f"Input exceeds {MAX_INPUT_CHARS} characters.")
        self.proc.write(text.encode("utf-8"))

    def resize(self, cols: Any, rows: Any) -> None:
        self.proc.resize(_clamp_dim(cols, DEFAULT_COLS, 20, 500), _clamp_dim(rows, DEFAULT_ROWS, 5, 200))

    def terminate(self) -> None:
        try:
            self.proc.terminate()
        except Exception:
            pass

    def describe(self, home: Path) -> dict[str, Any]:
        try:
            rel = self.cwd.relative_to(home)
            cwd_masked = "~" if str(rel) == "." else f"~/{rel.as_posix()}"
        except ValueError:
            cwd_masked = self.cwd.name
        return {
            "session_id": self.id,
            "label": self.label,
            "cwd_masked": cwd_masked,
            "args": self.argv[1:],
            "attached": self.attached,
            "exited": self.exited,
            "exit_code": self.exit_code,
            "created_at": int(self.created_at),
        }


class TerminalSessionManager:
    """Owns all terminal sessions, enforces the session cap, workspace allowlist and one-shot tickets."""

    def __init__(
        self,
        agy_resolver: Callable[[], str | None] = resolve_agy_binary,
        allowed_roots_provider: Callable[[], Iterable[Path]] | None = None,
        process_factory: Callable[[list[str], str, int, int], PtyProcess] = default_process_factory,
        home: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        max_sessions: int = MAX_TERMINAL_SESSIONS,
        ticket_ttl: float = TICKET_TTL_SEC,
    ) -> None:
        self.agy_resolver = agy_resolver
        self.allowed_roots_provider = allowed_roots_provider or (lambda: [])
        self.process_factory = process_factory
        self.home = (home or Path.home()).resolve()
        self.clock = clock
        self.max_sessions = max_sessions
        self.ticket_ttl = ticket_ttl
        self._lock = threading.Lock()
        self._sessions: dict[str, TerminalSession] = {}
        self._tickets: dict[str, tuple[str, float]] = {}

    # ------------------------------ helpers ---------------------------- #

    def _resolve_workspace(self, raw: Any) -> Path:
        if raw in (None, "", "~"):
            return self.home
        if not isinstance(raw, str) or "\x00" in raw or len(raw) > 1024:
            raise TerminalError(400, "invalid_launch_args", "cwd must be a path string.")
        s = raw.strip()
        if s.startswith("~/") or s.startswith("~\\"):
            cand = self.home / s[2:]
        else:
            cand = Path(s)
        try:
            resolved = cand.resolve(strict=True)
        except (OSError, RuntimeError):
            raise TerminalError(403, "workspace_not_allowed", "Workspace folder does not exist.") from None
        if not resolved.is_dir():
            raise TerminalError(403, "workspace_not_allowed", "Workspace must be a folder.")
        if resolved == self.home:
            return resolved
        for root in self.allowed_roots_provider():
            try:
                r = Path(root).resolve()
            except (OSError, RuntimeError):
                continue
            if resolved == r or r in resolved.parents:
                return resolved
        raise TerminalError(
            403,
            "workspace_not_allowed",
            "Workspace must be your home folder or one of your discovered repositories.",
        )

    def _prune_locked(self) -> None:
        now = self.clock()
        for tk in [t for t, (_sid, exp) in self._tickets.items() if exp <= now]:
            self._tickets.pop(tk, None)
        for sid in [s for s, sess in self._sessions.items() if sess.exited and not sess.attached]:
            self._sessions.pop(sid, None)

    def _issue_ticket_locked(self, session_id: str) -> str:
        ticket = secrets.token_urlsafe(24)
        self._tickets[ticket] = (session_id, self.clock() + self.ticket_ttl)
        return ticket

    def _get_locked(self, session_id: Any) -> TerminalSession:
        if not isinstance(session_id, str) or not SESSION_ID_RE.match(session_id):
            raise TerminalError(400, "invalid_session", "session_id is malformed.")
        sess = self._sessions.get(session_id)
        if sess is None:
            raise TerminalError(404, "session_not_found", "Terminal session not found or already closed.")
        return sess

    # ------------------------------ public API ------------------------- #

    def agy_available(self) -> bool:
        return bool(self.agy_resolver())

    def create_session(self, params: Mapping[str, Any]) -> dict[str, Any]:
        agy_bin = self.agy_resolver()
        if not agy_bin:
            raise TerminalError(503, "agy_not_found", "Antigravity CLI (agy) was not found on this machine.")
        argv = build_agy_argv(agy_bin, params)
        cwd = self._resolve_workspace(params.get("cwd"))
        cols = _clamp_dim(params.get("cols"), DEFAULT_COLS, 20, 500)
        rows = _clamp_dim(params.get("rows"), DEFAULT_ROWS, 5, 200)

        with self._lock:
            self._prune_locked()
            live = sum(1 for s in self._sessions.values() if not s.exited)
            if live >= self.max_sessions:
                raise TerminalError(
                    409, "max_sessions", f"At most {self.max_sessions} terminal sessions can run at once."
                )
            session_id = secrets.token_hex(8)
            try:
                proc = self.process_factory(argv, str(cwd), cols, rows)
            except OSError as exc:
                raise TerminalError(500, "spawn_failed", f"Could not start agy: {exc}") from exc
            label = cwd.name if cwd != self.home else "~"
            sess = TerminalSession(session_id, proc, argv, cwd, label)
            self._sessions[session_id] = sess
            ticket = self._issue_ticket_locked(session_id)
            info = sess.describe(self.home)
        info.update({"ws_ticket": ticket, "ticket_expires_in": int(self.ticket_ttl)})
        return info

    def issue_ticket(self, session_id: Any) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            sess = self._get_locked(session_id)
            if sess.exited:
                raise TerminalError(410, "session_exited", "This session has already exited.")
            ticket = self._issue_ticket_locked(sess.id)
        return {"session_id": sess.id, "ws_ticket": ticket, "ticket_expires_in": int(self.ticket_ttl)}

    def redeem_ticket(self, session_id: Any, ticket: Any) -> TerminalSession:
        if not isinstance(ticket, str) or not ticket:
            raise TerminalError(403, "bad_ticket", "Missing terminal ticket.")
        with self._lock:
            now = self.clock()
            match_key = None
            for tk in list(self._tickets.keys()):
                if hmac.compare_digest(tk, ticket):
                    match_key = tk
                    break
            if match_key is None:
                raise TerminalError(403, "bad_ticket", "Invalid, expired, or already-used terminal ticket.")
            bound_sid, expires = self._tickets.pop(match_key)
            if expires <= now:
                raise TerminalError(403, "bad_ticket", "Invalid, expired, or already-used terminal ticket.")
            if not isinstance(session_id, str) or not hmac.compare_digest(bound_sid, session_id):
                raise TerminalError(403, "bad_ticket", "Ticket does not belong to this session.")
            sess = self._sessions.get(bound_sid)
            if sess is None:
                raise TerminalError(404, "session_not_found", "Terminal session not found or already closed.")
            return sess

    def close_session(self, session_id: Any) -> dict[str, Any]:
        with self._lock:
            sess = self._get_locked(session_id)
            self._sessions.pop(sess.id, None)
            for tk in [t for t, (sid, _e) in self._tickets.items() if sid == sess.id]:
                self._tickets.pop(tk, None)
        sess.terminate()
        return {"session_id": sess.id, "closed": True}

    def list_sessions(self) -> list[dict[str, Any]]:
        with self._lock:
            self._prune_locked()
            return [s.describe(self.home) for s in self._sessions.values()]

    def shutdown_all(self) -> None:
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._tickets.clear()
        for sess in sessions:
            sess.terminate()
