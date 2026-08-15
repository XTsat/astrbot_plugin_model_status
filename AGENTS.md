# AGENTS.md — astrbot_plugin_model_status

本文件由 opencode 自动读取,是本项目所有代码生成、修改、重构的**最高优先级规则**。违反本文件的改动视为不合格。

## 项目简介

AstrBot 插件:在 AstrBot WebUI 中检测所有已配置模型提供器的可用性。包含:

- **WebUI 检测面板**(pages/status/):卡片式展示所有提供器,支持单个/全部并发检测(SSE 流式刷新)。
- **持续检测**:可选定时检测,记录历史,展示 24h/7d 可用率与 7 天状态时间线。
- **连续失败通知**:连续失败达阈值自动通知管理员/自定义目标,支持冷却、免打扰 (DND)、恢复通知。
- **聊天命令** `/模型状态`(别名 `ms` / `modelstatus`):以图片(Pillow → Playwright → 文本降级)返回检测报告。

要求 AstrBot `>= 4.24.2`（插件 Pages 机制于 v4.24.2 引入）。数据持久化于 `data/plugins/astrbot_plugin_model_status/`。

## ⚠️ 强制规则:每次改动必须同步更新 CHANGELOG.md 与 README.md

**任何对代码、配置、前端资源的改动,在本轮工作验证通过后、报告完成前,必须同步更新文档。未同步文档 = 任务未完成。**

### CHANGELOG.md(必改)

- 改动的**每个行为/功能变化**都必须在 CHANGELOG.md 中体现。
- 格式遵循既有结构:`## vX.Y.Z (YYYY-MM-DD)` 版本条目下按 `### 功能` / `### 变更` / `### 修复` 分类列出,条目为一行粗体开头简述(`- **功能名**:说明`)。
- 若当前版本条目已存在,在对应分类下追加;否则新建版本条目。
- **版本号联动**:涉及功能新增/删除、行为变化、配置项变化时,同步递增 `metadata.yaml` 的 `version`(vX.Y.Z 格式),并保持 CHANGELOG 版本号一致。纯修复/内部重构可只更新既有版本条目。

### README.md(按影响面选择更新)

| 改动类型 | 必须更新的 README 位置 |
| --- | --- |
| 功能新增/删除 | 「功能」列表 |
| 使用方式/命令变化 | 「使用」章节(含命令表格) |
| 配置项变化 | 「插件配置」表格、`_conf_schema.json` 说明 |
| 检测原理/API 变化 | 「检测原理」或相关章节 |
| 已知问题变化 | 「常见问题」 |

- 纯内部重构(行为完全不变)可只更新 CHANGELOG,不强制改 README。
- 更新后通读一遍 README,确保与新行为一致(示例:默认值、超时说明、数据目录等)。

## 项目结构

```
astrbot_plugin_model_status/
├── main.py                 # 全部后端逻辑(单文件):Web API + 聊天命令 + 后台任务 + Pillow 渲染
├── metadata.yaml           # 插件元数据(version 与 CHANGELOG 联动)
├── _conf_schema.json       # 插件配置 schema(唯一配置来源)
├── cjk_font.ttf            # 自带 CJK 字体(Pillow 渲染)
├── CHANGELOG.md / README.md / LICENSE / logo.png
├── pages/status/           # 前端页面(两个 Tab 共用一个页面)
│   ├── index.html          # 页面骨架 + Tab 导航 + 内联 tab 切换
│   ├── style.css           # 全部样式(浅/深色主题 CSS 变量)
│   ├── app.js              # Tab1 模型连通性(ES Module)
│   └── history-tab.js      # Tab2 持续检测(ES Module)
└── .astrbot-plugin/i18n/   # 页面标题/描述 i18n(zh-CN / en-US)
```

main.py 内部通过注释分隔条组织:`内部工具方法 → Web API → 数据持久化 → 状态聚合 → 执行与调度 → Web API(持续检测) → 聊天命令 → 生命周期`。新增方法按职责放入对应分区。

## 代码规范(遵循既有风格,禁止套用通用模板)

### 后端 main.py

- **结构**:单一 `ModelStatusPlugin(Star)` 类 + `@register(PLUGIN_NAME, 作者, 描述, 版本)`;模块级常量 UPPER_SNAKE(`DEFAULT_TIMEOUT`、`DEFAULT_SETTINGS` 等)。
- **命名**:私有方法 `_` 前缀 snake_case;Web API 方法 `api_` 前缀;命令方法 `cmd_` 前缀。
- **类型**:Python 3.10+ 现代写法 `dict | None`、`list[dict]`、`tuple[str, str]`。
- **注释**:模块级 + 方法级中文 docstring(说明用途/参数/返回),区块用 `# ----` 分隔条。
- **错误处理**:精确捕获(`asyncio.TimeoutError`)→ `except Exception as exc` + 日志 → 优雅降级;配置值防御式校验(`max(1, int(...))`、`(TypeError, ValueError)` → 默认值);禁止空 catch。
- **日志**:统一 `logger.info/warning/error`,**必须带 `[{PLUGIN_NAME}]` 前缀**。
- **Web API**:`json_response()` / `error_response(msg, status_code=...)` / `stream_response()`;路径统一 `/{PLUGIN_NAME}/{action}`;SSE 事件 `{"type": "start|result|done"}`;所有 `json.dumps` 用 `ensure_ascii=False`。
- **持久化**:JSON 文件存于 `get_astrbot_plugin_data_path() / PLUGIN_NAME`,写操作持 `asyncio.Lock`(self._data_lock),读写 `encoding="utf-8"` + `ensure_ascii=False`;settings 读取用「DEFAULT_SETTINGS 合并,只保留已知字段」模式。
- **并发**:`asyncio.Semaphore(MAX_CONCURRENCY)` + `asyncio.as_completed`,`finally` 中取消未完成任务。

### 前端 pages/status/(原生 JS,无框架、无构建)

- **通信**:仅通过 `window.AstrBotPluginPage` bridge —— `bridge.apiGet("path")`、`bridge.apiPost("path", body)`、`bridge.subscribeSSE("path", handlers, { timeout })`。
- **结构**:模块级 `state` 对象 + `els` 对象(缓存 DOM);函数 camelCase;常量 UPPER_SNAKE。
- **安全**:插入外部文本必须经本文件内的 `escapeHtml()`(两个 JS 各自维护一份,不要跨文件依赖)。
- **状态值**:统一字符串 `"ok" | "fail" | "slow" | "unknown" | "running"`,与后端语义对齐。
- **注释**:中文 `//` 行注释 + `/* ---- 分区 ---- */` 分隔条。
- **样式**:颜色/尺寸一律走 `:root` 与 `[data-theme="dark"]` 的 CSS 变量;类名 kebab-case。

### 配置与数据文件

- 新增配置项 → 先改 `_conf_schema.json`(type/hint/default/options),再在 `DEFAULT_SETTINGS` 加默认值,再实现读写;`render_mode` 枚举仅 `pillow | playwright | text`。
- 页面新增/改名 → 同步 `.astrbot-plugin/i18n/zh-CN.json` 与 `en-US.json`。

## 工作流约定

- **版本管理**:`metadata.yaml` ↔ `CHANGELOG.md` 版本号必须一致。
- **提交信息**:中文短句式(如「失败发送通知 聊天命令」),不写英文模板式 commit。
- **测试/CI**:项目无测试、无 linter、无 CI 配置;改动后自检语法与逻辑即可,不引入测试框架。
- **第三方依赖**:优先惰性 import(如 PIL、playwright 在方法内 import);不新增 requirements 声明,除非必须。
