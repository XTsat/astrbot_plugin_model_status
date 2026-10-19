# AGENTS.md — astrbot_plugin_model_status

> 本文件是任何 AI 编码代理（agent）进入本项目的**必读**工作说明书，也是本项目所有代码生成、修改、重构的**最高优先级规则**。违反本文件的改动视为不合格。
> 它约定插件的架构、代码规范、文档维护与提交流程；任何对代码、配置、前端资源、文档的改动，都必须同时遵守本文档。
>
> 适用项目：`astrbot_plugin_model_status`（AstrBot 插件，Python）。
>
> **来源**：本文件派生自 [agent-templates](https://github.com/XTsat/agent-templates) 的 `templates/astrbot-plugin/AGENTS.md`，并回填了本项目的架构事实与特有约定（插件名、命令、数据目录、`pages/status/` 前端规范）。最新版模板见该仓库 `main` 分支。
> 用户说「更新 AGENTS」时按此流程：① 拉取来源模板最新版 → ② 与本地逐节比对 → ③ 合并（保留本项目已回填的插件名、命令前缀、目录结构与项目特有约定）→ ④ 展示 diff 与改动清单，等用户确认后再落盘。**禁止整文件覆盖**。

---

## 1. 项目概览

**AstrBot 插件**是基于 `astrbot.api.star` 框架的 Python 插件，以 `Star` 子类为核心，通过装饰器注册指令组、事件监听器、过滤器，在 AstrBot 运行时中加载。

**本项目**：`astrbot_plugin_model_status`（展示名「模型状态检测」），在 AstrBot WebUI 与聊天中检测所有已配置模型提供器的可用性，包含四块能力：

- **WebUI 检测面板**（`pages/status/`）：卡片式展示全部提供器，支持单个/全部并发检测，SSE 流式刷新。
- **持续检测**：可选定时检测，记录历史，展示 24h/7d 可用率与 7 天状态时间线。
- **连续失败通知**：连续失败达阈值自动通知管理员/自定义目标，支持冷却、免打扰（DND）、恢复通知。
- **聊天命令** `/模型状态`（别名 `ms` / `modelstatus`）：以图片（Pillow → Playwright → 文本降级）返回检测报告。

要求 AstrBot `>= 4.24.2`（插件 Pages 机制于 v4.24.2 引入）；数据落盘于 `data/plugins/astrbot_plugin_model_status/`。

核心文件清单：

| 文件 | 必选 | 职责 |
|------|------|------|
| `main.py` | ✅ | 插件主体，全部后端逻辑（单文件，见 2.2） |
| `metadata.yaml` | ✅ | 插件元数据（name、display_name、version、author、desc、repo、astrbot_version、tags）——**唯一版本源** |
| `_conf_schema.json` | ✅ | WebUI 配置 Schema（定义所有可配置项的类型、默认值、枚举）——唯一配置来源 |
| `README.md` | ✅ | 中文文档（功能、指令、配置、常见问题） |
| `CHANGELOG.md` | ✅ | 变更日志（`[Unreleased]` + 版本段） |
| `LICENSE` | ✅ | 许可证 |
| `logo.png` | ✅ | 插件图标 |
| `cjk_font.ttf` | ✅ | 自带 CJK 字体（Pillow 渲染图片报告，不依赖系统字体） |
| `pages/status/` | ✅ | WebUI 页面（原生 JS，无框架无构建，两个 Tab 共用一个页面） |
| `.astrbot-plugin/i18n/` | ✅ | 插件页面标题/描述 i18n（`zh-CN.json` / `en-US.json`） |
| `requirements.txt` | ❌ 无 | 依赖全部惰性 import，不声明（见第 3 章） |

---

## 2. 目录结构与架构

### 2.1 项目结构

插件以目录形式存放于 AstrBot 的 `addons/`（部署时通常是 `data/plugins/`）目录下，目录名即插件名。

```
astrbot_plugin_model_status/
├── main.py                 # 全部后端逻辑（单文件 1800+ 行，分区见 2.2）
├── metadata.yaml           # 插件元数据（version 是唯一版本源，见 7.1）
├── _conf_schema.json       # 插件配置 Schema（唯一配置来源）
├── CHANGELOG.md            # 变更日志（[Unreleased] + 版本段）
├── README.md               # 中文文档
├── LICENSE                 # 许可证
├── logo.png                # 插件图标
├── cjk_font.ttf            # 自带 CJK 字体（Pillow 渲染图片报告）
├── .astrbot-plugin/i18n/   # 页面标题/描述 i18n（zh-CN.json / en-US.json）
└── pages/status/           # WebUI 页面（两个 Tab 共用一个页面）
    ├── index.html          # 页面骨架 + Tab 导航 + 内联 tab 切换
    ├── style.css           # 全部样式（浅/深色主题 CSS 变量）
    ├── app.js              # Tab1 模型连通性（ES Module）
    └── history-tab.js      # Tab2 持续检测（ES Module）
```

### 2.2 架构倾向

AstrBot 插件有两种主流架构风格，**新建项目时二选一，并在整个生命周期内保持一致**：

| 风格 | 适用场景 | 参考项目 |
|---|---|---|
| **单文件** | 逻辑简单（< 1500 行） | `astrbot_plugin_msg_forward_cc`、`astrbot_plugin_model_status` |
| **分层多文件** | 逻辑复杂，需模块化 | `astrbot_plugin_help_panel_typst`（main.py → core → utils → domain） |

**本项目固定采用「单文件风格」**：`main.py` 当前 1800+ 行，已越过 1500 行的经验阈值——继续增长时先在下一次大改前与用户确认是否拆分，**未确认前不得擅自拆包**。

**单文件风格**（本项目现状）：
- 所有后端逻辑在 `main.py` 一个文件中，通过注释分隔条组织，本项目实际分区顺序为：
  `# 内部工具方法 → # Web API → # 持续检测:数据持久化 → # 持续检测:状态聚合 → # 持续检测:执行与调度 → # 持续检测:Web API → # 聊天命令: /模型状态 → # 生命周期`
- 分隔条写法沿用既有风格：主分区用 `# ---------------------------------------------------------------- #` + 下一行 `# 分区名`（缩进 4 空格，位于类内）；方法内部的次要区块用 `# ---- 区块名 ----`
- 新增方法按职责放入对应分区，不新增未登记的分区；前端与 i18n 例外（`pages/status/`、`.astrbot-plugin/i18n/` 独立成目录，不受单文件约束）

**分层多文件风格**（本项目**不采用**，仅供其它插件参考）：
- 依赖方向严格单向：`main.py → core → utils / domain`；`utils → domain`；`domain` 不依赖任何人
- `domain/`：数据定义层（constants、config、schemas），最底层，无内部依赖
- `utils/`：通用工具层（font、image、hash 等），禁止 import core/ 或 main
- `core/`：核心业务层（analyzer、renderer、worker），纯 Python 逻辑
- 新增常量 → 放 `domain/constants.py`，禁止散落硬编码
- 新增配置项 → 改 `domain/config.py` 的 dataclass 字段 + 兜底逻辑 + `_conf_schema.json`

---

## 3. 技术栈与依赖

- **Python 3.10+**（AstrBot 4.x 最低要求）
- **AstrBot 版本**：`>= 4.24.2`，写在 `metadata.yaml` 的 `astrbot_version`；插件 Pages 机制由该版本引入，不得下调
- **AstrBot API**：`astrbot.api.star`（Context、Star、register）、`astrbot.api.event`（filter、AstrMessageEvent）、`astrbot.api.web`（json_response、error_response、stream_response、request）、`astrbot.api`（logger）
- **AstrBot 内部模块**（`astrbot.core.*`：`provider.entities.ProviderType`、`provider.provider.Provider`、`message.message_event_result.MessageChain`、`platform.*`、`utils.astrbot_path.get_astrbot_plugin_data_path`）本项目已在用；这类 import 随 AstrBot 大版本变动，升级前先核对
- **第三方依赖**：只有 Pillow 被直接使用，且**惰性 import**（`from PIL import ImageFont` / `from PIL import Image, ImageDraw` 都在方法内），import 失败即降级，不影响插件加载；Playwright 不直接 import（见下一条）
- **不声明 `requirements.txt`**：不引入与原功能无关的依赖；确需新增时先与用户确认再补文件
- Playwright 渲染走 AstrBot 内置 `self.html_render(...)`，不直接 import playwright；渲染链路固定为 Pillow → `html_render` → 纯文本降级

---

## 4. 核心代码规范

### 4.1 插件骨架

```python
import asyncio
import json
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.web import error_response, json_response, stream_response
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

PLUGIN_NAME = "astrbot_plugin_model_status"
DEFAULT_TIMEOUT = 45.0          # 单个提供器检测超时（秒）
MAX_CONCURRENCY = 3             # 并发检测上限
DEFAULT_SETTINGS = {...}        # 持续检测默认设置（合并模式见 5.2）

@register(PLUGIN_NAME, "XTsat", "在 WebUI 中检测 AstrBot 配置的所有模型提供器的可用性", "1.2.0")
class ModelStatusPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.plugin_config = config      # _conf_schema.json 的配置实例
        self._data_lock = asyncio.Lock()  # 数据文件写锁
        context.register_web_api(
            f"/{PLUGIN_NAME}/list", self.api_list_providers, ["GET"], "列出所有已加载的模型提供器",
        )

    @filter.command("模型状态", alias={"modelstatus", "ms"})
    async def cmd_model_status(self, event: AstrMessageEvent):
        ...
```

> 本项目的配置对象类型是 `config: dict | None`（存为 `self.plugin_config`），不是模板其它项目常用的 `AstrBotConfig` 注解；改动时不要顺手换注解。指令用单条 `@filter.command` + `alias`，不建 `command_group`（见 6.1）。

> `@register` 的最后一个参数只是注册信息，**不是版本源**。插件版本以 `metadata.yaml` 的 `version` 为准（见 7.1 版本号）；日常改动不递增；准备发布时改这一处，并按 7.1 把 `@register`、README 徽章等辅助位置同步到同一版本号。

### 4.2 命名约定

| 元素 | 约定 |
|------|------|
| 模块级常量 | `UPPER_SNAKE`（`DEFAULT_TIMEOUT`、`MAX_CONCURRENCY`） |
| 私有方法 | `_` 前缀 + `snake_case`（`_rebuild_media_component`） |
| Web API 方法 | `api_` 前缀 |
| 命令方法 | `cmd_` 前缀 |
| 类名 | `PascalCase`（`MsgForward`、`ModelStatusPlugin`） |
| 文件名 | `snake_case`（`main.py`、`_conf_schema.json`） |

### 4.3 类型与语法

- Python 3.10+ 现代联合类型写法（`dict \| None`、`list[dict]`、`tuple[str, str]`）
- 函数签名**必须完整类型注解**（参数 + 返回类型）；用 `yield` 返回结果的命令/事件处理方法标注为 `AsyncGenerator[MessageEventResult, None]`
- 禁止 `Any` 作为类型注解（除非调用方签名强制要求）
- 禁止 `# type: ignore`（无理由的类型作弊）

### 4.4 注释规范

- 注释规范见第 7 章「文档维护规范」的 [7.3 注释规范](#73-注释规范)

### 4.5 日志

- 统一 `logger.info/warning/error`，**必须带 `[{PLUGIN_NAME}]` 前缀**
- 错误信息带 emoji 前缀（如 `❌`、`⚠️`）
- 精确捕获异常类型（`asyncio.TimeoutError`），禁止空 `except: pass`（除非注释说明理由）
- 异常分类记录：ValueError = 非法参数，OSError = 文件/IO 错误，各自记录，单规则失败不影响其它规则

### 4.6 错误处理与防御性编程

- 面对不规范的输入必须优雅 fallback（参考 `_get_safe_plugin_info` 风格）
- 外部 IO 必须 try/except 并记录日志，**不允许静默吞异常**
- 配置值防御式校验：`max(1, int(...))`、`(TypeError, ValueError)` → 默认值
- 降级链路清晰：首选方案 → 兜底方案 → 占位文本

### 4.7 并发

- 异步方法使用 `async/await`，**禁止阻塞事件循环**
- 并发限制用 `asyncio.Semaphore(MAX_CONCURRENCY)` + `asyncio.as_completed`，`finally` 中取消未完成任务
- 渲染/计算重活必须走 `asyncio.to_thread` 或子进程
- `ProcessPoolExecutor` 即用即销（`with ProcessPoolExecutor(...)`），子进程结束强制释放内存

### 4.8 回复消息

- 统一 `yield event.plain_result(...)`
- 用户可读输出用中文 + emoji 图标风格

### 4.9 权限控制

- 管理类命令加 `@filter.permission_type(filter.PermissionType.ADMIN)`

### 4.10 Web API 约定（本项目特有）

- 全部 HTTP 端点在 **Web API 分区**用 `context.register_web_api()` 注册，路径统一 `f"/{PLUGIN_NAME}/{action}"`，不写字面量插件名
- 返回：`json_response(data)` / `error_response(msg, status_code=...)`；流式（SSE）用 `stream_response(gen())`
- SSE 帧固定三种：`{"type": "start", "total": N}` → `{"type": "result", "provider": {...}}` → `{"type": "done", "ok": N, "fail": N, "total": N}`
- 所有 `json.dumps` 必须 `ensure_ascii=False`
- 请求体用 `astrbot.api.web.request` 读取，字段先做防御式校验再用
- 端点新增/改名/改返回结构 → 同步 `pages/status/` 调用方 + README「功能」「指令」描述
- 现有 12 个端点（新增前先核对是否重名）：`list`、`test`、`test_all`、`disable`、`failure_status`、`failure_reset`、`notify_config`（GET + POST）、`continuous/status`、`continuous/settings`、`continuous/check_now`、`continuous/history`

### 4.11 前端 pages/status/（原生 JS，无框架、无构建）

- **通信**：只经 `window.AstrBotPluginPage` bridge —— `bridge.apiGet("path")`、`bridge.apiPost("path", body)`、`bridge.subscribeSSE("path", handlers, { timeout })`；禁止裸 `fetch`
- **结构**：模块级 `state` 对象 + `els` 对象（缓存 DOM 引用）；函数 camelCase；常量 UPPER_SNAKE。`app.js`（Tab1 模型连通性）与 `history-tab.js`（Tab2 持续检测）各自独立，均按 ES Module 加载
- **安全**：插入 DOM 的外部文本必须经本文件内的 `escapeHtml()`；`escapeHtml()` 两个文件**各维护一份**，不要跨文件依赖
- **状态值**：统一字符串 `"ok" | "fail" | "slow" | "unknown" | "running"`，与后端返回语义一致
- **注释**：中文 `//` 行注释 + `/* ---- 分区 ---- */` 分隔条
- **样式**：颜色/尺寸一律走 `:root` 与 `[data-theme="dark"]` 的 CSS 变量；类名 kebab-case
- **页面新增/改名** → 同步 `.astrbot-plugin/i18n/zh-CN.json` 与 `en-US.json`

---

## 5. 配置与数据文件

### 5.1 配置 Schema（_conf_schema.json）

- 新增配置项 → 先在 `_conf_schema.json` 补 schema（type/hint/default/options），再在代码中实现读写
- 配置项在文档（README 配置表、CHANGELOG）中引用时，**中文名在前、英文 key 在后**：统一写成「中文名（`key`）」形式，例如「超时时间（`timeout`）」「转发图片到游戏内（`forward_image_to_mc`）」；中文名取自 `_conf_schema.json` 的 `hint` 字段，`key` 用反引号包裹。
- 配置持久化：本项目配置对象是 `self.plugin_config`（`dict | None`，来自 `_conf_schema.json`），写入后调 `self.plugin_config.save_config()`
- 数据文件存于 `data/plugins/astrbot_plugin_model_status/`：路径由 `Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME` 得到（**不要**改用 `StarTools.get_data_dir`）。当前两个文件：`settings.json`（持续检测设置）、`history.json`（检测历史）
- 设置读取用 5.2 的「`DEFAULT_SETTINGS` 合并、只保留已知字段」模式；检测历史按 `max_records_per_provider` 裁剪后再落盘
- 写操作持 `asyncio.Lock`（`self._data_lock`），读写用 `encoding="utf-8"` + `ensure_ascii=False`
- 原子写入：先写 `.tmp` 再 replace（本插件的 `_save_settings` 目前是直接 `write_text`，新增写路径时按此规范做）

### 5.2 配置读取模式

```python
DEFAULT_SETTINGS = {
    "timeout": 30,
    "max_retries": 3,
}

# 合并：只保留已知字段，丢弃未知字段
settings = {k: self.config.get(k, v) for k, v in DEFAULT_SETTINGS.items()}
```

---

## 6. 指令注册与命令清单

### 6.1 指令注册模式

```python
@filter.command("模型状态", alias={"modelstatus", "ms"})   # 指令 /模型状态，别名 /ms、/modelstatus
async def cmd_model_status(self, event: AstrMessageEvent):
    yield event.plain_result("结果")
```

- 本项目只用**单条指令 + 别名**，不建 `command_group`；新增指令沿用 `cmd_` 前缀方法名 + `@filter.command(...)`，别名走 `alias=`
- 需要管理员权限的指令加 `@filter.permission_type(filter.PermissionType.ADMIN)`（现有 `/模型状态` 无权限限制，所有人可用）
- 返回图片用 `yield event.image_result(path)` 或 `yield event.make_result().message("").base64_image(b64)`；失败降级 `yield event.plain_result(text)`

### 6.2 事件监听

```python
@filter.event_message_type(filter.EventMessageType.ALL)
async def on_message(
    self, event: AstrMessageEvent
) -> AsyncGenerator[MessageEventResult, None]:
    # 处理全部消息（若不 yield，则标注 -> None）
    pass
```

### 6.3 命令表格式（README 中呈现）

| 命令 | 权限 | 说明 |
|------|------|------|
| `/模型状态` | 全部 | 检测全部模型提供器并返回报告（图片，失败降级为文本） |
| `/ms`、`/modelstatus` | 全部 | `/模型状态` 的别名，效果相同 |

---

## 7. 文档维护规范（强制，不可省略）

> 本项目的**硬性要求**：任何改动在合并前，必须同步维护 `README.md` 与 `CHANGELOG.md`。未同步文档 = 任务未完成。

### 7.1 CHANGELOG 维护

#### 流程

- 日常改动先记在 `## [Unreleased]` 段（顶部固定）。**发版时**再把内容移动到带版本号的新段。
- **先记后合**：记录阶段同一工作周期内的改动各自独立记入 `[Unreleased]`（同一功能的多处调整也先各记一条，避免遗漏）；提交或发版前的整理阶段统一过一遍 `[Unreleased]`，把描述同一件事的多条合并成一条，不相关改动保持独立（判断标准：用户会不会把它当成同一件事，细则见下方「写作视角」）。
- **发版日期**：版本段日期 `(YYYY-MM-DD)` 填**当前日期**（以发版当天的系统时间为准，例如 `2026-09-22`）。

#### 格式

统一使用 **分组式**（与 scaffold 的 `CHANGELOG.md.template` 一致）：按分类用 `###` 子标题分组，条目用「标题 + 冒号 + 说明」，**仅重点条目/重点内容才加粗**：

```markdown
# Changelog

## [Unreleased]

> 一句话总结这个版本（可选）

### 新增
- 功能 A：说明
- **功能 B**：说明

### 修复
- 问题 C：说明

## v0.3.0 (2026-07-06)

> 一句话总结这个版本（可选）

### 新增
- 功能 D：说明
```

分组子标题分类：`新增` / `修复` / `变更` / `移除` / `性能`（只保留本次有内容的分类，无内容的分类不写空标题）

**加粗规则**：条目默认不加粗；写 changelog 时先识别本次改动中的**重点改动**（核心新功能、重要修复、破坏性变更等），只对重点改动用 `**加粗**` 标题强调，其余条目一律不加粗。

**版本总结**：版本标题（`## [Unreleased]` / `## vX.Y.Z (YYYY-MM-DD)`）与分类子标题之间，可加一行 `> 引用` 形式的一句话总结（概括该版本/该批改动的主旨），可选，不强制。

#### 写作视角（面向用户）

CHANGELOG 的读者是**插件使用者**（服务器管理员、群成员），不是开发者。条目只写「用户能感知到的变化」，不写内部实现：

- **写用户视角的结果**：用户能做什么、会看到什么、行为/默认值/配置有什么不同。
- **禁止内部实现细节**：类名/函数名、方法拆分、数据结构、算法、缓存与并发策略、日志埋点、依赖升级、重构过程，一律不写。
- **禁止出现代码标识符与文件路径**（如 `_rebuild_media_component`、`core/worker.py`）；用户直接接触的**命令名**、**配置项 key** 除外。
- **无用户感知的改动不记入 CHANGELOG**：纯内部重构、格式化、注释与测试调整等，写了用户也读不懂、也用不上。
- **只写相对上一版的变化**：每条回答「这个版本和用户手上的版本比，变了什么」，只讲差异；不复述仍然有效的旧功能，不写「继续优化」「体验更好」这类没有信息量的空话。
- **同一个变化合并成一条**：同一功能的多处调整、跨多个提交的同一件事，在提交或发版前的整理阶段合并为一条；同一内容不要在不同分类或不同版本段里重复出现。
- **一句话说清改了什么**：按「做了什么 + 用户得到什么」写完，不加背景、动机与实现过程，也不用复杂形容；用户扫一眼就能对上自己关心的功能。
- 判断标准：使用者读完一条，能决定「要不要升级、升级后有什么不同」。

正反例：

```markdown
### 新增
- ✅ 转发图片到游戏内（`forward_image_to_mc`）：开启后图片以地图画形式发送
- ❌ 新增 `_rebuild_media_component` 并重构消息构造链路，改用 dataclass 缓存节点

### 修复
- ✅ 修复超时后不再重试、消息被静默丢弃的问题
- ❌ 修复 `as_completed` 回调未捕获 `asyncio.TimeoutError` 导致的 `finally` 泄漏
```

#### 版本号（准备发布时才确认）

- **日常开发不碰版本号**：只往 `[Unreleased]` 追加条目，`metadata.yaml` 的 `version` 保持原值；每个功能、每个修复各自是一次独立提交，提交里不带版本号变更，也不改辅助位置的版本字样。
- **准备发布时才确认并递增一次**：一次发版汇总了多个独立的功能/修复提交，等合并到指定版本、把 `[Unreleased]` 内容移入 `## vX.Y.Z (YYYY-MM-DD)` 的同一次操作里，才确认版本号（SemVer 见 8.2）、写进下方的**唯一版本源文件**、把辅助位置同步成同一个版本号并打 `git tag vX.Y.Z`。**不能每改一点就递增**——否则版本号会随提交次数突进，与实际发布节奏脱节。
- **唯一版本源**：`metadata.yaml` 的 `version` 字段（`vX.Y.Z` 格式，AstrBot 读取的插件版本）。需要「插件版本」时一律以它为准。

| 版本源文件 | 位置 |
|------|------|
| `metadata.yaml` | `version` 字段（`vX.Y.Z` 格式） |

下列位置属于**辅助信息，不是版本源**，不决定版本号（需要「插件版本」时以 `metadata.yaml` 为准）：`main.py` 中 `@register` 传入的版本号、`README.md` / `README_en.md` 的版本徽章与正文版本字样、`.astrbot-plugin/i18n` 中的版本文案。**日常提交不动它们；准备发布时必须逐个同步到同一个新版本号**，不得残留旧版本号或自相矛盾的版本字样。也不要新增此类重复版本号——需要展示版本时从 `metadata.yaml` 读取，不手写。

#### 多会话并行开发

**⚠️ 更新 `CHANGELOG.md` 前必须先读取当前文件内容**，识别并保留其他会话已写入的既有条目（含 `[Unreleased]` 下未提交的功能），只追加自己的条目，**严禁整文件覆盖或删除他人记录**。

### 7.2 README 维护

#### 7.2.1 写作视角（面向用户）

README 的读者是**插件使用者**（服务器管理员、群成员），不是开发者。只写用户能直接用到的东西：

- **该写的**：能做什么（能力清单）、怎么装、怎么配（配置表）、怎么用（指令表与示例）、出问题怎么办（常见问题、前置条件与限制）。
- **不该写的**：实现原理与设计理念、架构分层与模块划分、算法与数据结构、内部调用流程、类名/函数名/文件路径、性能优化手段、依赖内部实现。
- **代码只贴用户要用的最小片段**：安装命令、配置项、指令示例；不贴内部实现代码。
- **技术细节翻译成用户语言**：不写「用 `asyncio.Semaphore` 限制并发」，写「同时处理的任务数量上限（`max_concurrency`），超出后排队」。
- 判断标准：使用者只读 README，就能独立完成安装 → 配置 → 使用 → 排障。

正反例：

```markdown
- ✅ 支持把图片以地图画形式转发到游戏内（需在配置中开启）
- ❌ 图片经 `_rebuild_media_component` 转为 dataclass 节点，再由 worker 渲染为地图画
```

#### 7.2.2 头部的表头格式

每个插件维护 **两个** README（中文 `README.md` + 英文 `README_en.md`），**中文版为权威版本（源）**，任何修改先落中文版、再同步到英文版（方向规则见 7.2.5）。表头格式如下（**元素间不留空行**）：

> 本项目现状：仓库只有中文版 `README.md`，`README_en.md` 尚未创建。创建前的改动只落中文版；一旦创建，两份文件必须按 7.2.5 逐条同步，不得单边更新。

**中文版（`README.md`）：**

```html
<div align="center">
<h1>DisplayName</h1>
<p><strong>插件描述（desc）</strong></p>
<p><sub>标签1 &nbsp;&nbsp; 标签2 &nbsp;&nbsp; 标签3</sub></p>
<p><strong>中文</strong> &nbsp;/&nbsp; <a href="README_en.md">English</a></p>
</div>
```

**英文版（`README_en.md`）：**

```html
<div align="center">
<h1>Plugin Name</h1>
<!-- 英文 h1 取插件名后缀首字母大写：astrbot_plugin_model_status → Model Status -->
<p><strong>Plugin description</strong></p>
<p><sub>tag1 &nbsp;&nbsp; tag2 &nbsp;&nbsp; tag3</sub></p>
<p><a href="README.md">中文</a> &nbsp;/&nbsp; <strong>English</strong></p>
</div>
```

命名规则：
- **中文版 h1**：直接取 `metadata.yaml` 的 `display_name` 字段（如 `模型状态检测`、`跨平台消息转发`）。
- **英文版 h1**：取插件名 `astrbot_plugin_xxx` 中的 `xxx` 部分，拆分为单词后每个首字母大写。例如 `astrbot_plugin_reread` → `Reread`；`astrbot_plugin_model_status` → `Model Status`；`astrbot_plugin_help_panel_typst` → `Help Panel Typst`。
- **desc**：中文版用 `metadata.yaml` 的 `desc` 字段；英文版做地道翻译。
- **标签（tags）**：取自 `metadata.yaml` 的 `tags` 字段（若有），用 `&nbsp;&nbsp;` 分隔。中文版用中文标签，英文版用英文标签。

#### 7.2.3 README 四大结构

README 正文严格按以下 4 大板块组织，但不强制使用 `##` 标题层级，可灵活组合：

| 板块 | 内容 | 说明 |
|------|------|------|
| **一、功能/介绍** | 功能介绍、特性列表、用户使用场景、截图/演示 | 独立板块 |
| **二、指令** | 命令表格（命令、权限、说明）、使用示例 | 独立板块 |
| **三、配置** | 配置项表格（配置项、类型、默认值、说明）、`_conf_schema.json` 说明 | 独立板块 |
| **四、其它** | 安装、快速开始、运行环境与依赖要求、贡献指南、常见问题、许可证、鸣谢等 | 剩余所有内容放这里 |

注意点：
- 板块 4 是兜底区域，不强制子标题顺序，但**安装/快速开始**建议放在最前。
- **板块一/板块四只写用户视角**：写「运行环境与依赖要求」而非框架选型理由、架构分层、模块职责；实现原理一律不进 README（写作视角见 7.2.1）。
- 更新后通读一遍 README，确保与新行为一致（示例：默认值、超时说明、数据目录等）。

#### 7.2.4 何时必须更新 README

| 改动类型 | 必须更新的板块 |
|----------|--------------|
| 功能新增/删除 | 一、功能/介绍 |
| 使用方式/命令变化 | 二、指令 |
| 配置项变化 | 三、配置 |
| 依赖/版本要求变化 | 四、其它（安装/依赖部分） |
| 已知问题/行为变化 | 四、其它（常见问题部分） |

**何时不需要更新 README：**
- 纯内部重构（行为完全不变）、样式调整、bug 修复（除非修复改变了用户可见行为）

#### 7.2.5 双语文档同步

- 中文版用 `README.md`，英文版用 `README_en.md`。
- **中文为主（单向同步）**：中文版是**权威版本（源）**，英文版跟随中文版。所有改动**先落中文版，再从中文同步到英文版**；**禁止反向**——不得先改英文版再回填中文，不得用英文版覆盖中文版。
- 章节结构必须保持一致，新增章节两个文件都要加。
- 中文版使用自然中文，英文版使用地道英文，**禁止**逐字机翻、禁止留下半翻译的句子。
- 头部的语言切换链接互相指向对方文件。
- 修改时逐条 diff，确保无内容遗漏或错位。

#### 7.2.6 格式与多会话约束

- **禁止无意义的换行**：HTML 头部区块内元素间不留空行；正文长句不要人为软换行（一段文字保持一行，由 Markdown 自动折行显示）；空行只用于分隔标题、表格、列表、代码块等结构性区块。
- **多会话并行修改**：更新 `README.md` / `README_en.md` 前必须先读取当前文件内容，识别并保留其他会话已写入的既有内容，只追加/修改自己的部分，**严禁整文件覆盖或删除他人记录**。

### 7.3 注释规范

- **注释只写 non-obvious reason**：解释「为什么这么做」，而不是「做了什么」（代码本身应自文档化）
  - 坏：`# 设置超时时间为30秒`（代码已写 `timeout = 30`）
  - 好：`# 30秒超时，因为上游API的SLA承诺P99为25秒`
- **禁止残留 intermediate attempts**：不保留被注释掉的旧代码、TODO 但未完成的方案、调试输出
- 方法级 docstring 用中文说明用途/参数/返回（仅对 `_` 开头私有方法可省略，如果用途足够明显）
- 代码分区用分隔条（`main.py` 类内主分区用 2.2 的长横线风格，方法内部次要区块用 `# ---- 分区名 ----`），不新增其它风格

### 7.4 PR 描述规范

- **PR 描述只写最终行为**：描述最终完成了什么，而不是过程中尝试了什么
- 禁止提及：尝试过的方案、被否定的设计、从未合入的中间状态
- 只写 diff 里看不出来的取舍理由（如「选用方案A因为性能比B高20%」）

---

## 8. 提交与发布流程

### 8.1 提交规范

- 提交信息遵循 **Conventional Commits**：`<type>(<scope>): <中文短句式 subject>`（如 `feat: 开放颜色配置项`、`fix: 失败发送通知补重试`、`docs: 补充配置说明`）
- **禁止**将未完成的功能、多轮迭代的中间状态、被废弃的方案写进提交信息
- **提交前必须先向用户展示，等用户确认后再执行 commit**，展示内容缺一不可：
  - 待提交文件清单
  - 改动概要（如 `git diff --stat`）
  - **提交标题，尽量给 2–3 个候选**（同一改动的不同侧重点：做了什么 / 为什么改 / 是否带 scope），逐条注明侧重供用户挑选并标出推荐项；确实只有一种合理写法时才只给一个
  - 用户选定标题（或自拟）后才 commit；涉及推送时另附提交 hash、提交信息、目标分支与改动概要
- 推荐顺序：完成功能代码 → 跑通验证 → 更新 CHANGELOG 与 README → 提交
- 文档更新与代码改动**在同一提交中完成**（不单独拆「补文档」提交）
- 只有用户明确要求时才 commit / push
- **授权一次性，不延续**（「上一轮说过推送」≠ 本轮可以提交）：
  - 用户的确认**只对当次动作生效**；下一次改动必须重新展示改动内容与提交标题，重新确认
  - 展示后改动内容又变了（用户提了新要求、你又改了文件，哪怕只改一行），**原确认立即失效**，必须重新展示并再次确认
  - 下列情形**都不算授权**：上一轮 / 上一个任务 / 上一个会话说过「提交」「推送」；会话恢复（resume / fork）后继承的历史授权；用户对功能或代码表示满意；用户正在讨论其它需求；用户未回复
  - 授权范围逐项独立：确认 commit ≠ 授权 push；确认推送某分支 ≠ 授权后续继续提交或推送；确认一个提交 ≠ 授权 `--amend` 或追加提交
  - 执行前自检：能指出用户**本轮**对**本次改动**的明确同意原话；指不出来就先问，不要执行

### 8.2 版本号规范

- 采用 **SemVer**：新功能 → `minor` 递增；bug 修复/小改进 → `patch` 递增
- **只在准备发布时递增**（规则见 7.1）：单个功能/修复提交不碰版本号；一次发版汇总多个独立提交、合并到指定版本时才确认版本号，改 `metadata.yaml` 的 `version`，并把 `@register`、README 徽章、i18n 等辅助位置同步到同一版本号——逐次递增会让版本号突进
- 发版一致性：`metadata.yaml` version = CHANGELOG 新版本段号 = `git tag vX.Y.Z`，tag 推送同样需用户确认

### 8.3 测试与验证

- 项目无测试、无 linter、无 CI：**改动后自检语法与逻辑即可**，不新增测试框架或 linter
- 语法自检：`python -m py_compile main.py`；改了 `pages/` 时另跑 `node --check pages/status/app.js`（环境无 node 则浏览器打开页面自检）
- 动了图片报告/渲染链路时，至少手动跑一次 `/模型状态`，确认 Pillow → `html_render` → 文本降级三条路径没断
- 本项目无 ruff 历史，**不强制** ruff

---

## 9. 最终检查清单（每次任务完成前）

- [ ] 架构：所选风格（单文件 / 分层多文件）与既有代码一致
- [ ] 注释：只写 non-obvious reason，无残留中间状态、无被注释掉的旧代码
- [ ] 日志：`[{PLUGIN_NAME}]` 前缀，异常分类记录，无空 catch
- [ ] CHANGELOG：`[Unreleased]` 已追加条目，**只写相对上一版的变化**、同一变化已合并为一条（无重复条目），条目面向用户（无内部实现细节、无复杂形容即可看懂），保留了他人的既有记录
- [ ] README：涉及用户可见变更时已同步更新，且面向用户书写（无实现原理与内部细节）
- [ ] 版本号：日常任务不递增版本号；仅发版任务改 `metadata.yaml` 的 `version`（与 CHANGELOG 新版本段、tag 一致），并把 `@register`、README 徽章、i18n 等辅助位置同步到同一版本号
- [ ] 配置：新增配置项已在 `_conf_schema.json` 和代码中同步
- [ ] 提交信息：Conventional Commits 格式（`type: 中文短句式`）
- [ ] 提交前展示：已给出待提交文件清单、`git diff --stat`、2–3 个候选提交标题（逐条注明侧重并标出推荐项），并取得用户对本次改动的明确确认（一次性授权，未沿用上一轮）
- [ ] 本地验证：`python -m py_compile main.py` 通过；改了 `pages/` 时页面能正常加载，SSE 能收到 `start` / `result` / `done`
- [ ] i18n：页面新增/改名已同步 `.astrbot-plugin/i18n/` 的 `zh-CN.json` 与 `en-US.json`
- [ ] Web API：新增/改名端点已同步 `pages/status/` 调用方与 README 描述