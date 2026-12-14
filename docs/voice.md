# 语音交互

> 返回 [README](../README.md) · 相关：[配置参考](configuration.md) · [AX8860 部署](ax8860-deployment.md)

## 实时语音链路（唤醒 + Qwen ASR + VoxCPM2）

`mechdiagbot.voice` 是精简后的实时语音链路：本地唤醒词（sherpa-onnx KWS）→ 自适应能量 VAD 切句 → Qwen ASR 转写 → `AgentLoop.handle()` → VoxCPM2 分句流式播报。ASR/TTS 模型不加载进 MechDiagBot 进程，只通过 OpenAI 兼容 HTTP 接口调用；核心包仍保持零依赖。

```text
麦克风 → 唤醒词 → VAD 分段 → POST /v1/audio/transcriptions
      → AgentLoop（复用会话、编排与审批）→ POST /v1/audio/speech
      → 分句流式播放 → 清空积压帧、重置 VAD
```

- **精简范围**：不做服务器端 AEC、声纹校验与语义轮次检测。CLI 播报期间丢弃麦克风输入，播完清空积压帧并重置 VAD；网页会话依靠浏览器 `echoCancellation` / `noiseSuppression` / `autoGainControl` 抑制回声与底噪，并在播报中允许语音打断。
- **流式 TTS**：请求 `stream=true` + `response_format=pcm`，响应为服务端采样率（默认 48 kHz）的裸 s16le；客户端边收边重采样到播放采样率（默认 24 kHz）逐句播放。服务忽略流式、改为整段 WAV 返回时自动退化。
- **声音克隆**：`tts.ref_audio` 支持 WAV 路径、`data:` URL 或裸 base64；可选 `tts.ref_text`。未配置时默认使用仓库内的 [qwen_tts_reference.wav](../src/mechdiagbot/voice/qwen_tts_reference.wav)（存在即生效）。
- **VAD**：门限 `max(能量下限, noise_ratio × 环境噪声估计)`，支持起始前滚、短句提前收尾、最短语音过滤与单句最长时长。
- **TTS 音色**：固定使用配置音色，不按情绪切换语气。

### 网页连续语音会话

浏览器 AudioWorklet 采集并重采样到 16 kHz，按 20 ms 一帧经 `WS /api/voice/session` 上送；服务端复用同一套 VAD 断句与 Qwen ASR。网页会话关闭 150 ms 短句提前收尾，按 `silence_ms` 整句收尾，避免一句话被拆成多轮。识别后复用 `/api/turn`，回复仍走流式 TTS，首段音频到达即播放。

播报期间麦克风保持开启，打断分两级：

1. 有效语音累计达到 `session.barge_in_confirm_ms`（默认 600 ms）时下发 `speech_start`，只更新提示，不立刻停播；
2. 继续说话达到 `speech_commit`（默认约 1.2 s）才确认是真实打断并停止播放，避免环境噪声或 TTS 回声把整轮朗读误杀。

短指令不必等到 `speech_commit`：转写结果到达后会启动新回合，新回合立即停掉旧播报。短促噪声被 VAD 丢弃时下发 `discard` 撤销打断状态；`session.barge_in=false` 可完全关闭网页打断。只有语音输入的问题会朗读回复，键盘输入保持静默。

## 快速开始

语音是可选依赖；ASR（Qwen）和 TTS（VoxCPM2）作为独立的 OpenAI 兼容 HTTP 服务运行，默认地址分别为 `http://127.0.0.1:8021` 与 `http://127.0.0.1:8028`，可在配置或环境变量中修改。

```bash
# 依赖：uv sync --extra voice；需要本地唤醒词时改用 --extra voice-wake
# sounddevice 依赖系统 PortAudio（Debian/Ubuntu：apt install libportaudio2）

# 下载 sherpa-onnx 中文唤醒模型（约 3.3M 参数）
./scripts/download_kws_model.sh

# 按部署环境修改 ASR/TTS 地址、唤醒词与参考音色
cp config/voice-config.example.json runtime/voice-config.json

# 实时语音对话：默认「你好，阿克西娅」唤醒，确认音「我在」
uv run python run.py voice
```

Web 控制台 同样支持语音：安装语音依赖后，输入框右侧出现麦克风按钮，未接入设备时也可用于通用语音问答；点击一次开启连续会话，再点一次结束。网页端不依赖本地声卡，但浏览器需要录音权限。

离线 WAV 链路不需要声卡：

```bash
uv run python run.py voice --input ask.wav --output reply.wav
```

## CLI 参数

```bash
uv run python run.py voice [参数...]
```

| 参数 | 说明 |
|---|---|
| `--config PATH` | 语音 JSON 配置；默认查找 `$MECHDIAGBOT_VOICE_CONFIG`、`runtime/voice-config.json`、`config/voice-config.json` |
| `--model-config-path PATH` | 模型/运行时配置，默认 `runtime/runtime-config.json` |
| `--list-devices` | 列出音频设备后退出 |
| `--input WAV` | 离线模式输入 WAV |
| `--output WAV` | 离线模式回复输出路径；省略时写到输入文件旁的 `*.reply.wav` |
| `--no-wake` | 关闭唤醒词，VAD 常开，便于联调 |
| `--wake-word TEXT` | 覆盖唤醒词 |
| `--no-ack` | 唤醒后不播放确认音 |
| `--input-device` / `--output-device` | 指定麦克风 / 扬声器序号或名称 |
| `--asr-url` / `--tts-url` | 临时覆盖 ASR / TTS 服务地址 |
| `--ref-audio` / `--ref-text` | 覆盖参考音色 WAV 与对应文本 |
| `--machine-id` / `--operator-id` / `--session-id` | 覆盖语音轮次关联的设备、操作员与会话 |
| `--verbose` | 输出详细日志 |

