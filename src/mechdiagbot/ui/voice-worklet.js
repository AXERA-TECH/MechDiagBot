// 连续语音会话采集：把麦克风音频重采样到 16 kHz，打包成 s16le PCM，
// 每 20ms（320 采样点）一帧经 port 发给主线程，由主线程走 WebSocket 上送。
"use strict";

class VoiceCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.targetRate = Number(options?.processorOptions?.targetRate) || 16000;
    this.chunkSize = Math.round(this.targetRate * 0.02);
    this.source = new Float32Array(0);
    this.output = new Float32Array(0);
    this.position = 0;
  }

  process(inputs) {
    const input = inputs && inputs[0] && inputs[0][0];
    if (input && input.length) {
      if (sampleRate === this.targetRate) {
        this.output = concatFloat(this.output, input);
      } else {
        // 上下文不是目标采样率时线性插值降采样；position 记录相位，
        // 跨 process 调用连续，不会逐块丢尾。
        this.source = concatFloat(this.source, input);
        while (this.position + 1 < this.source.length) {
          const index = Math.floor(this.position);
          const fraction = this.position - index;
          const sample = this.source[index] * (1 - fraction)
            + this.source[index + 1] * fraction;
          this.output = pushFloat(this.output, sample);
          this.position += sampleRate / this.targetRate;
        }
        const consumed = Math.floor(this.position);
        if (consumed > 0) {
          this.source = this.source.slice(consumed);
          this.position -= consumed;
        }
      }
    }
    while (this.output.length >= this.chunkSize) {
      const piece = this.output.slice(0, this.chunkSize);
      this.output = this.output.slice(this.chunkSize);
      const pcm = new Int16Array(this.chunkSize);
      for (let i = 0; i < this.chunkSize; i += 1) {
        const value = Math.max(-1, Math.min(1, piece[i]));
        pcm[i] = value < 0 ? value * 0x8000 : value * 0x7fff;
      }
      this.port.postMessage(pcm.buffer, [pcm.buffer]);
    }
    return true;
  }
}

function concatFloat(left, right) {
  const merged = new Float32Array(left.length + right.length);
  merged.set(left, 0);
  merged.set(right, left.length);
  return merged;
}

function pushFloat(buffer, value) {
  const merged = new Float32Array(buffer.length + 1);
  merged.set(buffer, 0);
  merged[merged.length - 1] = value;
  return merged;
}

registerProcessor("voice-capture", VoiceCaptureProcessor);
