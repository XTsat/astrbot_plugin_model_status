# 目录结构与架构

> 本文件是 [`../AGENTS.md`](../AGENTS.md) 的细则页：核心文件清单、标准目录树、两种架构风格与各层职责。
> 不在自动注入范围内，需要时用 `read` 打开。

---

## 核心文件清单

| 文件 | 必选 | 职责 |
|------|------|------|
| `main.py` | ✅ | 插件主体，全部后端逻辑（单文件约 1800 行，分区见下方「单文件风格」） |
| `metadata.yaml` | ✅ | 插件元数据（**唯一版本源**，字段规则见 [`metadata.md`](metadata.md)） |
| `_conf_schema.json` | ✅ | WebUI 配置 Schema（**唯一配置来源**，见 [`config.md`](config.md)） |
| `README.md` | ✅ | 中文文档（功能、指令、配置、常见问题） |
| `CHANGELOG.md` | ✅ | 变更日志（`[Unreleased]` + 版本段） |
| `LICENSE` | ✅ | 许可证（本项目为 AGPL-3.0） |
| `logo.png` | ✅ | 插件图标 |
| `cjk_font.ttf` | ✅ | 自带 CJK 字体（Pillow 渲染图片报告，不依赖系统字体） |
| `views/status/` | ✅ | 插件视图页（原生 JS，无框架无构建，两个 Tab 共用一个页面） |
| `.astrbot-plugin/i18n/` | ✅ | 插件页面标题/描述 i18n（`zh-CN.json` / `en-US.json`） |
| `agent-docs/` | ✅ | **模板细则页**（随模板复制而来，不是项目文档，本项目原在 `docs/`）；项目自己的额外文档另放 `docs/` |
| `.gitignore` | 可选 | Git 忽略规则 |
| `requirements.txt` | ❌ 无 | 依赖全部惰性 import，不声明（见 [`code.md`](code.md) 的「技术栈与依赖」） |

## 项目结构

插件以目录形式存放于 AstrBot 的 `data/plugins/` 目录下，目录名即插件名（AstrBot 4.x；`addons/` 是 3.x 旧路径，已废弃）。

```
astrbot_plugin_model_status/
├── main.py                 # 全部后端逻辑（单文件 1800 行，分区见下）
├── metadata.yaml           # 插件元数据（version 是唯一版本源）
├── _conf_schema.json       # 插件配置 Schema（唯一配置来源）
├── CHANGELOG.md            # 变更日志（[Unreleased] + 版本段）
├── README.md               # 中文文档
├── LICENSE                 # 许可证（AGPL-3.0）
├── logo.png                # 插件图标
├── cjk_font.ttf            # 自带 CJK 字体（Pillow 渲染图片报告）
├── .astrbot-plugin/i18n/   # 页面标题/描述 i18n（zh-CN.json / en-US.json）
└── views/status/           # 插件视图页（两个 Tab 共用一个页面）
    ├── index.html          # 页面骨架 + Tab 导航 + 内联 tab 切换
    ├── style.css           # 全部样式（浅/深色主题 CSS 变量）
    ├── app.js              # Tab1 模型连通性（ES Module）
    └── history-tab.js      # Tab2 持续检测（ES Module）
```

> 页面目录用 `views/<view>/`（`pages/` 仅作兼容别名，见 [`views.md`](views.md)）；本项目已迁到 `views/status/`，**两处同时存在时只有 `views/` 生效**，不要再放回 `pages/`。`views/` 自 AstrBot 4.29.0 起被读取，故 `metadata.yaml` 的 `astrbot_version` 下限为 `>=4.29.0`。

## 架构倾向

AstrBot 插件有两种主流架构风格，**新建项目时二选一，全程保持一致**：

| 风格 | 适用场景 |
|---|---|
| **单文件** | 逻辑简单（< 1500 行） |
| **分层多文件** | 逻辑复杂，需模块化 |

**本项目固定采用「单文件风格」**：`main.py` 当前约 1800 行，已越过 1500 行的经验阈值——继续增长时先在下一次大改前与用户确认是否拆分，**未确认前不得擅自拆包**。

单文件风格（本项目现状）：

- 所有后端逻辑在 `main.py` 一个文件中，通过注释分隔条组织，实际分区顺序为：
  `# 内部工具方法 → # Web API → # 持续检测:数据持久化 → # 持续检测:状态聚合 → # 持续检测:执行与调度 → # 持续检测:Web API → # 聊天命令: /模型状态 → # 生命周期`
- 分隔条写法沿用既有风格：主分区用 `# ---------------------------------------------------------------- #` + 下一行 `# 分区名`（缩进 4 空格，位于类内）；方法内部的次要区块用 `# ---- 区块名 ----`
- 新增方法按职责放入对应分区，不新增未登记的分区；前端与 i18n 例外（`views/status/`、`.astrbot-plugin/i18n/` 独立成目录，不受单文件约束）

分层多文件风格（本项目**不采用**，仅供其它插件参考）：

- 依赖方向严格单向：`main.py → core → utils / domain`；`utils → domain`；`domain` 不依赖任何人
- `domain/`：数据定义层（constants、config、schemas），最底层，无内部依赖
- `utils/`：通用工具层（font、image、hash 等），禁止 import core/ 或 main
- `core/`：核心业务层（analyzer、renderer、worker），纯 Python 逻辑
- 新增常量 → 放 `domain/constants.py`，禁止散落硬编码
- 新增配置项 → 改 `domain/config.py` 的 dataclass 字段 + 兜底逻辑 + `_conf_schema.json`
