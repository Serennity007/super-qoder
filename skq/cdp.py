"""极简 WebSocket + CDP 客户端（只用标准库）。

Qoder 是 Electron 应用，带 --remote-debugging-port 启动后就能用 CDP 连进去
执行 JS。标准库没有 WebSocket，这里按 RFC 6455 实现客户端需要的最小子集：
握手、掩码文本帧、分片、ping/pong、close。
"""

from __future__ import annotations

import base64
import json
import os
import socket
import struct
import threading
import urllib.request


class CdpError(Exception):
    pass


class WebSocket:
    def __init__(self, url: str, timeout: float = 20.0):
        if not url.startswith("ws://"):
            raise CdpError("只支持 ws:// 地址：%s" % url)
        rest = url[5:]
        host_port, _, path = rest.partition("/")
        host, _, port = host_port.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET /%s HTTP/1.1\r\n"
            "Host: %s\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ) % (path, host_port, key)
        self.sock.sendall(request.encode())
        header = b""
        while b"\r\n\r\n" not in header:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise CdpError("WebSocket 握手连接被关闭")
            header += chunk
        head, _, self._buf = header.partition(b"\r\n\r\n")
        if b"101" not in head.split(b"\r\n")[0]:
            raise CdpError("WebSocket 握手失败：%s" % head.split(b"\r\n")[0][:120])

    # ------------------------------------------------------------ 发送

    def _send_frame(self, opcode: int, payload: bytes):
        header = bytearray([0x80 | opcode])
        length = len(payload)
        mask_bit = 0x80
        if length < 126:
            header.append(mask_bit | length)
        elif length < 65536:
            header.append(mask_bit | 126)
            header += struct.pack(">H", length)
        else:
            header.append(mask_bit | 127)
            header += struct.pack(">Q", length)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def send(self, text: str):
        self._send_frame(0x1, text.encode("utf-8"))

    def close(self):
        try:
            self._send_frame(0x8, b"")
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass

    # ------------------------------------------------------------ 接收

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise CdpError("WebSocket 连接已关闭")
            self._buf += chunk
        data, self._buf = self._buf[:n], self._buf[n:]
        return data

    def recv(self) -> str:
        """返回一条完整文本消息（自动处理分片与心跳）。"""
        chunks = []
        while True:
            first, second = self._read_exact(2)
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else b""
            payload = self._read_exact(length) if length else b""
            if masked:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:
                raise CdpError("WebSocket 被对端关闭")
            if opcode == 0x9:
                self._send_frame(0xA, payload)
                continue
            if opcode == 0xA:
                continue
            if opcode == 0x1:
                chunks = [payload]
            elif opcode == 0x0:
                chunks.append(payload)
            if fin and chunks:
                return b"".join(chunks).decode("utf-8", "replace")


class CDP:
    """一个页面/浏览器目标的 CDP 会话。"""

    def __init__(self, ws_url: str, timeout: float = 25.0):
        self.ws = WebSocket(ws_url, timeout=timeout)
        self._id = 0
        self._lock = threading.Lock()
        self.events: list = []

    def call(self, method: str, params: dict | None = None, timeout: float = 25.0) -> dict:
        with self._lock:
            self._id += 1
            msg_id = self._id
            self.ws.send(json.dumps({"id": msg_id, "method": method, "params": params or {}}))
            self.ws.sock.settimeout(timeout)
            while True:
                raw = self.ws.recv()
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                if data.get("id") == msg_id:
                    if "error" in data:
                        raise CdpError("%s 失败：%s" % (method, data["error"].get("message", data["error"])))
                    return data.get("result", {})
                if "method" in data:
                    self.events.append(data)
                    if len(self.events) > 200:
                        self.events = self.events[-100:]

    def eval(self, expression: str, await_promise: bool = False, timeout: float = 25.0):
        result = self.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True,
            "awaitPromise": await_promise,
        }, timeout=timeout)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"]
            text = detail.get("text") or ""
            desc = (detail.get("exception") or {}).get("description") or ""
            raise CdpError("JS 异常：%s %s" % (text, desc[:200]))
        return result.get("result", {}).get("value")

    def close(self):
        self.ws.close()


def http_json(url: str, timeout: float = 3.0):
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def targets(port: int) -> list:
    return http_json("http://127.0.0.1:%d/json" % port) or []


def browser_version(port: int) -> dict:
    try:
        return http_json("http://127.0.0.1:%d/json/version" % port)
    except Exception:  # noqa: BLE001
        return {}
