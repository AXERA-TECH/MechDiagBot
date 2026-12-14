# 系统架构

> 返回 [README](../README.md) · 深入设计见 [设计决策与边界](design-decisions.md)。

## 架构总览

![MechDiagBot 架构总览](../image.png)

主链路遵循"**接入 → Turn 边界 → 计划 → 逐步执行 → 响应投递**"：

**用户请求 → AgentLoop（实时 MachineSnapshot）→ TaskOrchestrator → TaskPlanner 生成 TaskPlan → PlanExecutor（PolicyEngine 检查 → CapabilityRegistry 调度 → Provider 执行 → 收集 Artifact）→ AssistantResponse → 渠道投递**

普通请求由 `TaskPlanner` 生成新的 `TaskPlan`；确认请求沿用同一 Session 中暂存的计划，以 `approved=true` 重新执行。待确认计划绑定**发起人、设备与生成时的设备状态签名**，默认 5 分钟有效：换人确认、换设备确认、设备状态变化、超时、取消或发起新请求都会阻止旧计划执行，并写入 `approval/requested`、`approval/confirmed`、`approval/operator_mismatch`、`approval/state_changed`、`approval/expired`、`approval/superseded` 等审计事件。确认回复采用完整短语匹配（"确认 / 确认执行 / 同意 / yes / proceed"），否定或取消语义优先识别。实时遥测是设备状态的权威来源，会话历史与长期记忆仅作上下文提示。

## 分层职责

| 层 | 目录 | 职责 | 关键类型 |
|---|---|---|---|
| 领域层 | [domain/](../src/mechdiagbot/domain/) | 端口与纯数据模型，无任何实现细节 | `MachineTelemetryPort`、`KnowledgePort`、`LanguageModelPort`、`CapabilityDescriptor`、`Artifact` |
| 应用层 | [application/](../src/mechdiagbot/application/) | 循环、编排、策略、上下文与生命周期 | `AgentLoop`、`TaskOrchestrator`、`PolicyEngine`、`BoundedAgentRunner`、`CapabilityRegistry`、`PluginManager` |
| 适配层 | [adapters/](../src/mechdiagbot/adapters/) | 端口的具体实现，可整体替换 | `OpenAICompatibleModel`、`ScenarioTelemetry`、`JsonlEventStore`、内置能力 Provider |
| 接入层 | [channels/](../src/mechdiagbot/channels/) | 各 IM 平台的收/发适配 | `OneBotV11Channel`、`WeChatWebhookChannel`、`WebhookServer`、`ChannelBridge` |
| 语音层 | [voice/](../src/mechdiagbot/voice/) | 可选实时语音链路：唤醒、VAD、录音、ASR/TTS 客户端 | `VoiceLoop`、`SherpaOnnxWakeDetector`、`EnergyVad`、`QwenAsrClient`、`VoxCpmClient` |

## 文件目录

