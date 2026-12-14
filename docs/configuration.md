# 配置与接入

> 返回 [README](../README.md) · 相关：[AX8860 部署](ax8860-deployment.md) · [语音交互](voice.md) · [插件系统](plugins.md)

## 模型接入

模型通过 `LanguageModelPort` 接口接入，内置两种实现：

- **`DemoRuleBasedModel`** —— 离线规则模型，检索本地知识并引用来源，无任何外部依赖，默认启用
- **`OpenAICompatibleModel`** —— 纯标准库实现的 OpenAI 兼容 `/chat/completions` 客户端，支持 Function Calling，可对接 vLLM、Ollama、AX8860 板端 llama.cpp 或任何兼容端点

`provider` 支持的取值：

| provider | 默认 base_url | 说明 |
|---|---|---|
| `demo` | — | 离线规则模型，无需部署 |
| `vllm` | `http://127.0.0.1:8000/v1` | vLLM 推理服务 |
| `ollama` | `http://127.0.0.1:11434/v1` | 本地 Ollama |
| `openai_compatible` | 需显式配置 | 任意 OpenAI 兼容端点（含 AX8860 板端 llama.cpp），运行示例见 [AX8860 部署](ax8860-deployment.md) |
| `axllm` | 需显式配置 | AXera AXLLM 边缘推理（爱芯边缘 · Qwen） |

针对边缘推理运行时的适配（`OpenAICompatibleModel` 内置）：

- **`disable_thinking`** —— 在系统提示注入 Qwen3 `/no_think` 软开关，跳过思考阶段（对不识别该指令的模型无副作用）
- **`stop`** —— 显式下发停止词：边缘运行时经常漏注册 `<|im_end|>` 停止词，模型会越过本轮回合并开始生成下一轮 ChatML，停止词可截断这类失控输出
- **越轮输出截断** —— 响应中出现 `<|im_start|>` / `<|im_end|>` / `<|endoftext|>` 时只保留第一个控制符之前的文本，伪造的下一轮不会到达操作员或诊断上下文
- **纯文本工具调用恢复** —— AXLLM、llama.cpp 或未启用 tool-call 解析的 vLLM 常把 `<tool_call>` 块以纯文本形式放进 `content`；结构化 `tool_calls` 为空时自动从文本恢复调用，畸形块静默跳过并降级为“未选择能力”
- **`finish_reason` 与 `usage` 审计** —— 记录停止原因与 token 用量（含 `reasoning_tokens`），可分辨“模型耗尽预算思考而未产出工具调用”（`finish_reason=length`）这类边缘故障

`planning_mode` 三种取值：

| 模式 | 行为 |
|---|---|
| `auto` | 配置了非 demo 模型时走 Tool Calling 规划，否则规则规划 |
| `tool_call` | 强制 Tool Calling 规划（模型异常时仍退回规则规划） |
| `rule` | 始终使用离线规则规划器 |

## 配置参考

默认读取 `runtime/runtime-config.json`，模板见 [config/runtime-config.example.json](../config/runtime-config.example.json)。`models` 每项是一个独立模型档位，连接、推理与超时参数各自独立——切换模型等于把这一整套参数一起切过去；`active_model_id` 指定运行时启动使用的档位。

```json
{
  "version": 2,
  "active_model_id": "qwen3-5-9b",
  "models": [
    {
      "id": "qwen3-5-9b",
      "name": "本地 Qwen3.5-9B",
      "provider": "vllm",
      "model": "Qwen/Qwen3.5-9B",
      "base_url": "http://127.0.0.1:8000/v1",
      "api_key": "",
      "api_key_env": "MECHDIAGBOT_API_KEY",
      "temperature": 0.1,
      "max_tokens": 1024,
      "timeout_seconds": 30,
      "max_steps": 4,
      "planning_mode": "auto",
      "disable_thinking": false,
      "stop": [],
      "model_call_timeout_seconds": 60.0,
      "tool_call_timeout_seconds": 30.0,
      "turn_timeout_seconds": 120.0
    }
  ],
  "mcp_servers": [
    {
      "id": "mcp-1",
      "name": "docs",
      "transport": "stdio",
      "command": "mcp-server",
      "arguments": [],
      "env_keys": ["MCP_TOKEN"],
      "tool_allowlist": ["*"],
      "enabled": false
    }
  ],
  "plugins": [
    {
      "id": "plugin-1",
      "name": "my-plugin",
      "version": "1.0.0",
      "reference": "my_package.module:factory",
      "config": {},
      "enabled": false
    }
  ]
}
```

