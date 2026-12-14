from __future__ import annotations

import base64
import io
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path

try:
    import numpy  # noqa: F401

    from mechdiagbot.voice.config import (
        AudioSettings,
        SessionSettings,
        VadSettings,
        VoiceConfig,
    )
    from mechdiagbot.voice.stream import VoiceStreamSession
    from mechdiagbot.voice.ws import WebSocketClosed, WebSocketConnection, accept_key

    VOICE_READY = True
except ImportError:  # numpy 是可选语音依赖；缺失时跳过语音测试。
    VOICE_READY = False


def client_frame(
    opcode: int,
    payload: bytes = b"",
    *,
    fin: bool = True,
    masked: bool = True,
    mask: bytes = b"\x01\x02\x03\x04",
) -> bytes:
    """构造浏览器风格的客户端帧（默认带掩码）。"""

    first = (0x80 if fin else 0) | opcode
    length = len(payload)
    header = bytearray([first])
    mask_bit = 0x80 if masked else 0
    if length < 126:
        header.append(mask_bit | length)
    elif length < 65_536:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))
    if masked:
        header.extend(mask)
        payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
    return bytes(header) + payload


def server_frame(data: bytes) -> tuple[int, bytes, bool]:
    first, second = data[0], data[1]
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    offset = 2
    if length == 126:
        length = struct.unpack("!H", data[offset : offset + 2])[0]
        offset += 2
    elif length == 127:
        length = struct.unpack("!Q", data[offset : offset + 8])[0]
        offset += 8
    return opcode, data[offset : offset + length], masked


class WebSocketTests(unittest.TestCase):
    def test_accept_key_matches_rfc6455_example(self) -> None:
        self.assertEqual(
            accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
            "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=",
        )

    def test_recv_masked_binary(self) -> None:
        reader = io.BytesIO(client_frame(0x2, b"\x00\x01hello"))
        writer = io.BytesIO()
        connection = WebSocketConnection(reader, writer)
        self.assertEqual(connection.recv(), ("binary", b"\x00\x01hello"))
        self.assertEqual(writer.getvalue(), b"")

    def test_recv_fragmented_text(self) -> None:
        reader = io.BytesIO(
            client_frame(0x1, "你".encode("utf-8"), fin=False)
            + client_frame(0x0, "好".encode("utf-8"), fin=True)
        )
        connection = WebSocketConnection(reader, io.BytesIO())
        kind, payload = connection.recv()
        self.assertEqual(kind, "text")
        self.assertEqual(payload.decode("utf-8"), "你好")

    def test_ping_gets_pong_and_keeps_reading(self) -> None:
        reader = io.BytesIO(client_frame(0x9, b"hi") + client_frame(0x1, b"next"))
        writer = io.BytesIO()
        connection = WebSocketConnection(reader, writer)
        self.assertEqual(connection.recv(), ("text", b"next"))
        opcode, payload, masked = server_frame(writer.getvalue())
        self.assertEqual((opcode, payload, masked), (0xA, b"hi", False))

    def test_close_frame_returns_none(self) -> None:
        reader = io.BytesIO(client_frame(0x8, struct.pack("!H", 1000)))
        writer = io.BytesIO()
        connection = WebSocketConnection(reader, writer)
        self.assertIsNone(connection.recv())
        self.assertEqual(server_frame(writer.getvalue())[0], 0x8)

    def test_unmasked_client_frame_is_rejected(self) -> None:
        reader = io.BytesIO(client_frame(0x1, b"oops", masked=False))
        writer = io.BytesIO()
        connection = WebSocketConnection(reader, writer)
        with self.assertRaises(WebSocketClosed):
            connection.recv()
        opcode, payload, _ = server_frame(writer.getvalue())
        self.assertEqual(opcode, 0x8)
        self.assertEqual(struct.unpack("!H", payload)[0], 1002)

    def test_send_text_is_unmasked(self) -> None:
        writer = io.BytesIO()
        connection = WebSocketConnection(io.BytesIO(), writer)
        connection.send_json({"type": "ready"})
        opcode, payload, masked = server_frame(writer.getvalue())
        self.assertEqual(opcode, 0x1)
        self.assertFalse(masked)
        self.assertEqual(payload.decode("utf-8"), '{"type": "ready"}')


