"""Meno's bridge for a session outside Meno (plugins/mcp/bridge.py), run as Meno starts it - copied alone, with the tools
written beside it - between a scripted client on its standard input and output and a scripted Meno on a local socket in a
place made for each test, or on Windows on a named pipe made for each test: what it tells the client, the lines it sends
Meno, field for field and byte for byte where it matters, how it keeps its one connection, and what it never does.
Python alone; nothing here reaches Meno.

The codes, keys, tools, greeting and Meno's answers are MADE UP here, in the shapes Meno's backend gives (Meno's
docs/CONVERSATIONS.md, *The outside entrance, as built*); the sentences Meno's backend says itself are written as it
says them."""

import ast
import functools
import io
import json
import os
import pathlib
import queue
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/mcp"
BRIDGE = PLUGIN / "bridge.py"
LONGEST = 1 << 20
WAIT = 10
WINDOWS = sys.platform == "win32"

# (made up: two live codes, the conversation each is for, the key its join gives, what it reaches)
CODE_A, CODE_B = "K7Q2-M9XD", "M3XD-7HQ2"
KEY_A, KEY_B = "pair-7H2Q-X9DN", "pair-R4TB-22WK"
JOINS = {CODE_A: ("conversation A", KEY_A, "frame"), CODE_B: ("conversation B", KEY_B, "page")}
SECRETS = (CODE_A, CODE_B, KEY_A, KEY_B, "7H2Q", "R4TB", "K7Q2", "M3XD")

# (Meno's backend's own words)
NOT_JOINED = 'This session is not joined to a conversation in Meno. Ask the person to press "Join a session" on one and give you its code, then call join.'
NOT_THIS_CHAT = 'This chat is not the one joined here. If you are, give the key join gave this session, as "key".'
NOT_GOOD = "That code is not good. Ask the person for the code now shown on the conversation."
# (the bridge's)
NOT_WAITING = 'Meno is not waiting for a session. In Meno, press "Join a session" on a conversation and give me the new code.'
NOT_PRIVATE = "Meno's place on this computer is not private: {}. Nothing was sent."
WENT_AWAY = "Meno went away. Join again with a new code."
TOO_LARGE = "That call is too large for Meno: nothing was sent."
NOT_AN_OBJECT = "That call's arguments are not an object: nothing was sent."
TOO_DEEP = "That call's arguments are nested too deeply for Meno: nothing was sent."
UNREADABLE = "That call's arguments hold a number or text Meno cannot read: nothing was sent."


def form(required, **properties):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


KEY = {"type": "string", "description": "The key join gave this chat."}
# (made up: the shape Meno writes - greeting and ten tools, join first - with words of the test's own, one of them not ASCII)
TOOLS = {
    "greeting": "Made-up greeting: these tools work in one conversation in Meno \u2013 join it with the person's code first.",
    "tools": [
        {"name": "join", "description": "Joins this chat (made up).", "inputSchema": form(["code"], code={"type": "string", "description": "The code."})},
        {"name": "joined", "description": "Says what this chat is joined to (made up).", "inputSchema": form(["key"], key=KEY)},
        {"name": "leave", "description": "Ends this chat's join (made up).", "inputSchema": form(["key"], key=KEY)},
    ] + [
        {"name": t, "description": f"The table's {t} (made up, \u00e9).", "inputSchema": form(["key", "id"], id={"type": "string", "pattern": "^[a-z]+:\\d+$"}, key=KEY)}
        for t in ("list", "read", "search", "look", "ask", "put", "change")
    ],
}


def place(test):
    """A place as Meno makes it: `meno-entrance-<user>`, a folder the person's alone (0700), in a temporary folder of the
    test's - returned with it."""
    base = tempfile.mkdtemp(prefix="mcp")
    test.addCleanup(shutil.rmtree, base, True)
    root = os.path.join(base, f"meno-entrance-{os.geteuid()}")
    os.mkdir(root)
    os.chmod(root, 0o700)
    return base, root