`version: 1` 的旧配置（单个 `model` 字段）会在加载时自动迁移成一个档位，参数与密钥原样保留，无需手工改写。`snapshot()` 仍会派生一个 `model` 字段指向当前档位（不写入磁盘），因此读取配置的调用方无需改动。

`RuntimeConfigStore` 提供原子读写（临时文件 + rename）与逐字段校验；保存的是声明，而不是正在运行的实例——配置中的 MCP / 插件在宿主校验并加载前一直处于 “configured”（已配置）状态。运行时始终需要一个可启动的模型，因此最后一个档位不允许删除。

### 模型档位字段

| 字段 | 默认值 | 校验 / 说明 |
|---|---|---|
| `id` | 按模型名生成 | 档位标识；列表与激活接口使用 |
| `name` | 取 `model` | 列表显示名 |
| `provider` | `demo` | `demo` / `vllm` / `ollama` / `openai_compatible` / `axllm` |
| `model` | 必填 | 服务端模型名；AX8860 上以 `/v1/models` 返回为准 |
| `base_url` | 按 provider | 自定义端点必须显式配置 |
| `api_key` | 空 | 不建议在配置文件中保存明文密钥 |
| `api_key_env` | 空 | 密钥环境变量名；进程环境中的值优先 |
| `temperature` | `0.1` | 0–2 |
| `max_tokens` | `1024` | 1–131072 |
| `timeout_seconds` | `30` | 1–600，单次 HTTP 调用超时 |
| `max_steps` | `4` | 1–12，内层 Agent Runner 的模型步数上限 |
| `planning_mode` | `auto` | `auto` / `tool_call` / `rule` |
| `disable_thinking` | `false` | 注入 Qwen3 `/no_think` 软开关 |
| `stop` | `[]` | 停止词，如 `["<|im_end|>", "<|im_start|>"]` |
| `model_call_timeout_seconds` | `60.0` | 0.1–600，单次模型调用预算 |
| `tool_call_timeout_seconds` | `30.0` | 0.1–600，工具调用预算 |
| `turn_timeout_seconds` | `120.0` | 0.1–1800，整轮请求预算 |

## 配置文件与环境变量

- 模型配置默认读取 `runtime/runtime-config.json`；Web 控制台 可用 `--config-path` 覆盖，语音入口可用 `--model-config-path` 指定模型配置。
- 语音配置默认依次查找 `$MECHDIAGBOT_VOICE_CONFIG`、`runtime/voice-config.json`、`config/voice-config.json`，详见 [语音交互](voice.md)。
- 启动时会加载环境文件：依次尝试 `$MECHDIAGBOT_ENV_FILE`、`./.env`、`./config/.env`。真实环境变量始终优先，空值会被忽略；文件中的 `export` 前缀和引号会被清理。
- 密钥建议通过 `api_key_env` 引用环境变量名，配置文件只保存引用，不保存明文。

## Web 控制台

`uv run python run.py ui` 启动零依赖本地 Web 控制台（默认 `http://127.0.0.1:8765/`），支持对话、事件流查看、场景切换/推进、多模型档位与 MCP/插件配置编辑（每个模型档位独立配置 `provider`、`disable_thinking`、`stop`、超时等参数）。

控制台启动时不预绑定任何设备：点击左侧“工作台”是未接入设备的通用助手，可直接问答（不读取遥测、不暴露设备工具）；点击左侧设备列表中的一台设备，则接入该设备的实时状态、设备会话与诊断能力。即使已在设备工作台，点击“工作台”也会断开设备回到通用助手；刷新页面同样回到未接入状态。语音入口与网页连续会话见 [语音交互](voice.md)。

