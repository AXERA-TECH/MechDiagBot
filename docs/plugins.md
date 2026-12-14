# 插件系统

> 返回 [README](../README.md) · 相关：[配置参考](configuration.md) · [系统架构](system-architecture.md)

## 插件契约

插件实现 `Plugin` 协议，由 `PluginManager` 统一管理加载、依赖检查、资源归属与卸载：

```python
from mechdiagbot.application.plugins import PluginContext, PluginManifest

class MyPlugin:
    manifest = PluginManifest(
        name="my.capability-plugin",   # 全局唯一；也是资源归属方 owner
        version="1.0.0",
        description="Example capability plugin",
        dependencies=(),               # 依赖的插件名，未加载则拒绝加载
    )

    def register(self, context: PluginContext) -> None:
        knowledge = context.services.require("knowledge")
        context.capabilities.register(
            MyProvider(knowledge),
            owner=self.manifest.name,   # 卸载时按 owner 回收
        )

    def shutdown(self, context: PluginContext) -> None:
        ...
```

`PluginManifest` 字段：

| 字段 | 说明 |
|---|---|
| `name` | 全局唯一标识，同时作为工具/能力的归属方 |
| `version` | 插件版本 |
| `description` | 描述 |
| `dependencies` | 依赖的插件名元组；加载时全部必须已加载 |

`PluginContext` 向插件暴露宿主资源：

| 字段 | 说明 |
|---|---|
| `tools` | `ToolRegistry`，注册只读诊断工具 |
| `capabilities` | `CapabilityRegistry`，注册能力 Provider（可选） |
| `services` | `ServiceRegistry`，按名称获取或注册共享服务 |
| `events` | `EventRecorder`，写入审计事件 |
| `config` | 来自 `runtime-config.json` 的插件配置对象 |

`ServiceRegistry` 的 `register()` 默认拒绝重复名称，`replace=True` 才会覆盖；`require()` 在服务缺失时抛出 `LookupError`。

## 生命周期

`PluginManager` 提供两条加载路径：

- `load_sync(plugin)`：同步插件，供非异步组合根使用；`register()` 返回可等待对象时报错。
- `load(plugin)`：异步加载，支持 `register()` 返回协程；成功后写入 `plugin/loaded` 审计事件。

加载失败会回滚：注销该 owner 注册的工具与能力；异步加载路径还会关闭已启动的能力 Provider。加载重名插件、依赖缺失都会在注册前拒绝。

卸载规则：

- 仍有其他插件依赖它时拒绝卸载，并列出依赖方；
- 先调用插件自身的 `shutdown()`，再由 Registry 关闭该 owner 的能力 Provider，最后注销工具与能力并移除记录；
- 写入 `plugin/unloaded` 审计事件；
- `PluginManager.shutdown()` 按加载的逆序卸载全部插件。

宿主还可以通过入口点组 `mechdiagbot.plugins` 发现已安装插件。生产环境应使用显式白名单，而不是无条件加载全部入口点。

## 配置驱动加载

`runtime-config.json` 中的 `plugins` 是声明，不会在文件加载时自动执行；宿主校验后按 `reference` 解析并加载：

```json
{
  "id": "plugin-1",
  "name": "my-plugin",
  "version": "1.0.0",
  "reference": "my_package.module:factory",
  "config": { "threshold": 0.8 },
  "enabled": false
}
```

- `reference` 必须形如 `package.module:factory`，由 `PluginManager.load_object()` 解析；目标可以是类、工厂函数或插件实例。
- `config` 必须是 JSON 对象，原样放入 `PluginContext.config`。
- 保存后状态为 `configured`；只有宿主完成校验并调用加载后，插件才真正生效。
- Web 控制台只负责保存这些声明，不会自动执行插件；生产组合根应校验后用 `load_object()` / `load()` 接入。
- `enabled=false` 表示仅保存声明，不参与运行。

加载示例：

```python
manager = PluginManager(context)
plugin = manager.load_object("my_package.module:factory")
await manager.load(plugin)
```

## 内置插件

仓库内置 `mechdiagbot.readonly-equipment-tools`，作为内置实现展示“工具不再需要写在组合根里”：

- 通过 `context.services.require("knowledge")` 获取本地知识库；
- 注册 `MachineStatusTool`（读取设备状态）与 `ManualSearchTool`（检索本地手册）；
- 两个工具都以 `owner=self.manifest.name` 归属插件，插件卸载时一并移除；
- 工具保持只读，不暴露设备控制能力。

内置插件实现位于 [adapters/plugins.py](../src/mechdiagbot/adapters/plugins.py)，组合根在 [bootstrap.py](../src/mechdiagbot/bootstrap.py) 中加载。

## 资源归属与边界

- 插件注册的任何工具、能力或服务都应显式标注 owner；`PluginManager` 以 manifest 名作为统一归属方。
- 能力 Provider 的 `startup()` 由 `CapabilityRegistry` 调用且保证只调用一次；卸载时先 `shutdown_owner()` 再移除，避免留下后台资源。
- 插件不应直接修改 `AgentLoop` 或 `PlanExecutor`；扩展通过 Provider、Tool 与 Service 注册完成。
- 卸载采用“先关闭、后注销”：即使某个关闭钩子失败，也会继续清理其余资源，再把错误抛给调用方。
