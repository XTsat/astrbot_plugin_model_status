# AGENTS.md — astrbot_plugin_model_status（模型状态检测）

> 本文件是任何 AI 编码代理（agent）进入本项目时的**必读入口**：身份、必须遵守的硬规则、细则索引。规范正文按主题外置在 `agent-docs/`，**动手前按索引读对应页**（不在自动注入范围内，`read` 打开）。
> 适用项目：`astrbot_plugin_model_status`（展示名「模型状态检测」，AstrBot 插件，Python）。
>
> **模板版本**：v0.4.2（2026-12-04） —— 本行标记本文件对应的 `astrbot-plugin` 模板版本。回填项目内容时**不要改动本行**；只有从上游合并到新版本时才把它更新为合并到的版本。
> **来源**：本文件是 [agent-templates](https://github.com/XTsat/agent-templates) 的 `templates/astrbot-plugin/AGENTS.md` 副本，最新版见该仓库 `main` 分支；本项目已回填插件名、命令前缀、目录结构与特有约定。
> 用户说「更新 AGENTS」时：拉取来源模板最新版 → 跑上游 `tools/sync-check.sh <本项目路径>` 拿缺失清单（版本号一致 ≠ 正文齐全，核对同目录 `check-anchors.txt`）→ 与本地逐节比对（**含 `agent-docs/` 各细则页**）→ 合并（保留本项目已回填的插件名、命令前缀、目录结构与项目特有约定）→ 展示 diff 与改动清单，等用户确认后落盘，并把头部「模板版本」改为合并到的版本。**`agent-docs/` 必须整个带走**——缺页 = 那一类规则静默失效。**禁止整文件覆盖**。项目自己的额外文档另放 `docs/`。

---

## 1. 项目概览

**本项目**：`astrbot_plugin_model_status`（展示名「模型状态检测」），在 AstrBot WebUI 与聊天中检测所有已配置模型提供器的可用性，包含四块能力：

- **WebUI 检测面板**（`views/status/`）：卡片式展示全部提供器，支持单个/全部并发检测，SSE 流式刷新。
- **持续检测**：可选定时检测，记录历史，展示 24h/7d 可用率与 7 天状态时间线。
- **连续失败通知**：连续失败达阈值自动通知管理员/自定义目标，支持冷却、免打扰（DND）、恢复通知。
- **聊天命令** `/模型状态`（别名 `ms` / `modelstatus`）：以图片（Pillow → `html_render` → 文本降级）返回检测报告。

要求 AstrBot `>= 4.29.0`（页面目录 `views/`、`views` 声明与 i18n `views.<name>.title` 均自 v4.29.0 起被读取；更早版本只认 `pages/`，插件会被 `astrbot_version` 拦在加载前）。核心文件清单、目录树、架构风格与各层职责见 [`agent-docs/structure.md`](agent-docs/structure.md)。

## 2. 目录结构与架构

本项目**固定采用「单文件风格」**：全部后端逻辑在 `main.py`（约 1800 行，已越过 1500 行经验阈值）——继续增长时先在下一次大改前与用户确认是否拆分，**未确认前不得擅自拆包**。分区顺序、新增文件放哪、两种风格的取舍见 [`agent-docs/structure.md`](agent-docs/structure.md)。硬约束：依赖方向单向（`main.py → core → utils / domain`），`domain` 不依赖任何人（本项目尚未分层，拆分后生效）。

## 3. 技术栈与依赖

Python **3.12+**（AstrBot ≥ v4.14.7 的运行要求）。本项目**不声明 `requirements.txt`**：Pillow 惰性 import（失败即降级），Playwright 不直接 import（渲染走 `self.html_render`）。依赖只进 `requirements.txt`、复杂依赖惰性 import；禁止无关依赖，禁止把日志库写进 `requirements.txt`。细则见 [`agent-docs/code.md`](agent-docs/code.md)。

## 4. 核心代码规范

硬规则（不可让步，细则见 [`agent-docs/code.md`](agent-docs/code.md)）：

- **日志唯一来源** `from astrbot.api import logger`：禁止 `import logging` / `logging.getLogger(...)`（含「SDK 缺失时退回标准库」这类降级分支），禁止 `loguru` 等第三方日志库；日志必须带 `[{PLUGIN_NAME}]` 前缀。**存量代码同样受检**：不因「历史遗留 / fork 带进来的旧写法」豁免，跑 `tools/sync-check.sh <项目路径>` 的「代码」栏，`❗日志存量` 即不合格。
- **类型**：函数签名全量注解；禁止 `Any`；禁止 `# type: ignore`。
- **并发**：禁止阻塞事件循环；渲染/计算重活走 `asyncio.to_thread` 或子进程。
- **视图**：页面对后端只走 bridge，禁止裸 `fetch` / `new EventSource`（沙箱 iframe 里必然 401）。
- **错误**：外部 IO 必须 try/except 并记录日志；禁止静默吞异常、禁止空 `except: pass`。
- **模型调用**：取 Provider 走「异步优先、同步回退」；`text_chat` 失败（超时 / 取不到模型 / 不支持图像）**禁止静默当作成功或放行**，必须显式报错或按配置降级；独立问答要隔离会话（`contexts=[]`）。细则见 [`agent-docs/llm.md`](agent-docs/llm.md)。

命名、类型细节、注释、错误处理与降级、并发写法、回复消息、权限、指令注册示例、配置读取模式：见 [`agent-docs/code.md`](agent-docs/code.md)；PR 描述另见 [`agent-docs/notes.md`](agent-docs/notes.md)。

本项目特有的 Web API 与前端约定（新增/改动端点前必读）：

- 全部 HTTP 端点在 **Web API 分区**用 `context.register_web_api()` 注册，路径统一 `f"/{PLUGIN_NAME}/{action}"`，不写字面量插件名；返回 `json_response(data)` / `error_response(msg, status_code=...)`，流式（SSE）用 `stream_response(gen())`。
- SSE 帧固定三种：`{"type": "start", "total": N}` → `{"type": "result", "provider": {...}}` → `{"type": "done", "ok": N, "fail": N, "total": N}`；所有 `json.dumps` 必须 `ensure_ascii=False`。
- 现有 12 个端点（新增前先核对是否重名）：`list`、`test`、`test_all`、`disable`、`failure_status`、`failure_reset`、`notify_config`（GET + POST）、`continuous/status`、`continuous/settings`、`continuous/check_now`、`continuous/history`。
- 端点新增/改名/改返回结构 → 同步 `views/status/` 调用方 + README「功能」「指令」描述。
- 前端在 `views/status/`（页面目录用新标准 `views/<name>/`，`pages/` 仅作兼容别名，两处并存时只认 `views/`，见 [`agent-docs/views.md`](agent-docs/views.md)）：`app.js`（Tab1 模型连通性）与 `history-tab.js`（Tab2 持续检测）各自独立、均按 ES Module 加载；状态值统一 `"ok" | "fail" | "slow" | "unknown" | "running"`；插入 DOM 的外部文本必须经**本文件内**的 `escapeHtml()`（两个文件各维护一份）；颜色/尺寸走 `:root` 与 `[data-theme="dark"]` 的 CSS 变量。
- 页面新增/改名 → 同步 `.astrbot-plugin/i18n/` 的 `zh-CN.json` 与 `en-US.json`。

## 5. 配置与数据文件

- `metadata.yaml` 的字段、`category` 市场分类、改动后的同步动作：见 [`agent-docs/metadata.md`](agent-docs/metadata.md)。
- `_conf_schema.json` 的字段格式、分组与折叠、默认值：见 [`agent-docs/config.md`](agent-docs/config.md)。
- **schema 是扁平字典**：顶层 key 即配置项 key，禁止 `fields`/`schemaVersion` 之类自造外壳——套错外壳 = 一个配置项都不生成，也不报错。
- **用户数据只能落插件数据目录**（本项目经 `Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME`，**不要**改用 `StarTools.get_data_dir`）；**禁止写进插件自身目录**——更新/重装会覆盖插件目录，数据直接丢。现有两个文件：`settings.json`（持续检测设置）、`history.json`（检测历史）。
- 本项目配置对象是 `self.plugin_config`（`dict | None`，来自 `_conf_schema.json`），写入后调 `self.plugin_config.save_config()`；设置读取用 `DEFAULT_SETTINGS` 合并（只保留已知字段，见 [`agent-docs/code.md`](agent-docs/code.md)），检测历史按 `max_records_per_provider` 裁剪后再落盘。
- 写操作持 `asyncio.Lock`（`self._data_lock`），读写用 `encoding="utf-8"` + `ensure_ascii=False`；新增写路径一律先写 `.tmp` 再 replace（`_save_settings` 目前是直接 `write_text`，新增时按原子写法做）。
- 新增或修改配置项必须**三处同步**：`_conf_schema.json` + 代码读取 + README 配置表。
- 让用户选模型用 `_special: "select_provider"`，**留空 = 当前会话的对话模型**；解析见 [`agent-docs/llm.md`](agent-docs/llm.md)。
- 依赖新版才有的字段或能力（如 `views` 的 ChatUI target）时，必须在 `metadata.yaml` 的 `astrbot_version` 写下限——旧版对未知字段**静默忽略**，填了不生效且不报错。
- **页面显示名**：独立插件页的侧边栏 / 悬停卡片 / 详情页标题只认 `metadata.yaml` 的 `views[].title`，**不声明就回落成页面目录名**；目录名不像给人看的名词时声明一条最小 `views`（`name` 必须等于目录名）。本项目已声明 `views: [{name: status, title: 模型状态检测}]`，标题另在 `.astrbot-plugin/i18n/` 的 `views.status.title` 按语言覆盖。`views` 目录、`views` 声明与 i18n 的 `views.<name>.title` 自 AstrBot 4.29.0 起被读取（4.30.0 起才有 ChatUI `target` / `actions`）；本项目页面已落在 `views/`，故下限取 `>=4.29.0`。细则见 [`agent-docs/metadata.md`](agent-docs/metadata.md)。

## 6. 指令注册与命令清单

指令组 / 子命令 / 事件监听的注册示例、README 命令表格式：见 [`agent-docs/code.md`](agent-docs/code.md)。硬约束：**管理类命令必须加** `@filter.permission_type(filter.PermissionType.ADMIN)`。**LLM 工具不继承命令权限**：把功能注册成 `@filter.llm_tool` 时，写操作必须在函数体内自己 `event.is_admin()` 判权，细则见 [`agent-docs/llm-tools.md`](agent-docs/llm-tools.md)。

本项目只用**单条指令 + 别名**（`@filter.command("模型状态", alias={"modelstatus", "ms"})`），不建 `command_group`；方法名沿用 `cmd_` 前缀。现有 `/模型状态` 无权限限制，所有人可用。

## 7. 文档维护规范（强制）

**未同步 `README.md` 与 `CHANGELOG.md` = 任务未完成。** 细则按主题外置，动手前读对应页：

| 你要做的事 | 先读 |
|---|---|
| 写 / 改 `CHANGELOG.md`（流程、写作硬标准、版本号时机） | [`agent-docs/changelog.md`](agent-docs/changelog.md) |
| CHANGELOG 分组格式、加粗、破坏性标记、老版本折叠 | [`agent-docs/changelog-format.md`](agent-docs/changelog-format.md) |
| 写 / 改 `README.md`（写作视角、表头与四大板块、双语） | [`agent-docs/readme.md`](agent-docs/readme.md) |
| 写 / 改 `metadata.yaml`（`category` 分类等） | [`agent-docs/metadata.md`](agent-docs/metadata.md) |
| 写 / 改 `_conf_schema.json`（字段、分组折叠） | [`agent-docs/config.md`](agent-docs/config.md) |
| 写 / 改 `views/`（bridge、沙箱、配色、i18n） | [`agent-docs/views.md`](agent-docs/views.md) |
| 写代码（命名、日志、并发、指令、配置读取） | [`agent-docs/code.md`](agent-docs/code.md) |
| 调用大模型 / Provider（取模型、text_chat、流式、多模态、失败语义） | [`agent-docs/llm.md`](agent-docs/llm.md) |
| 让模型调用插件功能（`@filter.llm_tool`、工具描述、权限、命名冲突） | [`agent-docs/llm-tools.md`](agent-docs/llm-tools.md) |
| 定目录结构、分层、新文件放哪 | [`agent-docs/structure.md`](agent-docs/structure.md) |
| 写 PR 描述 | [`agent-docs/notes.md`](agent-docs/notes.md) |
| 提交信息（type / scope / subject / 正文 / 粒度）、版本号与验证 | [`agent-docs/commit.md`](agent-docs/commit.md) |
| 收尾自查（每次改动 / 提交前 / 按需） | [`agent-docs/checklist.md`](agent-docs/checklist.md) |

> **CHANGELOG 硬标准（写在这里，不必翻页）**：每条必须能回答「使用者手上的版本到这个版本，他**感知到**什么不同」。出现类名/函数名/模块名、文件路径、源码后缀、缓存与并发策略、日志埋点、重构或依赖升级 = **不合规——格式再对也不合规**。纯内部改动不记入。逐条判据、正反例与 30 秒自检见 [`agent-docs/changelog.md`](agent-docs/changelog.md) 的「写作硬标准」。

**多会话并行**：改 `CHANGELOG.md` / `README.md` 这类共享文件前必须先读取当前内容，只做定位式追加，**严禁整文件覆盖**（会盖掉他人条目）。完整协议见 [`agent-docs/changelog.md`](agent-docs/changelog.md) 的「多会话并行开发」节——**该文件缺失时本句只是残缺提醒，协议本身失效**（上表任一文件缺失同理，`agent-docs/` 须整个带走）。

## 8. 提交与发布流程

- **功能完整做完就主动展示提交方案**：任务目标全部达成、验证命令跑通、README / CHANGELOG 已同步、改动可单独描述与回滚时，**不等用户先开口**：待提交文件清单 + `git diff --stat` + **2–3 个候选提交标题**（注明侧重并标出推荐项）。
- **功能未完整就不提提交**：中间态、验证未过、有未完成子项或待用户拍板取舍时，只汇报进度与下一步，不提示提交、也不问「要不要提交」；禁止用「需要提交的话告诉我，我给候选提交标题」被动等待。判定口径见 [`agent-docs/commit.md`](agent-docs/commit.md)「何时展示提交方案」。
- **用户选定标题（或自拟并确认）后才 commit**；**禁止自动推送**：commit 后停手汇报，不得顺势 push；推送须复述用户本轮原话、展示待推提交（hash + 标题）与目标分支/tag，取得本轮确认后才推；授权一次性，不延续（确认 commit ≠ 授权 push）。
- **版本号只在准备发布时递增**：日常提交不碰 `metadata.yaml` 的 `version`；一次发版汇总多个提交后才确认版本号，并把 `@register`、README 徽章、i18n 等辅助位置同步到同一新号。
- **测试默认不写**：不主动新建测试文件、不为每次改动补测试、不把测试当提交门槛——只有用户明确要求「写测试 / 加单测」时才写。**禁止为「防止某实现被改回去」写测试**锁死内部细节（函数名、日志字符串、私有结构），那会让正常重构变红；验证靠 `python -m py_compile main.py`（改了 `views/` 时加跑 `node --check views/status/app.js`）与格式检查跑通，不靠断言实现。
- 提交信息的内容标准（各 type 用法、scope、subject 长度、正文与 footer、提交粒度、正反例）、SemVer 档位与提交前验证命令见 [`agent-docs/commit.md`](agent-docs/commit.md)。

## 9. 最终检查清单

三档清单（每次改动完成时 / 提交前 / 按需）见 [`agent-docs/checklist.md`](agent-docs/checklist.md)。每次收尾至少自查三条：日志来源只有 `astrbot.api`、README 与 CHANGELOG 已同步、`python -m py_compile main.py` 通过；改了 `views/` 时另跑 `node --check views/status/app.js views/status/history-tab.js`（无 node 则浏览器打开页面自检），动了图片报告/渲染链路时手动跑一次 `/模型状态` 确认 Pillow → `html_render` → 文本降级三条路径没断。
