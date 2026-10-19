"""AstrBot 插件:模型可用性检测 Web 界面

在 AstrBot WebUI 的插件页面中提供:
- 「模型状态」面板(pages/status/):手动检测所有已加载模型提供器的可用性。
- 「持续检测」面板(pages/history/):可选定时检测并记录历史状态,
  以状态页(status page)形式展示可用率与 7×24 小时状态时间线。
- 连续失败通知:当某个提供器连续失败达到阈值(可配置,默认 3 次)时,
  自动向管理员账号发送通知消息,并支持冷却时间防止重复骚扰。

后端基于插件 Pages 机制注册 Web API,检测数据持久化于
data/plugins/astrbot_plugin_model_status/ 目录。
"""

import asyncio
import base64
import io
import json
import time
from datetime import datetime
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register
from astrbot.api.web import error_response, json_response, request, stream_response
from astrbot.core.message.message_event_result import MessageChain
from astrbot.core.platform.astr_message_event import MessageSesion
from astrbot.core.platform.message_type import MessageType
from astrbot.core.provider.entities import ProviderType
from astrbot.core.provider.provider import Provider
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

PLUGIN_NAME = "astrbot_plugin_model_status"

# 单个提供器检测超时时间(秒)
DEFAULT_TIMEOUT = 45.0
# 并发检测的最大数量
MAX_CONCURRENCY = 3
# 错误信息最长保留长度,避免响应体过大
MAX_ERROR_LEN = 500

# 持续检测默认设置
DEFAULT_SETTINGS = {
    "enabled": False,  # 是否启用持续检测
    "interval_minutes": 5,  # 检测间隔(分钟)
    "timeout": 30.0,  # 单个提供器检测超时(秒)
    "max_records_per_provider": 2000,  # 每个提供器最多保留的历史记录条数
    "failure_notify_enabled": False,  # 是否启用连续失败通知
    "failure_notify_threshold": 1,  # 连续失败多少次后通知管理员
    "failure_notify_cooldown_minutes": 360,  # 单模型通知间隔(分钟,同一提供器两次通知的最小间隔)
    "failure_notify_global_cooldown_minutes": 30,  # 全局通知间隔(分钟,任意通知后此时间内不发送其他通知)
    "failure_notify_dnd_enabled": False,  # 是否启用免打扰(在指定时段延迟推送)
    "failure_notify_dnd_start_hour": 22,  # 免打扰开始时间(小时,0-23)
    "failure_notify_dnd_start_minute": 0,  # 免打扰开始时间(分钟,0-59)
    "failure_notify_dnd_end_hour": 8,  # 免打扰结束时间(小时,0-23)
    "failure_notify_dnd_end_minute": 0,  # 免打扰结束时间(分钟,0-59)
}

# 提供器能力类型的中文展示名
PROVIDER_TYPE_LABELS = {
    ProviderType.CHAT_COMPLETION.value: "聊天对话",
    ProviderType.SPEECH_TO_TEXT.value: "语音识别 (STT)",
    ProviderType.TEXT_TO_SPEECH.value: "语音合成 (TTS)",
    ProviderType.EMBEDDING.value: "向量嵌入 (Embedding)",
    ProviderType.RERANK.value: "重排序 (Rerank)",
}


