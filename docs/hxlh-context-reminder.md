# hxlh Freehand Fork：上下文不足提醒

## 维护和交付

只服务 Kettu → freehand-acp → Embedded Agent。宿主机 CLI、Kettu UI、MCP 转发和记忆 Hook 不变。
官方 `v0.1.5`（50ffa88）→ `hxlh-main` → `feature/context-reminder`。本地 worktree 与原仓库共享分支，
不改官方 `main`。测试后审查合入 `hxlh-main`，后续从上游稳定标签合并升级，不跟踪开发版。

由维护者创建自己的 GitHub Fork、推送分支并发布标签（如 `v0.1.5-hxlh.1`）。保留官方 remote，
另加个人 remote。不要把开发工作区路径、浮动分支或假设的远端地址写入生产依赖。
另行在 freehand-acp 的 pyproject.toml 中将 freehand-ai Git URL 换成个人 Fork 的发布标签，
更新 uv.lock 并核对锁定 SHA。包名和 `freehand.runtime.agent.Agent` 接口不变。
在新隔离环境以 `uv sync --frozen` 安装并跑 ACP 测试，核对模块路径、提交、恢复会话和工具循环。
确认后切换 Kettu 的 ACP 启动路径并重启，回滚时恢复旧环境和启动配置。不要设置 FREEHAND_ACP_FREEHAND。

## 配置和行为

提醒默认关闭。以下为 Kettu 推荐配置，写入会话 config.json 的字段（全局设置用于创建新会话）：

```json
{
  "context_reminder": {
    "enabled": true, "warning_ratio": 0.90, "critical_ratio": 0.98,
    "reset_ratio": 0.85, "repeat_interval": 5
  },
  "compaction": {
    "enabled": false,
    "fallback_on_threshold": false,
    "fallback_on_overflow": true
  }
}
```

Kettu 的 ACP 进程可设置 FREEHAND_CONTEXT_REMINDER=1 或 0，及 FREEHAND_CONTEXT_WARNING_RATIO、
FREEHAND_CONTEXT_CRITICAL_RATIO（小数比例），覆盖会话配置。warning_ratio 设为 null 只保留紧急提醒。
普通提醒间隔按运行时 turn 计，紧急提醒每次发送；低于 reset_ratio 清除冷却。未知窗口不发。

在 run_turn 主循环中，加载编辑和工具结果、执行原有压缩和进度提示后，在普通模型请求前用
append_note 提醒。不改变系统提示，不向摘要请求注入，不强制模型编辑。记录用量和级别，不记正文。
复用 compaction 的实际输入基准加增量估算；历史或请求改变时回退到估算，不能保证服务端接受请求。

两级提醒共用英文空间不足提示、预计用量及 `prompt.md` 原文，不指定摘要方式、保留轮数或裁剪目标。
旧配置的 `target_ratio` 仍可读取，但不再写入提示词。

## 两种兜底独立控制

两个布尔开关均默认 `true`，未配置时兼容 v0.1.5。它们只控制框架摘要，不禁用模型自行编辑。

- `fallback_on_threshold`：仅在 `compaction.enabled=false` 时生效。默认在估算输入超过
  `context_window - reserve_tokens` 时尝试摘要。300k 窗口默认超过 283616 即可能先于 98% 提醒压缩。
  设为 `false` 跳过这条路径，不必缩小预留空间。若显式开启自动摘要，仍按其正常阈值执行。
- `fallback_on_overflow`：独立于 `enabled`。当普通请求返回可识别的上下文溢出错误时，
  允许尝试一次强制摘要并在成功后重试。关闭、无法摘要、摘要失败或重试仍溢出时返回 `context_full`。
  本地用量越过 100% 不代表服务端已报错，不会单凭这个数值启动溢出兜底。

推荐配置下，300k 窗口估算达到 270000 时普通提醒，达到 294000 时紧急提醒；
只有服务端报溢出时框架才尝试摘要。单次工具结果可能直接超过服务端上限，使提醒无法送达。
若希望完全禁止框架摘要，将 `enabled` 及两个兜底开关均设为 `false`。