if WINDOWS:
    import ctypes
    from ctypes import wintypes

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                    ("hEvent", wintypes.HANDLE)]

    class SECURITY_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", wintypes.BOOL)]

    def api(library, name, result, *args):
        f = getattr(ctypes.WinDLL(library, use_last_error=True), name)
        f.restype, f.argtypes = result, args
        return f

    _H, _D, _B, _P, _S = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p, wintypes.LPCWSTR
    _O, _N = ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wintypes.DWORD)
    CreateNamedPipeW = api("kernel32", "CreateNamedPipeW", _H, _S, _D, _D, _D, _D, _D, _D, _P)
    ConnectNamedPipe = api("kernel32", "ConnectNamedPipe", _B, _H, _O)
    CreateFileW = api("kernel32", "CreateFileW", _H, _S, _D, _D, _P, _D, _D, _H)
    CreateEventW = api("kernel32", "CreateEventW", _H, _P, _B, _B, _S)
    WaitForSingleObject = api("kernel32", "WaitForSingleObject", _D, _H, _D)
    GetOverlappedResult = api("kernel32", "GetOverlappedResult", _B, _H, _O, _N, _B)
    CancelIoEx = api("kernel32", "CancelIoEx", _B, _H, _O)
    ReadFile = api("kernel32", "ReadFile", _B, _H, _P, _D, _N, _O)
    WriteFile = api("kernel32", "WriteFile", _B, _H, _P, _D, _N, _O)
    CloseHandle = api("kernel32", "CloseHandle", _B, _H)
    LocalFree = api("kernel32", "LocalFree", _P, _P)
    Descriptor = api("advapi32", "ConvertStringSecurityDescriptorToSecurityDescriptorW", _B, _S, _D, ctypes.POINTER(_P), _N)
    INVALID = ctypes.c_void_p(-1).value
    PIPE_ACCESS_DUPLEX, FILE_FLAG_OVERLAPPED, FILE_FLAG_FIRST_PIPE_INSTANCE, PIPE_REJECT_REMOTE_CLIENTS = 0x3, 0x40000000, 0x80000, 0x8
    ERROR_ACCESS_DENIED, ERROR_BROKEN_PIPE, ERROR_PIPE_NOT_CONNECTED, ERROR_PIPE_CONNECTED, ERROR_IO_PENDING, ERROR_INVALID_OWNER = 5, 109, 233, 535, 997, 1307

    @functools.cache
    def me():
        """The user this test runs as, by their identifier, as the system says."""
        out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True).stdout
        return out.strip().split(",")[-1].strip('"')

    def menos(user):
        """The security descriptor Meno makes its pipe with, for `user` (Meno's docs/CONVERSATIONS.md, *The outside
        entrance, as built*): theirs, refusing anyone across a network, open to them alone."""
        return f"O:{user}D:P(D;;FA;;;NU)(A;;FA;;;{user})"

    def pipe(name, descriptor, first=True):
        """An instance of pipe `name` made - with `descriptor`, or Windows' own where it is None - remote clients
        refused, read and written as bytes, each operation on its own: its handle."""
        attributes = None
        if descriptor is not None:
            d = ctypes.c_void_p()
            if not Descriptor(descriptor, 1, ctypes.byref(d), None):
                raise ctypes.WinError(ctypes.get_last_error())
            attributes = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), d, False)
        try:
            h = CreateNamedPipeW(name, PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | (FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0), PIPE_REJECT_REMOTE_CLIENTS,
                                 255, 65536, 65536, 0, ctypes.byref(attributes) if attributes else None)
            if h == INVALID:
                raise ctypes.WinError(ctypes.get_last_error())
            return h
        finally:
            if attributes:
                LocalFree(attributes.lpSecurityDescriptor)

    class PipeEnd:
        """A program's connection, the scripted Meno's end (Windows): read and written as a socket is."""

        def __init__(self, h):
            self.h = h
            self.lock = threading.Lock()
            self.closed = False

        def operate(self, operation, room, size):
            event = CreateEventW(None, True, False, None)
            under_way = OVERLAPPED(hEvent=event)
            try:
                with self.lock:
                    if self.closed:
                        raise OSError("closed")
                    if not operation(self.h, room, size, None, ctypes.byref(under_way)):
                        error = ctypes.get_last_error()
                        if error != ERROR_IO_PENDING:
                            raise ctypes.WinError(error)
                moved = wintypes.DWORD()
                if not GetOverlappedResult(self.h, ctypes.byref(under_way), ctypes.byref(moved), True):
                    raise ctypes.WinError(ctypes.get_last_error())
                return moved.value
            finally:
                CloseHandle(event)

        def sendall(self, data):
            while data:
                n = self.operate(WriteFile, ctypes.create_string_buffer(data, len(data)), len(data))
                if not n:
                    raise OSError("nothing written")
                data = data[n:]

        def makefile(self, mode):
            end = self

            class Raw(io.RawIOBase):
                def readable(self):
                    return True

                def readinto(self, b):
                    room = ctypes.create_string_buffer(len(b))
                    try:
                        n = end.operate(ReadFile, room, len(b))
                    except OSError as e:
                        if getattr(e, "winerror", None) in (ERROR_BROKEN_PIPE, ERROR_PIPE_NOT_CONNECTED):
                            return 0
                        raise
                    b[:n] = room.raw[:n]
                    return n

            return io.BufferedReader(Raw())

        def shutdown(self, how):
            with self.lock:
                if not self.closed:
                    CancelIoEx(self.h, None)

        def close(self):
            with self.lock:
                if not self.closed:
                    self.closed = True
                    CloseHandle(self.h)

    class PipeServer:
        """Meno's pipe, scripted (Windows): made as Meno makes it, with `descriptor`; an instance always waiting, the next
        made before the one a program connected to is handed on."""

        def __init__(self, name, descriptor):
            self.name = name
            self.descriptor = descriptor
            # (made as the first instance - as Meno makes it - once the pipe of a Meno closed before is gone: with the
            # last handle to it, the bridge's among them)
            end = time.monotonic() + WAIT
            while True:
                try:
                    self.waiting = pipe(name, descriptor)
                    return
                except OSError as e:
                    if e.winerror != ERROR_ACCESS_DENIED or time.monotonic() > end:
                        raise
                    time.sleep(0.05)

        def accept(self, stopped):
            """The next program connected, as its end; None once `stopped()`, the instance waiting closed."""
            while True:
                h = self.waiting
                event = CreateEventW(None, True, False, None)
                under_way = OVERLAPPED(hEvent=event)
                try:
                    connected = ConnectNamedPipe(h, ctypes.byref(under_way))
                    error = ctypes.get_last_error()
                    if not connected and error == ERROR_IO_PENDING:
                        while WaitForSingleObject(event, 50) != 0:
                            if stopped():
                                CancelIoEx(h, ctypes.byref(under_way))
                                GetOverlappedResult(h, ctypes.byref(under_way), ctypes.byref(wintypes.DWORD()), True)
                                CloseHandle(h)
                                return None
                        connected = GetOverlappedResult(h, ctypes.byref(under_way), ctypes.byref(wintypes.DWORD()), True)
                    else:
                        connected = connected or error == ERROR_PIPE_CONNECTED
                finally:
                    CloseHandle(event)
                if stopped():
                    CloseHandle(h)
                    return None
                self.waiting = pipe(self.name, self.descriptor, first=False)
                if connected:
                    return PipeEnd(h)
                CloseHandle(h)


def until(what, within=WAIT):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return what()


