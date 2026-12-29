"""Just enough of a WebSocket client (RFC 6455) for Foyer to talk to a program on this computer: text frames out (masked,
as a client must), text, ping and close frames in. Standard library only, like the rest of Foyer's server."""
import base64
import hashlib
import json
import os
import socket
import struct
import threading

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_FRAME = 4_000_000


class WsError(OSError):
    pass


class Ws:
    def __init__(self, host, port, path="/", origin=None, timeout=5.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.lock = threading.Lock()
        self.closed = False
        key = base64.b64encode(os.urandom(16)).decode()
        head = [f"GET {path} HTTP/1.1", f"Host: {host}:{port}", "Upgrade: websocket", "Connection: Upgrade",
                f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if origin:
            head.append(f"Origin: {origin}")
        try:
            self.sock.sendall(("\r\n".join(head) + "\r\n\r\n").encode())
            buf = b""
            while b"\r\n\r\n" not in buf:
                got = self.sock.recv(4096)
                if not got:
                    raise WsError("the connection closed during the handshake")
                buf += got
                if len(buf) > 65536:
                    raise WsError("the handshake's answer is too long")
            lines, self.rest = buf.split(b"\r\n\r\n", 1)
            lines = lines.decode("latin-1").split("\r\n")
            if " 101 " not in lines[0] + " ":
                raise WsError(f"refused: {lines[0].strip()[:120]}")
            hdr = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
            want = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            if hdr.get("sec-websocket-accept") != want:
                raise WsError("the handshake's answer doesn't match")
        except (OSError, ValueError):
            self.sock.close()
            raise

    def _send(self, op, data):
        head = bytes([0x80 | op])
        n = len(data)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        with self.lock:
            if self.closed:
                raise WsError("closed")
            self.sock.sendall(head + mask + body)

    def send(self, obj):
        """Send one JSON object as a text frame."""
        self._send(0x1, json.dumps(obj, separators=(",", ":")).encode())

    def _read(self, n):
        out = b""
        if self.rest:
            out, self.rest = self.rest[:n], self.rest[n:]
        while len(out) < n:
            got = self.sock.recv(n - len(out))
            if not got:
                raise WsError("the connection closed")
            out += got
        return out

    def recv(self):
        """The next text message (str), answering pings on the way; raises WsError when the other side closes."""
        while True:
            b0, b1 = self._read(2)
            op, n = b0 & 0x0F, b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            if n > MAX_FRAME:
                raise WsError("a frame too large")
            mask = self._read(4) if b1 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x9:
                self._send(0xA, data)
            elif op == 0x8:
                raise WsError("closed by the other side")
            elif op in (0x1, 0x0):
                return data.decode("utf-8", "replace")

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.sock.sendall(bytes([0x88, 0x80]) + os.urandom(4))
            except OSError:
                pass
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
