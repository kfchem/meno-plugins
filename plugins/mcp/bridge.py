"""Meno's bridge for a session outside Meno (docs/mcp.md): the program a client on this computer starts as its
registered command, `"<python>" -I "<bridge.py>" "<root>"`, `<root>` the folder of Meno's place.

To the client it speaks the Model Context Protocol (2025-11-25: the stdio transport, and tools) over its standard input
and output. To Meno it speaks Meno's own lines (Meno's docs/CONVERSATIONS.md, *The outside entrance, as built*) over
the local socket Meno's backend made in `<root>`. It holds no rights and decides nothing: Meno's backend says which
conversation a call is for, from the key the call carries. A key given in a call's arguments is moved into that call's
line, and a code into its `join`; neither is kept past it, in memory or on disk.

One bridge is one connection to Meno, made at the first `join` and used by every later one: so several chats of the
client may each be joined to a conversation of their own over it, told apart by their keys. Nothing that would close
that connection - and with it every chat's join - is ever sent: a call too large for Meno, or one its reader could not
read, is refused here, nothing sent. Meno's socket is read all the time, on a thread of its own, whatever the client
is doing; the client is written to from a queue, by another.

Meno copies this file alone, with the tools it offers written beside it (`tools.json`), and starts it from there: it
imports the standard library alone, and nothing that lies beside it. It reads `tools.json` and opens no other file,
writes none, starts no other program, and makes no socket but the local one."""

import collections
import json
import os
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
#: Whether the system has local sockets: not on Windows yet.
LOCAL = hasattr(socket, "AF_UNIX") and sys.platform != "win32"

# (JSON-RPC's errors)
PARSE = -32700
INVALID = -32600
NO_METHOD = -32601
BAD_PARAMS = -32602

#: Meno's own words (its backend's), said the same where the bridge answers by itself.
NOT_JOINED = 'This session is not joined to a conversation in Meno. Ask the person to press "Join a session" on one and give you its code, then call join.'
NOT_YET = "A program outside Meno cannot connect on Windows yet"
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
        if not LOCAL:
            return self.reply(rid, said(NOT_YET))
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
        """A connection to Meno where its place is as Meno makes it - the folder and its socket each the person's alone,
        neither a link, read without following one - with `hello` sent on it; or the words why not, nothing sent."""
        path = os.path.join(self.root, "socket")
        for at, kind in ((self.root, stat.S_ISDIR), (path, stat.S_ISSOCK)):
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
        sys.stderr.write("Meno's bridge: started with the folder of Meno's place alone: bridge.py <root>\n")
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
