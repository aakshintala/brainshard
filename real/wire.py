"""Throwaway: HTTPS and WebSocket to one service, with the standard library alone.

Nothing here knows what a message means. The key is read here, goes into the Authorization header, and nowhere else."""
import asyncio
import base64
import hashlib
import ipaddress
import os
import re
import ssl
import stat
import urllib.parse

REAL = "https://api.openai.com/v1"
MOST = 1 << 26
LOOKS_LIKE_KEY = re.compile(r"\b(?:sk|sess|ek|rk)-[\w*.\-]{4,}|[\w\-]*\*{3,}[\w*\-]*")


class Key:
    def __init__(self, text):
        if not re.fullmatch(r"[\x21-\x7e]{8,512}", text):
            raise SystemExit("the key file must hold one key and nothing else")
        self._text = text

    @classmethod
    def read(cls, path):
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError as e:
            raise SystemExit(f"the key file cannot be opened: {e.strerror}") from None
        with os.fdopen(fd) as f:
            if stat.S_IMODE(os.fstat(f.fileno()).st_mode) & 0o077:
                raise SystemExit("others can read the key file. Run chmod 600 on it first")
            return cls(f.read().strip())

    def __repr__(self):
        return "Key(hidden)"

    def header(self):
        return f"Authorization: Bearer {self._text}\r\n"

    def scrub(self, text):
        """An error can quote a part of the key. No such part goes further than this."""
        return LOOKS_LIKE_KEY.sub("[key]", text.replace(self._text, "[key]"))


class Address:
    """The real service, or a stand-in on this machine. There is no third choice."""

    def __init__(self, base=None, ca=None):
        u = urllib.parse.urlsplit(base or REAL)
        self.host, self.tls, self.path = u.hostname, u.scheme == "https", u.path.rstrip("/")
        if (base or REAL) != REAL:
            try:
                here = ipaddress.ip_address(self.host or "").is_loopback
            except ValueError:
                here = False
            if not here or u.scheme not in ("http", "https") or u.username or u.query or u.fragment:
                raise SystemExit("another address than the real one has to be http or https at a loopback number, such as http://127.0.0.1:8080/v1")
        elif ca:
            raise SystemExit("a certificate of our own is only for a stand-in")
        self.port = u.port or (443 if self.tls else 80)
        self.context = None
        if self.tls:
            self.context = ssl.create_default_context()  # Checks the certificate and the name on it.
            self.context.minimum_version = ssl.TLSVersion.TLSv1_2
            if ca:
                self.context.load_verify_locations(ca)

    async def connect(self, timeout=15):
        try:
            async with asyncio.timeout(timeout):
                return await asyncio.open_connection(self.host, self.port, ssl=self.context, limit=1 << 20)
        except ssl.SSLCertVerificationError as e:
            raise NotSent(f"its certificate is no good: {e.verify_message}") from None
        except (OSError, TimeoutError) as e:
            raise NotSent(f"no connection: {type(e).__name__}") from None

    def head(self, verb, path, key, *more):
        name = f"[{self.host}]" if ":" in self.host else self.host
        port = "" if self.port == (443 if self.tls else 80) else f":{self.port}"
        return (f"{verb} {self.path}{path} HTTP/1.1\r\nHost: {name}{port}\r\n" + key.header() + "User-Agent: brainshard-experiment\r\n" + "".join(x + "\r\n" for x in more) + "\r\n").encode()


class NotSent(Exception):
    """Nothing that asks for anything left this machine."""


class Lost(Exception):
    """It was sent, or a part of it was, and no whole answer came."""


class Denied(Exception):
    """The service answered a request for a WebSocket with something else."""

    def __init__(self, status, headers, text):
        super().__init__(f"status {status}")
        self.status, self.headers, self.text = status, headers, text


async def read_head(reader):
    line = (await reader.readuntil(b"\r\n")).decode("latin-1").split(" ", 2)
    if len(line) < 2 or not line[0].startswith("HTTP/1.") or not re.fullmatch(r"\d{3}\s*", line[1]):
        raise ValueError("not HTTP")
    headers = {}
    for _ in range(200):
        h = (await reader.readuntil(b"\r\n"))[:-2].decode("latin-1")
        if not h:
            return int(line[1]), headers
        k, _, v = h.partition(":")
        headers[k.strip().lower()] = v.strip()
    raise ValueError("too many headers")


async def read_body(reader, headers):
    if "chunked" in headers.get("transfer-encoding", "").lower():
        out = bytearray()
        while True:
            n = int((await reader.readuntil(b"\r\n")).split(b";")[0], 16)
            if len(out) + n > MOST:
                raise ValueError("too long")
            if n == 0:
                while (await reader.readuntil(b"\r\n")) != b"\r\n":
                    pass
                return bytes(out)
            out += await reader.readexactly(n)
            if await reader.readexactly(2) != b"\r\n":
                raise ValueError("a bad chunk")
    if "content-length" in headers:
        n = int(headers["content-length"])
        if not 0 <= n <= MOST:
            raise ValueError("too long")
        return await reader.readexactly(n)
    out = bytearray()
    while p := await reader.read(65536):
        out += p
        if len(out) > MOST:
            raise ValueError("too long")
    return bytes(out)


