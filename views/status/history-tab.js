// AstrBot 插件 Pages: 持续检测 Tab 前端
// 通过插件视图 bridge（window.AstrBotPluginView，旧名 AstrBotPluginPage 为兼容别名）与后端 Web API 通信。
// 此文件在 <script type="module"> 中加载，拥有独立模块作用域。
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;

const state = {
  settings: null,
  providers: new Map(), // id -> provider 汇总对象
  subId: null, // SSE 订阅 ID
  running: false,
  timerInterval: null,
  timerStartTime: 0,
  filter: "all", // "all" | "ok" | "fail" | "unknown"
  search: "",
};

const els = {
  banner: document.getElementById("banner"),
  bannerDot: document.getElementById("banner-dot"),
  bannerText: document.getElementById("banner-text"),
  btnCheckNow: document.getElementById("btn-check-now"),
  toggleEnabled: document.getElementById("toggle-enabled"),
  selectInterval: document.getElementById("select-interval"),
  selectTimeout: document.getElementById("select-timeout"),
  toggleNotify: document.getElementById("toggle-notify"),
  selectNotifyThreshold: document.getElementById("select-notify-threshold"),
  selectNotifyCooldown: document.getElementById("select-notify-cooldown"),
  selectGlobalCooldown: document.getElementById("select-global-cooldown"),
  notifyControls: document.getElementById("notify-controls"),
  toggleDnd: document.getElementById("toggle-dnd"),
  selectDndStart: document.getElementById("select-dnd-start"),
  selectDndEnd: document.getElementById("select-dnd-end"),
  selectDndStartMin: document.getElementById("select-dnd-start-min"),
  selectDndEndMin: document.getElementById("select-dnd-end-min"),
  dndControls: document.getElementById("dnd-controls"),
  toggleNotifyAdmins: document.getElementById("toggle-notify-admins"),
  notifyTargets: document.getElementById("notify-targets"),
  notifyTargetsBody: document.getElementById("notify-targets-body"),
  hint: document.getElementById("hint-history"),
  components: document.getElementById("components"),
  progressTimer: document.getElementById("progress-timer"),
  searchInput: document.getElementById("search-input"),
  filterOk: document.getElementById("filter-ok"),
  filterFail: document.getElementById("filter-fail"),
  filterUnknown: document.getElementById("filter-unknown"),
  filterAll: document.getElementById("filter-all"),
  resultCount: document.getElementById("result-count"),
  historyModal: document.getElementById("history-modal"),
  historyModalBody: document.getElementById("history-modal-body"),
  historyModalTitle: document.getElementById("history-modal-title"),
  historyModalClose: document.getElementById("history-modal-close"),
  emptyState: document.getElementById("empty-state"),
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function showHint(text, isError = false) {
  if (!text) {
    els.hint.hidden = true;
    return;
  }
  els.hint.textContent = text;
  els.hint.classList.toggle("hint-error", isError);
  els.hint.hidden = false;
}

// ---------- 进度条计时器 ----------

function startTimer() {
  state.timerStartTime = Date.now();
  els.progressTimer.textContent = "00:00";
  els.progressTimer.hidden = false;

  state.timerInterval = setInterval(() => {
    const elapsed = Math.floor((Date.now() - state.timerStartTime) / 1000);
    const min = String(Math.floor(elapsed / 60)).padStart(2, "0");
    const sec = String(elapsed % 60).padStart(2, "0");
    els.progressTimer.textContent = `${min}:${sec}`;
  }, 200);
}

function stopTimer() {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
  els.progressTimer.hidden = true;
  els.progressTimer.textContent = "00:00";
}

function formatRelative(ts) {
  if (!ts) return "从未检测";
  const diff = Math.max(0, Date.now() / 1000 - ts);
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  const d = new Date(ts * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getMonth() + 1}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatDateTime(ts) {
  if (!ts) return "--";
  const d = new Date(ts * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function formatPercent(value) {
  if (value == null) return "暂无数据";
  return `${value.toFixed(2)}%`;
}

function formatElapsed(ms) {
  if (ms == null) return "暂无数据";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

// ---------- 全局横幅 ----------

function renderBanner() {
  els.banner.classList.remove("banner-ok", "banner-fail", "banner-unknown", "banner-running");
  if (state.running) {
    els.banner.classList.add("banner-running");
    els.bannerText.textContent = "正在检测中，请稍候...";
    return;
  }
  const providers = [...state.providers.values()];
  const withData = providers.filter((p) => p.last_status === "ok" || p.last_status === "fail");
  const failCnt = providers.filter((p) => p.last_status === "fail").length;
  const okCnt = providers.filter((p) => p.last_status === "ok").length;
  const unknownCnt = providers.filter((p) => p.last_status === "unknown").length;

  switch (state.globalStatus) {
    case "ok": {
      els.banner.classList.add("banner-ok");
      const total = providers.length;
      els.bannerText.textContent =
        failCnt > 0
          ? `大部分系统运行正常（${failCnt} 个组件最近检测失败，共 ${total} 个）`
          : `所有 ${total} 个组件运行正常`;
      break;
    }
    case "fail": {
      els.banner.classList.add("banner-fail");
      els.bannerText.textContent = `${failCnt} 个组件检测失败，${okCnt} 个正常${unknownCnt > 0 ? `，${unknownCnt} 个未检测` : ""}`;
      break;
    }
    default: {
      els.banner.classList.add("banner-unknown");
      const total = providers.length;
      if (withData.length === 0 && total > 0) {
        els.bannerText.textContent = `尚未开始检测，共 ${total} 个组件待检测`;
      } else if (withData.length === 0) {
        els.bannerText.textContent = "尚未配置模型提供器";
      } else {
        els.bannerText.textContent = "尚未开始检测，启用持续检测后将自动记录状态";
      }
      break;
    }
  }
}

// ---------- 时间线颜色与渲染 ----------

// 根据延迟(ms)计算时间线色块颜色：每 2s 一个色阶，绿→黄→深橙
function timelineColor(avgElapsedMs) {
  if (avgElapsedMs == null) return "hsl(120, 100%, 50%)";
  const step = Math.floor(avgElapsedMs / 2000);
  switch (step) {
    case 0:  return "hsl(120, 100%, 50%)"; // 绿
    case 1:  return "hsl(105, 75%, 48%)";  // 浅黄绿
    case 2:  return "hsl(85, 70%, 45%)";   // 黄绿
    case 3:  return "hsl(60, 70%, 45%)";   // 黄
    case 4:  return "hsl(35, 80%, 40%)";   // 橙
    default: return "hsl(20, 80%, 38%)";   // 深橙红
  }
}

// 渲染 7 天时间线（42 桶，每桶 4 小时）
function buildTimeline(timeline, providerId) {
  const buckets = timeline || [];
  const pad = (n) => String(n).padStart(2, "0");

  if (buckets.length === 0) {
    return '<div class="timeline-bar"><span class="timeline-segment seg-none" title="无数据"></span></div>';
  }

  const segments = buckets.map((b) => {
    const d = new Date(b.ts * 1000);
    const timeStr = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:00`;
    let tip;
    let cls;
    let style = "";

    if (b.status === "ok") {
      cls = "seg-ok";
      const color = timelineColor(b.avg_elapsed_ms);
      style = ` style="background:${color}"`;
      const latency = b.avg_elapsed_ms != null ? `${b.avg_elapsed_ms}ms` : "ok";
      tip = `${timeStr}  ${latency}  (${b.ok}/${b.total} 次)`;
    } else if (b.status === "fail") {
      cls = "seg-fail";
      const err = b.error ? `${b.error}` : "失败";
      tip = `${timeStr}  ${err}  (${b.fail}/${b.total} 次)`;
    } else {
      cls = "seg-none";
      tip = `${timeStr}  无数据`;
    }

    // 桶结束时间由后端给出（end_ts）；旧数据缺失时按 4 小时兜底
    const bucketEndTs = b.end_ts != null ? b.end_ts : b.ts + 4 * 3600;

    return `<span class="timeline-segment ${cls}"${style} title="${escapeHtml(tip)}" data-provider="${escapeHtml(providerId)}" data-ts="${b.ts}" data-end-ts="${bucketEndTs}"></span>`;
  });

  return `<div class="timeline-bar">${segments.join("")}</div>`;
}

// ---------- 组件行 ----------

function buildComponent(p) {
  const dotClass =
    p.last_status === "ok"
      ? "dot-ok"
      : p.last_status === "fail"
        ? "dot-fail"
        : "dot-unknown";
  const modelText = p.model ? `<code>${escapeHtml(p.model)}</code>` : "未设置";
  const errorHtml = p.last_status === "fail" && p.last_error
    ? `<div class="component-error">最近失败：${escapeHtml(p.last_error)}</div>`
    : "";
  return `
    <div class="component" data-id="${escapeHtml(p.id)}">
      <div class="component-main">
        <span class="component-dot ${dotClass}"></span>
        <div class="component-info">
          <div class="component-name">
            <span class="name">${escapeHtml(p.id)}</span>
            <span class="badge badge-type">${escapeHtml(p.label)}</span>
            ${p.is_using ? '<span class="badge badge-using">当前使用</span>' : ""}
          </div>
          <div class="component-meta">模型 ${modelText} · 适配器 <code>${escapeHtml(p.type)}</code> · 最近 ${p.checks_24h} 次 / 24h</div>
          ${errorHtml}
        </div>
        <div class="component-stats">
          <div>24h 可用率 <b>${formatPercent(p.uptime_24h)}</b></div>
          <div>7d 可用率 <b>${formatPercent(p.uptime_7d)}</b></div>
          <div>平均延迟 <b>${formatElapsed(p.avg_elapsed_ms)}</b></div>
          <div class="last-check">${formatRelative(p.last_ts)}</div>
        </div>
      </div>
      <div class="timeline">${buildTimeline(p.timeline, p.id)}</div>
    </div>
  `;
}

function renderAll() {
  const filtered = filterProviders();
  if (filtered.length === 0) {
    els.components.innerHTML = "";
    els.emptyState.hidden = false;
    return;
  }
  els.emptyState.hidden = true;
  els.components.innerHTML = filtered.map(buildComponent).join("");
  els.resultCount.textContent = `${filtered.length} / ${state.providers.size}`;

  // 绑定时间线点击事件
  els.components.querySelectorAll(".timeline-segment").forEach((seg) => {
    seg.addEventListener("click", () => {
      const providerId = seg.dataset.provider;
      const ts = parseInt(seg.dataset.ts, 10);
      const endTs = parseInt(seg.dataset.endTs, 10);
      if (providerId && !isNaN(ts)) {
        openHistoryDetail(providerId, ts, endTs);
      }
    });
  });
}

// ---------- 筛选与搜索 ----------

function filterProviders() {
  const search = state.search.toLowerCase().trim();
  const filter = state.filter;

  return [...state.providers.values()].filter((p) => {
    // 搜索过滤
    if (search) {
      const name = (p.id || "").toLowerCase();
      const type = (p.type || "").toLowerCase();
      const model = (p.model || "").toLowerCase();
      if (!name.includes(search) && !type.includes(search) && !model.includes(search)) {
        return false;
      }
    }
    // 状态过滤
    if (filter === "ok" && p.last_status !== "ok") return false;
    if (filter === "fail" && p.last_status !== "fail") return false;
    if (filter === "unknown" && p.last_status !== "unknown") return false;
    return true;
  });
}

function updateFilterButtons() {
  els.filterAll.classList.toggle("active", state.filter === "all");
  els.filterOk.classList.toggle("active", state.filter === "ok");
  els.filterFail.classList.toggle("active", state.filter === "fail");
  els.filterUnknown.classList.toggle("active", state.filter === "unknown");
}

// ---------- 历史记录详情弹窗 ----------

async function openHistoryDetail(providerId, startTime, endTime) {
  try {
    // 按色块区间取数：早于最近 7 天窗口的记录也能取到，且不受默认 limit 截断
    const query =
      `continuous/history?provider_id=${encodeURIComponent(providerId)}` +
      `&start_ts=${startTime}&end_ts=${endTime}&limit=1000`;
    const data = await bridge.apiGet(query);
    renderHistoryDetail(providerId, data.records || [], startTime, endTime);
  } catch (error) {
    showHint(`加载历史记录失败：${error.message || error}`, true);
  }
}

function renderHistoryDetail(providerId, records, startTime, endTime) {
  if (!els.historyModalBody) return;

  const d1 = new Date(startTime * 1000);
  const d2 = new Date(endTime * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  // 跨天的色块两端都带日期，避免「01:00 ~ 05:00」看不出是哪天
  const timeRange =
    `${pad(d1.getMonth() + 1)}-${pad(d1.getDate())} ${pad(d1.getHours())}:00 ~ ` +
    `${pad(d2.getMonth() + 1)}-${pad(d2.getDate())} ${pad(d2.getHours())}:00`;

  els.historyModalTitle.textContent = `${providerId} · ${timeRange}`;

  if (records.length === 0) {
    els.historyModalBody.innerHTML = '<p class="empty-hint">该时间段内无检测记录</p>';
  } else {
    const rows = records.map((r) => {
      const status = r.ok
        ? '<span class="status-ok">正常</span>'
        : '<span class="status-fail">失败</span>';
      const latency = r.ok && r.elapsed_ms != null ? `${r.elapsed_ms}ms` : "-";
      const error = !r.ok && r.error ? escapeHtml(r.error) : "-";
      return `<tr>
        <td>${formatDateTime(r.ts)}</td>
        <td>${status}</td>
        <td>${latency}</td>
        <td class="error-cell">${error}</td>
      </tr>`;
    }).join("");
    els.historyModalBody.innerHTML = `<table class="history-table">
      <thead><tr><th>时间</th><th>状态</th><th>延迟</th><th>错误信息</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  }

  els.historyModal.hidden = false;
}

function closeHistoryDetail() {
  if (els.historyModal) {
    els.historyModal.hidden = true;
  }
}

// ---------- 检测状态更新 ----------

function setDot(pid, cls) {
  const comp = els.components.querySelector(`.component[data-id="${CSS.escape(pid)}"]`);
  const dot = comp?.querySelector(".component-dot");
  if (dot) dot.className = `component-dot ${cls}`;
}

function setAllRunning() {
  state.running = true;
  els.btnCheckNow.disabled = true;
  els.btnCheckNow.textContent = "检测中...";
  for (const p of state.providers.values()) {
    setDot(p.id, "dot-running");
  }
  startTimer();
  renderBanner();
}

function finishRunning() {
  state.running = false;
  els.btnCheckNow.disabled = false;
  els.btnCheckNow.textContent = "立即检测";
  stopTimer();
}

function applyResult(result) {
  const p = state.providers.get(result.id);
  if (!p) return;
  setDot(result.id, result.ok ? "dot-ok" : "dot-fail");
}

// ---------- 立即检测 (SSE) ----------

async function checkNow() {
  if (state.running) return;
  setAllRunning();
  showHint("正在执行一轮检测，结果将写入历史记录...");
  try {
    state.subId = await bridge.subscribeSSE(
      "continuous/check_now",
      {
        onOpen() {},
        onMessage(event) {
          const msg = event.parsed;
          if (!msg) return;
          if (msg.type === "result") {
            applyResult(msg.provider);
          } else if (msg.type === "done") {
            state.subId = null;
            showHint(`检测完成：${msg.ok} 正常，${msg.fail} 失败`, msg.fail > 0);
            refreshStatus();
          }
        },
        onError() {
          state.subId = null;
          showHint("检测流连接中断，请重试。", true);
          finishRunning();
          refreshStatus();
        },
      },
      { timeout: 45 },
    );
  } catch (error) {
    state.subId = null;
    showHint(`发起检测失败：${error.message || error}`, true);
    finishRunning();
  }
}

// ---------- 设置 ----------

function applySettingsToForm() {
  const s = state.settings;
  if (!s) return;
  els.toggleEnabled.checked = Boolean(s.enabled);
  els.selectInterval.value = String(s.interval_minutes);
  els.selectTimeout.value = String(s.timeout);
  els.toggleNotify.checked = Boolean(s.failure_notify_enabled);
  els.selectNotifyThreshold.value = String(s.failure_notify_threshold);
  els.selectNotifyCooldown.value = String(s.failure_notify_cooldown_minutes);
  els.selectGlobalCooldown.value = String(s.failure_notify_global_cooldown_minutes ?? 30);
  els.notifyControls.hidden = !s.enabled;
  els.notifyTargets.hidden = !s.enabled;
  els.toggleDnd.checked = Boolean(s.failure_notify_dnd_enabled);
  els.selectDndStart.value = String(s.failure_notify_dnd_start_hour);
  els.selectDndStartMin.value = String(s.failure_notify_dnd_start_minute ?? 0);
  els.selectDndEnd.value = String(s.failure_notify_dnd_end_hour);
  els.selectDndEndMin.value = String(s.failure_notify_dnd_end_minute ?? 0);
  els.dndControls.hidden = !s.enabled || !s.failure_notify_enabled;
}

function settingsBody() {
  return {
    enabled: els.toggleEnabled.checked,
    interval_minutes: parseInt(els.selectInterval.value, 10),
    timeout: parseFloat(els.selectTimeout.value),
    failure_notify_enabled: els.toggleNotify.checked,
    failure_notify_threshold: parseInt(els.selectNotifyThreshold.value, 10),
    failure_notify_cooldown_minutes: parseInt(els.selectNotifyCooldown.value, 10),
    failure_notify_global_cooldown_minutes: parseInt(els.selectGlobalCooldown.value, 10),
    failure_notify_dnd_enabled: els.toggleDnd.checked,
    failure_notify_dnd_start_hour: parseInt(els.selectDndStart.value, 10),
    failure_notify_dnd_end_hour: parseInt(els.selectDndEnd.value, 10),
    failure_notify_dnd_start_minute: parseInt(els.selectDndStartMin.value, 10),
    failure_notify_dnd_end_minute: parseInt(els.selectDndEndMin.value, 10),
  };
}

async function saveSettings() {
  try {
    const data = await bridge.apiPost("continuous/settings", settingsBody());
    state.settings = data.settings;
    els.notifyControls.hidden = !data.settings.enabled;
    els.notifyTargets.hidden = !data.settings.enabled;
    els.dndControls.hidden = !data.settings.enabled || !data.settings.failure_notify_enabled;
    showHint(
      `设置已保存${data.settings.enabled ? "，持续检测已启用" : "，持续检测已停用"}`,
      false,
    );
  } catch (error) {
    showHint(`保存设置失败：${error.message || error}`, true);
  }
}

// ---------- 数据加载 ----------

async function refreshStatus() {
  try {
    const data = await bridge.apiGet("continuous/status");
    state.settings = data.settings;
    state.globalStatus = data.global_status;
    state.providers = new Map(data.providers.map((p) => [p.id, p]));
    applySettingsToForm();
    renderBanner();
    renderAll();
    finishRunning();
  } catch (error) {
    showHint(`加载状态失败：${error.message || error}`, true);
    finishRunning();
  }
}

// ---------- 通知配置显示 ----------

function renderNotifyTargets(cfg) {
  els.toggleNotifyAdmins.checked = cfg.notify_admins !== false;
  const targets = cfg.notify_targets || [];
  if (targets.length === 0) {
    els.notifyTargets.hidden = true;
    return;
  }
  const parts = targets.map(
    (t) =>
      `<code>${escapeHtml(t.platform)}</code> ${escapeHtml(t.message_type)} <code>${escapeHtml(t.session_id)}</code>`
  );
  els.notifyTargetsBody.innerHTML = `其它通知通道：${parts.join("，")}`;
  els.notifyTargets.hidden = false;
}

async function refreshNotifyTargets() {
  try {
    const nc = await bridge.apiGet("notify_config");
    renderNotifyTargets(nc);
  } catch (_) { /* 静默降级 */ }
}

async function saveNotifyAdmins() {
  try {
    await bridge.apiPost("notify_config", { notify_admins: els.toggleNotifyAdmins.checked });
  } catch (error) {
    showHint(`保存失败：${error.message || error}`, true);
  }
}

// ---------- 初始化 ----------

async function init() {
  await bridge.ready();
  await refreshNotifyTargets();
  els.btnCheckNow.addEventListener("click", checkNow);
  els.toggleEnabled.addEventListener("change", saveSettings);
  els.selectInterval.addEventListener("change", saveSettings);
  els.selectTimeout.addEventListener("change", saveSettings);
  els.toggleNotify.addEventListener("change", saveSettings);
  els.selectNotifyThreshold.addEventListener("change", saveSettings);
  els.selectNotifyCooldown.addEventListener("change", saveSettings);
  els.selectGlobalCooldown.addEventListener("change", saveSettings);
  els.toggleNotifyAdmins.addEventListener("change", saveNotifyAdmins);
  els.toggleDnd.addEventListener("change", saveSettings);
  els.selectDndStart.addEventListener("change", saveSettings);
  els.selectDndEnd.addEventListener("change", saveSettings);
  els.selectDndStartMin.addEventListener("change", saveSettings);
  els.selectDndEndMin.addEventListener("change", saveSettings);

  // 搜索与筛选
  if (els.searchInput) {
    let searchTimer = null;
    els.searchInput.addEventListener("input", () => {
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.search = els.searchInput.value;
        renderAll();
      }, 200);
    });
  }
  if (els.filterAll) els.filterAll.addEventListener("click", () => { state.filter = "all"; updateFilterButtons(); renderAll(); });
  if (els.filterOk) els.filterOk.addEventListener("click", () => { state.filter = "ok"; updateFilterButtons(); renderAll(); });
  if (els.filterFail) els.filterFail.addEventListener("click", () => { state.filter = "fail"; updateFilterButtons(); renderAll(); });
  if (els.filterUnknown) els.filterUnknown.addEventListener("click", () => { state.filter = "unknown"; updateFilterButtons(); renderAll(); });

  // 弹窗关闭
  if (els.historyModalClose) els.historyModalClose.addEventListener("click", closeHistoryDetail);
  if (els.historyModal) {
    els.historyModal.addEventListener("click", (e) => {
      if (e.target === els.historyModal) closeHistoryDetail();
    });
  }

  // 键盘 ESC 关闭弹窗
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeHistoryDetail();
  });

  window.addEventListener("beforeunload", () => {
    if (state.subId) {
      bridge.unsubscribeSSE(state.subId);
      state.subId = null;
    }
  });
  await refreshStatus();
}

init();