class Meno:
    """Meno's side, scripted: a socket at `path` - the person's alone (0600) - taking connections; every line each sends,
    as read, and its size; answers as Meno's backend gives them: a live code joins its conversation once and gives its key;
    `call`, `joined` and `leave` are heard only with a key of that connection's own, else refused in Meno's words; a call
    is answered with its conversation, its tool and its arguments. `hold`: answers kept back, for the test to give."""

    def __init__(self, test, path, codes=(CODE_A, CODE_B), descriptor="meno"):
        self.path = path
        self.codes = set(codes)
        self.lock = threading.Lock()
        self.connections = []
        self.hold = False
        self.held = []
        self.extra = {}
        self.pad = 0
        self.written = 0
        self.stopped = False
        if WINDOWS:
            # (on Windows, a pipe: made as Meno makes it, unless the test gives another descriptor - or None, Windows' own)
            self.server = PipeServer(path, menos(me()) if descriptor == "meno" else descriptor)
        else:
            self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.server.bind(path)
            os.chmod(path, 0o600)
            self.server.listen(8)
            self.server.settimeout(0.05)
        self.thread = threading.Thread(target=self.accept, daemon=True)
        self.thread.start()
        test.addCleanup(self.close)

    def accept(self):
        while not self.stopped:
            if WINDOWS:
                sock = self.server.accept(lambda: self.stopped)
                if sock is None:
                    return
            else:
                try:
                    sock, _ = self.server.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                sock.settimeout(None)
            c = {"sock": sock, "lines": [], "sizes": [], "pairs": {}, "closed": False}
            with self.lock:
                self.connections.append(c)
            threading.Thread(target=self.serve, args=(c,), daemon=True).start()

    def serve(self, c):
        try:
            with c["sock"].makefile("rb") as lines:
                for raw in lines:
                    line = json.loads(raw)
                    with self.lock:
                        c["lines"].append(line)
                        c["sizes"].append(len(raw.rstrip(b"\n")))
                    answer = self.answer(c, line)
                    if answer is None:
                        continue
                    if self.hold:
                        with self.lock:
                            self.held.append((c, answer))
                        continue
                    self.write(c, answer)
        except OSError:
            pass
        c["sock"].close()
        c["closed"] = True

    def write(self, c, answer):
        c["sock"].sendall((json.dumps(answer) + "\n").encode("utf-8"))
        with self.lock:
            self.written += 1

    def give(self, i):
        """The `i`th answer held, given now."""
        with self.lock:
            c, answer = self.held.pop(i)
        self.write(c, answer)

    def answer(self, c, line):
        op, n = line.get("op"), line.get("n")
        said = lambda ok, text, **more: {"op": "answer", "n": n, "ok": ok, "text": text, **more}
        if op == "join":
            code = line.get("code")
            with self.lock:
                live = code in self.codes
                self.codes.discard(code)
            if not live:
                return said(False, NOT_GOOD)
            conversation, key, scope = JOINS[code]
            c["pairs"][key] = (conversation, code, scope)
            return said(True, f"Joined with the code {code} to {conversation} (made up). This session's key is {key}.")
        if op not in ("call", "joined", "leave"):
            return None
        key = line.get("key")
        pair = c["pairs"].get(key) if isinstance(key, str) else None
        if pair is None:
            return said(False, NOT_THIS_CHAT if c["pairs"] else NOT_JOINED)
        conversation, code, scope = pair
        if op == "leave":
            del c["pairs"][key]
            return said(True, "Left.")
        if op == "joined":
            return said(True, f"Joined to {conversation} with the code {code} (made up).", scope=scope)
        text = f"{conversation}: {line['tool']} {json.dumps(line['args'], sort_keys=True)}" + " " * bool(self.pad) + "x" * self.pad
        return said(True, text, **self.extra.get(line["tool"], {}))

    def lines(self, op=None):
        with self.lock:
            return [l for c in self.connections for l in c["lines"] if op is None or l.get("op") == op]

    def count(self):
        with self.lock:
            return len(self.connections)

    def drop(self):
        """Every connection closed from Meno's side, listening on - as Meno closes one that held no pair for 5 minutes."""
        with self.lock:
            socks = [c["sock"] for c in self.connections]
        for s in socks:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            s.close()

    def close(self):
        """Meno gone: every connection closed, the socket taken away (on Windows, the pipe gone with its last instance)."""
        self.stopped = True
        self.drop()
        if WINDOWS:
            self.thread.join(WAIT)
            return
        self.server.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass


class Session:
    """The client's side, scripted: the bridge copied alone with the tools beside it, as Meno copies it, and started as
    Meno's command says, in `cwd`; requests written to it, and what it answers read by id."""

    def __init__(self, test, root, cwd=None, tools=TOOLS, before=None):
        self.test = test
        self.dir = tempfile.mkdtemp(prefix="mcp-bridge")
        test.addCleanup(shutil.rmtree, self.dir, True)
        bridge = os.path.join(self.dir, "bridge.py")
        shutil.copyfile(BRIDGE, bridge)
        if tools is not None:
            with open(os.path.join(self.dir, "tools.json"), "w", encoding="utf-8") as f:
                f.write(tools if isinstance(tools, str) else json.dumps(tools, ensure_ascii=False))
        command = [sys.executable, "-I", bridge, str(root)]
        if before:
            # (a line of Python run first, then the bridge as its own __main__)
            command = [sys.executable, "-I", "-c", before + "\nimport runpy, sys\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')", bridge, str(root)]
        self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd or self.dir)
        self.messages = queue.Queue()
        self.kept = {}
        self.err = []
        self.next = 0
        # (cleared: the bridge's output left unread, after the line under way)
        self.flowing = threading.Event()
        self.flowing.set()
        threading.Thread(target=self.drain, daemon=True).start()
        threading.Thread(target=self.read, daemon=True).start()
        test.addCleanup(self.close)

    def drain(self):
        for raw in self.p.stderr:
            self.err.append(raw.decode("utf-8", "replace"))

    def read(self):
        while self.flowing.wait():
            raw = self.p.stdout.readline()
            if not raw:
                return
            self.messages.put(json.loads(raw))

    def send(self, message):
        self.raw((json.dumps(message) + "\n").encode("utf-8"))

    def raw(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def request(self, method, params=None):
        self.next += 1
        self.send({"jsonrpc": "2.0", "id": self.next, "method": method, **({"params": params} if params is not None else {})})
        return self.next

    def answer(self, rid, within=WAIT):
        end = time.monotonic() + within
        while rid not in self.kept:
            m = self.messages.get(timeout=max(0.01, end - time.monotonic()))
            self.kept[m.get("id")] = m
        return self.kept.pop(rid)

    def nothing(self, within=0.5):
        """Nothing said to the client for `within` seconds."""
        try:
            m = self.messages.get(timeout=within)
        except queue.Empty:
            return True
        self.messages.put(m)
        return False

    def initialize(self, client=None, version="2025-11-25"):
        info = client if client is not None else {"name": "example-client", "title": "Example Client", "version": "1.0.0"}
        r = self.answer(self.request("initialize", {"protocolVersion": version, "capabilities": {}, "clientInfo": info}))
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return r["result"]

    def asking(self, name, args=None):
        return self.request("tools/call", {"name": name, **({"arguments": args} if args is not None else {})})

    def call(self, name, args=None):
        return self.answer(self.asking(name, args))["result"]

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait(WAIT)
        for f in (self.p.stdin, self.p.stdout, self.p.stderr):
            try:
                f.close()
            except OSError:
                pass
        # (no key and no code ever on standard error)
        said = "".join(self.err)
        self.test.assertFalse([s for s in SECRETS if s in said], said)


def text(result):
    return result["content"][0]["text"]


def refused(test, result, words):
    test.assertEqual(result, {"content": [{"type": "text", "text": words}], "isError": True})


class Bridge(unittest.TestCase):
    def setUp(self):
        if WINDOWS:
            # (on Windows, Meno's place is its pipe: the bridge is given its name)
            self.root = self.socket = f"\\\\.\\pipe\\meno-entrance-test-{uuid.uuid4().hex}"
            return
        self.base, self.root = place(self)
        self.socket = os.path.join(self.root, "socket")

    def meno(self, **kw):
        return Meno(self, self.socket, **kw)

    def joined(self, *codes, **kw):
        """A Meno, and a session joined with each code in turn."""
        meno = self.meno()
        s = Session(self, self.root, **kw)
        s.initialize()
        for code in codes:
            self.assertFalse(s.call("join", {"code": code})["isError"])
        return meno, s

    # 1
    def test_01_with_no_meno_it_greets_and_lists_the_tools_written_beside_it_as_written(self):
        if not WINDOWS:
            shutil.rmtree(self.root)
        s = Session(self, self.root)
        for asked, given in (("2025-11-25", "2025-11-25"), ("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("2099-01-01", "2025-11-25")):
            r = s.initialize(version=asked)
            self.assertEqual(r["protocolVersion"], given)
            self.assertEqual(r["capabilities"], {"tools": {}})
            self.assertEqual(r["serverInfo"], {"name": "meno", "version": json.loads((PLUGIN / "manifest.json").read_text())["version"]})
            self.assertEqual(r["instructions"], TOOLS["greeting"])
        tools = s.answer(s.request("tools/list"))["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], [t["name"] for t in TOOLS["tools"]])
        for got, written in zip(tools, TOOLS["tools"]):
            self.assertEqual(json.dumps(got, ensure_ascii=False), json.dumps(written, ensure_ascii=False))
        self.assertEqual(s.answer(s.request("ping"))["result"], {})

    def test_01_tools_beside_it_unreadable_or_not_of_meno_s_shape_it_says_so_and_stops(self):
        for tools in (None, "{not json", json.dumps({"greeting": "g"}), json.dumps({"greeting": "g", "tools": [{"name": "read"}]}),
                      json.dumps({"greeting": 1, "tools": []}), json.dumps({"greeting": "g", "tools": [TOOLS["tools"][0], TOOLS["tools"][0]]})):
            with self.subTest(tools):
                s = Session(self, self.root, tools=tools)
                self.assertEqual(s.p.wait(WAIT), 1)
                self.assertTrue(s.nothing(0.2))
                self.assertTrue(until(lambda: "tools beside it" in "".join(s.err)))

    # 2
    def test_02_not_joined_it_answers_meno_s_own_sentence_and_connects_to_nothing(self):
        meno = self.meno()
        s = Session(self, self.root)
        s.initialize()
        for name, args in (("read", {"key": KEY_A, "id": "structure:12"}), ("joined", {"key": KEY_A}), ("leave", {"key": KEY_A}), ("list", {})):
            refused(self, s.call(name, args), NOT_JOINED)
        time.sleep(0.2)
        self.assertEqual(meno.count(), 0)

    # 3
    def test_03_join_with_nothing_listening_says_meno_is_not_waiting(self):
        s = Session(self, self.root)
        s.initialize()
        # (no socket in the place; on Windows, no pipe)
        refused(self, s.call("join", {"code": CODE_A}), NOT_WAITING)
        if WINDOWS:
            return
        # (a socket Meno left, nothing listening on it)
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(self.socket)
        os.chmod(self.socket, 0o600)
        stale.close()
        refused(self, s.call("join", {"code": CODE_A}), NOT_WAITING)
        # (no place at all)
        os.unlink(self.socket)
        os.rmdir(self.root)
        refused(self, s.call("join", {"code": CODE_A}), NOT_WAITING)

    # 4
    def test_04_join_says_hello_then_join_and_nothing_else_and_gives_meno_s_words_unchanged(self):
        cwd = tempfile.mkdtemp(prefix="mcp-work")
        self.addCleanup(shutil.rmtree, cwd, True)
        meno = self.meno()
        s = Session(self, self.root, cwd=cwd)
        s.initialize()
        r = s.call("join", {"code": CODE_A})
        self.assertEqual(r, {"content": [{"type": "text", "text": f"Joined with the code {CODE_A} to conversation A (made up). This session's key is {KEY_A}."}], "isError": False})
        lines = meno.lines()
        if WINDOWS:
            # (the folder as Windows says it: perhaps in its short form, the same folder)
            self.assertTrue(os.path.samefile(lines[0]["folder"], cwd), lines[0])
            lines[0]["folder"] = os.path.realpath(cwd)
        self.assertEqual(lines, [
            {"op": "hello", "v": 1, "client": "Example Client", "folder": os.path.realpath(cwd)},
            {"op": "join", "n": 1, "code": CODE_A},
        ])
        # (a wrong code: Meno's words, the connection kept)
        refused(self, s.call("join", {"code": "2222-2222"}), NOT_GOOD)
        self.assertEqual(meno.count(), 1)

    def test_04_the_client_is_named_by_its_title_or_else_its_name_as_meno_keeps_a_label(self):
        meno = self.meno()
        s = Session(self, self.root)
        s.initialize(client={"name": "n" * 300, "version": "1"})
        s.call("join", {"code": CODE_A})
        self.assertEqual(meno.lines("hello")[0]["client"], "n" * 200)

    # 5
    def test_05_the_key_is_moved_from_the_arguments_into_the_line_never_kept(self):
        meno, s = self.joined(CODE_A)
        r = s.call("read", {"key": KEY_A, "id": "structure:12"})
        self.assertEqual(r, {"content": [{"type": "text", "text": 'conversation A: read {"id": "structure:12"}'}], "isError": False})
        self.assertEqual(meno.lines()[-1], {"op": "call", "n": 2, "key": KEY_A, "tool": "read", "args": {"id": "structure:12"}})
        # (no key: none put in; Meno's refusal is the result)
        refused(self, s.call("read", {"id": "structure:12"}), NOT_THIS_CHAT)
        self.assertEqual(meno.lines()[-1], {"op": "call", "n": 3, "tool": "read", "args": {"id": "structure:12"}})
        # (joined and leave: the key as the line's own, nothing else)
        self.assertFalse(s.call("joined", {"key": KEY_A})["isError"])
        self.assertEqual(meno.lines()[-1], {"op": "joined", "n": 4, "key": KEY_A})
        self.assertEqual(s.call("leave", {"key": KEY_A}), {"content": [{"type": "text", "text": "Left."}], "isError": False})
        self.assertEqual(meno.lines()[-1], {"op": "leave", "n": 5, "key": KEY_A})
        refused(self, s.call("joined", {}), NOT_JOINED)
        self.assertEqual(meno.lines()[-1], {"op": "joined", "n": 6})

    # 6
    def test_06_two_chats_over_one_connection_each_on_its_own_conversation_by_its_own_key(self):
        meno = self.meno()
        s = Session(self, self.root)
        s.initialize()
        # ("chat 1" and "chat 2" of one client, on one standard input)
        self.assertIn(KEY_A, text(s.call("join", {"code": CODE_A})))
        self.assertIn(KEY_B, text(s.call("join", {"code": CODE_B})))
        self.assertEqual((meno.count(), len(meno.lines("hello")), len(meno.lines("join"))), (1, 1, 2))
        for i in range(10):
            self.assertEqual(text(s.call("read", {"key": KEY_A, "id": f"structure:{i}"})), f'conversation A: read {{"id": "structure:{i}"}}')
            self.assertEqual(meno.lines()[-1]["key"], KEY_A)
            self.assertEqual(text(s.call("read", {"key": KEY_B, "id": f"structure:{i}"})), f'conversation B: read {{"id": "structure:{i}"}}')
            self.assertEqual(meno.lines()[-1]["key"], KEY_B)
        calls = meno.lines("call")
        self.assertEqual([c["key"] for c in calls], [KEY_A, KEY_B] * 10)
        # (chat 2 leaves: chat 1 is still answered)
        self.assertEqual(text(s.call("leave", {"key": KEY_B})), "Left.")
        self.assertEqual(text(s.call("read", {"key": KEY_A, "id": "structure:99"})), 'conversation A: read {"id": "structure:99"}')
        # (no key, a code in its place, a key made up: each carried as given, refused in Meno's words, nothing added)
        for given in (None, CODE_A, "pair-AAAA-AAAA"):
            with self.subTest(given):
                args = {"id": "structure:1"} if given is None else {"key": given, "id": "structure:1"}
                refused(self, s.call("read", args), NOT_THIS_CHAT)
                line = meno.lines()[-1]
                self.assertEqual(line.get("key"), given)
                self.assertEqual("key" in line, given is not None)
                self.assertEqual(line["args"], {"id": "structure:1"})
        self.assertEqual((meno.count(), len(meno.lines("hello"))), (1, 1))

    # 7
    def test_07_a_picture_is_an_image_and_a_scope_is_left_to_the_words(self):
        meno, s = self.joined(CODE_A, CODE_B)
        meno.extra["look"] = {"picture": {"mime": "image/png", "base64": "iVBORw0KGgo="}}
        r = s.call("look", {"key": KEY_A, "id": "structure:1"})
        self.assertEqual(r, {"content": [{"type": "text", "text": 'conversation A: look {"id": "structure:1"}'},
                                         {"type": "image", "data": "iVBORw0KGgo=", "mimeType": "image/png"}], "isError": False})
        r = s.call("joined", {"key": KEY_B})
        self.assertEqual(r, {"content": [{"type": "text", "text": f"Joined to conversation B with the code {CODE_B} (made up)."}], "isError": False})

    # 8
    def test_08_calls_sent_together_are_sent_in_turn_and_each_answer_goes_to_its_own_request(self):
        meno, s = self.joined(CODE_A)
        meno.hold = True
        first = s.asking("read", {"key": KEY_A, "id": "structure:1"})
        second = s.asking("search", {"key": KEY_A, "id": "structure:2"})
        self.assertTrue(until(lambda: len(meno.held) == 2))
        self.assertEqual([(l["tool"], l["n"]) for l in meno.lines("call")], [("read", 2), ("search", 3)])
        meno.give(1)
        meno.give(0)
        self.assertEqual(text(s.answer(second)["result"]), 'conversation A: search {"id": "structure:2"}')
        self.assertEqual(text(s.answer(first)["result"]), 'conversation A: read {"id": "structure:1"}')

    # 9
    def test_09_meno_gone_a_call_under_way_says_so_and_only_the_client_s_next_join_connects_anew(self):
        meno, s = self.joined(CODE_A)
        meno.hold = True
        waiting = s.asking("read", {"key": KEY_A, "id": "structure:1"})
        self.assertTrue(until(lambda: len(meno.held) == 1))
        meno.close()
        refused(self, s.answer(waiting)["result"], WENT_AWAY)
        refused(self, s.call("read", {"key": KEY_A, "id": "structure:1"}), NOT_JOINED)
        again = self.meno()
        time.sleep(0.3)
        self.assertEqual(again.count(), 0)
        self.assertFalse(s.call("join", {"code": CODE_B})["isError"])
        self.assertEqual([l["op"] for l in again.lines()], ["hello", "join"])
        self.assertEqual(again.lines("join")[0]["n"], 3)
        self.assertEqual(len(meno.lines("join")), 1)
        self.assertEqual(text(s.call("read", {"key": KEY_B, "id": "structure:2"})), 'conversation B: read {"id": "structure:2"}')

    # 10
    def test_10_a_connection_closed_while_idle_is_said_only_when_the_client_next_calls(self):
        meno, s = self.joined(CODE_A)
        self.assertEqual(text(s.call("leave", {"key": KEY_A})), "Left.")
        meno.drop()
        self.assertTrue(until(lambda: all(c["closed"] for c in meno.connections)))
        self.assertTrue(s.nothing(0.5))
        refused(self, s.call("read", {"key": KEY_A, "id": "structure:1"}), NOT_JOINED)
        self.assertFalse(s.call("join", {"code": CODE_B})["isError"])
        self.assertEqual((meno.count(), len(meno.lines("hello")), len(meno.lines("join"))), (2, 2, 2))

    # 11
    def test_11_nothing_that_would_close_the_connection_is_sent(self):
        meno, s = self.joined(CODE_A, CODE_B)
        # (a line of 1 MiB exactly is sent; one byte more is not)
        bare = {"op": "call", "n": 3, "key": KEY_A, "tool": "read", "args": {"id": ""}}
        fill = "x" * (LONGEST - len(json.dumps(bare, separators=(",", ":")).encode("utf-8")))
        self.assertFalse(s.call("read", {"key": KEY_A, "id": fill})["isError"])
        self.assertEqual(meno.lines()[-1]["n"], 3)
        self.assertEqual(meno.connections[0]["sizes"][-1], LONGEST)
        sent = len(meno.lines())
        refused(self, s.call("read", {"key": KEY_A, "id": fill + "x"}), TOO_LARGE)
        refused(self, s.call("read", {"key": KEY_A, "id": "\u00e9" * (LONGEST // 2)}), TOO_LARGE)
        refused(self, s.call("read", [KEY_A, "structure:1"]), NOT_AN_OBJECT)
        refused(self, s.call("join", "K7Q2"), NOT_AN_OBJECT)
        # (nested as deep as Meno's reader goes - 127 arrays and objects in a line in all: the line, its args, 125 arrays -
        # and one deeper)
        deep = lambda k: [] if k == 1 else [deep(k - 1)]
        self.assertFalse(s.call("read", {"key": KEY_A, "id": deep(125)})["isError"])
        sent += 1
        refused(self, s.call("read", {"key": KEY_A, "id": deep(126)}), TOO_DEEP)
        # (a whole number past what Meno holds; a number that is none; text that is no Unicode)
        refused(self, s.call("read", {"key": KEY_A, "id": 10 ** 400}), UNREADABLE)
        s.raw(b'{"jsonrpc":"2.0","id":"big","method":"tools/call","params":{"name":"read","arguments":{"key":"' + KEY_A.encode() + b'","id":1e400}}}\n')
        refused(self, s.answer("big")["result"], UNREADABLE)
        s.raw(b'{"jsonrpc":"2.0","id":"lone","method":"tools/call","params":{"name":"read","arguments":{"key":"' + KEY_A.encode() + b'","id":"\\ud800"}}}\n')
        refused(self, s.answer("lone")["result"], UNREADABLE)
        self.assertEqual(len(meno.lines()), sent)
        # (the other chat's next call: answered, on the same connection)
        self.assertEqual(text(s.call("read", {"key": KEY_B, "id": "structure:5"})), 'conversation B: read {"id": "structure:5"}')
        self.assertEqual(meno.count(), 1)
        self.assertFalse(meno.connections[0]["closed"])

    # 12
    def test_12_the_client_gone_the_bridge_closes_its_connection_and_ends_at_once(self):
        # (on Windows, a signal sent to another program ends it from outside: its input closed alone)
        for how in ("input closed",) + (() if WINDOWS else ("SIGINT", "SIGTERM")):
            with self.subTest(how):
                meno = Meno(self, self.socket)
                s = Session(self, self.root)
                s.initialize()
                self.assertFalse(s.call("join", {"code": CODE_A})["isError"])
                c = meno.connections[0]
                began = time.monotonic()
                if how == "input closed":
                    s.p.stdin.close()
                else:
                    s.p.send_signal(getattr(signal, how))
                self.assertEqual(s.p.wait(2), 0)
                self.assertLess(time.monotonic() - began, 2)
                self.assertTrue(until(lambda: c["closed"], 2))
                meno.close()

    # 13
    @unittest.skipIf(WINDOWS, "a folder and its socket: macOS and Linux (WindowsPipe: Windows)")
    def test_13_a_place_not_as_meno_makes_it_is_refused_before_anything_is_sent(self):
        meno = self.meno()
        s = Session(self, self.root)
        s.initialize()
        # (the folder open to others)
        os.chmod(self.root, 0o755)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.root))
        os.chmod(self.root, 0o700)
        # (the socket open to others)
        os.chmod(self.socket, 0o666)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.socket))
        os.chmod(self.socket, 0o600)
        self.assertEqual(meno.count(), 0)
        meno.close()
        # (a link where the socket should be, to a Meno listening elsewhere)
        elsewhere = Meno(self, os.path.join(self.base, "elsewhere"))
        os.symlink(elsewhere.path, self.socket)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.socket))
        os.unlink(self.socket)
        # (a plain file there)
        with open(self.socket, "w"):
            pass
        os.chmod(self.socket, 0o600)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.socket))
        os.unlink(self.socket)
        # (a link where the folder should be, to a place as Meno makes it)
        real = os.path.join(self.base, "real")
        os.mkdir(real, 0o700)
        os.chmod(real, 0o700)
        there = Meno(self, os.path.join(real, "socket"))
        os.rmdir(self.root)
        os.symlink(real, self.root)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.root))
        self.assertEqual((elsewhere.count(), there.count()), (0, 0))

    # 15
    def test_15_the_protocol_s_edges(self):
        s = Session(self, self.root)
        s.initialize()
        r = s.answer(s.request("resources/list"))
        self.assertEqual(r["error"]["code"], -32601)
        r = s.answer(s.request("tools/call", {"name": "draw", "arguments": {}}))
        self.assertEqual(r["error"], {"code": -32602, "message": "Unknown tool: draw"})
        # (notifications: no answer - the next one heard is the ping's)
        s.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
        s.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        ping = s.request("ping")
        self.assertEqual(s.messages.get(timeout=WAIT), {"jsonrpc": "2.0", "id": ping, "result": {}})
        # (a broken line, a line of no object, NaN: each said, and the bridge up)
        for raw, number in ((b'{"jsonrpc": "2.0", "id": 9, "method": \n', -32700), (b"[1, 2]\n", -32600), (b"\xff\xfe\n", -32700),
                            (b'{"jsonrpc":"2.0","id":10,"method":"ping","params":{"x":NaN}}\n', -32700)):
            with self.subTest(raw):
                s.raw(raw)
                m = s.messages.get(timeout=WAIT)
                self.assertEqual((m["id"], m["error"]["code"]), (None, number))
        self.assertEqual(s.answer(s.request("ping"))["result"], {})
        self.assertTrue(s.nothing(0.2))

    # 16
    def test_16_meno_s_answers_are_read_while_the_client_does_not_read(self):
        meno, s = self.joined(CODE_A)
        meno.pad = 10_000
        meno.hold = True
        s.flowing.clear()
        # (200 calls written together: each sent at once, none waiting on another's answer)
        sent = [s.asking("read", {"key": KEY_A, "id": f"structure:{i}"}) for i in range(200)]
        self.assertTrue(until(lambda: len(meno.held) == 200), len(meno.held))
        # (Meno's 200 answers, 2 MB in all, the last first, written while the client reads nothing: written all the same,
        # within 2 s)
        meno.written = 0
        threading.Thread(target=lambda: [meno.give(i) for i in reversed(range(200))], daemon=True).start()
        self.assertTrue(until(lambda: meno.written == 200, 2), meno.written)
        s.flowing.set()
        for i, rid in enumerate(sent):
            self.assertTrue(text(s.answer(rid)["result"]).startswith(f'conversation A: read {{"id": "structure:{i}"}} xxx'))


