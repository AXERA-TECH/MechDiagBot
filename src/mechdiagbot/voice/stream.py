"""Web 连续语音会话：服务端 VAD 断句 → ASR → JSON 事件。

浏览器把 16 kHz 单声道 s16le PCM 经 WebSocket 持续上送；本模块复用
``voice.vad.Segmenter`` 在服务端切句，只把完整语音段交给 ASR。事件：

- ``ready``        会话就绪，附采样率与 VAD 名称
- ``speech_start`` 累计有效语音达到确认时长，可用于打断正在播报的 TTS
- ``status``       阶段变化（recognizing）
- ``transcript``   ASR 结果文本
- ``discard``      语音段太短被 VAD 丢弃（撤销打断状态）
- ``error``        识别失败

TTS 固定使用配置的音色，不根据情绪切换语气。
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from mechdiagbot.voice.config import VoiceConfig
from mechdiagbot.voice.pcm import AudioFrame
from mechdiagbot.voice.vad import build_segmenter

logger = logging.getLogger(__name__)

SAMPLE_WIDTH = 2
DEFAULT_BARGE_IN_CONFIRM_MS = 600
DEFAULT_BARGE_IN_COMMIT_MS = 1200
MAX_CHUNK_SECONDS = 5


class VoiceStreamSession:
    """单条 WebSocket 连接的语音状态机。"""

    def __init__(
        self,
        config: VoiceConfig,
        *,
        transcribe: Callable[[bytes, int], str],
        send: Callable[[dict], None],
        barge_in_confirm_ms: int | None = None,
    ) -> None:
        self.config = config
        # 网页采集契约固定为 16 kHz，与浏览器 AudioWorklet 一致；不跟随
        # CLI 声卡配置，避免 sample_rate 被改成 48 kHz 时把 16k PCM 误标。
        self.sample_rate = 16_000
        self.frame_ms = int(config.audio.frame_ms)
        self.frame_bytes = int(self.sample_rate * self.frame_ms / 1000) * SAMPLE_WIDTH
        vad = config.vad
        self.segmenter = build_segmenter(
            sample_rate=self.sample_rate,
            frame_ms=self.frame_ms,
            silence_ms=vad.silence_ms,
            min_speech_ms=vad.min_speech_ms,
            max_utterance_s=vad.max_utterance_s,
            pre_roll_ms=vad.pre_roll_ms,
            energy_threshold=vad.energy_threshold,
            noise_ratio=vad.noise_ratio,
            # 网页里每条 transcript 都会触发一整轮对话，不能在自然停顿处
            # 提前切句（CLI 的 150ms 短句提前收尾会把一句话拆成多轮）。
            # 等配置的静音时长到了再收尾，保持“一句话=一个回合”。
            early_release=False,
        )
        self._transcribe = transcribe
        self._send = send
        self._barge_in = bool(config.session.barge_in)
        confirm_ms = (
            config.session.barge_in_confirm_ms
            if barge_in_confirm_ms is None
            else barge_in_confirm_ms
        )
        self._barge_in_confirm_ms = max(0, int(confirm_ms))
        self._barge_in_commit_ms = max(
            DEFAULT_BARGE_IN_COMMIT_MS, self._barge_in_confirm_ms + 600
        )
        self._buffer = bytearray()
        self._timestamp_ms = 0
        self._speech_start_sent = False
        self._speech_commit_sent = False
        self._was_active = False
        self._closed = False
        self._max_chunk_bytes = self.sample_rate * MAX_CHUNK_SECONDS * SAMPLE_WIDTH

    @property
    def closed(self) -> bool:
        return self._closed

    def start(self) -> None:
        self._send(
            {
                "type": "ready",
                "sample_rate": self.sample_rate,
                "frame_ms": self.frame_ms,
                "vad": "energy",
                "barge_in": self._barge_in,
            }
        )

    def push_pcm(self, pcm: bytes) -> None:
        """喂入一段 PCM；按帧切分后走 VAD，切出的语音送 ASR。"""

        if self._closed or not pcm:
            return
        if len(pcm) % SAMPLE_WIDTH:
            pcm = pcm[: len(pcm) - (len(pcm) % SAMPLE_WIDTH)]
        if not pcm:
            return
        if len(pcm) > self._max_chunk_bytes:
            logger.warning("语音会话收到超长 PCM 帧 %d 字节，丢弃", len(pcm))
            return
        self._buffer.extend(pcm)
        while len(self._buffer) >= self.frame_bytes and not self._closed:
            block = bytes(self._buffer[: self.frame_bytes])
            del self._buffer[: self.frame_bytes]
            frame = AudioFrame(block, self.sample_rate, self._timestamp_ms)
            self._timestamp_ms += self.frame_ms
            was_active = self.segmenter.active
            utterance = self.segmenter.push(frame)
            active = self.segmenter.active
            if utterance is not None:
                self._speech_start_sent = False
                self._speech_commit_sent = False
                self._was_active = False
                self._handle_utterance(utterance)
                continue
            if active:
                self._was_active = True
                self._maybe_speech_start()
            elif was_active or self._was_active:
                self._was_active = False
                if self._speech_start_sent:
                    # 触发过打断提示，但语音段太短被 VAD 丢弃：显式撤销，
                    # 避免客户端一直停在“正在听…”。
                    self._speech_start_sent = False
                    self._speech_commit_sent = False
                    self._send({"type": "discard", "label": "short"})

    def close(self) -> None:
        self._closed = True
        self.segmenter.reset()

    def _maybe_speech_start(self) -> None:
        if not self._barge_in:
            return
        speech_ms = self.segmenter.speech_ms
        if not self._speech_start_sent:
            if speech_ms < self._barge_in_confirm_ms:
                return
            self._speech_start_sent = True
            self._send({"type": "speech_start", "speech_ms": speech_ms})
        if not self._speech_commit_sent and speech_ms >= self._barge_in_commit_ms:
            # 连续说话到达提交时长：确认是真实打断，客户端可安全停播。
            self._speech_commit_sent = True
            self._send({"type": "speech_commit", "speech_ms": speech_ms})

    def _handle_utterance(self, utterance) -> None:
        self._send({"type": "status", "phase": "recognizing"})
        try:
            text = self._transcribe(utterance.pcm, utterance.sample_rate)
        except Exception as exc:  # noqa: BLE001 - 转成前端可显示的错误事件
            logger.exception("语音会话识别失败")
            self._send({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
            return
        self._send(
            {
                "type": "transcript",
                "text": (text or "").strip(),
                "duration_ms": utterance.duration_ms,
            }
        )


__all__ = [
    "DEFAULT_BARGE_IN_COMMIT_MS",
    "DEFAULT_BARGE_IN_CONFIRM_MS",
    "VoiceStreamSession",
]
