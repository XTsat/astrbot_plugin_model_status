"""AstrBot 插件:模型可用性检测 Web 界面

在 AstrBot WebUI 的插件页面中提供:
- 「模型状态」面板(pages/status/):手动检测所有已加载模型提供器的可用性。
- 「持续检测」面板(pages/history/):可选定时检测并记录历史状态,
  以状态页(status page)形式展示可用率与 7×24 小时状态时间线。

后端基于插件 Pages 机制注册 Web API,检测数据持久化于
data/plugins/astrbot_plugin_model_status/ 目录。
"""

import asyncio
import json
import time
from pathlib import Path

from astrbot.api import logger
from astrbot.api.star import Context, Star, register
from astrbot.api.web import error_response, json_response, request, stream_response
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
}

# 状态页时间线的小时桶数量(最近 7 天 × 24 小时)
HISTORY_BUCKET_HOURS = 7 * 24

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
    "1.0.0",
)
class ModelStatusPlugin(Star):
    def __init__(self, context: Context):
        super().__init__(context)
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
            f"/{PLUGIN_NAME}/disable",
            self.api_disable_provider,
            ["POST"],
            "禁用指定模型提供器",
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

    # ---------------------------------------------------------------- #
    # 持续检测:状态聚合
    # ---------------------------------------------------------------- #

    def _build_continuous_status(self) -> dict:
        """汇总持续检测状态:设置 + 全局状态 + 各提供器的当前状态/可用率/7×24h 时间线。"""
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

            # 7×24h 小时桶聚合
            hourly = [
                {"ts": now - week_secs + i * 3600, "count": 0, "fail": 0}
                for i in range(HISTORY_BUCKET_HOURS)
            ]
            for r in week_recs:
                idx = (r["ts"] - (now - week_secs)) // 3600
                if 0 <= idx < HISTORY_BUCKET_HOURS:
                    hourly[idx]["count"] += 1
                    if not r["ok"]:
                        hourly[idx]["fail"] += 1

            def _uptime(recs_subset) -> float | None:
                if not recs_subset:
                    return None
                ok_cnt = sum(1 for r in recs_subset if r["ok"])
                return round(ok_cnt / len(recs_subset) * 100, 2)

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
                    "hourly": hourly,
                    "recent_records": [
                        {
                            "ts": r["ts"],
                            "ok": r["ok"],
                            "elapsed_ms": r.get("elapsed_ms"),
                            "error": r.get("error"),
                        }
                        for r in recs[-50:]
                    ],
                }
            )

        last_statuses = [p["last_status"] for p in providers]
        if any(s == "fail" for s in last_statuses):
            global_status = "fail"
        elif any(s == "ok" for s in last_statuses):
            global_status = "ok"
        else:
            global_status = "unknown"

        return {
            "settings": settings,
            "global_status": global_status,
            "providers": providers,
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
