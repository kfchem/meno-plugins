"""Meno's bridge for a session outside Meno (docs/mcp.md): the program a client on this computer starts as its
registered command, `"<python>" -I "<bridge.py>" "<root>"`, `<root>` Meno's place: the folder of its local socket on
macOS and Linux, the name of its named pipe on Windows.

To the client it speaks the Model Context Protocol (2025-11-25: the stdio transport, and tools) over its standard input
and output. To Meno it speaks Meno's own lines (Meno's docs/CONVERSATIONS.md, *The outside entrance, as built*) over
the local socket Meno's backend made in `<root>` - on Windows, over the named pipe `<root>`. It holds no rights and
decides nothing: Meno's backend says which conversation a call is for, from the key the call carries. A key given in a
call's arguments is moved into that call's line, and a code into its `join`; neither is kept past it, in memory or on
disk.

One bridge is one connection to Meno, made at the first `join` and used by every later one: so several chats of the
client may each be joined to a conversation of their own over it, told apart by their keys. Nothing that would close
that connection - and with it every chat's join - is ever sent: a call too large for Meno, or one its reader could not
read, is refused here, nothing sent. Meno's socket, or pipe, is read all the time, on a thread of its own, whatever the
client is doing; the client is written to from a queue, by another.

Before it sends a line it checks the place is as Meno makes it, and says what it checked by what it refuses: the
folder and its socket each the person's alone, neither a link (`to_socket`); on Windows, a pipe on this computer whose
owner is the person and whose access list gives access to them alone (`to_pipe`). What it cannot check there, it does
not claim: that the program holding the pipe is Meno (another program of the person's could make such a pipe; Meno
makes it first, and Meno's backend reads who each program is), and that remote programs are refused (Meno's backend
asks the system for that as it makes the pipe; the pipe's name opens it on this computer alone besides).

Meno copies this file alone, with the tools it offers written beside it (`tools.json`), and starts it from there: it
imports the standard library alone, and nothing that lies beside it. It reads `tools.json` and opens no other file,
writes none, starts no other program, and makes no socket but the local one; on Windows it opens no pipe but Meno's,
and calls the system's functions named in `foreign` alone."""

import collections
import io
import json
import os
import re
import signal
import socket
import stat
import sys
import threading

#: The protocol's versions this bridge speaks - what it uses of each is the same - the newest last. An `initialize`
#: asking one of them is answered with it, any other with the newest.
VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
#: This bridge's own version: its plugin's (manifest.json).
VERSION = "0.1.0"
#: The longest line Meno reads, in bytes, its end not counted: a longer one closes the connection.
LONGEST = 1 << 20
#: The most arrays and objects one line may nest, as Meno's reader of JSON takes them: one more closes the connection.
DEEPEST = 127
#: How much of a label it says of itself (`client`, `folder`) Meno keeps, in characters.
LABEL = 200
#: Whether Meno's place is a named pipe - on Windows - rather than a local socket.
WINDOWS = sys.platform == "win32"
#: Meno's pipe's name as the bridge is given it - each `\` perhaps doubled, as a shell's quoting leaves it, or a `/` in
#: its place - read as `\\.\pipe\<name>`: a pipe on this computer, nothing else.
PIPE_NAME = re.compile(r"[\\/]{2,}\.[\\/]+pipe[\\/]+([^\\/]+)", re.IGNORECASE)

# (JSON-RPC's errors)
PARSE = -32700
INVALID = -32600
NO_METHOD = -32601
BAD_PARAMS = -32602

#: Meno's own words (its backend's), said the same where the bridge answers by itself.
NOT_JOINED = 'This session is not joined to a conversation in Meno. Ask the person to press "Join a session" on one and give you its code, then call join.'
#: The bridge's own words.
NOT_WAITING = 'Meno is not waiting for a session. In Meno, press "Join a session" on a conversation and give me the new code.'
NOT_PRIVATE = "Meno's place on this computer is not private: {}. Nothing was sent."
WENT_AWAY = "Meno went away. Join again with a new code."
TOO_LARGE = "That call is too large for Meno: nothing was sent."
NOT_AN_OBJECT = "That call's arguments are not an object: nothing was sent."
TOO_DEEP = "That call's arguments are nested too deeply for Meno: nothing was sent."
UNREADABLE = "That call's arguments hold a number or text Meno cannot read: nothing was sent."