@unittest.skipUnless(WINDOWS, "Meno's named pipe: Windows")
class WindowsPipe(unittest.TestCase):
    """The bridge on Windows: Meno's pipe found by the name it is given, and refused - nothing sent - where it is not as
    Meno makes it."""

    def setUp(self):
        self.name = f"\\\\.\\pipe\\meno-entrance-test-{uuid.uuid4().hex}"
        self.me = me()

    def meno(self, descriptor):
        try:
            return Meno(self, self.name, descriptor=descriptor)
        except OSError as e:
            # (an owner the test's user may not give: in CI it may)
            if e.winerror == ERROR_INVALID_OWNER and not os.environ.get("CI"):
                self.skipTest("this user may not make a pipe another's")
            raise

    def test_the_pipe_s_name_is_read_however_a_shell_s_quoting_left_it(self):
        meno = self.meno(menos(self.me))
        forms = (self.name, self.name.replace("\\", "\\\\"), self.name.replace("\\", "/"), self.name.replace("pipe", "PIPE"))
        for i, root in enumerate(forms):
            with self.subTest(root):
                s = Session(self, root)
                s.initialize()
                refused(self, s.call("join", {"code": "2222-2222"}), NOT_GOOD)
                self.assertEqual([l["op"] for l in meno.lines()][-2:], ["hello", "join"])
                self.assertEqual(meno.count(), i + 1)

    def test_a_name_that_is_no_pipe_on_this_computer_is_refused_and_nothing_opened(self):
        meno = self.meno(menos(self.me))
        there = tempfile.mkdtemp(prefix="mcp")
        self.addCleanup(shutil.rmtree, there, True)
        for root in (self.name.replace("\\\\.\\", "\\\\localhost\\"), self.name.replace("\\\\.\\", "\\\\server\\"), self.name + "\\more",
                     self.name.replace("pipe", "mailslot"), there):
            with self.subTest(root):
                s = Session(self, root)
                s.initialize()
                refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(root))
        self.assertEqual(meno.count(), 0)

    def test_no_pipe_or_none_free_meno_is_not_waiting(self):
        s = Session(self, self.name)
        s.initialize()
        refused(self, s.call("join", {"code": CODE_A}), NOT_WAITING)
        # (its one instance taken by another program: waited for a second, then said)
        h = pipe(self.name, menos(self.me))
        self.addCleanup(CloseHandle, h)
        other = CreateFileW(self.name, 0xC0000000, 0, None, 3, 0, None)
        self.assertNotEqual(other, INVALID)
        self.addCleanup(CloseHandle, other)
        began = time.monotonic()
        refused(self, s.call("join", {"code": CODE_A}), NOT_WAITING)
        self.assertGreaterEqual(time.monotonic() - began, 0.9)

    def refused_before_a_line(self, descriptor):
        meno = self.meno(descriptor)
        s = Session(self, self.name)
        s.initialize()
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(self.name))
        time.sleep(0.3)
        self.assertEqual(meno.lines(), [])

    def test_a_pipe_another_owns_is_refused_before_a_line_is_sent(self):
        self.refused_before_a_line(f"O:BAD:P(A;;FA;;;{self.me})")

    def test_a_pipe_open_to_another_is_refused_before_a_line_is_sent(self):
        # (open to everyone to read besides; with no access list at all; as Windows makes a pipe where it is given none)
        for descriptor in (f"O:{self.me}D:P(D;;FA;;;NU)(A;;FA;;;{self.me})(A;;GR;;;WD)", f"O:{self.me}D:NO_ACCESS_CONTROL", ""):
            with self.subTest(descriptor):
                self.name = f"\\\\.\\pipe\\meno-entrance-test-{uuid.uuid4().hex}"
                self.refused_before_a_line(descriptor or None)

    def test_a_pipe_as_meno_makes_it_is_taken(self):
        # (an entry refusing a user: anyone's; the person's alone given access)
        for descriptor in (menos(self.me), f"O:{self.me}D:P(A;;FA;;;{self.me})", f"O:{self.me}D:P(D;;FA;;;AN)(A;;FA;;;{self.me})"):
            with self.subTest(descriptor):
                self.name = f"\\\\.\\pipe\\meno-entrance-test-{uuid.uuid4().hex}"
                meno = self.meno(descriptor)
                s = Session(self, self.name)
                s.initialize()
                self.assertFalse(s.call("join", {"code": CODE_A})["isError"])
                self.assertEqual([l["op"] for l in meno.lines()], ["hello", "join"])