@register(
    PLUGIN_NAME,
    "XTsat",
    "在 WebUI 中检测 AstrBot 配置的所有模型提供器的可用性",
    "1.2.0",
)
class ModelStatusPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.plugin_config = config  # _conf_schema.json 的配置
        context.register_web_api(
            f"/{PLUGIN_NAME}/list",
            self.api_list_providers,
            ["GET"],
            "列出所有已加载的模型提供器",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/test",
            self.api_test_provider,
            ["POST"],
            "检测单个模型提供器的可用性",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/test_all",
            self.api_test_all,
            ["GET"],
            "流式检测所有模型提供器的可用性 (SSE)",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/continuous/status",
            self.api_get_continuous_status,
            ["GET"],
            "获取持续检测设置与全部提供器的状态汇总",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/continuous/settings",
            self.api_update_continuous_settings,
            ["POST"],
            "更新持续检测设置",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/continuous/check_now",
            self.api_check_now,
            ["GET"],
            "立即执行一轮持续检测并记录历史 (SSE)",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/continuous/history",
            self.api_continuous_history,
            ["GET"],
            "获取指定提供器的详细历史记录",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/disable",
            self.api_disable_provider,
            ["POST"],
            "禁用指定模型提供器",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/failure_status",
            self.api_failure_status,
            ["GET"],
            "获取连续失败状态与通知设置",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/failure_reset",
            self.api_failure_reset,
            ["POST"],
            "重置指定提供器的连续失败计数",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/notify_config",
            self.api_notify_config,
            ["GET"],
            "获取通知目标配置(来自 _conf_schema.json)",
        )
        context.register_web_api(
            f"/{PLUGIN_NAME}/notify_config",
            self.api_notify_config_update,
            ["POST"],
            "更新通知配置(来自 _conf_schema.json)",
        )
        self._data_lock = asyncio.Lock()
        self._check_task = None

    # ---------------------------------------------------------------- #
    # 内部工具方法
    # ---------------------------------------------------------------- #

    def _collect_providers(self) -> list:
        """收集所有已加载的提供器实例,按能力类型分组。"""
        pm = self.context.provider_manager
        groups = [
            (ProviderType.CHAT_COMPLETION, pm.provider_insts),
            (ProviderType.SPEECH_TO_TEXT, pm.stt_provider_insts),
            (ProviderType.TEXT_TO_SPEECH, pm.tts_provider_insts),
            (ProviderType.EMBEDDING, pm.embedding_provider_insts),
            (ProviderType.RERANK, pm.rerank_provider_insts),
        ]
        providers = []
        for ptype, insts in groups:
            for inst in insts:
                providers.append((ptype, inst))
        return providers

    def _provider_meta(self, prov) -> dict:
        """提取提供器的展示元信息。"""
        try:
            meta = prov.meta()
            provider_type = (
                meta.provider_type.value
                if hasattr(meta.provider_type, "value")
                else str(meta.provider_type)
            )
        except Exception as exc:  # 个别适配器可能未正确注册,容错降级
            logger.warning(f"获取提供器元信息失败: {exc}")
            provider_type = ""
            return {
                "id": str(getattr(prov, "provider_config", {}).get("id", "unknown")),
                "type": str(getattr(prov, "provider_config", {}).get("type", "unknown")),
                "provider_type": provider_type,
                "model": None,
                "label": "未知",
            }
        return {
            "id": meta.id,
            "type": meta.type,
            "provider_type": provider_type,
            "model": meta.model,
            "label": PROVIDER_TYPE_LABELS.get(
                provider_type,
                meta.type if meta.type else "未知",
            ),
        }

    def _using_provider_ids(self) -> set:
        """获取当前正在使用的提供器 ID 集合。
        
        直接从 AstrBot 配置中读取各能力类型启用的提供器 ID，
        包括默认对话模型、回退对话模型、图片标注模型、STT、TTS。
        """
        pm = self.context.provider_manager
        using_ids = set()

        settings = pm.provider_settings
        stt_settings = pm.provider_stt_settings
        tts_settings = pm.provider_tts_settings

        # 默认对话模型
        default_id = settings.get("default_provider_id")
        if default_id:
            using_ids.add(default_id)

        # 回退对话模型
        fallback_ids = settings.get("fallback_chat_models", [])
        if isinstance(fallback_ids, list):
            for fid in fallback_ids:
                if fid:
                    using_ids.add(fid)

        # 图片标注模型（多模态场景下解析图片文字）
        image_caption_id = settings.get("default_image_caption_provider_id")
        if image_caption_id:
            using_ids.add(image_caption_id)

        # 语音识别 (STT)
        if stt_settings.get("enable"):
            stt_id = stt_settings.get("provider_id")
            if stt_id:
                using_ids.add(stt_id)

        # 语音合成 (TTS)
        if tts_settings.get("enable"):
            tts_id = tts_settings.get("provider_id")
            if tts_id:
                using_ids.add(tts_id)

        return using_ids

    async def _test_single(self, prov, timeout: float) -> dict:
        """对单个提供器执行健康检测,返回带状态的元信息。

        成功时 ok=True;失败时 ok=False 且 error 为原因摘要。
        """
        meta = self._provider_meta(prov)
        started = time.monotonic()
        try:
            if isinstance(prov, Provider):
                # 聊天提供器的 test() 自带超时控制
                await prov.test(timeout=timeout)
            else:
                await asyncio.wait_for(prov.test(), timeout=timeout)
        except asyncio.TimeoutError:
            meta["ok"] = False
            meta["error"] = f"检测超时(超过 {int(timeout)} 秒)"
        except Exception as exc:
            meta["ok"] = False
            meta["error"] = str(exc)[:MAX_ERROR_LEN]
        else:
            meta["ok"] = True
            meta["error"] = None
        meta["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return meta

    # ---------------------------------------------------------------- #
    # Web API
    # ---------------------------------------------------------------- #

    async def api_list_providers(self):
        """GET list:列出所有已加载的模型提供器,附带最近 7 天检测历史。"""
        using_ids = self._using_provider_ids()
        records = self._load_history()
        now = int(time.time())
        week_secs = 7 * 24 * 3600

        # 按提供器聚合最近的检测历史
        history_by_id: dict = {}
        for rec in records:
            if rec["ts"] < now - week_secs:
                continue
            pid = rec["provider_id"]
            history_by_id.setdefault(pid, []).append(
                {
                    "ts": rec["ts"],
                    "status": "ok" if rec["ok"] else "fail",
                    "latency": rec.get("elapsed_ms"),
                }
            )

        items = []
        for _, prov in self._collect_providers():
            meta = self._provider_meta(prov)
            meta["is_using"] = meta["id"] in using_ids
            meta["history"] = history_by_id.get(meta["id"], [])
            items.append(meta)
        return json_response({"providers": items, "total": len(items)})

    async def api_test_provider(self):
        """POST test,请求体 {"id": str, "timeout"?: number}:检测单个提供器。"""
        payload = await request.json(default={})
        provider_id = payload.get("id")
        if not provider_id:
            return error_response("缺少 id 参数", status_code=400)
        try:
            timeout = float(payload.get("timeout", DEFAULT_TIMEOUT))
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        prov = await self.context.provider_manager.get_provider_by_id(provider_id)
        if prov is None:
            return error_response(f"未找到提供器: {provider_id}", status_code=404)
        result = await self._test_single(prov, timeout)
        try:
            await self._append_history([result])
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 写入检测历史失败: {exc}")
        return json_response(result)

    async def api_disable_provider(self):
        """POST disable,请求体 {"id": str}:禁用一个模型提供器。

        通过 AstrBot 的 update_provider() 将配置中的 enable 字段设为 False,
        这会触发 reload() 将提供器实例从内存中卸载。
        """
        payload = await request.json(default={})
        provider_id = payload.get("id")
        if not provider_id:
            return error_response("缺少 id 参数", status_code=400)

        pm = self.context.provider_manager
        config = pm.get_provider_config_by_id(provider_id)
        if config is None:
            return error_response(f"未找到提供器: {provider_id}", status_code=404)

        if not config.get("enable", True):
            return error_response(f"提供器 {provider_id} 已经是禁用状态", status_code=400)

        new_config = dict(config)
        new_config["enable"] = False

        try:
            await pm.update_provider(provider_id, new_config)
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 禁用提供器失败: {exc}")
            return error_response(f"禁用失败: {exc}", status_code=500)

        logger.info(f"[{PLUGIN_NAME}] 提供器 {provider_id} 已被用户禁用")
        return json_response({"ok": True, "id": provider_id})

    async def api_test_all(self):
        """GET test_all?timeout=45&id=a&id=b:以 SSE 流式检测所有(或指定)提供器。

        事件:
            {"type": "start", "total": N}
            {"type": "result", "provider": {...}}
            {"type": "done", "ok": N, "fail": N, "total": N}
        """
        try:
            timeout = float(request.query.get("timeout", DEFAULT_TIMEOUT))
        except (TypeError, ValueError):
            timeout = DEFAULT_TIMEOUT
        requested = request.query.getlist("id")

        candidates = [prov for _, prov in self._collect_providers()]
        if requested:
            wanted = set(requested)
            candidates = [p for p in candidates if p.meta().id in wanted]
        if not candidates:
            return error_response("没有可检测的模型提供器", status_code=400)

        semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

        async def run(prov):
            async with semaphore:
                return await self._test_single(prov, timeout)

        async def events():
            yield f"data: {json.dumps({'type': 'start', 'total': len(candidates)}, ensure_ascii=False)}\n\n"
            ok_count = 0
            fail_count = 0
            results: list = []
            tasks = [asyncio.create_task(run(p)) for p in candidates]
            try:
                for task in asyncio.as_completed(tasks):
                    result = await task
                    results.append(result)
                    if result["ok"]:
                        ok_count += 1
                    else:
                        fail_count += 1
                    payload = json.dumps(
                        {"type": "result", "provider": result},
                        ensure_ascii=False,
                    )
                    yield f"data: {payload}\n\n"
                done_payload = json.dumps(
                    {
                        "type": "done",
                        "ok": ok_count,
                        "fail": fail_count,
                        "total": len(candidates),
                    },
                    ensure_ascii=False,
                )
                yield f"data: {done_payload}\n\n"
            finally:
                # 取消未完成的任务,确保信号量被释放
                for t in tasks:
                    if not t.done():
                        t.cancel()
                # 无论如何都写入历史(即使客户端提前断开)
                if results:
                    try:
                        await self._append_history(results)
                    except Exception as exc:
                        logger.error(f"[{PLUGIN_NAME}] 写入检测历史失败: {exc}")

        return stream_response(events())

    # ---------------------------------------------------------------- #
    # 持续检测:数据持久化
    # ---------------------------------------------------------------- #

    def _data_dir(self) -> Path:
        return Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME

    def _settings_path(self) -> Path:
        return self._data_dir() / "settings.json"

    def _history_path(self) -> Path:
        return self._data_dir() / "history.json"

    def _load_settings(self) -> dict:
        """读取持续检测设置,不存在或损坏时返回默认值。"""
        try:
            data = json.loads(self._settings_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(DEFAULT_SETTINGS)
                merged.update(
                    {k: v for k, v in data.items() if k in DEFAULT_SETTINGS},
                )
                return merged
        except FileNotFoundError:
            pass
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 读取持续检测设置失败: {exc}")
        return dict(DEFAULT_SETTINGS)

    async def _save_settings(self, settings: dict) -> dict:
        """保存持续检测设置(仅保留已知字段)。"""
        merged = dict(DEFAULT_SETTINGS)
        merged.update({k: v for k, v in settings.items() if k in DEFAULT_SETTINGS})
        async with self._data_lock:
            self._data_dir().mkdir(parents=True, exist_ok=True)
            self._settings_path().write_text(
                json.dumps(merged, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return merged

    def _load_history(self) -> list:
        """读取检测历史记录(按时间先后排列)。"""
        try:
            data = json.loads(self._history_path().read_text(encoding="utf-8"))
            records = data.get("records", []) if isinstance(data, dict) else []
            return records if isinstance(records, list) else []
        except FileNotFoundError:
            return []
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 读取检测历史失败: {exc}")
            return []

    async def _append_history(self, results: list) -> None:
        """将一轮检测结果追加写入历史,并按提供器裁剪条数上限。"""
        if not results:
            return
        async with self._data_lock:
            settings = self._load_settings()
            max_records = max(1, int(settings["max_records_per_provider"]))
            records = self._load_history()
            now = int(time.time())
            records.extend(
                {
                    "ts": now,
                    "provider_id": r["id"],
                    "ok": bool(r["ok"]),
                    "elapsed_ms": r.get("elapsed_ms"),
                    "error": r.get("error"),
                }
                for r in results
            )
            # 逆序遍历,每个提供器保留最近的 max_records 条
            kept = {}
            pruned = []
            for rec in reversed(records):
                pid = rec["provider_id"]
                if kept.get(pid, 0) >= max_records:
                    continue
                kept[pid] = kept.get(pid, 0) + 1
                pruned.append(rec)
            pruned.reverse()
            self._data_dir().mkdir(parents=True, exist_ok=True)
            self._history_path().write_text(
                json.dumps({"records": pruned}, ensure_ascii=False),
                encoding="utf-8",
            )

    def _failure_state_path(self) -> Path:
        """返回连续失败状态文件的路径。"""
        return self._data_dir() / "failure_state.json"

    def _load_failure_state(self) -> dict:
        """读取连续失败跟踪状态,文件不存在或损坏时返回默认值。"""
        try:
            data = json.loads(self._failure_state_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "consecutive_failures": data.get("consecutive_failures", {}),
                    "last_notify_ts": data.get("last_notify_ts", {}),
                    "last_global_notify_ts": data.get("last_global_notify_ts", 0),
                }
        except FileNotFoundError:
            pass
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 读取连续失败状态失败: {exc}")
        return {"consecutive_failures": {}, "last_notify_ts": {}, "last_global_notify_ts": 0, "pending_notifications": []}

    async def _save_failure_state(self, state: dict) -> None:
        """保存连续失败跟踪状态到 failure_state.json。"""
        async with self._data_lock:
            self._data_dir().mkdir(parents=True, exist_ok=True)
            self._failure_state_path().write_text(
                json.dumps(state, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

    async def _update_failure_counts(self, results: list) -> None:
        """根据本轮检测结果更新各提供器的连续失败计数。

        - ok=True → 重置该提供器计数为 0
        - ok=False → 递增该提供器计数
        """
        state = self._load_failure_state()
        cf = state.setdefault("consecutive_failures", {})
        for r in results:
            pid = r["id"]
            if r["ok"]:
                cf[pid] = 0
            else:
                cf[pid] = cf.get(pid, 0) + 1
        state["consecutive_failures"] = cf
        await self._save_failure_state(state)

    def _build_notify_targets(self) -> list[dict]:
        """构建通知目标列表,合并管理员(如开关打开)和自定义通知目标。"""
        targets = []

        # 获取运行中的平台实例(统一使用 meta().id 作为 platform_name)
        platforms = []
        try:
            platforms = self.context.platform_manager.get_insts()
        except AttributeError:
            try:
                platforms = self.context.platform_manager.platform_insts
            except AttributeError:
                pass

        # 平台名→平台ID映射(支持用户填写平台别名)
        platform_map: dict[str, str] = {}
        for p in platforms:
            pid = p.meta().id
            platform_map[pid] = pid
            platform_map[p.meta().name] = pid  # 别名映射

        # ① 自定义通知目标(来自 _conf_schema.json)
        cfg = self.plugin_config or {}
        custom_targets = cfg.get("notify_targets", [])
        if isinstance(custom_targets, list):
            for t in custom_targets:
                if not isinstance(t, dict):
                    continue
                user_platform = str(t.get("platform", "")).strip()
                session_id = str(t.get("session_id", "")).strip()
                if not user_platform or not session_id:
                    continue
                # 匹配用户填写的平台名到运行中平台的 meta().id
                resolved = platform_map.get(user_platform, user_platform)
                if resolved != user_platform:
                    logger.info(f"[{PLUGIN_NAME}] 平台 '{user_platform}' 已匹配到 '{resolved}'")
                targets.append({
                    "platform_name": resolved,
                    "message_type": (
                        MessageType.FRIEND_MESSAGE
                        if str(t.get("message_type", "")) == "FriendMessage"
                        else MessageType.GROUP_MESSAGE
                    ),
                    "session_id": session_id,
                    "label": "自定义目标",
                })

        # ② 管理员(来自 _conf_schema.json)
        if cfg.get("notify_admins", True):
            admin_ids = []
            try:
                ids = self.context._config.get("admins_id", [])
                if isinstance(ids, list):
                    admin_ids = [str(a) for a in ids]
            except Exception:
                try:
                    ids = getattr(self.context._config, "admins_id", [])
                    if isinstance(ids, list):
                        admin_ids = [str(a) for a in ids]
                except Exception:
                    pass

            for p in platforms:
                platform_name = p.meta().id
                for admin_id in admin_ids:
                    targets.append({
                        "platform_name": platform_name,
                        "message_type": MessageType.FRIEND_MESSAGE,
                        "session_id": admin_id,
                        "label": f"管理员({admin_id})",
                    })

        return targets

    async def _send_admin_notification(
        self, provider_id: str, consecutive_count: int, last_error: str | None
    ) -> None:
        """向通知目标发送连续失败通知消息。"""
        targets = self._build_notify_targets()
        if not targets:
            logger.warning(f"[{PLUGIN_NAME}] 无通知目标(未配置管理员且无自定义目标),跳过通知")
            return

        now_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        notification_text = (
            f"⚠️ 模型提供器 {provider_id} 已连续失败 {consecutive_count} 次,请检查!\n"
            f"失败时间: {now_str}\n"
            f"最近错误: {last_error or '未知'}"
        )

        sent = False
        for t in targets:
            try:
                message_type = t["message_type"]
                if isinstance(message_type, str):
                    message_type = (
                        MessageType.FRIEND_MESSAGE
                        if message_type == "FriendMessage"
                        else MessageType.GROUP_MESSAGE
                    )
                session = MessageSesion(
                    platform_name=t["platform_name"],
                    message_type=message_type,
                    session_id=t["session_id"],
                )
                message_chain = MessageChain().message(notification_text)
                await self.context.send_message(session, message_chain)
                sent = True
                logger.info(
                    f"[{PLUGIN_NAME}] 已向 {t['label']} (平台={t['platform_name']}) 发送通知"
                )
            except Exception as exc:
                logger.warning(
                    f"[{PLUGIN_NAME}] 向 {t['label']} (平台={t['platform_name']}) 发送通知失败: {exc}"
                )

        if not sent:
            logger.warning(f"[{PLUGIN_NAME}] 所有通知发送均失败: {provider_id} 连续失败 {consecutive_count} 次")

    def _is_in_dnd(self, settings: dict) -> bool:
        """判断当前时间是否在免打扰时段内。

        支持跨天时段(如 22:00-08:00):start > end 时表示跨天。
        """
        if not settings.get("failure_notify_dnd_enabled", False):
            return False
        now = time.localtime()
        now_minutes = now.tm_hour * 60 + now.tm_min
        start_h = max(0, min(23, int(settings.get("failure_notify_dnd_start_hour", 22))))
        start_m = max(0, min(59, int(settings.get("failure_notify_dnd_start_minute", 0))))
        end_h = max(0, min(23, int(settings.get("failure_notify_dnd_end_hour", 8))))
        end_m = max(0, min(59, int(settings.get("failure_notify_dnd_end_minute", 0))))
        start_minutes = start_h * 60 + start_m
        end_minutes = end_h * 60 + end_m
        if start_minutes <= end_minutes:
            return start_minutes <= now_minutes < end_minutes
        else:
            # 跨天时段: 如 22:00-08:00 → 22:00~23:59 或 00:00~08:00
            return now_minutes >= start_minutes or now_minutes < end_minutes

    async def _send_pending_notifications(self, settings: dict) -> None:
        """发送失败状态中积压的延迟通知(仅在非免打扰时段调用)。

        按提供器逐个排队发送(间隔 3 秒),避免同时轰炸管理员。
        每个提供器发送后更新全局冷却时间戳,后续提供器受全局冷却约束。
        """
        state = self._load_failure_state()
        pending = state.get("pending_notifications", [])
        if not pending:
            return

        # 获取当前仍在失败的提供器 ID 集合
        current_failures = {
            pid for pid, cnt in state.get("consecutive_failures", {}).items() if cnt > 0
        }

        # 去重并分类
        still_failing: dict[str, dict] = {}
        recovered: dict[str, dict] = {}
        for item in pending:
            pid = item["provider_id"]
            if pid in current_failures:
                still_failing[pid] = item
            else:
                recovered[pid] = item

        now = int(time.time())
        lnt = state.setdefault("last_notify_ts", {})
        last_global = state.get("last_global_notify_ts", 0)
        per_provider_secs = max(1, int(settings.get("failure_notify_cooldown_minutes", 360))) * 60
        global_secs = max(1, int(settings.get("failure_notify_global_cooldown_minutes", 30))) * 60

        # 全局冷却检查:冷却期内暂不发送,保留在 pending 中
        if now - last_global < global_secs:
            logger.info(f"[{PLUGIN_NAME}] 全局冷却期内,{len(pending)} 条积压通知暂不发送")
            return

        # 仍在失败的:逐个排队发送(间隔 3 秒)
        for pid, item in still_failing.items():
            if now - lnt.get(pid, 0) < per_provider_secs:
                continue
            await self._send_admin_notification(
                pid, item["consecutive_count"], item.get("error")
            )
            lnt[pid] = now
            last_global = now
            # 排队间隔,下一条等 3 秒再发
            await asyncio.sleep(3)

        # 已恢复的:发送恢复通知(不受冷却限制)
        for pid, item in recovered.items():
            await self._send_admin_recovery_notification(
                pid, item["consecutive_count"]
            )
            await asyncio.sleep(2)

        state["pending_notifications"] = []
        state["last_notify_ts"] = lnt
        state["last_global_notify_ts"] = last_global
        await self._save_failure_state(state)

    async def _send_admin_recovery_notification(
        self, provider_id: str, fail_count: int
    ) -> None:
        """向通知目标发送提供器已恢复正常的通知。"""
        targets = self._build_notify_targets()
        if not targets:
            return

        now_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        recovery_text = (
            f"✅ 模型提供器 {provider_id} 已恢复正常。\n"
            f"(此前连续失败 {fail_count} 次，恢复时间: {now_str})"
        )

        for t in targets:
            try:
                message_type = t["message_type"]
                if isinstance(message_type, str):
                    message_type = (
                        MessageType.FRIEND_MESSAGE
                        if message_type == "FriendMessage"
                        else MessageType.GROUP_MESSAGE
                    )
                session = MessageSesion(
                    platform_name=t["platform_name"],
                    message_type=message_type,
                    session_id=t["session_id"],
                )
                message_chain = MessageChain().message(recovery_text)
                await self.context.send_message(session, message_chain)
                logger.info(
                    f"[{PLUGIN_NAME}] 已向 {t['label']} 发送恢复通知: {provider_id}"
                )
            except Exception as exc:
                logger.warning(
                    f"[{PLUGIN_NAME}] 发送恢复通知失败({t['label']}): {exc}"
                )

    async def _check_and_notify(self, results: list) -> None:
        """检查连续失败阈值并在满足条件时发送管理员通知。

        免打扰机制:
        - 在免打扰时段内,通知不会立即发送,而是写入 pending_notifications 队列。
        - 每轮检测开始时,先检查是否有积压的延迟通知,非免打扰时段则立即发送。
        - 冷却时间在发送成功后生效(无论立即还是延迟)。
        """
        await self._update_failure_counts(results)
        settings = self._load_settings()
        if not settings.get("failure_notify_enabled", False):
            # 静默跳过,不刷日志。如需通知,请在 WebUI 开启「失败通知」开关。
            return
        threshold = max(1, int(settings.get("failure_notify_threshold", 1)))
        per_provider_secs = max(1, int(settings.get("failure_notify_cooldown_minutes", 360))) * 60
        global_secs = max(1, int(settings.get("failure_notify_global_cooldown_minutes", 30))) * 60
        now = int(time.time())

        state = self._load_failure_state()
        cf = state.get("consecutive_failures", {})
        lnt = state.get("last_notify_ts", {})
        last_global = state.get("last_global_notify_ts", 0)
        pending = list(state.get("pending_notifications", []))

        # 先发送积压的延迟通知(仅在非免打扰时段且全局冷却到期)
        if not self._is_in_dnd(settings) and now - last_global >= global_secs:
            await self._send_pending_notifications(settings)
            # 重新加载
            state = self._load_failure_state()
            lnt = state.get("last_notify_ts", {})
            last_global = state.get("last_global_notify_ts", 0)
            pending = []

        notified = False
        any_sent = False  # 本轮是否已成功发送过通知(用于全局冷却)
        for r in results:
            if r["ok"]:
                continue
            pid = r["id"]
            count = cf.get(pid, 0)
            if count < threshold:
                continue
            # 单模型冷却检查
            if now - lnt.get(pid, 0) < per_provider_secs:
                continue
            # 检查是否已在 pending 中:是则更新 count/error,否则新增
            existing = next((p for p in pending if p["provider_id"] == pid), None)
            if existing is not None:
                existing["consecutive_count"] = count
                existing["error"] = r.get("error")
                notified = True
                continue

            if self._is_in_dnd(settings):
                # 免打扰时段:延迟推送
                pending.append({
                    "provider_id": pid,
                    "consecutive_count": count,
                    "error": r.get("error"),
                })
                logger.info(f"[{PLUGIN_NAME}] 提供器 {pid} 处于免打扰时段,通知已延迟")
                notified = True
            elif any_sent and now - last_global < global_secs:
                # 全局冷却期内(本轮已发过通知):排队延迟
                pending.append({
                    "provider_id": pid,
                    "consecutive_count": count,
                    "error": r.get("error"),
                })
                logger.info(f"[{PLUGIN_NAME}] 提供器 {pid} 处于全局冷却期,通知已排队")
                notified = True
            else:
                logger.info(f"[{PLUGIN_NAME}] 准备发送通知: {pid} 连续失败 {count} 次")
                await self._send_admin_notification(pid, count, r.get("error"))
                lnt[pid] = now
                any_sent = True
                notified = True

        if notified:
            state["last_notify_ts"] = lnt
            if any_sent:
                state["last_global_notify_ts"] = now
            state["pending_notifications"] = pending
            await self._save_failure_state(state)

    # ---------------------------------------------------------------- #
    # 持续检测:状态聚合
    # ---------------------------------------------------------------- #

    def _build_timeline(self, week_recs: list[dict], days: int = 7, bucket_hours: int = 4) -> list[dict]:
        """从周记录生成紧凑时间线。

        将 days 天按 bucket_hours 间隔分桶（默认 4 小时 = 42 桶），
        每桶返回 status/ok/fail/total/avg_elapsed_ms，以及该桶的时间区间
        ts/end_ts（前端点击色块时按此区间取逐条记录，避免硬编码桶长）。
        """
        now = int(time.time())
        start = now - days * 86400
        bucket_seconds = bucket_hours * 3600
        total_buckets = days * 24 // bucket_hours  # 42

        # 按桶分组记录
        buckets: dict[int, list[dict]] = {}
        for rec in week_recs:
            if rec["ts"] < start or rec["ts"] > now:
                continue
            idx = (rec["ts"] - start) // bucket_seconds
            if 0 <= idx < total_buckets:
                buckets.setdefault(idx, []).append(rec)

        result: list[dict] = []
        for i in range(total_buckets):
            bucket_start = start + i * bucket_seconds
            recs = buckets.get(i, [])
            total = len(recs)
            if total == 0:
                result.append({
                    "status": "none", "ts": bucket_start,
                    "end_ts": bucket_start + bucket_seconds,
                    "ok": 0, "fail": 0, "total": 0,
                    "avg_elapsed_ms": None, "error": None,
                })
                continue
            ok = sum(1 for r in recs if r["ok"])
            fail = total - ok
            elapsed_vals = [r["elapsed_ms"] for r in recs if r.get("elapsed_ms") is not None]
            avg_elapsed = round(sum(elapsed_vals) / len(elapsed_vals)) if elapsed_vals else None
            # 取最近一条失败的错误信息
            errors = [r.get("error") for r in recs if not r["ok"] and r.get("error")]
            status = "fail" if fail > 0 else "ok"
            result.append({
                "status": status, "ts": bucket_start,
                "end_ts": bucket_start + bucket_seconds,
                "ok": ok, "fail": fail, "total": total,
                "avg_elapsed_ms": avg_elapsed,
                "error": errors[-1] if errors else None,
            })
        return result

    def _build_continuous_status(self) -> dict:
        """汇总持续检测状态:设置 + 全局状态 + 各提供器的当前状态/可用率/7 天时间线。"""
        settings = self._load_settings()
        records = self._load_history()
        using_ids = self._using_provider_ids()
        now = int(time.time())
        day_secs = 24 * 3600
        week_secs = 7 * day_secs

        by_provider: dict = {}
        for rec in records:
            by_provider.setdefault(rec["provider_id"], []).append(rec)

        providers = []
        for _, prov in self._collect_providers():
            meta = self._provider_meta(prov)
            pid = meta["id"]
            recs = by_provider.get(pid, [])
            last = recs[-1] if recs else None

            week_recs = [r for r in recs if r["ts"] >= now - week_secs]

            # 紧凑时间线（4 小时桶，42 段）
            timeline = self._build_timeline(week_recs, days=7, bucket_hours=4)

            def _uptime(recs_subset) -> float | None:
                if not recs_subset:
                    return None
                ok_cnt = sum(1 for r in recs_subset if r["ok"])
                return round(ok_cnt / len(recs_subset) * 100, 2)

            # 7 天平均延迟（仅成功检测）
            ok_elapsed = [r["elapsed_ms"] for r in week_recs if r["ok"] and r.get("elapsed_ms") is not None]
            avg_elapsed = round(sum(ok_elapsed) / len(ok_elapsed)) if ok_elapsed else None

            providers.append(
                {
                    **meta,
                    "is_using": pid in using_ids,
                    "last_status": (
                        "ok" if last["ok"] else "fail"
                    )
                    if last
                    else "unknown",
                    "last_ts": last["ts"] if last else None,
                    "last_elapsed_ms": last.get("elapsed_ms") if last else None,
                    "last_error": (last.get("error") or None) if last else None,
                    "uptime_24h": _uptime([r for r in recs if r["ts"] >= now - day_secs]),
                    "uptime_7d": _uptime(week_recs),
                    "checks_24h": sum(1 for r in recs if r["ts"] >= now - day_secs),
                    "checks_7d": len(week_recs),
                    "avg_elapsed_ms": avg_elapsed,
                    "timeline": timeline,
                }
            )

        # 全局状态：基于每个提供器 7 天内最后一条检测记录
        global_status = "unknown"
        week_7d_last: dict[str, dict] = {}
        for rec in records:
            if rec["ts"] >= now - week_secs:
                week_7d_last[rec["provider_id"]] = rec
        if week_7d_last:
            global_status = "ok"
            for last in week_7d_last.values():
                if not last["ok"]:
                    global_status = "fail"
                    break

        # 连续失败通知状态
        failure_state = self._load_failure_state()
        cf = failure_state.get("consecutive_failures", {})
        lnt = failure_state.get("last_notify_ts", {})
        threshold = max(1, int(settings.get("failure_notify_threshold", 1)))
        failure_notify = {
            "enabled": bool(settings.get("failure_notify_enabled", False)),
            "settings": {
                "threshold": threshold,
                "cooldown_minutes": int(settings.get("failure_notify_cooldown_minutes", 360)),
                "global_cooldown_minutes": int(settings.get("failure_notify_global_cooldown_minutes", 30)),
                "dnd_enabled": bool(settings.get("failure_notify_dnd_enabled", False)),
                "dnd_start_hour": int(settings.get("failure_notify_dnd_start_hour", 22)),
                "dnd_start_minute": int(settings.get("failure_notify_dnd_start_minute", 0)),
                "dnd_end_hour": int(settings.get("failure_notify_dnd_end_hour", 8)),
                "dnd_end_minute": int(settings.get("failure_notify_dnd_end_minute", 0)),
            },
            "pending": failure_state.get("pending_notifications", []),
            "failures": {
                pid: {
                    "consecutive_failures": count,
                    "last_notify_ts": lnt.get(pid),
                    "is_breached": count >= threshold,
                }
                for pid, count in cf.items()
            },
        }

        return {
            "settings": settings,
            "global_status": global_status,
            "providers": providers,
            "failure_notify": failure_notify,
        }

    # ---------------------------------------------------------------- #
    # 持续检测:执行与调度
    # ---------------------------------------------------------------- #

    async def _run_continuous_check(self, timeout: float | None = None) -> list:
        """执行一轮持续检测(并发),返回结果列表;调用方负责写入历史。"""
        settings = self._load_settings()
        if timeout is None:
            timeout = float(settings["timeout"] or DEFAULT_TIMEOUT)
        candidates = [prov for _, prov in self._collect_providers()]
        if not candidates:
            return []
        semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

        async def run(prov):
            async with semaphore:
                return await self._test_single(prov, timeout)

        return await asyncio.gather(*(run(p) for p in candidates))

    async def _check_loop(self) -> None:
        """持续检测后台任务:按设置间隔循环执行。"""
        while True:
            try:
                settings = self._load_settings()
                if settings["enabled"]:
                    try:
                        results = await self._run_continuous_check()
                        await self._append_history(results)
                        await self._check_and_notify(results)
                        fail_cnt = sum(1 for r in results if not r["ok"])
                        logger.info(
                            f"[{PLUGIN_NAME}] 持续检测完成:"
                            f"{len(results) - fail_cnt}/{len(results)} 个提供器正常"
                        )
                    except Exception as exc:
                        logger.error(f"[{PLUGIN_NAME}] 持续检测执行失败: {exc}")
                interval = max(1, int(settings["interval_minutes"])) * 60
            except Exception as exc:
                logger.error(f"[{PLUGIN_NAME}] 持续检测循环异常: {exc}")
                interval = 60
            await asyncio.sleep(interval)

    # ---------------------------------------------------------------- #
    # 持续检测:Web API
    # ---------------------------------------------------------------- #

    async def api_get_continuous_status(self):
        """GET continuous/status:获取持续检测设置、全局状态与全部提供器汇总。"""
        return json_response(self._build_continuous_status())

    async def api_update_continuous_settings(self):
        """POST continuous/settings:更新持续检测设置(部分字段可省略)。"""
        payload = await request.json(default={})
        merged = self._load_settings()
        if "enabled" in payload:
            merged["enabled"] = bool(payload["enabled"])
        if "interval_minutes" in payload:
            try:
                merged["interval_minutes"] = max(1, int(payload["interval_minutes"]))
            except (TypeError, ValueError):
                pass
        if "timeout" in payload:
            try:
                merged["timeout"] = min(max(float(payload["timeout"]), 5.0), 300.0)
            except (TypeError, ValueError):
                pass
        if "max_records_per_provider" in payload:
            try:
                merged["max_records_per_provider"] = max(
                    100,
                    min(int(payload["max_records_per_provider"]), 10000),
                )
            except (TypeError, ValueError):
                pass
        if "failure_notify_enabled" in payload:
            merged["failure_notify_enabled"] = bool(payload["failure_notify_enabled"])
        if "failure_notify_threshold" in payload:
            try:
                merged["failure_notify_threshold"] = max(1, int(payload["failure_notify_threshold"]))
            except (TypeError, ValueError):
                pass
        if "failure_notify_cooldown_minutes" in payload:
            try:
                merged["failure_notify_cooldown_minutes"] = max(1, int(payload["failure_notify_cooldown_minutes"]))
            except (TypeError, ValueError):
                pass
        if "failure_notify_global_cooldown_minutes" in payload:
            try:
                merged["failure_notify_global_cooldown_minutes"] = max(1, int(payload["failure_notify_global_cooldown_minutes"]))
            except (TypeError, ValueError):
                pass
        if "failure_notify_dnd_enabled" in payload:
            merged["failure_notify_dnd_enabled"] = bool(payload["failure_notify_dnd_enabled"])
        if "failure_notify_dnd_start_hour" in payload:
            try:
                merged["failure_notify_dnd_start_hour"] = max(0, min(23, int(payload["failure_notify_dnd_start_hour"])))
            except (TypeError, ValueError):
                pass
        if "failure_notify_dnd_end_hour" in payload:
            try:
                merged["failure_notify_dnd_end_hour"] = max(0, min(23, int(payload["failure_notify_dnd_end_hour"])))
            except (TypeError, ValueError):
                pass
        if "failure_notify_dnd_start_minute" in payload:
            try:
                merged["failure_notify_dnd_start_minute"] = max(0, min(59, int(payload["failure_notify_dnd_start_minute"])))
            except (TypeError, ValueError):
                pass
        if "failure_notify_dnd_end_minute" in payload:
            try:
                merged["failure_notify_dnd_end_minute"] = max(0, min(59, int(payload["failure_notify_dnd_end_minute"])))
            except (TypeError, ValueError):
                pass
        if "render_mode" in payload:
            mode = str(payload["render_mode"]).strip().lower()
            if mode in ("pillow", "playwright", "text"):
                merged["render_mode"] = mode
        saved = await self._save_settings(merged)
        return json_response({"settings": saved})

    async def api_check_now(self):
        """GET continuous/check_now:立即执行一轮持续检测(SSE),结果写入历史。

        事件:
            {"type": "start", "total": N}
            {"type": "result", "provider": {...}}
            {"type": "done", "ok": N, "fail": N, "total": N}
        """
        settings = self._load_settings()
        try:
            timeout = float(
                request.query.get("timeout", settings["timeout"] or DEFAULT_TIMEOUT),
            )
        except (TypeError, ValueError):
            timeout = float(settings["timeout"] or DEFAULT_TIMEOUT)

        candidates = [prov for _, prov in self._collect_providers()]
        if not candidates:
            return error_response("没有可检测的模型提供器", status_code=400)

        semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

        async def run(prov):
            async with semaphore:
                return await self._test_single(prov, timeout)

        async def events():
            yield (
                f"data: {json.dumps({'type': 'start', 'total': len(candidates)}, ensure_ascii=False)}\n\n"
            )
            results = []
            ok_count = 0
            fail_count = 0
            tasks = [asyncio.create_task(run(p)) for p in candidates]
            try:
                for task in asyncio.as_completed(tasks):
                    result = await task
                    results.append(result)
                    if result["ok"]:
                        ok_count += 1
                    else:
                        fail_count += 1
                    payload = json.dumps(
                        {"type": "result", "provider": result},
                        ensure_ascii=False,
                    )
                    yield f"data: {payload}\n\n"
                try:
                    await self._append_history(results)
                    await self._check_and_notify(results)
                except Exception as exc:
                    logger.error(f"[{PLUGIN_NAME}] 写入检测历史失败: {exc}")
                done_payload = json.dumps(
                    {
                        "type": "done",
                        "ok": ok_count,
                        "fail": fail_count,
                        "total": len(candidates),
                    },
                    ensure_ascii=False,
                )
                yield f"data: {done_payload}\n\n"
            finally:
                # 客户端断开或重新检测时,取消所有尚未完成的任务,
                # 释放信号量槽位以便新一轮检测立即开始
                for t in tasks:
                    if not t.done():
                        t.cancel()

        return stream_response(events())

    async def api_continuous_history(self):
        """GET continuous/history:获取指定提供器的详细历史记录。

        查询参数:
            provider_id: 提供器 ID（必填）
            hours: 时间范围（小时，默认 168 = 7 天；传了 start_ts/end_ts 时忽略）
            start_ts / end_ts: 精确时间窗（秒级时间戳，左闭右开），前端按时间线色块区间取数用
            limit: 最大返回条数（默认 200）
        """
        provider_id = request.query.get("provider_id")
        if not provider_id:
            return error_response("缺少 provider_id 参数", status_code=400)

        limit = 200
        try:
            limit = max(1, int(request.query.get("limit", 200)))
        except (TypeError, ValueError):
            pass

        now = int(time.time())
        hours = 168
        start = now - hours * 3600
        end = now + 1  # 右端留 1 秒，保持「包含当前时刻」的旧语义

        start_raw = request.query.get("start_ts")
        end_raw = request.query.get("end_ts")
        if start_raw and end_raw:
            # 按时间窗取数：不受 7 天 + limit 截断影响，早时段也能取全
            try:
                start, end = int(start_raw), int(end_raw)
                if start > end:
                    start, end = end, start
            except (TypeError, ValueError):
                start, end = now - hours * 3600, now + 1
        else:
            try:
                hours = max(1, int(request.query.get("hours", 168)))
            except (TypeError, ValueError):
                hours = 168
            start = now - hours * 3600

        records = self._load_history()
        filtered = [
            r for r in records
            if r["provider_id"] == provider_id and start <= r["ts"] < end
        ]
        filtered.sort(key=lambda r: r["ts"], reverse=True)
        filtered = filtered[:limit]

        return json_response({
            "provider_id": provider_id,
            "hours": hours,
            "start_ts": start,
            "end_ts": end,
            "limit": limit,
            "total": len(filtered),
            "records": filtered,
        })

    async def api_failure_status(self):
        """GET failure_status:获取连续失败状态与通知设置。"""
        failure_state = self._load_failure_state()
        settings = self._load_settings()
        threshold = max(1, int(settings.get("failure_notify_threshold", 1)))
        cf = failure_state.get("consecutive_failures", {})
        lnt = failure_state.get("last_notify_ts", {})

        failures = {}
        for pid, count in cf.items():
            failures[pid] = {
                "consecutive_failures": count,
                "last_notify_ts": lnt.get(pid),
                "is_breached": count >= threshold,
            }

        return json_response(
            {
                "settings": {
                    "failure_notify_threshold": threshold,
                    "failure_notify_cooldown_minutes": int(
                        settings.get("failure_notify_cooldown_minutes", 360)
                    ),
                    "failure_notify_global_cooldown_minutes": int(
                        settings.get("failure_notify_global_cooldown_minutes", 30)
                    ),
                },
                "failures": failures,
            }
        )

    async def api_failure_reset(self):
        """POST failure_reset:重置指定提供器的连续失败计数。

        请求体: {"provider_id": str}
        """
        payload = await request.json(default={})
        provider_id = payload.get("provider_id")
        if not provider_id:
            return error_response("缺少 provider_id 参数", status_code=400)

        state = self._load_failure_state()
        cf = state.get("consecutive_failures", {})
        if provider_id not in cf:
            return error_response(
                f"未找到提供器 {provider_id} 的失败记录", status_code=404
            )

        cf[provider_id] = 0
        state["consecutive_failures"] = cf
        await self._save_failure_state(state)
        logger.info(f"[{PLUGIN_NAME}] 已重置提供器 {provider_id} 的连续失败计数")
        return json_response({"ok": True, "provider_id": provider_id})

    async def api_notify_config(self):
        """GET notify_config:获取通知目标配置(来自 _conf_schema.json)。"""
        cfg = self.plugin_config or {}
        targets = []
        custom_targets = cfg.get("notify_targets", [])
        if isinstance(custom_targets, list):
            for t in custom_targets:
                if isinstance(t, dict):
                    targets.append({
                        "platform": t.get("platform", ""),
                        "message_type": t.get("message_type", ""),
                        "session_id": t.get("session_id", ""),
                    })
        return json_response({
            "notify_admins": cfg.get("notify_admins", True),
            "notify_targets": targets,
        })

    async def api_notify_config_update(self):
        """POST notify_config:更新通知配置(来自 _conf_schema.json)。"""
        if self.plugin_config is None:
            return error_response("插件配置不可用", status_code=500)
        payload = await request.json(default={})
        if "notify_admins" in payload:
            self.plugin_config["notify_admins"] = bool(payload["notify_admins"])
            self.plugin_config.save_config()
        return json_response({"ok": True})

    # ---------------------------------------------------------------- #
    # 聊天命令: /模型状态
    # ---------------------------------------------------------------- #

    # fmt: off
    # HTML 模板(html_render 回退用，需 Playwright)
    STATUS_TMPL = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=680">
<style>*{margin:0;padding:0;box-sizing:border-box}body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;background:#1a1a2e;color:#e5e7eb;padding:28px 32px;width:680px}.header{margin-bottom:20px}.header h1{font-size:26px;font-weight:700}.header .time{font-size:12px;color:#6b7280;margin-top:6px}.summary{display:flex;gap:16px;margin-bottom:22px;padding:14px 20px;border-radius:12px;background:#1e2430;border:1px solid #2d323a}.sum-ok{color:#4ade80;font-weight:600;font-size:14px}.sum-fail{color:#f87171;font-weight:600;font-size:14px}.sum-total{color:#9ca3af;font-size:14px}table{width:100%;border-collapse:collapse}th{text-align:left;padding:10px 14px;font-size:11px;color:#6b7280;text-transform:uppercase;letter-spacing:.5px;border-bottom:2px solid #2d323a}td{padding:12px 14px;font-size:13px;border-bottom:1px solid #1e2430}.st-ok{color:#4ade80;font-weight:600}.st-fail{color:#f87171;font-weight:600}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:8px;vertical-align:middle}.dot-ok{background:#4ade80}.dot-fail{background:#f87171}.model-id{color:#9ca3af;font-size:12px;margin-left:6px}.error-cell{color:#f87171;font-size:11px;max-width:200px;word-break:break-all}.footer{margin-top:18px;font-size:11px;color:#4a4a6a;text-align:center}</style></head>
<body><div class="header"><h1>模型连通性检测</h1><div class="time">{{ timestamp }}</div></div>
<div class="summary"><span class="sum-total">共 {{ total }} 个提供器</span><span class="sum-ok">正常 {{ ok_count }}</span>{% if fail_count > 0 %}<span class="sum-fail">失败 {{ fail_count }}</span>{% endif %}</div>
<table><thead><tr><th style="width:28%">提供器</th><th style="width:18%">能力类型</th><th style="width:24%">模型</th><th style="width:30%">状态</th></tr></thead>
<tbody>{% for p in providers %}<tr><td><span class="dot {% if p.ok %}dot-ok{% else %}dot-fail{% endif %}"></span>{{ p.type }}{% if p.id %}<span class="model-id">{{ p.id }}</span>{% endif %}</td><td>{{ p.label or '-' }}</td><td>{{ p.model or '-' }}</td><td>{% if p.ok %}<span class="st-ok">正常</span><span style="color:#9ca3af;margin-left:8px">({{ p.elapsed_ms }}ms)</span>{% else %}<span class="st-fail">失败</span>{% if p.error %}<div class="error-cell">{{ p.error[:120] }}</div>{% endif %}{% endif %}</td></tr>{% endfor %}</tbody></table>
<div class="footer">AstrBot 模型状态检测 · {{ timestamp }}</div></body></html>"""
    # fmt: on

    # ---- Pillow 轻量渲染 ----

    # 每行最小高度
    _ROW_H_NORMAL = 46
    # 有错误时额外高度（显示在状态列第二行）
    _ROW_H_ERR_EXTRA = 22

    @staticmethod
    def _get_cjk_font(size: int):
        """获取 CJK 字体。优先使用插件自带的 cjk_font.ttf（smSans，SIL OFL，~2MB）。"""
        import os as _os
        from PIL import ImageFont

        # 插件自带字体
        bundled = Path(__file__).parent / "cjk_font.ttf"
        if _os.path.isfile(str(bundled)):
            return ImageFont.truetype(str(bundled), size, index=0)

        # 系统字体兜底
        import platform
        candidates = []
        sysname = platform.system()
        if sysname == "Windows":
            try:
                fd = _os.environ.get("WINDIR", "C:/Windows") + "/Fonts"
                for fname in _os.listdir(fd):
                    low = fname.lower()
                    if not (low.endswith(".ttc") or low.endswith(".ttf")):
                        continue
                    if any(k in low for k in ["msyh", "simhei", "simsun"]):
                        candidates.append(_os.path.join(fd, fname))
            except OSError:
                pass
        elif sysname == "Darwin":
            for fd in ["/System/Library/Fonts", "/Library/Fonts"]:
                try:
                    for fname in _os.listdir(fd):
                        low = fname.lower()
                        if low.endswith((".ttc", ".ttf", ".otf")) and any(
                            k in low for k in ["pingfang", "stheiti"]
                        ):
                            candidates.append(_os.path.join(fd, fname))
                except OSError:
                    continue
        else:
            for fd in ["/usr/share/fonts"]:
                try:
                    for fname in _os.listdir(fd):
                        low = fname.lower()
                        if low.endswith((".ttc", ".ttf", ".otf")) and any(
                            k in low for k in ["wqy", "noto", "droid", "cjk"]
                        ):
                            candidates.append(_os.path.join(fd, fname))
                except OSError:
                    continue

        for path in candidates:
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue

        logger.warning(f"[{PLUGIN_NAME}] 缺少 cjk_font.ttf 且无系统字体，中文可能为方块")
        return ImageFont.load_default()

    @staticmethod
    def _extract_error_hint(error: str) -> tuple[str, str]:
        """从错误信息中提取简短代码和摘要。

        返回 (code, detail)，例如:
            "401 Unauthorized..." → ("401", "Unauthorized")
            "Connection refused (Errno 111)" → ("REFUSED", "Connection refused")
            "检测超时(超过 45 秒)" → ("TIMEOUT", "超时(45s)")
        """
        import re

        error_lower = error.lower().strip()

        # 1) HTTP 状态码
        m = re.search(r'\b(4\d{2}|5\d{2})\b', error)
        if m:
            code = m.group(1)
            # 尝试提取状态码后面的短语
            rest = error[m.end():].strip()
            phrase = re.match(r'[\w\s]+', rest)
            detail = phrase.group(0).strip()[:20] if phrase else code
            return (code, detail)

        # 2) 超时
        if any(kw in error for kw in ["超时", "timeout", "timed out"]):
            return ("TIMEOUT", "超时" if "超时" in error else "timeout")

        # 3) 连接被拒 / 重置
        if any(kw in error_lower for kw in ["refused", "拒绝", "reset by peer", "connection reset"]):
            return ("REFUSED", "Connection refused")

        # 4) 认证 / 鉴权
        if any(kw in error_lower for kw in ["unauthorized", "forbidden", "未授权", "鉴权失败", "invalid api key", "auth"]):
            return ("AUTH", "Authentication failed")

        # 5) 速率限制
        if any(kw in error_lower for kw in ["rate limit", "too many requests", "限流"]):
            return ("LIMIT", "Rate limited")

        # 6) 配额
        if any(kw in error_lower for kw in ["quota", "exceeded", "余额不足", "insufficient"]):
            return ("QUOTA", "Quota exceeded")

        # 7) DNS / 解析 / 连接失败
        if any(kw in error_lower for kw in ["resolve", "dns", "name or service not known", "无法解析", "host"]):
            return ("DNS", "DNS resolve failed")

        # 8) SSL / 证书
        if any(kw in error_lower for kw in ["ssl", "certificate", "tls", "证书"]):
            return ("SSL", "SSL error")

        # 9) 500 类服务端错误
        if any(kw in error_lower for kw in ["internal server error", "bad gateway", "service unavailable", "内部错误"]):
            return ("500", "Server error")

        # 10) 通用连接错误
        if any(kw in error_lower for kw in ["connection", "connect", "econn", "network", "网络", "无法连接"]):
            return ("CONNECT", "Connection failed")

        # Fallback: 取前 8 个字符
        detail = error[:30].replace('\n', ' ').strip()
        code = "ERR" if len(detail) > 3 else detail.upper()
        return (code, detail)

    @staticmethod
    def _render_status_image(
        results: list,
        ok_count: int,
        fail_count: int,
        timestamp: str,
    ) -> bytes:
        """用 Pillow 绘制一张深色主题的模型状态卡片 PNG，返回 bytes。

        失败行会自动扩高并在状态列显示错误码和第二行摘要。
        """
        from PIL import Image, ImageDraw

        HEADER_H = 92
        SUMMARY_H = 44
        TH_H = 32
        PAD_X = 28
        PAD_Y = 24
        W = 700

        # 预计算每行的实际高度
        row_heights = []
        for r in results:
            has_err = not r.get("ok", False) and bool(r.get("error"))
            row_heights.append(
                ModelStatusPlugin._ROW_H_NORMAL + ModelStatusPlugin._ROW_H_ERR_EXTRA
                if has_err
                else ModelStatusPlugin._ROW_H_NORMAL
            )

        n = len(results)
        total_row_h = sum(row_heights)
        H = PAD_Y + HEADER_H + SUMMARY_H + TH_H + total_row_h + PAD_Y

        # 颜色
        BG       = (26, 26, 46)
        CARD_BG  = (30, 36, 48)
        BORDER   = (45, 50, 58)
        TEXT     = (229, 231, 235)
        MUTED    = (107, 114, 128)
        GREEN    = (74, 222, 128)
        RED      = (248, 113, 113)
        GREEN_BG = (74, 222, 128, 36)
        RED_BG   = (248, 113, 113, 36)
        ROW_ALT  = (35, 40, 52)

        img = Image.new("RGBA", (W, H), BG)
        draw = ImageDraw.Draw(img)

        font_title = ModelStatusPlugin._get_cjk_font(22)
        font_body  = ModelStatusPlugin._get_cjk_font(13)
        font_small = ModelStatusPlugin._get_cjk_font(11)

        y = PAD_Y

        # ---- 标题 ----
        draw.text((PAD_X, y), "模型连通性检测", fill=TEXT, font=font_title)
        y += 28
        draw.text((PAD_X, y), timestamp, fill=MUTED, font=font_small)
        y += 20

        # ---- 汇总条 ----
        summary_rect = (PAD_X, y, W - PAD_X, y + SUMMARY_H)
        draw.rounded_rectangle(summary_rect, radius=10, fill=CARD_BG, outline=BORDER, width=1)

        sx = PAD_X + 16
        sy = y + (SUMMARY_H - 18) // 2
        draw.text((sx, sy), f"共 {n} 个提供器", fill=MUTED, font=font_body)
        sx += draw.textbbox((0, 0), f"共 {n} 个提供器", font=font_body)[2] + 20
        draw.text((sx, sy), f"正常 {ok_count}", fill=GREEN, font=font_body)
        if fail_count > 0:
            sx += draw.textbbox((0, 0), f"正常 {ok_count}", font=font_body)[2] + 20
            draw.text((sx, sy), f"失败 {fail_count}", fill=RED, font=font_body)

        y += SUMMARY_H + 8

        # ---- 表头 ----
        th_y = y + (TH_H - 16) // 2
        draw.text((PAD_X, th_y), "提供器", fill=MUTED, font=font_small)
        draw.text((178, th_y), "能力类型", fill=MUTED, font=font_small)
        draw.text((280, th_y), "模型", fill=MUTED, font=font_small)
        draw.text((422, th_y), "状态", fill=MUTED, font=font_small)
        y += TH_H
        draw.line((PAD_X, y, W - PAD_X, y), fill=BORDER, width=1)

        # ---- 数据行 ----
        col_x = [PAD_X, 178, 280, 422]
        row_y_base = y
        for i, r in enumerate(results):
            row_h = row_heights[i]
            row_y = row_y_base + sum(row_heights[:i])

            # 交替行背景
            if i % 2 == 1:
                draw.rectangle((0, row_y, W, row_y + row_h), fill=ROW_ALT)

            is_ok = r.get("ok", False)
            dot_color = GREEN if is_ok else RED
            text_y = row_y + (ModelStatusPlugin._ROW_H_NORMAL - 18) // 2

            # 彩色圆点
            dot_r = 4
            draw.ellipse(
                (col_x[0], text_y + 6, col_x[0] + dot_r * 2, text_y + 6 + dot_r * 2),
                fill=dot_color,
            )
            # 提供器名称
            prov_name = r.get("type", "?")[:18]
            draw.text((col_x[0] + 14, text_y), prov_name, fill=TEXT, font=font_body)

            # 能力类型
            label = (r.get("label") or "-")[:8]
            draw.text((col_x[1], text_y), label, fill=MUTED, font=font_body)

            # 模型
            model = (r.get("model") or "-")[:20]
            draw.text((col_x[2], text_y), model, fill=MUTED, font=font_small)

            # 状态
            status_x = col_x[3]
            if is_ok:
                pill_text = "正常"
                pill_w = draw.textbbox((0, 0), pill_text, font=font_small)[2] + 16
                pill_h = 20
                pill_rect = (status_x, text_y - 1, status_x + pill_w, text_y + pill_h - 1)
                draw.rounded_rectangle(pill_rect, radius=10, fill=GREEN_BG)
                draw.text((status_x + 8, text_y), pill_text, fill=GREEN, font=font_small)
                latency = f"{r.get('elapsed_ms', '?')}ms"
                lx = status_x + pill_w + 8
                draw.text((lx, text_y), latency, fill=MUTED, font=font_small)
            else:
                # 提取错误码
                err_raw = r.get("error") or ""
                err_code, err_detail = ModelStatusPlugin._extract_error_hint(err_raw)

                # 第一行：失败 pill + 错误码（正常行放延迟的位置）
                pill_text = "失败"
                pill_w = draw.textbbox((0, 0), pill_text, font=font_small)[2] + 16
                pill_h = 20
                pill_rect = (status_x, text_y - 1, status_x + pill_w, text_y + pill_h - 1)
                draw.rounded_rectangle(pill_rect, radius=10, fill=RED_BG)
                draw.text((status_x + 8, text_y), pill_text, fill=RED, font=font_small)
                # 错误码放在 pill 右侧（等同于正常行的延迟位置）
                code_x = status_x + pill_w + 8
                draw.text((code_x, text_y), err_code, fill=RED, font=font_small)

                # 第二行：完整错误信息，从"能力类型"列(col_x[1])起横跨至右边界
                full_error = err_raw.replace("\n", " ").strip()
                err_x = col_x[1]
                max_w = W - PAD_X - err_x

                detail_text = full_error
                while (
                    draw.textbbox((0, 0), detail_text, font=font_body)[2] > max_w
                    and len(detail_text) > 3
                ):
                    detail_text = detail_text[:-1]
                if len(detail_text) < len(full_error):
                    detail_text = detail_text[:-1] + "\u2026"

                detail_y = text_y + pill_h + 4
                strip_h = 20
                draw.rounded_rectangle(
                    (err_x - 4, detail_y - 1, W - PAD_X + 4, detail_y + strip_h - 1),
                    radius=5,
                    fill=RED_BG,
                )
                draw.text((err_x, detail_y + 1), detail_text, fill=RED, font=font_body)

            # 行底部分隔线
            draw.line((PAD_X, row_y + row_h - 1, W - PAD_X, row_y + row_h - 1), fill=BORDER, width=1)

        # ---- 页脚 ----
        footer_y = H - PAD_Y + 4
        draw.text((W // 2 - 80, footer_y), "AstrBot Plugin · Model Status", fill=(74, 74, 106), font=font_small)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    @filter.command("模型状态", alias={"modelstatus", "ms"})
    async def cmd_model_status(self, event: AstrMessageEvent):
        """检测所有模型提供器的可用性并以图片形式返回状态报告。"""
        logger.info(f"[{PLUGIN_NAME}] 收到 /模型状态 命令")

        event.should_call_llm(False)

        yield event.plain_result("正在检测所有模型提供器，请稍候...")

        try:
            results = await self._run_continuous_check()
        except Exception as exc:
            logger.error(f"[{PLUGIN_NAME}] 命令检测失败: {exc}")
            yield event.plain_result(f"检测失败: {exc}")
            event.stop_event()
            return

        if not results:
            yield event.plain_result("当前没有已加载的模型提供器。")
            event.stop_event()
            return

        ok_count = sum(1 for r in results if r["ok"])
        fail_count = len(results) - ok_count
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        logger.info(
            f"[{PLUGIN_NAME}] 检测完成: {len(results)} 个提供器,"
            f" {ok_count} 正常, {fail_count} 失败"
        )

        # ---- 根据 render_mode 设置选择渲染方式 ----
        settings = self._load_settings()
        render_mode = settings.get("render_mode", "pillow")
        image_sent = False

        if render_mode == "pillow":
            try:
                png_bytes = self._render_status_image(
                    results, ok_count, fail_count, now_str,
                )
                b64 = base64.b64encode(png_bytes).decode()
                yield event.make_result().message("").base64_image(b64)
                image_sent = True
            except Exception as exc:
                logger.warning(f"[{PLUGIN_NAME}] Pillow 渲染失败: {exc}")

        if not image_sent and render_mode in ("playwright", "pillow"):
            try:
                render_params = {
                    "timestamp": now_str,
                    "total": len(results),
                    "ok_count": ok_count,
                    "fail_count": fail_count,
                    "providers": results,
                }
                image_path = await self.html_render(
                    self.STATUS_TMPL, render_params
                )
                yield event.image_result(image_path)
                image_sent = True
            except Exception as exc:
                logger.warning(f"[{PLUGIN_NAME}] html_render 失败: {exc}")

        if not image_sent:
            lines = [
                f"模型连通性检测 · {now_str}",
                f"共 {len(results)} 个 → 正常 {ok_count}"
                + (f" | 失败 {fail_count}" if fail_count else ""),
                "",
            ]
            for r in results:
                status = "OK" if r["ok"] else "FAIL"
                line = (
                    f"[{status}] [{r.get('label', '?')}] {r.get('type', '?')}"
                    f" · {r.get('model') or '-'}"
                    f" · {r.get('elapsed_ms', '?')}ms"
                )
                if not r["ok"] and r.get("error"):
                    line += f"\n    {r['error'][:200]}"
                lines.append(line)
            yield event.plain_result("\n".join(lines))

        event.stop_event()

    # ---------------------------------------------------------------- #
    # 生命周期
    # ---------------------------------------------------------------- #

    async def initialize(self):
        """启动持续检测后台任务。"""
        self._check_task = asyncio.create_task(
            self._check_loop(),
            name=f"{PLUGIN_NAME}:continuous-check",
        )

    async def terminate(self):
        """停止持续检测后台任务(插件被卸载/停用时调用)。"""
        if self._check_task:
            self._check_task.cancel()
            try:
                await self._check_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                logger.error(f"[{PLUGIN_NAME}] 停止持续检测任务失败: {exc}")
            self._check_task = None