def label(text):
    """A label as Meno keeps it: text, its first 200 characters - any that UTF-8 cannot carry put as '?' - or none."""
    if not isinstance(text, str):
        return ""
    return text[:LABEL].encode("utf-8", "replace").decode("utf-8")


def here():
    """The folder the bridge was started in, as a label."""
    try:
        return label(os.getcwd())
    except OSError:
        return ""


def unreadable(value):
    """Why Meno's reader could not read a line holding `value`: arrays and objects nested deeper than it goes, or a whole
    number larger than it holds. None where it could."""
    stack = [(value, 1)]
    while stack:
        v, depth = stack.pop()
        if isinstance(v, (dict, list)):
            if depth > DEEPEST:
                return TOO_DEEP
            stack.extend((x, depth + 1) for x in (v.values() if isinstance(v, dict) else v))
        elif isinstance(v, int) and not isinstance(v, bool):
            try:
                float(v)
            except OverflowError:
                return UNREADABLE
    return None


def line_of(line):
    """A line for Meno, as the bytes sent - or, where it would close the connection, the words why it is not sent."""
    try:
        data = json.dumps(line, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except RecursionError:
        return None, TOO_DEEP
    except ValueError:
        # (a number that is no number - NaN, an infinity - or text that is no Unicode: a lone surrogate)
        return None, UNREADABLE
    if len(data) > LONGEST:
        return None, TOO_LARGE
    why = unreadable(line)
    return (None, why) if why else (data + b"\n", None)


def refuse_constant(name):
    """NaN and the infinities: not JSON."""
    raise ValueError(f"{name} is not JSON")


def result_of(told):
    """A tool's result from Meno's answer: its words, unchanged, as text; its picture, where it gives one, as an image; an
    error where it is not `ok`. Nothing else of it: the words say it already."""
    text = told.get("text")
    content = [{"type": "text", "text": text if isinstance(text, str) else ""}]
    picture = told.get("picture")
    if isinstance(picture, dict) and isinstance(picture.get("mime"), str) and isinstance(picture.get("base64"), str):
        content.append({"type": "image", "data": picture["base64"], "mimeType": picture["mime"]})
    return {"content": content, "isError": told.get("ok") is not True}


def said(text):
    """A tool's result in the bridge's own words: an error."""
    return {"content": [{"type": "text", "text": text}], "isError": True}


class Client:
    """The client's side: each message to it written in turn, whole, by one thread of its own, from a queue no one else
    waits on - so that what reads Meno's socket never waits on the client."""

    def __init__(self, gone):
        self.queue = collections.deque()
        self.ready = threading.Condition()
        self.gone = gone
        threading.Thread(target=self.write, daemon=True).start()

    def put(self, message):
        try:
            data = json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except UnicodeEncodeError:
            data = json.dumps(message, separators=(",", ":")).encode("ascii")
        with self.ready:
            self.queue.append(data + b"\n")
            self.ready.notify()

    def write(self):
        while True:
            with self.ready:
                while not self.queue:
                    self.ready.wait()
                data = self.queue.popleft()
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(1, view):]
            except OSError:
                # (the client no longer reads: it is gone)
                self.gone()
                return


class Connection:
    """One connection to Meno: its socket, and the calls sent on it whose answers have not come, each its request's id by
    the line's `n`."""

    def __init__(self, sock):
        self.sock = sock
        self.waiting = {}
        self.over = False