async def post(address, key, path, body, timeout=150):
    """One request, sent at most once. Status, headers and text."""
    reader, writer = await address.connect()
    try:
        async with asyncio.timeout(timeout):
            writer.write(address.head("POST", path, key, "Content-Type: application/json", "Accept: application/json", f"Content-Length: {len(body)}", "Connection: close") + body)
            await writer.drain()
            status, headers = await read_head(reader)
            while 100 <= status < 200:
                status, headers = await read_head(reader)
            return status, headers, key.scrub((await read_body(reader, headers)).decode(errors="replace")) if status >= 400 else (await read_body(reader, headers)).decode(errors="replace")
    except (OSError, EOFError, ValueError, TimeoutError, asyncio.LimitOverrunError) as e:
        raise Lost(type(e).__name__) from None
    finally:
        writer.transport.abort()


def xor(data, mask):
    n = len(data)
    return (int.from_bytes(data, "big") ^ int.from_bytes((mask * (n // 4 + 1))[:n], "big")).to_bytes(n, "big") if n else b""


def frame(kind, data, mask=None):
    """One whole frame, as a client sends it: always masked."""
    n, mask = len(data), mask or os.urandom(4)
    size = bytes([0x80 | n]) if n < 126 else b"\xfe" + n.to_bytes(2, "big") if n < 65536 else b"\xff" + n.to_bytes(8, "big")
    return bytes([0x80 | kind]) + size + mask + xor(data, mask)


TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10


class WebSocket:
    def __init__(self, reader, writer):
        self.reader, self.writer, self.code, self.why, self.closing, self.pongs = reader, writer, None, "", False, 0
        self.heard_at = asyncio.get_running_loop().time()

    @classmethod
    async def open(cls, address, key, path, timeout=15):
        reader, writer = await address.connect(timeout)
        nonce = base64.b64encode(os.urandom(16)).decode()
        try:
            async with asyncio.timeout(timeout):
                writer.write(address.head("GET", path, key, "Upgrade: websocket", "Connection: Upgrade", f"Sec-WebSocket-Key: {nonce}", "Sec-WebSocket-Version: 13"))
                status, headers = await read_head(reader)
                if status != 101:
                    raise Denied(status, headers, key.scrub((await read_body(reader, headers)).decode(errors="replace")))
        except (OSError, EOFError, ValueError, TimeoutError, asyncio.LimitOverrunError) as e:
            writer.transport.abort()
            raise NotSent(f"no WebSocket: {type(e).__name__}") from None
        except Denied:
            writer.transport.abort()
            raise
        want = base64.b64encode(hashlib.sha1((nonce + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if headers.get("upgrade", "").lower() != "websocket" or headers.get("sec-websocket-accept") != want or "sec-websocket-extensions" in headers:
            writer.transport.abort()
            raise NotSent("no WebSocket: it answered with something else")
        return cls(reader, writer)

    def put(self, kind, data):
        if not self.writer.is_closing():
            self.writer.write(frame(kind, data))

    def send(self, text):
        if not self.closing:
            self.put(TEXT, text.encode())

    def ping(self):
        self.put(PING, b"still there?")

    async def one(self):
        a, b = await self.reader.readexactly(2)
        last, kind, n = a & 0x80, a & 15, b & 0x7F
        if a & 0x70 or b & 0x80:
            raise Broken(1002, "a frame that no server may send")
        if kind >= 8 and (n > 125 or not last):
            raise Broken(1002, "a control frame that is too long or in pieces")
        if n == 126:
            n = int.from_bytes(await self.reader.readexactly(2), "big")
        elif n == 127:
            n = int.from_bytes(await self.reader.readexactly(8), "big")
        if n > MOST:
            raise Broken(1009, "too long")
        self.heard_at = asyncio.get_running_loop().time()
        return last, kind, await self.reader.readexactly(n)

    async def messages(self):
        """Every whole text, until the connection ends. Then `code` is the service's reason, or None if it gave none."""
        parts, size = None, 0
        try:
            while True:
                last, kind, data = await self.one()
                if kind == PING:
                    self.put(PONG, data)
                elif kind == PONG:
                    self.pongs += 1
                elif kind == CLOSE:
                    if len(data) >= 2:
                        self.code, self.why = int.from_bytes(data[:2], "big"), data[2:].decode(errors="replace")
                    if not self.closing:
                        self.closing = True
                        self.put(CLOSE, data[:2])
                    return
                elif kind in (TEXT, BINARY, 0):
                    if (kind == 0) != (parts is not None):
                        raise Broken(1002, "a piece of nothing")
                    if kind == BINARY:
                        raise Broken(1003, "not text")
                    parts = (parts or []) + [data]
                    size += len(data)
                    if size > MOST:
                        raise Broken(1009, "too long")
                    if last:
                        whole, parts, size = b"".join(parts), None, 0
                        try:
                            yield whole.decode()
                        except UnicodeDecodeError:
                            raise Broken(1007, "not UTF-8") from None
                else:
                    raise Broken(1002, "a frame of no known kind")
        except Broken as e:
            self.code, self.why = e.code, e.why
            self.put(CLOSE, e.code.to_bytes(2, "big"))
        except (OSError, EOFError):
            pass
        finally:
            self.ended = True
            self.writer.close()

    ended = False

    async def close(self, code=1000, wait=3):
        """Say goodbye and wait a little for the answer. Somebody else has to be reading `messages`."""
        if not self.closing:
            self.closing = True
            self.put(CLOSE, code.to_bytes(2, "big"))
        for _ in range(wait * 50):
            if self.ended:
                return
            await asyncio.sleep(0.02)
        self.cut()

    def cut(self):
        """As when a cable is pulled: no goodbye."""
        self.closing = True
        self.writer.transport.abort()


class Broken(Exception):
    def __init__(self, code, why):
        self.code, self.why = code, why