常用启动参数：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--host` / `--port` | `127.0.0.1` / `8765` | 监听地址与端口 |
| `--event-path` | `runtime/debug-events.jsonl` | 审计事件文件 |
| `--config-path` | `runtime/runtime-config.json` | 模型与 MCP/插件配置 |
| `--voice-config-path` | `runtime/voice-config.json` | 网页语音配置 |
| `--scenario` / `--phase` | 无 / `0` | 启动确定性故障场景及初始阶段 |

### 主要接口

| 接口 | 说明 |
|---|---|
| `GET /api/health` | 健康检查 |
| `GET /api/state` | 运行时状态（模型适配器、能力清单等）；省略 `machine_id` 时返回通用会话状态 |
| `GET /api/events` | 读取审计事件流 |
| `GET /api/simulations` / `/api/machines` | 场景目录 / 设备列表 |
| `GET /api/config` | 读取运行时配置 |
| `POST /api/turn` | 发送一轮对话；`machine_id` 为空表示未接入设备的通用问答 |
| `POST /api/remember` | 写入显式记忆 |
| `POST /api/session/delete` | 清除会话 |
| `POST /api/config/model/save` `/activate` `/delete` | 新增/更新、启用、删除模型档位 |
| `POST /api/config/model` | 写入当前档位（v1 单模型接口，保留兼容） |
| `POST /api/config/mcp` `/plugin` | 保存配置（对应 `/delete` 接口删除） |

语音相关接口（状态、转写、合成与连续会话）见 [语音交互](voice.md#http-接口)。

切换或修改**正在使用**的档位会热重载模型适配器（无需重启进程）；重载失败时自动回滚到上一份可用配置，坏配置既不会拖垮控制台，也不会留下无法启动的文件。编辑未启用的档位只写盘，不触碰运行中的适配器。

UI 静态资源在 [ui/](../src/mechdiagbot/ui/)（`index.html` / `app.js` / `style.css`）。远程分享可用 [scripts/cloudflare-tunnel.sh](../scripts/cloudflare-tunnel.sh)：`quick` 模式走临时隧道，`named` 模式需要 `CLOUDFLARE_TUNNEL_TOKEN`，生产环境建议命名隧道 + Access 访问策略。

### MCP 与插件配置

MCP Server 字段：

| 字段 | 说明 |
|---|---|
| `id` / `name` | 配置标识与显示名 |
| `transport` | `streamable_http` / `sse` / `stdio` |
| `endpoint` | 远程传输必填 |
| `command` / `arguments` | `stdio` 传输必填 / 启动参数 |
| `env_keys` | 需要从环境变量注入的密钥名 |
| `tool_allowlist` | 允许暴露的工具，默认 `["*"]` |
| `enabled` | 是否启用；保存后状态为 `configured`，由宿主校验并加载 |

插件字段：

| 字段 | 说明 |
|---|---|
| `id` / `name` / `version` | 配置标识、显示名与版本 |
| `reference` | 入口引用，格式 `package.module:factory` |
| `config` | 传给插件的 JSON 对象 |
| `enabled` | 是否启用；同样先保存为 `configured` |

插件契约、加载与卸载规则见 [插件系统](plugins.md)。

## IM 渠道接入

所有渠道适配器实现 `MessageChannel`（`handle_update` + `send_text`），经 `ChannelBridge` 接入 `AgentLoop`。会话隔离策略：`session_id = channel:chat_id`，`operator_id = channel:sender_id`，历史不会在用户之间泄漏；`machine_id` 可以是固定设备，也可以传入一个按消息动态解析的函数。

| 渠道 | 类 | 说明 |
|---|---|---|
| QQ | `OneBotV11Channel` | OneBot v11 HTTP 反向事件，群聊/私聊，免 SDK |
| 微信 | `WeChatWebhookChannel` | 企业微信机器人 webhook / 自建网关（可注入自定义发送器 sender） |
| Telegram / Discord / Slack / 飞书 / 钉钉 | 对应 Channel 类 | webhook 出站 + `WebhookServer` 入站 |

`WebhookServer` 是零依赖的 JSON webhook 服务端，把 `/qq`、`/wechat` 等任意路径路由到渠道适配器；默认只绑定 `127.0.0.1`，暴露公网前必须在反向代理层加认证与 TLS。

QQ 接入示例：

```bash
ONEBOT_API_URL=http://127.0.0.1:5700 \
ONEBOT_TOKEN=... \
MECHDIAGBOT_MACHINE_ID=cat-306-demo \
MECHDIAGBOT_CONFIG_PATH=runtime/runtime-config.json \
uv run python scripts/qq-channel.py
```