class Bridge:
    def __init__(self, root, offered):
        self.root = root
        self.greeting = offered["greeting"]
        self.tools = offered["tools"]
        self.names = {t["name"] for t in self.tools}
        self.client = ""
        self.lock = threading.Lock()
        self.link = None
        self.n = 0
        self.out = Client(self.end)

    # (the client's side)

    def heard(self, raw):
        """A line from the client: a request answered, a notification heard and let be, anything else said to be wrong."""
        if not raw.strip():
            return
        try:
            message = json.loads(raw.decode("utf-8"), parse_constant=refuse_constant)
        except (ValueError, RecursionError):
            return self.error(None, PARSE, "Parse error")
        if not isinstance(message, dict):
            return self.error(None, INVALID, "Invalid Request")
        method = message.get("method")
        if "id" not in message:
            # (a notification - or a response, though the bridge asks the client nothing: no answer)
            return
        rid = message["id"]
        if not isinstance(method, str):
            if "result" in message or "error" in message:
                return
            return self.error(rid if isinstance(rid, (str, int)) else None, INVALID, "Invalid Request")
        if isinstance(rid, bool) or not isinstance(rid, (str, int)):
            return self.error(None, INVALID, "Invalid Request")
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        if method == "initialize":
            self.initialize(rid, params)
        elif method == "ping":
            self.reply(rid, {})
        elif method == "tools/list":
            self.reply(rid, {"tools": self.tools})
        elif method == "tools/call":
            self.call(rid, params)
        else:
            self.error(rid, NO_METHOD, f"Method not found: {method}")

    def reply(self, rid, result):
        self.out.put({"jsonrpc": "2.0", "id": rid, "result": result})

    def error(self, rid, number, message):
        self.out.put({"jsonrpc": "2.0", "id": rid, "error": {"code": number, "message": message}})

    def initialize(self, rid, params):
        asked = params.get("protocolVersion")
        who = params.get("clientInfo")
        if isinstance(who, dict):
            title, name = who.get("title"), who.get("name")
            self.client = label(title if isinstance(title, str) and title.strip() else name)
        self.reply(rid, {
            "protocolVersion": asked if asked in VERSIONS else VERSIONS[-1],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "meno", "version": VERSION},
            "instructions": self.greeting,
        })

    def call(self, rid, params):
        """A tool's call: `join` to Meno, opening the connection where none is; every other to Meno over the connection
        open, its key moved from its arguments into its line - or, with none open, answered here."""
        name = params.get("name")
        if not isinstance(name, str):
            return self.error(rid, BAD_PARAMS, "Invalid params: a tool is called by its name")
        if name not in self.names:
            return self.error(rid, BAD_PARAMS, f"Unknown tool: {name}")
        args = params.get("arguments")
        args = {} if args is None else args
        if not isinstance(args, dict):
            return self.reply(rid, said(NOT_AN_OBJECT))
        if name == "join":
            return self.join(rid, args)
        link = self.link
        if link is None:
            return self.reply(rid, said(NOT_JOINED))
        rest = dict(args)
        n = self.next()
        line = {"op": name if name in ("joined", "leave") else "call", "n": n}
        if "key" in rest:
            line["key"] = rest.pop("key")
        if line["op"] == "call":
            line["tool"] = name
            line["args"] = rest
        self.send(rid, n, line, link)

    def join(self, rid, args):
        n = self.next()
        line = {"op": "join", "n": n}
        if "code" in args:
            line["code"] = args["code"]
        _, why = line_of(line)
        if why:
            return self.reply(rid, said(why))
        link = self.link
        if link is None:
            link, why = self.connect()
            if why:
                return self.reply(rid, said(why))
        self.send(rid, n, line, link)

    def next(self):
        """The next line's `n`: counted up from 1, for the life of the process."""
        self.n += 1
        return self.n

    # (Meno's side)

    def connect(self):
        """A connection to Meno where its place is as Meno makes it (`to_socket`, `to_pipe`), with `hello` sent on it; or
        the words why not, nothing sent."""
        sock, why = (to_pipe if WINDOWS else to_socket)(self.root)
        if why:
            return None, why
        link = Connection(sock)
        with self.lock:
            self.link = link
        threading.Thread(target=self.read, args=(link,), daemon=True).start()
        data, _ = line_of({"op": "hello", "v": 1, "client": self.client, "folder": here()})
        try:
            sock.sendall(data)
        except OSError:
            self.lost(link)
            return None, NOT_WAITING
        return link, None

    def send(self, rid, n, line, link):
        """`line` sent on `link`, its answer to go to the client's request `rid`; refused here where it would close the
        connection; said gone where Meno is."""
        data, why = line_of(line)
        if why:
            return self.reply(rid, said(why))
        with self.lock:
            gone = link.over
            if not gone:
                link.waiting[n] = rid
        if gone:
            return self.reply(rid, said(WENT_AWAY))
        try:
            link.sock.sendall(data)
        except OSError:
            self.lost(link)

    def read(self, link):
        """Meno's answers on `link`, read as they come, all the time - each given to the request that waits for it, by its
        `n` - till the connection closes."""
        try:
            with link.sock.makefile("rb") as lines:
                for raw in lines:
                    self.answered(link, raw)
        except (OSError, ValueError):
            pass
        self.lost(link)

    def answered(self, link, raw):
        try:
            told = json.loads(raw)
        except ValueError:
            return
        if not isinstance(told, dict) or told.get("op") != "answer" or type(told.get("n")) is not int:
            return
        with self.lock:
            rid = link.waiting.pop(told["n"], None)
        if rid is not None:
            self.reply(rid, result_of(told))

    def lost(self, link):
        """Meno gone from `link` - quit, or the connection closed on its side: each call still waiting there answered so,
        and the bridge not connected, till the client's next `join`. It never joins again by itself."""
        with self.lock:
            if self.link is link:
                self.link = None
            link.over = True
            waiting, link.waiting = link.waiting, {}
        for rid in waiting.values():
            self.reply(rid, said(WENT_AWAY))
        try:
            link.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        link.sock.close()

    def end(self, *_):
        """The client gone - its input closed, or told to stop: the connection closed, so that Meno ends every join on
        it, and the bridge with it, at once. (No lock is taken: this may run in the middle of anything.)"""
        link = self.link
        if link is not None:
            try:
                link.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        os._exit(0)


