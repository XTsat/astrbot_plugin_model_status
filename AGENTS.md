# AGENTS.md — astrbot_plugin_model_status（模型状态检测）

> 本文件是任何 AI 编码代理（agent）进入本项目时的**必读入口**：身份、必须遵守的硬规则、细则索引。规范正文按主题外置在 `docs/`，**动手前按索引读对应页**（不在自动注入范围内，`read` 打开）。
> 适用项目：`astrbot_plugin_model_status`（展示名「模型状态检测」，AstrBot 插件，Python）。
>
> **模板版本**：v0.3.2（2026-12-03） —— 本行标记本文件对应的 `astrbot-plugin` 模板版本。回填项目内容时**不要改动本行**；只有从上游合并到新版本时才把它更新为合并到的版本。
> **来源**：本文件是 [agent-templates](https://github.com/XTsat/agent-templates) 的 `templates/astrbot-plugin/AGENTS.md` 副本，最新版见该仓库 `main` 分支；本项目已回填插件名、命令前缀、目录结构与特有约定。
> 用户说「更新 AGENTS」时：拉取来源模板最新版 → 跑上游 `tools/sync-check.sh <本项目路径>` 拿缺失清单（版本号一致 ≠ 正文齐全，核对同目录 `check-anchors.txt`）→ 与本地逐节比对（**含 `docs/` 各细则页**）→ 合并（保留本项目已回填的插件名、命令前缀、目录结构与项目特有约定）→ 展示 diff 与改动清单，等用户确认后落盘，并把头部「模板版本」改为合并到的版本。**`docs/` 必须整个带走**——缺页 = 那一类规则静默失效。**禁止整文件覆盖**。

---

## 1. 项目概览

**本项目**：`astrbot_plugin_model_status`（展示名「模型状态检测」），在 AstrBot WebUI 与聊天中检测所有已配置模型提供器的可用性，包含四块能力：

- **WebUI 检测面板**（`pages/status/`）：卡片式展示全部提供器，支持单个/全部并发检测，SSE 流式刷新。
- **持续检测**：可选定时检测，记录历史，展示 24h/7d 可用率与 7 天状态时间线。
- **连续失败通知**：连续失败达阈值自动通知管理员/自定义目标，支持冷却、免打扰（DND）、恢复通知。
- **聊天命令** `/模型状态`（别名 `ms` / `modelstatus`）：以图片（Pillow → `html_render` → 文本降级）返回检测报告。

要求 AstrBot `>= 4.24.2`（插件 Pages 机制于 v4.24.2 引入）。核心文件清单、目录树、架构风格与各层职责见 [`docs/structure.md`](docs/structure.md)。

## 2. 目录结构与架构

本项目**固定采用「单文件风格」**：全部后端逻辑在 `main.py`（约 1800 行，已越过 1500 行经验阈值）——继续增长时先在下一次大改前与用户确认是否拆分，**未确认前不得擅自拆包**。分区顺序、新增文件放哪、两种风格的取舍见 [`docs/structure.md`](docs/structure.md)。硬约束：依赖方向单向（`main.py → core → utils / domain`），`domain` 不依赖任何人（本项目尚未分层，拆分后生效）。

## 3. 技术栈与依赖

Python **3.12+**（AstrBot ≥ v4.14.7 的运行要求）。本项目**不声明 `requirements.txt`**：Pillow 惰性 import（失败即降级），Playwright 不直接 import（渲染走 `self.html_render`）。依赖只进 `requirements.txt`、复杂依赖惰性 import；禁止无关依赖，禁止把日志库写进 `requirements.txt`。细则见 [`docs/code.md`](docs/code.md)。

## 4. 核心代码规范

硬规则（不可让步，细则见 [`docs/code.md`](docs/code.md)）：

- **日志唯一来源** `from astrbot.api import logger`：禁止 `import logging` / `logging.getLogger(...)`（含「SDK 缺失时退回标准库」这类降级分支），禁止 `loguru` 等第三方日志库；日志必须带 `[{PLUGIN_NAME}]` 前缀。
- **类型**：函数签名全量注解；禁止 `Any`；禁止 `# type: ignore`。
- **并发**：禁止阻塞事件循环；渲染/计算重活走 `asyncio.to_thread` 或子进程。
- **视图**：页面对后端只走 bridge，禁止裸 `fetch` / `new EventSource`（沙箱 iframe 里必然 401）。
- **错误**：外部 IO 必须 try/except 并记录日志；禁止静默吞异常、禁止空 `except: pass`。

命名、类型细节、注释、错误处理与降级、并发写法、回复消息、权限、指令注册示例、配置读取模式：见 [`docs/code.md`](docs/code.md)；PR 描述另见 [`docs/notes.md`](docs/notes.md)。

本项目特有的 Web API 与前端约定（新增/改动端点前必读）：

- 全部 HTTP 端点在 **Web API 分区**用 `context.register_web_api()` 注册，路径统一 `f"/{PLUGIN_NAME}/{action}"`，不写字面量插件名；返回 `json_response(data)` / `error_response(msg, status_code=...)`，流式（SSE）用 `stream_response(gen())`。
- SSE 帧固定三种：`{"type": "start", "total": N}` → `{"type": "result", "provider": {...}}` → `{"type": "done", "ok": N, "fail": N, "total": N}`；所有 `json.dumps` 必须 `ensure_ascii=False`。
- 现有 12 个端点（新增前先核对是否重名）：`list`、`test`、`test_all`、`disable`、`failure_status`、`failure_reset`、`notify_config`（GET + POST）、`continuous/status`、`continuous/settings`、`continuous/check_now`、`continuous/history`。
- 端点新增/改名/改返回结构 → 同步 `pages/status/` 调用方 + README「功能」「指令」描述。
- 前端现状是 `pages/status/`（模板新标准为 `views/`，两处并存时只认 `views/`，见 [`docs/views.md`](docs/views.md)）：`app.js`（Tab1 模型连通性）与 `history-tab.js`（Tab2 持续检测）各自独立、均按 ES Module 加载；状态值统一 `"ok" | "fail" | "slow" | "unknown" | "running"`；插入 DOM 的外部文本必须经**本文件内**的 `escapeHtml()`（两个文件各维护一份）；颜色/尺寸走 `:root` 与 `[data-theme="dark"]` 的 CSS 变量。
- 页面新增/改名 → 同步 `.astrbot-plugin/i18n/` 的 `zh-CN.json` 与 `en-US.json`。

## 5. 配置与数据文件

- `metadata.yaml` 的字段、`category` 市场分类、改动后的同步动作：见 [`docs/metadata.md`](docs/metadata.md)。
- `_conf_schema.json` 的字段格式、分组与折叠、默认值：见 [`docs/config.md`](docs/config.md)。
- **schema 是扁平字典**：顶层 key 即配置项 key，禁止 `fields`/`schemaVersion` 之类自造外壳——套错外壳 = 一个配置项都不生成，也不报错。
- **用户数据只能落插件数据目录**（本项目经 `Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME`，**不要**改用 `StarTools.get_data_dir`）；**禁止写进插件自身目录**——更新/重装会覆盖插件目录，数据直接丢。现有两个文件：`settings.json`（持续检测设置）、`history.json`（检测历史）。
- 本项目配置对象是 `self.plugin_config`（`dict | None`，来自 `_conf_schema.json`），写入后调 `self.plugin_config.save_config()`；设置读取用 `DEFAULT_SETTINGS` 合并（只保留已知字段，见 [`docs/code.md`](docs/code.md)），检测历史按 `max_records_per_provider` 裁剪后再落盘。
- 写操作持 `asyncio.Lock`（`self._data_lock`），读写用 `encoding="utf-8"` + `ensure_ascii=False`；新增写路径一律先写 `.tmp` 再 replace（`_save_settings` 目前是直接 `write_text`，新增时按原子写法做）。
- 新增或修改配置项必须**三处同步**：`_conf_schema.json` + 代码读取 + README 配置表。
- 依赖新版才有的字段或能力（如 `views` 的 ChatUI target）时，必须在 `metadata.yaml` 的 `astrbot_version` 写下限——旧版对未知字段**静默忽略**，填了不生效且不报错。

## 6. 指令注册与命令清单

指令组 / 子命令 / 事件监听的注册示例、README 命令表格式：见 [`docs/code.md`](docs/code.md)。硬约束：**管理类命令必须加** `@filter.permission_type(filter.PermissionType.ADMIN)`。

本项目只用**单条指令 + 别名**（`@filter.command("模型状态", alias={"modelstatus", "ms"})`），不建 `command_group`；方法名沿用 `cmd_` 前缀。现有 `/模型状态` 无权限限制，所有人可用。

## 7. 文档维护规范（强制）

**未同步 `README.md` 与 `CHANGELOG.md` = 任务未完成。** 细则按主题外置，动手前读对应页：

| 你要做的事 | 先读 |
|---|---|
| 写 / 改 `CHANGELOG.md`（流程、写作视角、版本号时机） | [`docs/changelog.md`](docs/changelog.md) |
| CHANGELOG 分组格式、加粗、破坏性标记、老版本折叠 | [`docs/changelog-format.md`](docs/changelog-format.md) |
| 写 / 改 `README.md`（写作视角、表头与四大板块、双语） | [`docs/readme.md`](docs/readme.md) |
| 写 / 改 `metadata.yaml`（`category` 分类等） | [`docs/metadata.md`](docs/metadata.md) |
| 写 / 改 `_conf_schema.json`（字段、分组折叠） | [`docs/config.md`](docs/config.md) |
| 写 / 改 `views/`（bridge、沙箱、配色、i18n） | [`docs/views.md`](docs/views.md) |
| 写代码（命名、日志、并发、指令、配置读取） | [`docs/code.md`](docs/code.md) |
| 定目录结构、分层、新文件放哪 | [`docs/structure.md`](docs/structure.md) |
| 写 PR 描述 | [`docs/notes.md`](docs/notes.md) |
| 提交信息（type / scope / subject / 正文 / 粒度）、版本号与验证 | [`docs/commit.md`](docs/commit.md) |
| 收尾自查（每次改动 / 提交前 / 按需） | [`docs/checklist.md`](docs/checklist.md) |

**多会话并行**：改 `CHANGELOG.md` / `README.md` 这类共享文件前必须先读取当前内容，只做定位式追加，**严禁整文件覆盖**（会盖掉他人条目）。完整协议见 [`docs/changelog.md`](docs/changelog.md) 的「多会话并行开发」节——**该文件缺失时本句只是残缺提醒，协议本身失效**（上表任一文件缺失同理，`docs/` 须整个带走）。

## 8. 提交与发布流程

- **提交前必须先向用户展示**：待提交文件清单 + `git diff --stat` + **2–3 个候选提交标题**（注明侧重并标出推荐项），用户选定后才 commit。
- **只有用户明确要求时才 commit**；**禁止自动推送**：commit 后停手汇报，不得顺势 push；推送须复述用户本轮原话、展示待推提交（hash + 标题）与目标分支/tag，取得本轮确认后才推；授权一次性，不延续（确认 commit ≠ 授权 push）。
- **版本号只在准备发布时递增**：日常提交不碰 `metadata.yaml` 的 `version`；一次发版汇总多个提交后才确认版本号，并把 `@register`、README 徽章、i18n 等辅助位置同步到同一新号。
- 提交信息的内容标准（各 type 用法、scope、subject 长度、正文与 footer、提交粒度、正反例）、SemVer 档位与提交前验证命令见 [`docs/commit.md`](docs/commit.md)。

## 9. 最终检查清单

三档清单（每次改动完成时 / 提交前 / 按需）见 [`docs/checklist.md`](docs/checklist.md)。每次收尾至少自查三条：日志来源只有 `astrbot.api`、README 与 CHANGELOG 已同步、`python -m py_compile main.py` 通过；改了 `pages/` 时另跑 `node --check pages/status/app.js`（无 node 则浏览器打开页面自检），动了图片报告/渲染链路时手动跑一次 `/模型状态` 确认 Pillow → `html_render` → 文本降级三条路径没断。