```text
src/mechdiagbot/
├── domain/              # 端口与核心模型，无外部依赖
│   ├── ports.py         # 遥测 / 知识 / 会话 / 记忆 / 模型 / 事件 / 语音 / 追踪端口
│   ├── models.py        # Utterance、MachineSnapshot、TurnRecord、DomainEvent …
│   ├── capabilities.py  # CapabilityDescriptor、Artifact、CapabilityResult
│   └── plans.py         # TaskStep、TaskPlan、StepResult
├── application/         # 编排与策略
│   ├── loop.py          # AgentLoop：外层循环、会话锁、超时、持久化
│   ├── orchestration.py # TaskPlanner / PlanExecutor / PolicyEngine / TaskOrchestrator
│   ├── runner.py        # BoundedAgentRunner：有界内层循环
│   ├── capabilities.py  # CapabilityRegistry + Schema 校验
│   ├── context.py       # ContextBuilder：有界上下文组装
│   ├── tools.py         # ToolRegistry：只读白名单工具
│   ├── plugins.py       # PluginManager / PluginContext / ServiceRegistry
│   ├── query.py         # DeterministicQueryService：确定性快速通道
│   ├── approvals.py     # 审批绑定、计划摘要、确认/取消回复解析
│   ├── intent.py        # 否定/疑问/启停意图识别（规划器与执行器共用）
│   ├── voice.py         # VoiceGateway：语音边界
│   ├── events.py        # EventRecorder：审计事件记录
│   └── tracing.py       # Tracer / TraceNode 端口实现与 span() 上下文管理
├── adapters/            # 端口实现（可替换）
│   ├── model.py         # DemoRuleBasedModel / OpenAICompatibleModel
│   ├── telemetry.py     # InMemoryTelemetry（4 台内置设备）
│   ├── simulation.py    # 3 个确定性故障场景 + ScenarioTelemetry
│   ├── knowledge.py     # InMemoryKnowledge：故障码加权检索
│   ├── memory.py        # JsonlSessionStore / JsonlMemoryStore
│   ├── capabilities.py  # 9 个内置能力 Provider
│   ├── control.py       # SimulatedMachineControl：机器控制占位执行器
│   ├── tools.py         # MachineStatusTool / ManualSearchTool：只读诊断工具
│   ├── plugins.py       # 内置插件：mechdiagbot.readonly-equipment-tools
│   ├── speech.py        # Utf8TestRecognizer / Utf8TestSynthesizer：语音端口桩实现
│   ├── tracing.py       # LangfuseTracer / TracedLanguageModel / RecordingTracer
│   ├── runtime_config.py # 原子 JSON 配置存储与校验
│   └── events.py        # JsonlEventStore
├── channels/            # QQ / 微信 / Telegram / Discord / Slack / 飞书 / 钉钉 + WebhookServer
├── voice/               # 精简语音链路（可选依赖）：唤醒 → VAD → Qwen ASR → Agent → VoxCPM2
│   ├── config.py        # voice-config.json + 环境变量覆盖
│   ├── pcm.py           # s16le 分帧、流式重采样、WAV 读写
│   ├── vad.py           # 自适应能量 VAD 与语音分段
│   ├── wake.py          # sherpa-onnx 本地唤醒词
│   ├── asr.py           # Qwen /v1/audio/transcriptions 客户端
│   ├── tts.py           # VoxCPM2 /v1/audio/speech 客户端与分句
│   ├── audio.py         # sounddevice 麦克风/扬声器、WAV 输入输出
│   ├── player.py        # 分句流式合成与播放
│   ├── loop.py          # 实时语音循环
│   ├── web.py           # 网页语音的转写/合成服务封装
│   ├── ws.py            # 标准库最小 WebSocket（连续语音会话）
│   ├── stream.py        # 语音会话：服务端 VAD 断句 + JSON 事件
│   └── __main__.py      # run.py voice 入口
├── ui/                  # Web 控制台静态资源（含 voice-worklet.js 采集）
├── bootstrap.py         # 组合根：build_demo_app()
├── __main__.py          # run.py cli 入口
└── debug_ui.py          # run.py ui 入口
config/                  # runtime-config（含 AX8860 模板）、voice-config 模板与 cloudflared 配置模板
docs/system-architecture.md # 分层、文件目录、编排与能力
docs/design-decisions.md    # 设计约束、边界与策略
models/                  # download_kws_model.sh 下载的本地唤醒模型（已 gitignore）
scripts/                 # qq-channel.py、cloudflare-tunnel.sh、download_kws_model.sh
tests/                   # 自动化校验用例（覆盖核心流程）
run.py                   # uv 工作流入口：cli / ui / voice
uv.lock                  # uv 依赖锁文件（uv sync 使用）
```

## 任务编排

请求先由 Planner 拆解成 `TaskPlan`（一个小的步骤依赖 DAG），再由 `PlanExecutor` 按依赖顺序执行。典型步骤链：

```text
observe → retrieve → infer → propose → approve → act → verify
```

- **ToolCallingTaskPlanner**（默认路线）：把所有已启用能力的名称、描述与输入 Schema 映射为模型可用的 Function Tools，由 LLM 挑选完成请求所需的最小工具集合并给出参数；这些调用先转换为顺序依赖的 `TaskStep` DAG。模型无响应、未选择任何能力或返回未知工具时，自动退回规则规划器。
- **RuleBasedTaskPlanner**（离线路线）：基于关键词与能力注册表的 `auto_select` / `trigger_terms` 发现机制分解请求，无模型也完整可用。
- 例如"查看当前状态，查询 E123 手册，给出方案，确认后停机"会形成：

```text
telemetry.read → telemetry.summarize → knowledge.search
→ diagnostic.agent → action.propose → 审批门 → machine.control → verify.state
```

## 上下文与记忆

四类信息严格分离处理，共同进入 `ContextBuilder`：

```text
MachineTelemetryPort ──▶ MachineSnapshot（当前权威事实）
SessionStorePort    ──▶ 最近 8 轮会话 Turn + 可选外部摘要
MemoryPort          ──▶ 按机器/操作员隔离的显式记忆
EventStorePort      ──▶ 不可变审计事件，不会自动回填进 Prompt
                            │
                     ContextBuilder（字符预算 12,000，逐层裁剪）
                            │
                     BoundedAgentRunner
```

