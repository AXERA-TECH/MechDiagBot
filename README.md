# MechDiagBot（设备诊断智能体）

MechDiagBot 是面向工程设备现场的离线诊断智能体。操作员用自然语言即可完成设备状态查询、故障诊断与处置建议；方案经确认后执行，执行后自动复核，全过程在设备侧闭环，数据不出场。

https://github.com/user-attachments/assets/58743766-163b-4be5-8755-bbe591b2e75d

## 项目背景

工程设备现场运维长期依赖“老师傅经验 + 纸质手册 + 专家到场”，响应慢、资料难查、经验难沉淀；矿山与工地网络不稳定，云端方案也常受限制。MechDiagBot 把“问状态、查故障、给方案”放到设备侧，通过常用 IM 或语音入口使用，适用于现场运维、机队管理、新人带教与远程支持。

## 文档导航

| 文档 | 内容 |
|---|---|
| [快速开始](#快速开始) | 环境、CLI、Web 控制台、语音与故障场景 |
| [配置与接入](docs/configuration.md) | 模型接入、runtime-config、Web 控制台 API、IM 渠道 |
| [语音交互](docs/voice.md) | 语音链路、CLI 参数、网页连续会话、配置与语音网关 |
| [插件系统](docs/plugins.md) | 插件契约、生命周期、配置驱动加载与内置插件 |
| [系统架构](docs/system-architecture.md) | 分层职责、文件目录、任务编排、上下文与能力清单 |
| [设计决策与边界](docs/design-decisions.md) | 技术选型、设计约束、审批策略、视觉扩展与路线图 |
| [AX8860 部署](docs/ax8860-deployment.md) | Qwen3.5-9B + llama.cpp 板端部署与验证 |

## 核心特性

- **问状态**：读取实时遥测快照；简单事实查询走确定性快速通道，不经过生成模型。
- **查故障**：按机型/故障码检索本地手册，结论附出处与置信度。
- **给方案**：`action.propose` 生成待审阅方案；审批绑定发起人、设备与设备状态签名。
- **执行与复核**：`machine.control` 执行后由 `verify.state` 重新读取遥测并比对结果。
- **多入口**：CLI、Web 控制台、QQ / 微信 / Telegram / Discord / Slack / 飞书 / 钉钉，以及实时语音。
- **可替换**：六边形架构、DAG 编排、Artifact 证据链与插件系统；无模型配置时使用内置规则模型。

## 系统架构

![MechDiagBot 架构总览](image.png)

**用户请求 → AgentLoop（实时 MachineSnapshot）→ TaskOrchestrator → TaskPlanner 生成 TaskPlan → PlanExecutor（PolicyEngine 检查 → CapabilityRegistry 调度 → Provider 执行 → 收集 Artifact）→ AssistantResponse → 渠道投递**

详见 [系统架构](docs/system-architecture.md)；设计取舍与边界见 [设计决策与边界](docs/design-decisions.md)。

## 快速开始

### 1. 环境准备

推荐 [uv](https://docs.astral.sh/uv/)；`uv.lock` 已提交，依赖解析结果可复现。

```bash
uv sync                     # 核心零依赖
uv sync --extra voice       # 语音：numpy + sounddevice
uv sync --extra voice-wake  # 本地唤醒：额外 sherpa-onnx + pypinyin
uv sync --extra tracing     # Langfuse 追踪
```

引擎直接从源码运行，入口为 [run.py](run.py)。

### 2. CLI 与 Web 控制台

```bash
uv run python run.py        # 终端对话；无模型配置时使用内置规则模型
uv run python run.py ui     # Web 控制台：http://127.0.0.1:8765/
```

Web 控制台支持对话、事件流、场景切换/推进、模型档位与 MCP/插件配置编辑；启动后默认未接入设备，点击左侧设备进入对应工作台。接口、模型配置与 IM 接入见 [配置与接入](docs/configuration.md)。

### 3. 语音交互（可选）

ASR/TTS 作为独立的 OpenAI 兼容 HTTP 服务运行，MechDiagBot 只负责唤醒、VAD、录音、转写与播报。完整依赖、服务配置、CLI 参数与网页连续会话见 [语音交互](docs/voice.md)。

```bash
./scripts/download_kws_model.sh
cp config/voice-config.example.json runtime/voice-config.json
uv run python run.py voice
```

### 4. 故障场景

```bash
uv run python run.py ui --scenario hydraulic-pressure-drift
uv run python run.py ui --scenario coolant-overheat --phase 2
uv run python run.py ui --scenario fuel-and-service-due
```