## 配置

配置优先级为 CLI > 环境变量 > JSON > 内置默认值。主要字段：

| 配置段 | 关键字段 | 说明 |
|---|---|---|
| `audio` | `sample_rate` / `output_sample_rate` / `frame_ms` | 采集 16 kHz；TTS 播放 24 kHz；20 ms 分帧 |
| `vad` | `energy_threshold` / `silence_ms` / `min_speech_ms` / `max_utterance_s` / `pre_roll_ms` | 能量门限（默认 0.02，与 Axea1207 对齐）、断句静音（默认 600 ms，网页会话按此整句收尾）、最短语音、单句上限、起始前滚 |
| `wake` | `provider` / `model` / `word` / `threshold` / `ack` / `followup_timeout_ms` | `sherpa_onnx` 或 `none`；`ack` 为 `voice` / `tone` / `none` |
| `asr` | `base_url` / `api_key` / `model` / `language` | Qwen 转写端点，默认 `http://127.0.0.1:8021` |
| `tts` | `base_url` / `ref_audio` / `ref_text` / `source_sample_rate` / `streaming` | VoxCPM2 端点，默认 `http://127.0.0.1:8028`；`ref_audio` 留空时使用内置参考音 |
| `session` | `machine_id` / `operator_id` / `session_id` / `barge_in` / `barge_in_confirm_ms` | 语音轮次关联的设备与会话；网页打断开关（默认开）与确认时长（默认 600 ms） |

常用环境变量：`ASR_BASE_URL`、`ASR_API_KEY`、`ASR_LANGUAGE`、`TTS_BASE_URL`、`TTS_API_KEY` / `VOXCPM_API_KEY`、`VOXCPM_REF_AUDIO`、`VOXCPM_REF_TEXT`、`VOXCPM_STREAMING`、`MECHDIAGBOT_VOICE_WAKE_PROVIDER`、`MECHDIAGBOT_VOICE_WAKE_WORD`、`MECHDIAGBOT_VOICE_WAKE_MODEL`、`MECHDIAGBOT_VOICE_INPUT_DEVICE`、`MECHDIAGBOT_VOICE_OUTPUT_DEVICE`、`MECHDIAGBOT_VOICE_BARGE_IN`、`MECHDIAGBOT_VOICE_BARGE_IN_CONFIRM_MS`、`MECHDIAGBOT_VOICE_SILENCE_MS`。

模板见 [config/voice-config.example.json](../config/voice-config.example.json)。

## HTTP 接口

Web 控制台 的语音相关接口：

| 接口 | 说明 |
|---|---|
| `GET /api/voice/status` | 网页语音是否可用（依赖安装情况） |
| `WS /api/voice/session` | 连续语音会话：上送 16 kHz 单声道 s16le PCM，服务端 VAD 断句并回传 `ready` / `speech_start` / `speech_commit` / `transcript` / `discard` / `error` 事件 |
| `POST /api/voice/transcribe` | 单段录音转写（连续会话走 WebSocket；此接口保留给脚本与联调） |
| `POST /api/voice/speak` | 文本合成整段 WAV（请求体 `{"text": "..."}`） |
| `POST /api/voice/speak/stream` | 流式合成裸 PCM（24 kHz 单声道 s16le，`X-Sample-Rate` 响应头；首段到达即播放） |

## 语音网关（自定义 ASR/TTS）

`VoiceGateway` 是面向自定义语音端口的接入层：`SpeechRecognizerPort.transcribe()` → 置信度低于 0.65 时返回澄清话术 → 否则走 `AgentLoop.handle()` → `SpeechSynthesizerPort.synthesize()` 合成语音。替换两个语音端口即可接入 NVIDIA Riva 流式 ASR/TTS 等外部服务，无需改动循环与编排；与上面的内置语音链路互不影响。

## 常见问题

- **提示未安装语音依赖**：执行 `uv sync --extra voice`；本地唤醒词需要 `uv sync --extra voice-wake`。
- **没有音频设备或打不开麦克风**：先 `uv run python run.py voice --list-devices` 确认设备；Linux 需要系统 PortAudio（如 `apt install libportaudio2`），ALSA 权限不足时检查当前用户所属音频组。
- **唤醒没有反应**：确认已执行 `./scripts/download_kws_model.sh` 并把 `wake.provider` 设为 `sherpa_onnx`；排查时可加 `--no-wake` 直接用 VAD 触发。
- **网页没有麦克风按钮**：麦克风按钮只在语音依赖可用时出现；安装依赖后重启 `run.py ui`，并在浏览器允许录音。
- **ASR/TTS 连接失败**：两个服务独立部署，确认 `asr.base_url` / `tts.base_url` 可达，且服务暴露 OpenAI 兼容的 `/v1/audio/transcriptions` 与 `/v1/audio/speech`；临时可用 `--asr-url` / `--tts-url` 覆盖。
- **朗读被环境噪声打断**：提高 `session.barge_in_confirm_ms` 让确认更保守，或设置 `session.barge_in=false` 关闭网页打断。
- **声音不像参考音色**：检查 `tts.ref_audio` 是否为有效 WAV；留空时使用内置 `qwen_tts_reference.wav`。