@unittest.skipUnless(os.environ.get("MENO_ANOTHER_USER"), "only where the runner lets a file be another user's (CI: MENO_ANOTHER_USER)")
class AnotherUser(unittest.TestCase):
    # 14
    def test_14_a_place_another_user_made_is_refused_before_a_line_is_sent(self):
        self.assertTrue(sys.platform.startswith("linux"), "Linux CI alone")

        def sudo(*args):
            subprocess.run(["sudo", "-n", *args], stdin=subprocess.DEVNULL, capture_output=True, check=True)

        me = f"{os.geteuid()}:{os.getegid()}"
        base, root = place(self)
        meno = Meno(self, os.path.join(root, "socket"))
        s = Session(self, root)
        s.initialize()
        # (the socket another user's - the system's own - in the person's folder)
        sudo("chown", "0:0", meno.path)
        self.addCleanup(sudo, "chown", me, meno.path)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(meno.path))
        sudo("chown", me, meno.path)
        # (the folder of the right name another user's, the socket in it)
        sudo("chown", "0:0", root)
        self.addCleanup(sudo, "chown", me, root)
        refused(self, s.call("join", {"code": CODE_A}), NOT_PRIVATE.format(root))
        self.assertEqual(meno.count(), 0)


class Source(unittest.TestCase):
    # 17
    def test_17_the_bridge_reaches_nothing_but_meno_s_socket_and_keeps_no_key_or_code(self):
        tree = ast.parse(BRIDGE.read_text(encoding="utf-8"))
        names = [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)] + [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
        imported = [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names] + [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        strings = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        for word in ("AF_INET", "AF_INET6", "create_connection", "urllib", "http", "ssl", "subprocess", "settimeout", "getaddrinfo", "gethostbyname"):
            self.assertNotIn(word, names + imported + strings, word)
        for module in imported:
            self.assertIn(module.split(".")[0], sys.stdlib_module_names, module)
            self.assertNotIn(module.split(".")[0], ("urllib", "http", "ssl", "subprocess", "asyncio", "ftplib", "smtplib"), module)
        # (one file opened, for reading; none written, made or taken away)
        opened = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open"]
        self.assertEqual(len(opened), 1)
        mode = [a.value for a in opened[0].args[1:2]] + [k.value.value for k in opened[0].keywords if k.arg == "mode"]
        self.assertIn(mode, ([], ["r"], ["rb"]))
        for word in ("fdopen", "write_text", "write_bytes", "mkdir", "makedirs", "remove", "unlink", "rename", "rmdir", "symlink", "chmod", "truncate", "system", "popen", "spawn", "fork", "execv"):
            self.assertNotIn(word, names, word)
        # (on Windows, the system's functions it calls: these alone, each named once, by `foreign` alone - one library
        # loaded there, by name, and no other way to reach one)
        foreign = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "foreign"]
        self.assertTrue(all(isinstance(a, ast.Constant) for c in foreign for a in c.args[:2]))
        self.assertEqual(sorted((c.args[0].value, c.args[1].value) for c in foreign), sorted([
            ("kernel32", f) for f in ("CreateFileW", "WaitNamedPipeW", "ReadFile", "WriteFile", "GetOverlappedResult", "CancelIoEx", "CreateEventW",
                                      "CloseHandle", "GetCurrentProcess", "LocalFree")] + [
            ("advapi32", f) for f in ("OpenProcessToken", "GetTokenInformation", "GetSecurityInfo", "EqualSid", "GetAclInformation", "GetAce")]))
        self.assertEqual(names.count("WinDLL"), 1)
        for word in ("CDLL", "cdll", "windll", "oledll", "OleDLL", "PyDLL", "pydll", "LibraryLoader", "LoadLibrary", "CFUNCTYPE", "WINFUNCTYPE", "memmove",
                     "memset", "string_at"):
            self.assertNotIn(word, names, word)
        # (no name holding a key or a code assigned to an attribute, or at the module's level)
        held = lambda name: "key" in name.lower() or "code" in name.lower()
        targets = []
        for n in ast.walk(tree):
            if isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    targets += [x for x in ast.walk(t) if isinstance(x, (ast.Attribute, ast.Name))]
            if isinstance(n, (ast.Global, ast.Nonlocal)):
                self.assertFalse([x for x in n.names if held(x)])
        for t in targets:
            if isinstance(t, ast.Attribute):
                self.assertFalse(held(t.attr), t.attr)
        for n in tree.body:
            if isinstance(n, (ast.Assign, ast.AnnAssign)):
                for t in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    self.assertFalse([x.id for x in ast.walk(t) if isinstance(x, ast.Name) and held(x.id)])
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                self.assertFalse(held(n.name), n.name)

    # 18
    def test_18_the_manifest_fills_the_outside_entrance_alone_naming_no_hosts_and_runs_no_worker(self):
        m = json.loads((PLUGIN / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["id"], "mcp")
        self.assertEqual(m["environment"], "uv")
        self.assertEqual(m["roles"], [{"role": "outside-entrance"}])
        self.assertNotIn("hosts", json.dumps(m))
        for k in ("steps", "reads", "writes", "kinds", "downloads", "installed", "uses", "systems"):
            self.assertNotIn(k, m)
        self.assertTrue(m["name"] and len(m["name"]) <= 60 and m["description"] and len(m["description"]) <= 300)
        self.assertEqual(sorted(p.name for p in PLUGIN.iterdir() if p.name != "__pycache__"), ["bridge.py", "manifest.json", "requirements.in", "requirements.lock"])
        self.assertFalse([l for l in (PLUGIN / "requirements.lock").read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")])
        # (the bridge says the plugin's version as its own)
        self.assertIn(f'VERSION = "{m["version"]}"', BRIDGE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
