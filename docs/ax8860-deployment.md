# AX8860 部署：Qwen3.5-9B + llama.cpp

> 返回 [README](../README.md) · 相关：[配置参考](configuration.md) · [语音交互](voice.md)

AX8860 上运行 MechDiagBot 有两种方式：

- **分离部署** —— AX8860 只跑 llama.cpp 推理服务，MechDiagBot 运行在同网主机上，`base_url` 指向 AX8860 的局域网地址（适合联调）
- **全量部署** —— MechDiagBot 本体与推理服务同机运行在 AX8860 上，`base_url` 指向 `127.0.0.1`，状态查询、诊断、处置全流程离线闭环

## 模型包

从 ModelScope 下载 [AXERA-TECH/Qwen3.5-9B-AX8860-llama.cpp](https://modelscope.cn/models/AXERA-TECH/Qwen3.5-9B-AX8860-llama.cpp)。需要 AX8860 + SDK V0.5.1 或更新版本。

| 文件 | 说明 |
|---|---|
| `qwen3.5-9b-mxfp4.gguf` | 模型权重，6.00 GB |
| `mmproj-qwen3.5-9b-bf16.gguf` | 视觉编码器，921 MB |
| `bin/` | llama.cpp 板端程序（静态链接） |
| `kernels/` | NPU kernel 与 `manifest.json` |
| `run.sh` / `chat_template.jinja` | 启动脚本与服务端对话模板 |
| `bench.sh` / `scenes/` / `MTP.md` | 性能复现、MTP 场景与说明 |

模型包已针对 AX8860 NPU 适配：服务端默认上下文 16384、默认关闭思考（`--reasoning off`），运行时独占 NPU 4 核（`-np 1`）。

## 启动推理服务

在 AX8860 侧启动 OpenAI 兼容服务（`/v1/chat/completions`，默认端口 8080）：

```bash
cd /path/to/Qwen3.5-9B-AX8860-llama.cpp
sh run.sh -s 8085              # 端口 8085，与 MechDiagBot 配置保持一致

# 可选：自适应 MTP 加速
MTP=1 sh run.sh -s 8085

# 可选：长上下文（模型支持到 262144）
CTX=131072 sh run.sh -s 8085
```

- 模型包自带脚本在部分下载方式下没有执行权限，用 `sh run.sh` 调用即可。
- `MTP=1` 为自适应 MTP 加速（默认关闭），`MTP=force` 可强制开启；不改变采样参数。
- Prompt cache 默认放在宿主 4 GB 内存；设置 `CACHE_DIR=<SSD 目录>` 可落盘，重启后仍能命中。
- 服务启动后可访问 `http://<AX8860-IP>:8085/v1/models` 确认模型与上下文信息。

## 接入 MechDiagBot

将 [config/runtime-config.ax8860.example.json](../config/runtime-config.ax8860.example.json) 复制为 `runtime/runtime-config.json`，按部署方式修改 `base_url`：

```json
{
  "version": 2,
  "active_model_id": "qwen3-5-9b",
  "models": [
    {
      "id": "qwen3-5-9b",
      "name": "AX8860 Qwen3.5-9B",
      "provider": "openai_compatible",
      "model": "qwen3.5-9b",
      "base_url": "http://192.168.1.100:8085/v1",
      "planning_mode": "tool_call",
      "disable_thinking": true,
      "stop": [],
      "max_tokens": 4096,
      "model_call_timeout_seconds": 300,
      "tool_call_timeout_seconds": 120,
      "turn_timeout_seconds": 600
    }
  ],
  "mcp_servers": [],
  "plugins": []
}
```

- `base_url` —— 全量部署填 `http://127.0.0.1:8085/v1`，分离部署换成 AX8860 的局域网地址
- `model` —— 通常填 `qwen3.5-9b`；部分 llama.cpp 构建在 `/v1/models` 中返回完整 GGUF 路径，若服务端严格匹配，按返回值填写
- `disable_thinking` / `stop` —— 边缘运行时适配；该模型包已默认 `--reasoning off`，保留 `disable_thinking` 对不识别 `/no_think` 的模型无副作用
- 其余字段含义与校验范围见 [配置参考](configuration.md#模型档位字段)

启动：

```bash
uv run python run.py        # CLI 对话
uv run python run.py ui     # Web 控制台：http://127.0.0.1:8765/
```

## 验证

1. 确认推理服务可达：`curl -s http://<AX8860-IP>:8085/v1/models`，应返回 OpenAI 兼容的模型列表。
2. 首次连接建议先用 CLI 提一个简单状态问题，确认 Tool Calling 规划正常；若模型未返回工具调用，规划器会自动退回规则规划。
3. 打开Web 控制台，在“设置”中确认模型档位已启用；切换档位会热重载适配器，无需重启进程。
4. 语音部署可继续参考 [语音交互](voice.md)，ASR/TTS 可独立运行在 AX8860 或其他同网主机。

## 性能参考

模型卡在 AX8860 上的实测数据：

| 项目 | 结果 |
|---|---|
| decode | 43.7 tokens/s |
| decode（自适应 MTP） | 最高 76.6 tokens/s |
| 4k prompt prefill | 约 2959 tokens/s（3908 token 约 1.32 s） |
| 上下文 | 最长 262144（默认 16384） |

数据来自模型包 README；实际吞吐受上下文长度、MTP 开关与采样参数影响，以板端 `bench.sh` 复现为准。

## 常见问题

- **连续请求偶发失败**：模型卡说明个别环境下连续请求可能出现 `ret = -3`，重试即可。
- **脚本无法执行**：下载后未保留执行位时，统一用 `sh run.sh` / `sh bench.sh`。
- **端口被占用**：修改 `run.sh -s` 的端口，并同步修改配置中的 `base_url`。
- **模型名不匹配**：以 `/v1/models` 返回的 ID 为准；llama.cpp 通常不校验该字段。
- **内存不足**：长上下文会显著增加缓存占用，可降低 `CTX`，或用 `CACHE_DIR` 将 prompt cache 落到 SSD。

![AX8860 Web 控制台](../image-2.png)