@unittest.skipUnless(VOICE_READY, "需要安装 numpy")
class VoiceStreamSessionTests(unittest.TestCase):
    FRAME_BYTES = 640  # 20ms @ 16 kHz s16le

    def config(self) -> "VoiceConfig":
        return VoiceConfig(
            audio=AudioSettings(sample_rate=16_000, frame_ms=20),
            vad=VadSettings(
                silence_ms=100,
                min_speech_ms=60,
                max_utterance_s=15,
                pre_roll_ms=40,
                energy_threshold=0.001,
                noise_ratio=1.5,
            ),
        )

    def loud_frame(self) -> bytes:
        return struct.pack("<h", 10_000) * 320

    def silence_frame(self) -> bytes:
        return b"\x00\x00" * 320

    def test_ready_speech_start_and_transcript(self) -> None:
        events: list[dict] = []
        calls: list[tuple[bytes, int]] = []

        def transcribe(pcm: bytes, sample_rate: int) -> str:
            calls.append((pcm, sample_rate))
            return "  主轴温度多少  "

        session = VoiceStreamSession(
            self.config(),
            transcribe=transcribe,
            send=events.append,
            barge_in_confirm_ms=40,
        )
        session.start()
        self.assertEqual(events[0]["type"], "ready")
        self.assertEqual(events[0]["sample_rate"], 16_000)

        for _ in range(6):
            session.push_pcm(self.loud_frame())
        speech_starts = [event for event in events if event["type"] == "speech_start"]
        self.assertEqual(len(speech_starts), 1)
        self.assertGreaterEqual(speech_starts[0]["speech_ms"], 40)

        for _ in range(8):
            session.push_pcm(self.silence_frame())
        transcripts = [event for event in events if event["type"] == "transcript"]
        self.assertEqual(len(transcripts), 1)
        self.assertEqual(transcripts[0]["text"], "主轴温度多少")
        self.assertTrue(calls)
        self.assertEqual(calls[0][1], 16_000)
        self.assertEqual(len(calls[0][0]), len(calls[0][0]) // 2 * 2)
        self.assertIn("status", [event["type"] for event in events])

    def test_short_speech_sends_discard(self) -> None:
        events: list[dict] = []
        session = VoiceStreamSession(
            self.config(),
            transcribe=lambda pcm, rate: self.fail("过短语音不应送 ASR"),
            send=events.append,
            barge_in_confirm_ms=20,
        )
        session.start()
        for _ in range(2):
            session.push_pcm(self.loud_frame())
        self.assertTrue(any(event["type"] == "speech_start" for event in events))
        for _ in range(8):
            session.push_pcm(self.silence_frame())
        discards = [event for event in events if event["type"] == "discard"]
        self.assertEqual(len(discards), 1)
        self.assertEqual(discards[0]["label"], "short")
        self.assertFalse(any(event["type"] == "transcript" for event in events))

    def test_transcribe_error_becomes_event(self) -> None:
        events: list[dict] = []

        def boom(pcm: bytes, sample_rate: int) -> str:
            raise RuntimeError("ASR 不可用")

        session = VoiceStreamSession(
            self.config(),
            transcribe=boom,
            send=events.append,
            barge_in_confirm_ms=40,
        )
        session.start()
        for _ in range(6):
            session.push_pcm(self.loud_frame())
        for _ in range(8):
            session.push_pcm(self.silence_frame())
        errors = [event for event in events if event["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("ASR 不可用", errors[0]["message"])

    def test_web_session_always_uses_16khz_contract(self) -> None:
        events: list[dict] = []
        config = VoiceConfig(
            audio=AudioSettings(sample_rate=48_000, frame_ms=20),
            vad=VadSettings(
                silence_ms=100,
                min_speech_ms=60,
                max_utterance_s=15,
                pre_roll_ms=40,
                energy_threshold=0.001,
                noise_ratio=1.5,
            ),
        )
        session = VoiceStreamSession(
            config,
            transcribe=lambda pcm, rate: "好",
            send=events.append,
        )
        session.start()
        self.assertEqual(events[0]["sample_rate"], 16_000)
        self.assertEqual(session.frame_bytes, 640)

    def test_partial_frames_are_buffered(self) -> None:
        events: list[dict] = []
        session = VoiceStreamSession(
            self.config(),
            transcribe=lambda pcm, rate: "好",
            send=events.append,
            barge_in_confirm_ms=40,
        )
        session.start()
        half = self.loud_frame()[:320]
        session.push_pcm(half)
        self.assertFalse(any(event["type"] == "speech_start" for event in events))
        payload = bytearray()
        for _ in range(6):
            payload.extend(self.loud_frame())
        session.push_pcm(bytes(payload))
        self.assertTrue(any(event["type"] == "speech_start" for event in events))

    def test_barge_in_disabled_never_sends_speech_start(self) -> None:
        events: list[dict] = []
        config = self.config()
        config = VoiceConfig(
            audio=config.audio,
            vad=config.vad,
            session=SessionSettings(barge_in=False),
        )
        session = VoiceStreamSession(
            config, transcribe=lambda pcm, rate: "好", send=events.append
        )
        session.start()
        self.assertFalse(events[0]["barge_in"])
        for _ in range(60):
            session.push_pcm(self.loud_frame())
        self.assertFalse(
            any(event["type"] == "speech_start" for event in events),
            "barge_in 关闭时不应下发 speech_start",
        )

    def test_speech_commit_after_sustained_speech(self) -> None:
        events: list[dict] = []
        config = self.config()
        config = VoiceConfig(
            audio=config.audio,
            vad=config.vad,
            session=SessionSettings(barge_in_confirm_ms=200),
        )
        session = VoiceStreamSession(
            config, transcribe=lambda pcm, rate: "好", send=events.append
        )
        session.start()
        for _ in range(60):  # 1.2s 连续语音
            session.push_pcm(self.loud_frame())
        starts = [event for event in events if event["type"] == "speech_start"]
        commits = [event for event in events if event["type"] == "speech_commit"]
        self.assertEqual(len(starts), 1)
        self.assertEqual(len(commits), 1)
        self.assertGreaterEqual(commits[0]["speech_ms"], 1200)

    def test_noise_below_threshold_does_not_barge_in(self) -> None:
        events: list[dict] = []
        config = self.config()
        config = VoiceConfig(
            audio=config.audio,
            vad=VadSettings(
                silence_ms=100,
                min_speech_ms=60,
                max_utterance_s=15,
                pre_roll_ms=40,
                energy_threshold=0.02,
                noise_ratio=2.0,
            ),
        )
        session = VoiceStreamSession(
            config, transcribe=lambda pcm, rate: "好", send=events.append
        )
        session.start()
        ambient = struct.pack("<h", 500) * 320  # RMS≈0.015，低于 0.02 门限
        for _ in range(100):  # 2s 底噪
            session.push_pcm(ambient)
        self.assertFalse(any(event["type"] == "speech_start" for event in events))

    def test_config_confirm_ms_controls_speech_start(self) -> None:
        events: list[dict] = []
        config = self.config()
        config = VoiceConfig(
            audio=config.audio,
            vad=config.vad,
            session=SessionSettings(barge_in_confirm_ms=200),
        )
        session = VoiceStreamSession(
            config, transcribe=lambda pcm, rate: "好", send=events.append
        )
        session.start()
        self.assertTrue(events[0]["barge_in"])
        for _ in range(9):  # 180ms：未到确认时长
            session.push_pcm(self.loud_frame())
        self.assertFalse(any(event["type"] == "speech_start" for event in events))
        session.push_pcm(self.loud_frame())  # 200ms：确认
        speech_starts = [event for event in events if event["type"] == "speech_start"]
        self.assertEqual(len(speech_starts), 1)
        self.assertGreaterEqual(speech_starts[0]["speech_ms"], 200)

    def test_web_session_waits_for_full_silence_before_cutting(self) -> None:
        events: list[dict] = []
        config = VoiceConfig(
            audio=AudioSettings(sample_rate=16_000, frame_ms=20),
            vad=VadSettings(
                silence_ms=300,
                min_speech_ms=60,
                max_utterance_s=15,
                pre_roll_ms=40,
                energy_threshold=0.001,
                noise_ratio=1.5,
            ),
        )
        session = VoiceStreamSession(
            config,
            transcribe=lambda pcm, rate: "整句",
            send=events.append,
            barge_in_confirm_ms=40,
        )
        self.assertFalse(session.segmenter.early_release)
        session.start()
        for _ in range(50):  # 1s 语音
            session.push_pcm(self.loud_frame())
        for _ in range(10):  # 200ms 静音，超过 CLI 的 150ms 提前收尾阈值
            session.push_pcm(self.silence_frame())
        self.assertFalse(
            any(event["type"] == "transcript" for event in events),
            "网页会话不应在 150ms 自然停顿处提前切句",
        )
        for _ in range(5):  # 补足 300ms 静音后才收尾
            session.push_pcm(self.silence_frame())
        transcripts = [event for event in events if event["type"] == "transcript"]
        self.assertEqual([event["text"] for event in transcripts], ["整句"])


@unittest.skipUnless(VOICE_READY, "需要安装 numpy")
class VoiceSessionEndpointTests(unittest.TestCase):
    def test_websocket_handshake_returns_ready(self) -> None:
        from mechdiagbot.debug_ui import create_server

        with tempfile.TemporaryDirectory() as directory:
            server = create_server(
                "127.0.0.1",
                0,
                event_path=Path(directory) / "events.jsonl",
                config_path=Path(directory) / "runtime-config.json",
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address[:2]
            connection = socket.create_connection((host, port), timeout=5)
            try:
                key = base64.b64encode(os.urandom(16)).decode("ascii")
                request = (
                    "GET /api/voice/session HTTP/1.1\r\n"
                    f"Host: {host}:{port}\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {key}\r\n"
                    "Sec-WebSocket-Version: 13\r\n"
                    "\r\n"
                )
                connection.sendall(request.encode("ascii"))
                buffer = b""
                while b"\r\n\r\n" not in buffer:
                    chunk = connection.recv(4096)
                    if not chunk:
                        self.fail("连接在握手完成前关闭")
                    buffer += chunk
                head, _, remainder = buffer.partition(b"\r\n\r\n")
                self.assertIn(b"101 Switching Protocols", head)
                self.assertIn(accept_key(key).encode("ascii"), head)

                data = bytearray(remainder)

                def need(size: int) -> None:
                    while len(data) < size:
                        chunk = connection.recv(size - len(data))
                        if not chunk:
                            self.fail("连接在收到 ready 前关闭")
                        data.extend(chunk)

                need(2)
                first, second = data[0], data[1]
                length = second & 0x7F
                offset = 2
                if length == 126:
                    need(4)
                    (length,) = struct.unpack("!H", bytes(data[2:4]))
                    offset = 4
                elif length == 127:
                    need(10)
                    (length,) = struct.unpack("!Q", bytes(data[2:10]))
                    offset = 10
                need(offset + length)
                payload = bytes(data[offset : offset + length])
                self.assertEqual(first & 0x0F, 0x1)
                event = json.loads(payload.decode("utf-8"))
                self.assertEqual(event["type"], "ready")
                self.assertEqual(event["sample_rate"], 16_000)
                connection.sendall(client_frame(0x8, struct.pack("!H", 1000)))
            finally:
                connection.close()
                server.shutdown()
                server.server_close()
                server.runtime.close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
