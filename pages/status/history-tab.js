// AstrBot 插件 Pages: 持续检测 Tab 前端
// 通过 window.AstrBotPluginPage bridge 与后端 Web API 通信。
// 此文件在 <script type="module"> 中加载，拥有独立模块作用域。
const bridge = window.AstrBotPluginPage;

const state = {
  settings: null,
  providers: new Map(), // id -> provider 汇总对象
  subId: null, // SSE 订阅 ID
  running: false,
  timerInterval: null,
  timerStartTime: 0,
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

function formatPercent(value) {
  if (value == null) return "暂无数据";
  return `${value.toFixed(2)}%`;
}

// ---------- 全局横幅 ----------

function renderBanner() {
  els.banner.classList.remove("banner-ok", "banner-fail", "banner-unknown", "banner-running");
  if (state.running) {
    els.banner.classList.add("banner-running");
    els.bannerText.textContent = "正在检测中，请稍候...";
    return;
  }
  switch (state.globalStatus) {
    case "ok": {
      els.banner.classList.add("banner-ok");
      const failCnt = [...state.providers.values()].filter((p) => p.last_status === "fail").length;
      els.bannerText.textContent =
        failCnt > 0 ? `大部分系统运行正常（${failCnt} 个组件最近检测失败）` : "所有系统运行正常";
      break;
    }
    case "fail": {
      els.banner.classList.add("banner-fail");
      const failCnt = [...state.providers.values()].filter((p) => p.last_status === "fail").length;
      els.bannerText.textContent = `${failCnt} 个组件检测失败`;
      break;
    }
    default: {
      els.banner.classList.add("banner-unknown");
      els.bannerText.textContent = "尚未开始检测，启用持续检测后将自动记录状态";
      break;
    }
  }
}

const TIMELINE_SEGMENTS = 50;

// 根据延迟(ms)计算色块颜色：每 2s 一个色阶，绿→黄→深橙
function segmentColor(ok, elapsedMs) {
  if (!ok) return null; // 失败由 CSS class 处理
  if (elapsedMs == null) return "hsl(120, 100%, 50%)";

  // 阶梯：0-2s 绿 / 2-4s 浅黄绿 / 4-6s 黄绿 / 6-8s 黄 / 8-10s 橙 / 10s+ 深橙
  const step = Math.floor(elapsedMs / 2000);
  switch (step) {
    case 0:  return "hsl(120, 100%, 50%)"; // 绿
    case 1:  return "hsl(105, 75%, 48%)";  // 浅黄绿
    case 2:  return "hsl(85, 70%, 45%)";   // 黄绿
    case 3:  return "hsl(60, 70%, 45%)";   // 黄
    case 4:  return "hsl(35, 80%, 40%)";   // 橙
    default: return "hsl(20, 80%, 38%)";   // 深橙红
  }
}

// ---------- 组件行 ----------

function buildTimeline(recentRecords) {
  const records = recentRecords || [];
  const total = TIMELINE_SEGMENTS;
  const offset = total - records.length;
  const pad = (n) => String(n).padStart(2, "0");

  const segments = [];

  // 补前面的空格（无数据）
  for (let i = 0; i < offset; i++) {
    segments.push('<span class="timeline-segment seg-none"></span>');
  }

  // 实际记录
  for (const r of records) {
    const cls = r.ok ? "seg-ok" : "seg-fail";
    const color = segmentColor(r.ok, r.elapsed_ms);
    const style = color ? ` style="background:${color}"` : "";
    const d = new Date(r.ts * 1000);
    const timeStr = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    const tip = r.ok
      ? `${r.elapsed_ms != null ? r.elapsed_ms + "ms" : "--"}`
      : r.error
        ? `失败: ${r.error}`
        : "失败";
    segments.push(
      `<span class="timeline-segment ${cls}"${style} title="${timeStr}   ${tip}"></span>`,
    );
  }

  return `<div class="timeline-bar">${segments.join("")}</div>`;
}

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
          <div class="last-check">${formatRelative(p.last_ts)}</div>
        </div>
      </div>
      <div class="timeline">${buildTimeline(p.recent_records)}</div>
    </div>
  `;
}

function renderAll() {
  els.components.innerHTML = [...state.providers.values()].map(buildComponent).join("");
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
  window.addEventListener("beforeunload", () => {
    if (state.subId) {
      bridge.unsubscribeSSE(state.subId);
      state.subId = null;
    }
  });
  await refreshStatus();
}

init();
