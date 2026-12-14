"""最小 RFC 6455 WebSocket 服务端实现（仅用标准库）。

只覆盖调试 UI 连续语音会话需要的能力：接收客户端掩码的文本/二进制帧，
发送未掩码帧，处理分片、ping/pong 与 close。不实现扩展、压缩或客户端。
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from typing import Any, BinaryIO

_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_CONT, _TEXT, _BINARY, _CLOSE, _PING, _PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
# 上行是 20ms PCM 分片、下行是小 JSON 事件；2MB 足以覆盖异常，又不会
# 让恶意客户端用超大帧耗尽内存。
_MAX_MESSAGE_BYTES = 2 * 1024 * 1024


class WebSocketClosed(ConnectionError):
    """对端关闭、连接中断或协议错误。"""


def accept_key(key: str) -> str:
    """按 RFC 6455 计算 ``Sec-WebSocket-Accept``。"""

    digest = hashlib.sha1((key + _GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


def _frame(opcode: int, payload: bytes) -> bytes:
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65_536:
        header.append(126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", length))
    return bytes(header) + payload


class WebSocketConnection:
    """在完成握手的 socket 文件对象上收发完整消息。"""

    def __init__(self, rfile: BinaryIO, wfile: BinaryIO) -> None:
        self._rfile = rfile
        self._wfile = wfile
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    def send_text(self, text: str) -> None:
        self._send(_TEXT, text.encode("utf-8"))

    def send_json(self, payload: Any) -> None:
        self.send_text(json.dumps(payload, ensure_ascii=False))

    def send_binary(self, payload: bytes) -> None:
        self._send(_BINARY, payload)

    def close(self, code: int = 1000) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._write(_frame(_CLOSE, struct.pack("!H", code)))
        except OSError:
            pass

    def recv(self) -> tuple[str, bytes] | None:
        """返回下一条完整消息；对端关闭时返回 ``None``。

        文本与二进制消息都以 ``("text"|"binary", payload)`` 返回；ping
        自动回 pong，pong 忽略，close 回显后结束。
        """

        fragments = bytearray()
        fragment_opcode: int | None = None
        while True:
            first, second = self._read_exact(2)
            fin = bool(first & 0x80)
            opcode = first & 0x0F
            masked = bool(second & 0x80)
            length = second & 0x7F
            if length == 126:
                (length,) = struct.unpack("!H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack("!Q", self._read_exact(8))
            if length > _MAX_MESSAGE_BYTES:
                self.close(1009)
                raise WebSocketClosed("消息过大")
            if not masked:
                self.close(1002)
                raise WebSocketClosed("客户端帧必须掩码")
            mask = self._read_exact(4)
            payload = bytearray(self._read_exact(length))
            for index in range(length):
                payload[index] ^= mask[index % 4]

            if opcode == _CLOSE:
                self.close()
                return None
            if opcode == _PING:
                self._send(_PONG, bytes(payload))
                continue
            if opcode == _PONG:
                continue
            if opcode == _CONT:
                if fragment_opcode is None:
                    self.close(1002)
                    raise WebSocketClosed("意外的续帧")
                fragments.extend(payload)
                if len(fragments) > _MAX_MESSAGE_BYTES:
                    self.close(1009)
                    raise WebSocketClosed("消息过大")
                if fin:
                    kind = "text" if fragment_opcode == _TEXT else "binary"
                    return kind, bytes(fragments)
                continue
            if opcode not in (_TEXT, _BINARY):
                self.close(1002)
                raise WebSocketClosed(f"不支持的操作码 {opcode}")
            if fragment_opcode is not None:
                self.close(1002)
                raise WebSocketClosed("分片尚未结束又收到新消息")
            if fin:
                kind = "text" if opcode == _TEXT else "binary"
                return kind, bytes(payload)
            fragment_opcode = opcode
            fragments = bytearray(payload)

    def _read_exact(self, size: int) -> bytes:
        data = self._rfile.read(size)
        if data is None or len(data) != size:
            self._closed = True
            raise WebSocketClosed("连接已断开")
        return data

    def _send(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise WebSocketClosed("连接已关闭")
        try:
            self._write(_frame(opcode, payload))
        except OSError as exc:
            self._closed = True
            raise WebSocketClosed("发送失败") from exc

    def _write(self, data: bytes) -> None:
        self._wfile.write(data)
        self._wfile.flush()


__all__ = ["WebSocketClosed", "WebSocketConnection", "accept_key"]