def to_socket(root):
    """Meno's local socket in folder `root`, connected, where the place is as Meno makes it - the folder and its socket
    each the person's alone, neither a link, read without following one; or the words why not."""
    path = os.path.join(root, "socket")
    for at, kind in ((root, stat.S_ISDIR), (path, stat.S_ISSOCK)):
        try:
            st = os.lstat(at)
        except (FileNotFoundError, NotADirectoryError):
            return None, NOT_WAITING
        except OSError:
            return None, NOT_PRIVATE.format(at)
        if not kind(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o077:
            return None, NOT_PRIVATE.format(at)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(path)
    except OSError:
        sock.close()
        return None, NOT_WAITING
    return sock, None


# (Windows: the system's numbers the bridge uses)
GENERIC_READ, GENERIC_WRITE, OPEN_EXISTING = 0x80000000, 0x40000000, 3
FILE_FLAG_OVERLAPPED, SECURITY_SQOS_PRESENT, SECURITY_IDENTIFICATION = 0x40000000, 0x100000, 0x10000
ERROR_ACCESS_DENIED, ERROR_BROKEN_PIPE, ERROR_PIPE_BUSY, ERROR_PIPE_NOT_CONNECTED, ERROR_IO_PENDING = 5, 109, 231, 233, 997
TOKEN_QUERY, TOKEN_USER_CLASS, ACL_SIZE_CLASS = 0x8, 1, 2
SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION, DACL_SECURITY_INFORMATION = 6, 0x1, 0x4
ACCESS_ALLOWED_ACE_TYPE, ACCESS_DENIED_ACE_TYPE = 0, 1

if WINDOWS:
    import ctypes
    from ctypes import wintypes

    class Overlapped(ctypes.Structure):
        """An operation under way on a handle opened for them one at a time (overlapped): its event, set as it ends."""
        _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t), ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                    ("hEvent", wintypes.HANDLE)]

    def foreign(library, name, result, *args):
        """The system's function `name` in `library`, with the types of its result and its arguments: each function of the
        system's the bridge calls is named here, once."""
        f = getattr(ctypes.WinDLL(library, use_last_error=True), name)
        f.restype, f.argtypes = result, args
        return f

    class Win:
        """The system's functions the bridge calls on Windows: to open Meno's pipe, read who owns it and who may open it,
        and read and write it."""

        def __init__(self):
            H, D, B, P, S = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.c_void_p, wintypes.LPCWSTR
            O, N = ctypes.POINTER(Overlapped), ctypes.POINTER(wintypes.DWORD)
            self.CreateFileW = foreign("kernel32", "CreateFileW", H, S, D, D, P, D, D, H)
            self.WaitNamedPipeW = foreign("kernel32", "WaitNamedPipeW", B, S, D)
            self.ReadFile = foreign("kernel32", "ReadFile", B, H, P, D, N, O)
            self.WriteFile = foreign("kernel32", "WriteFile", B, H, P, D, N, O)
            self.GetOverlappedResult = foreign("kernel32", "GetOverlappedResult", B, H, O, N, B)
            self.CancelIoEx = foreign("kernel32", "CancelIoEx", B, H, O)
            self.CreateEventW = foreign("kernel32", "CreateEventW", H, P, B, B, S)
            self.CloseHandle = foreign("kernel32", "CloseHandle", B, H)
            self.GetCurrentProcess = foreign("kernel32", "GetCurrentProcess", H)
            self.LocalFree = foreign("kernel32", "LocalFree", P, P)
            self.OpenProcessToken = foreign("advapi32", "OpenProcessToken", B, H, D, ctypes.POINTER(H))
            self.GetTokenInformation = foreign("advapi32", "GetTokenInformation", B, H, ctypes.c_int, P, D, N)
            Q = ctypes.POINTER(P)
            self.GetSecurityInfo = foreign("advapi32", "GetSecurityInfo", D, H, ctypes.c_int, D, Q, Q, Q, Q, Q)
            self.EqualSid = foreign("advapi32", "EqualSid", B, P, P)
            self.GetAclInformation = foreign("advapi32", "GetAclInformation", B, P, P, D, ctypes.c_int)
            self.GetAce = foreign("advapi32", "GetAce", B, P, D, Q)

        def me(self):
            """The user this bridge runs as, as the system says: their identifier, and the room it lies in; or None."""
            token = wintypes.HANDLE()
            if not self.OpenProcessToken(self.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
                return None
            try:
                size = wintypes.DWORD()
                self.GetTokenInformation(token, TOKEN_USER_CLASS, None, 0, ctypes.byref(size))
                room = ctypes.create_string_buffer(size.value)
                if not size.value or not self.GetTokenInformation(token, TOKEN_USER_CLASS, room, size, ctypes.byref(size)):
                    return None
                # (the token's user first: a pointer to their identifier, within the same room)
                return ctypes.cast(room, ctypes.POINTER(ctypes.c_void_p))[0], room
            finally:
                self.CloseHandle(token)

        def private(self, handle):
            """Whether the pipe open at `handle` is the person's, as the system says of it: owned by the user this bridge
            runs as, and its access list - there is one - giving access to no one else (an entry refusing access may name
            anyone; any other kind of entry is not Meno's)."""
            me = self.me()
            if me is None:
                return False
            owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            if self.GetSecurityInfo(handle, SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION, ctypes.byref(owner), None,
                                    ctypes.byref(dacl), None, ctypes.byref(descriptor)) != 0:
                return False
            try:
                if not owner.value or not self.EqualSid(owner, me[0]) or not dacl.value:
                    return False
                # (how many entries the list holds, and how many bytes they fill, and how many are left)
                size = (wintypes.DWORD * 3)()
                if not self.GetAclInformation(dacl, size, ctypes.sizeof(size), ACL_SIZE_CLASS):
                    return False
                for i in range(size[0]):
                    entry = ctypes.c_void_p()
                    if not self.GetAce(dacl, i, ctypes.byref(entry)):
                        return False
                    # (an entry: its kind, a byte, then its flags, its size and its rights; the user after, at 8)
                    kind = ctypes.cast(entry, ctypes.POINTER(ctypes.c_ubyte))[0]
                    if kind == ACCESS_DENIED_ACE_TYPE:
                        continue
                    if kind != ACCESS_ALLOWED_ACE_TYPE or not self.EqualSid(entry.value + 8, me[0]):
                        return False
                return True
            finally:
                self.LocalFree(descriptor)


class Pipe:
    """Meno's named pipe, open (Windows): written and read as the bridge writes and reads a socket, each operation on its
    own - overlapped - so that it is read all the time while it is written. Shut, nothing more is begun on it, and what is
    under way ends."""

    def __init__(self, win, handle):
        self.win = win
        self.handle = handle
        self.lock = threading.RLock()
        self.shut = False
        self.closed = False

    def operate(self, operation, buffer, size):
        """`operation` - reading or writing - on `size` bytes of `buffer`, waited for: the bytes it moved."""
        win = self.win
        event = win.CreateEventW(None, True, False, None)
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            under_way = Overlapped(hEvent=event)
            with self.lock:
                if self.shut:
                    raise OSError("Meno's pipe is shut")
                if not operation(self.handle, buffer, size, None, ctypes.byref(under_way)):
                    error = ctypes.get_last_error()
                    if error != ERROR_IO_PENDING:
                        raise ctypes.WinError(error)
            moved = wintypes.DWORD()
            if not win.GetOverlappedResult(self.handle, ctypes.byref(under_way), ctypes.byref(moved), True):
                raise ctypes.WinError(ctypes.get_last_error())
            return moved.value
        finally:
            win.CloseHandle(event)

    def sendall(self, data):
        view = memoryview(data)
        while view:
            n = self.operate(self.win.WriteFile, ctypes.create_string_buffer(bytes(view), len(view)), len(view))
            if not n:
                raise OSError("nothing written to Meno's pipe")
            view = view[n:]

    def makefile(self, mode):
        return io.BufferedReader(PipeReader(self))

    def shutdown(self, how=None):
        """What is under way on it ended, and nothing more begun."""
        with self.lock:
            self.shut = True
            if not self.closed:
                self.win.CancelIoEx(self.handle, None)

    def close(self):
        with self.lock:
            self.shut = True
            if not self.closed:
                self.closed = True
                self.win.CloseHandle(self.handle)


class PipeReader(io.RawIOBase):
    """Meno's pipe, read: its end - Meno closing it - read as the end of a file."""

    def __init__(self, pipe):
        super().__init__()
        self.pipe = pipe

    def readable(self):
        return True

    def readinto(self, b):
        room = ctypes.create_string_buffer(len(b))
        try:
            n = self.pipe.operate(self.pipe.win.ReadFile, room, len(b))
        except OSError as e:
            if getattr(e, "winerror", None) in (ERROR_BROKEN_PIPE, ERROR_PIPE_NOT_CONNECTED):
                return 0
            raise
        b[:n] = room.raw[:n]
        return n


def to_pipe(root):
    """Meno's named pipe `root` opened (Windows), where it is as Meno makes it: a pipe on this computer, owned by the
    person, open to them alone (`Win.private`); or the words why not, nothing sent. Waited for a second where every
    instance of it is taken."""
    found = PIPE_NAME.fullmatch(root)
    if not found:
        return None, NOT_PRIVATE.format(root)
    name = "\\\\.\\pipe\\" + found.group(1)
    win = Win()
    while True:
        # (as the person's program, and Meno told it may know who that is - identify - and no more)
        handle = win.CreateFileW(name, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING,
                                 FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, None)
        if handle != ctypes.c_void_p(-1).value:
            break
        error = ctypes.get_last_error()
        if error == ERROR_ACCESS_DENIED:
            return None, NOT_PRIVATE.format(name)
        if error != ERROR_PIPE_BUSY or not win.WaitNamedPipeW(name, 1000):
            return None, NOT_WAITING
    pipe = Pipe(win, handle)
    if not win.private(handle):
        pipe.close()
        return None, NOT_PRIVATE.format(name)
    return pipe, None


def offered():
    """The tools Meno offers, as it wrote them beside this file (`tools.json`): `{greeting, tools}`, each tool `{name,
    description, inputSchema}`, each name once. None, said on standard error, where it is not so."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools.json")
    try:
        with open(path, encoding="utf-8") as f:
            told = json.load(f, parse_constant=refuse_constant)
    except (OSError, ValueError) as e:
        sys.stderr.write(f"Meno's bridge: the tools beside it cannot be read: {path}: {e}\n")
        return None
    tools = told.get("tools") if isinstance(told, dict) else None
    good = isinstance(told, dict) and isinstance(told.get("greeting"), str) and isinstance(tools, list) and all(
        isinstance(t, dict) and isinstance(t.get("name"), str) and isinstance(t.get("description"), str) and isinstance(t.get("inputSchema"), dict)
        for t in tools)
    if not good or len({t["name"] for t in tools}) != len(tools):
        sys.stderr.write(f"Meno's bridge: the tools beside it are not as Meno writes them: {path}\n")
        return None
    return told


def main():
    if len(sys.argv) != 2:
        sys.stderr.write("Meno's bridge: started with Meno's place alone - its folder, or on Windows its pipe's name: bridge.py <root>\n")
        return 2
    tools = offered()
    if tools is None:
        return 1
    bridge = Bridge(sys.argv[1], tools)
    signal.signal(signal.SIGINT, bridge.end)
    signal.signal(signal.SIGTERM, bridge.end)
    stdin = sys.stdin.buffer
    while True:
        raw = stdin.readline()
        if not raw:
            break
        bridge.heard(raw)
    bridge.end()


if __name__ == "__main__":
    sys.exit(main())