- 超预算时优先丢弃最早的历史对话，系统规则与当前机器快照始终保留
- 记忆按机器/操作员隔离，标注为"非权威设备状态"，不覆盖实时遥测
- 模型不能自主写入长期记忆：`remember()` 只接受受信任流程校验过的 `MemoryRecord`；`clear_session()` 只清会话历史与摘要，显式记忆不受影响

## 能力系统

所有可扩展能力实现统一的 `CapabilityProvider` 契约：

```text
CapabilityProvider
  ├── descriptor   名称、版本、Schema、风险、来源、触发词、消费/产出类型
  ├── execute()    执行并返回 CapabilityResult（含 Artifact）
  ├── startup()    可选启动钩子，由 Registry 调用且保证只调用一次
  ├── shutdown()   可选关闭钩子，应用关闭时全部执行
  └── health()     可选健康检查
```

`CapabilityRegistry` 负责注册、启停、按归属方（owner）卸载、Schema 校验、超时与机型适配检查；`enabled` 与 `started` 独立——注册不建立连接，`start_all()` 或首次执行前才真正启动。`model_selectable=False` 的能力（管道步骤、确定性回答、niche 观察器）保持可用但不进入模型工具菜单，让边缘小模型面对更短的工具列表。

步骤之间不传递任意 Python 返回值或拼接文本，而是传递带来源的 `Artifact`：

```text
Artifact
  ├── artifact_type      领域含义（如 machine_snapshot、indicator_report）
  ├── data               载荷
  ├── source_capability  产生者
  ├── confidence         置信度
  ├── provenance         来源说明（传感器 / 操作员 / 手册）
  └── observed_at        观测时间
```

Planner 无 `if capability == ...` 硬编码分支：Provider 通过 `auto_select` + `trigger_terms` 声明发现条件。如操作员说"指示灯亮、报警声响"，`observation.user_report` 自动生成置信度 0.5 的 `indicator_report` 与 `audio_alarm_report`；未来接入真实传感器后，注册相同领域含义、更高置信度的 Provider 即可自动插入证据链，无需改 Planner。

### 内置能力清单

| 能力 | kind | 说明 | 关键属性 |
|---|---|---|---|
| `telemetry.read` | observe | 读取本轮权威设备快照 | 产出 `machine_snapshot` |
| `telemetry.summarize` | infer | 生成可读状态摘要 | 对用户可见 |
| `observation.user_report` | observe | 采集操作员报告的视/听症状 | `auto_select`，置信度 0.5，非权威 |
| `knowledge.search` | retrieve | 按机型/故障码检索本地手册 | `auto_select`（故障/问题触发词），产出 `knowledge_evidence` |
| `response.compose` | summarize | 简单事实的确定性快速通道 | 不经过生成模型 |
| `diagnostic.agent` | infer | 汇聚证据生成有界诊断 | 超时绑定整轮预算 `turn_timeout_seconds`（默认 120s），内部调用 `BoundedAgentRunner` |
| `action.propose` | propose | 生成操作员审阅的处置方案 | 消费 `diagnostic_assessment` |
| `machine.control` | act | 经 Safety Gateway 改变设备状态 | 风险 critical，需审批，当前为占位执行器 |
| `verify.state` | verify | 动作后重新读取遥测并复核 | 消费 `action_result`，产出 `verification_report`，对用户可见但不进入模型工具菜单 |

带副作用的能力由 `PolicyEngine` 执行前校验：未获批准一律返回 `approval_required`，计划按 Session 暂存，用户回复"确认 / 同意 / yes / proceed"后以 `approved=true` 重跑。审批本身还绑定发起人、设备与设备状态签名并带 TTL（默认 5 分钟）；否定回复优先，"我不确认，请不要执行"不会触发执行。`machine.control` 由 `SimulatedMachineControl` 占位执行器承接：`apply()` 返回 `ControlOutcome`，确认后携带新 `MachineSnapshot` 写回内存遥测；未接入执行器（如场景回放模式）时默认拒绝写入。动作完成后，规则规划器与 Tool Calling 规划器都会自动追加 `verify.state`：它重新读取实时遥测，与 `action_result` 的预期状态比对，读数不一致时在"复核结果"中明确提示人工检查。该执行器也会拒绝否定语气、疑问句与同时包含启动/停止的冲突指令。
