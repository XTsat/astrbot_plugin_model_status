// AstrBot Plugin Pages - Model Status Detection Frontend
// Communicates with backend Web API via the plugin view bridge.
// AstrBot >= 4.29 exposes window.AstrBotPluginView; AstrBotPluginPage stays as an alias.
const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;

// 较慢判定阈值（ms）：响应正常但耗时超过此值视为 "slow"
const SLOW_THRESHOLD_MS = 2000;
// 柱状图最多展示条数
const CHART_MAX_BARS = 50;

const state = {
  providers: new Map(), // id -> provider object (with frontend state fields)
  running: 0,
  subId: null, // SSE subscription ID
  totalChecks: 0, // 累计检测次数
};

const els = {
  cards: document.getElementById("cards"),
  btnTestAll: document.getElementById("btn-test-all"),
  hint: document.getElementById("hint"),
  // 新的 header 元素
  headerUpdated: document.getElementById("header-updated"),
  headerUpdatedText: document.getElementById("header-updated-text"),
  headerOverallStatus: document.getElementById("header-overall-status"),
  headerOverallText: document.getElementById("header-overall-text"),
  badgeOk: document.getElementById("badge-ok"),
  badgeOkCount: document.getElementById("badge-ok-count"),
  badgeSlow: document.getElementById("badge-slow"),
  badgeSlowCount: document.getElementById("badge-slow-count"),
  badgeFail: document.getElementById("badge-fail"),
  badgeFailCount: document.getElementById("badge-fail-count"),
  badgeProviderCount: document.getElementById("badge-provider-count"),
  badgeModelCount: document.getElementById("badge-model-count"),
  headerSummary: document.getElementById("header-summary"),
  summaryHistory: document.getElementById("summary-history"),
};

// Adapter brand logos — SVG icon URLs keyed by AstrBot adapter type names.
// AstrBot uses names like "openai_chat_completion", "zhipu_chat_completion", etc.
// Sources: @lobehub/icons-static-svg CDN and vendor favicons.
const ADAPTER_LOGOS = {
  // Chat completions
  openai_chat_completion:      "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openai.svg",
  anthropic_chat_completion:   "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/anthropic.svg",
  googlegenai_chat_completion: "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/gemini-color.svg",
  zhipu_chat_completion:       "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/zhipu.svg",
  groq_chat_completion:        "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/groq.svg",
  xai_chat_completion:         "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/xai.svg",
  kimi_code_chat_completion:   "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/kimi.svg",
  longcat_chat_completion:     "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/longcat-color.svg",
  aihubmix_chat_completion:    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/aihubmix-color.svg",
  openrouter_chat_completion:  "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openrouter.svg",
  xiaomi_chat_completion:      "https://platform.xiaomimimo.com/favicon.874c9507.png",
  minimax_token_plan:          "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/minimax.svg",
  xiaomi_token_plan:           "https://platform.xiaomimimo.com/favicon.874c9507.png",
  // TTS / STT
  azure_tts:                   "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/azure.svg",
  dashscope_tts:               "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/alibabacloud-color.svg",
  edge_tts:                    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/microsoft.svg",
  elevenlabs_tts_api:          "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/elevenlabs.svg",
  fishaudio_tts_api:           "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/fishaudio.svg",
  gemini_tts:                  "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/gemini-color.svg",
  genie_tts:                   "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/microsoft.svg",
  gsvi_tts_api:                "https://github.githubassets.com/favicons/favicon.svg",
  gsv_tts_selfhost:            "https://github.githubassets.com/favicons/favicon.svg",
  mimo_tts_api:                "https://platform.xiaomimimo.com/favicon.874c9507.png",
  minimax_tts_api:             "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/minimax.svg",
  openai_tts_api:              "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openai.svg",
  volcengine_tts:              "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/volcengine-color.svg",
  mimo_stt_api:                "https://platform.xiaomimimo.com/favicon.874c9507.png",
  openai_whisper_api:          "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openai.svg",
  openai_whisper_selfhost:     "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openai.svg",
  sensevoice_stt_selfhost:     "https://github.githubassets.com/favicons/favicon.svg",
  xinference_stt:              "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/xinference-color.svg",
  // Embedding
  openai_embedding:            "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/openai.svg",
  ollama_embedding:            "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/ollama.svg",
  gemini_embedding:            "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/gemini-color.svg",
  nvidia_embedding:            "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/nvidia-color.svg",
  // Rerank
  bailian_rerank:              "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/bailian-color.svg",
  nvidia_rerank:               "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/nvidia-color.svg",
  tei_rerank:                  "https://github.githubassets.com/favicons/favicon.svg",
  vllm_rerank:                 "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/vllm.svg",
  xinference_rerank:           "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/xinference-color.svg",
  // Sub-brands — detected via id/model keywords for openai_chat_completion providers
  deepseek:                    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/deepseek.svg",
  siliconflow:                 "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/siliconcloud.svg",
  siliconcloud:                "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/siliconcloud.svg",
  moonshot:                    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/kimi.svg",
  perplexity:                  "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/perplexity.svg",
  together:                    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/together.svg",
  mistral:                     "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/mistral.svg",
  cohere:                      "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/cohere.svg",
  stepfun:                     "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/stepfun.svg",
  ppio:                        "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/ppio.svg",
  lmstudio:                    "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/lmstudio.svg",
  elevenlabs:                  "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@latest/icons/elevenlabs.svg",
  ai302:                       "https://cdn.jsdelivr.net/npm/@lobehub/icons-static-svg@1.53.0/icons/ai302-color.svg",
};

// Known AstrBot type-name suffixes to strip for display name and fallback matching.
const TYPE_SUFFIXES = [
  "_chat_completion", "_tts_api", "_tts", "_stt_api", "_stt",
  "_embedding", "_rerank", "_token_plan", "_selfhost",
];

/**
 * Normalize an AstrBot adapter type name to a base key for logo lookup.
 * Strips known suffixes (e.g. "openai_chat_completion" → "openai").
 * Also handles special renames (e.g. "googlegenai" → "google").
 */
function normalizeAdapterKey(raw) {
  let key = (raw || "").toLowerCase().trim();
  for (const sfx of TYPE_SUFFIXES) {
    if (key.endsWith(sfx)) { key = key.slice(0, -sfx.length); break; }
  }
  // Rename AstrBot-specific names to match CDN icon keys
  const renames = {
    googlegenai: "google",
    aihubmix: "aihubmix",
    "kimi_code": "kimi",
    mimo: "mimo",
    xiaomi: "mimo",
    minimax: "minimax",
    xai: "xai",
    longcat: "longcat",
    openrouter: "openrouter",
    groq: "groq",
    bailian: "bailian",
    volcengine: "volcengine",
    xinference: "xinference",
    dashscope: "dashscope",
    fishaudio: "fishaudio",
    ollama: "ollama",
    nvidia: "nvidia",
    vllm: "vllm",
    elevenlabs: "elevenlabs",
  };
  return renames[key] || key;
}

// Fallback gradients for unrecognized adapter types
const FALLBACK_GRADIENTS = [
  "linear-gradient(135deg, #6366f1, #8b5cf6)",
  "linear-gradient(135deg, #ec4899, #f472b6)",
  "linear-gradient(135deg, #22c55e, #16a34a)",
  "linear-gradient(135deg, #f59e0b, #d97706)",
  "linear-gradient(135deg, #3b82f6, #2563eb)",
  "linear-gradient(135deg, #14b8a6, #0d9488)",
  "linear-gradient(135deg, #f97316, #ea580c)",
];

function hashStr(s) {
  let hash = 0;
  for (let i = 0; i < s.length; i++) {
    hash = ((hash << 5) - hash) + s.charCodeAt(i);
    hash |= 0;
  }
  return Math.abs(hash);
}

/**
 * Get icon display info for an AstrBot adapter type name.
 * Returns { type: "logo", url, alt } for known adapters (SVG/PNG image).
 * Returns { type: "fallback", background, text } for unknown adapters.
 */
function adapterIcon(adapterType) {
  const raw = (adapterType || "").toLowerCase().trim();
  // 1) Exact match against full AstrBot type names
  let url = ADAPTER_LOGOS[raw];
  // 2) Try normalized base key
  if (!url) {
    const base = normalizeAdapterKey(raw);
    url = ADAPTER_LOGOS[base];
  }
  if (url) {
    return { type: "logo", url, alt: adapterType };
  }
  // Fallback: hash-based gradient + first letter on the raw name
  return {
    type: "fallback",
    background: FALLBACK_GRADIENTS[hashStr(adapterType || "?") % FALLBACK_GRADIENTS.length],
    text: (adapterType || "?")[0].toUpperCase(),
  };
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

/* ---- 提示 ---- */

function showHint(text, isError = false) {
  if (!text) {
    els.hint.hidden = true;
    return;
  }
  els.hint.textContent = text;
  els.hint.classList.toggle("hint-error", isError);
  els.hint.hidden = false;
}

/* ---- 状态工具 ---- */

function classifyStatus(provider) {
  if (provider.status === "running") return "running";
  if (provider.status === "ok") {
    if (provider.elapsed_ms != null && provider.elapsed_ms > SLOW_THRESHOLD_MS) {
      return "slow";
    }
    return "ok";
  }
  if (provider.status === "fail") return "fail";
  return "unknown";
}

function overallStatusClass(providers) {
  const values = [...providers.values()];
  if (values.length === 0) return "unknown";
  const hasFail = values.some((p) => p.status === "fail");
  const hasSlow = values.some(
    (p) => p.status === "ok" && p.elapsed_ms != null && p.elapsed_ms > SLOW_THRESHOLD_MS,
  );
  if (hasFail) return "fail";
  if (hasSlow) return "slow";
  const allOk = values.every((p) => p.status === "ok");
  if (allOk) return "ok";
  return "unknown";
}

const OVERALL_TEXT = { ok: "HEALTHY", slow: "SLOW", fail: "DEGRADED", unknown: "UNKNOWN" };

/* ---- Header 统计更新 ---- */

function updateHeaderStats() {
  const providers = state.providers;
  const values = [...providers.values()];

  let okCount = 0;
  let slowCount = 0;
  let failCount = 0;
  let runningCount = 0;

  for (const p of values) {
    const cls = classifyStatus(p);
    if (cls === "ok") okCount++;
    else if (cls === "slow") slowCount++;
    else if (cls === "fail") failCount++;
    else if (cls === "running") runningCount++;
  }

  // 状态 badge pills
  const showOk = okCount > 0 || runningCount > 0;
  els.badgeOk.hidden = !showOk;
  els.badgeOkCount.textContent = okCount;

  els.badgeSlow.hidden = slowCount === 0;
  els.badgeSlowCount.textContent = slowCount;

  els.badgeFail.hidden = failCount === 0;
  els.badgeFailCount.textContent = failCount;

  // Provider / Model counts
  const types = new Set();
  for (const p of values) {
    types.add(p.type || "(未知)");
  }
  els.badgeProviderCount.textContent = types.size;
  els.badgeModelCount.textContent = values.length;

  // Overall status pill
  const overall = overallStatusClass(providers);
  els.headerOverallStatus.className = `header-overall-status ${overall}`;
  els.headerOverallText.textContent = OVERALL_TEXT[overall];

  // Summary
  if (values.length > 0) {
    els.headerSummary.hidden = false;
    els.summaryHistory.textContent = `历史 ${state.totalChecks} 次`;
  } else {
    els.headerSummary.hidden = true;
  }

  // Button
  state.running = runningCount;
  els.btnTestAll.disabled = false;
  els.btnTestAll.textContent = runningCount > 0 ? `检测中 (${runningCount})` : "全部检测";
}

/* ---- 更新时间 ---- */

function updateTimestamp(unixTs = 0) {
  const pad = (n) => String(n).padStart(2, "0");
  const d = unixTs ? new Date(unixTs * 1000) : new Date();
  const ts =
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ` +
    `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  els.headerUpdatedText.textContent = `更新于 ${ts}`;
  els.headerUpdated.hidden = false;
}

/* ---- 柱状图 ---- */

/**
 * 根据状态和延迟(ms)计算柱状图颜色，和持续检测时间线使用相同逻辑。
 * 每 2s 一个色阶：绿 / 黄绿 / 黄 / 深黄 / 橙 / 深橙。
 * fail: 红色 / unknown: 灰色
 */
function barColor(status, latency) {
  if (status === "fail") return "hsl(0, 70%, 45%)";
  if (status === "unknown" || latency == null) return "var(--border)";

  const step = Math.floor(latency / 2000);
  switch (step) {
    case 0:  return "hsl(120, 100%, 50%)"; // 绿
    case 1:  return "hsl(105, 75%, 48%)";  // 浅黄绿
    case 2:  return "hsl(85, 70%, 45%)";   // 黄绿
    case 3:  return "hsl(60, 70%, 45%)";   // 黄
    case 4:  return "hsl(35, 80%, 40%)";   // 橙
    default: return "hsl(20, 80%, 38%)";   // 深橙红
  }
}

function barHeight(status, latency) {
  if (status === "fail") return "28%";
  if (latency == null) return "55%";
  if (latency < 2000) return "100%"; // 2s 内高度不变
  const t = Math.min((latency - 2000) / 8000, 1); // 2-10s 归一化
  return `${100 - t * 72}%`;
}

function buildBarChart(history) {
  const chart = document.createElement("div");
  chart.className = "bar-chart";

  const items = (history || []).slice(-CHART_MAX_BARS);
  for (const h of items) {
    const bar = document.createElement("div");
    bar.className = "bar";
    const status = h.status || h; // backward compat with old string format
    const latency = typeof h === "object" ? h.latency : null;
    bar.style.background = barColor(status, latency);
    bar.style.height = barHeight(status, latency);

    // hover tooltip
    const parts = [];
    const STATUS_CN = { ok: "正常", fail: "失败", slow: "较慢", unknown: "未知", running: "检测中" };
    parts.push(STATUS_CN[status] || status);
    if (latency != null) parts.push(`${latency}ms`);
    bar.title = parts.join(" | ");
    chart.appendChild(bar);
  }

  // 填充空白
  const remaining = CHART_MAX_BARS - items.length;
  for (let i = 0; i < remaining; i++) {
    const bar = document.createElement("div");
    bar.className = "bar unknown";
    bar.style.background = "var(--border)";
    bar.style.height = "15%";
    bar.title = "无数据";
    chart.appendChild(bar);
  }

  return chart;
}

/**
 * Sub-brand keywords mapped to icon keys.
 * When a provider uses the openai_chat_completion adapter, we check its id/model
 * for these keywords to detect the actual service (DeepSeek, SiliconFlow, etc.).
 */
const SUB_BRAND_KEYWORDS = {
  deepseek:    "deepseek",
  siliconflow: "siliconflow",
  moonshot:    "moonshot",
  kimi:        "kimi",
  perplexity:  "perplexity",
  together:    "together",
  groq:        "groq",
  openrouter:  "openrouter",
  aihubmix:    "aihubmix",
  zhipu:       "zhipu",
  qwen:        "dashscope",
  bailian:     "bailian",
  dashscope:   "dashscope",
  volcengine:  "volcengine",
  bytedance:   "volcengine",
  doubao:      "volcengine",
  cohere:      "cohere",
  mistral:     "mistral",
  xinference:  "xinference",
  vllm:        "vllm",
  ollama:      "ollama",
  minimax:     "minimax",
  "302ai":     "ai302",
  "ai302":     "ai302",
  stepfun:     "stepfun",
  longcat:     "longcat",
  ppio:        "ppio",
  lmstudio:    "lmstudio",
  "lm-studio": "lmstudio",
  mcp:         "mcp",
};

/**
 * Detect sub-adapter identity by scanning provider id and model for brand keywords.
 * Returns the effective brand name (e.g. "siliconflow"), or null to use the adapter type directly.
 * When multiple keywords match, the leftmost (earliest position) wins.
 */
function detectSubBrand(items, adapterType) {
  const base = normalizeAdapterKey(adapterType);
  if (base !== "openai") return null; // only needed for openai_chat_completion
  let best = null;
  let bestPos = Infinity;
  for (const p of items) {
    const haystack = `${p.id || ""} ${p.model || ""}`.toLowerCase();
    for (const [keyword, brand] of Object.entries(SUB_BRAND_KEYWORDS)) {
      const pos = haystack.indexOf(keyword);
      if (pos !== -1 && pos < bestPos) {
        best = brand;
        bestPos = pos;
      }
    }
  }
  // If bestPos still Infinity, no match; otherwise return the leftmost brand
  return bestPos < Infinity ? best : null;
}

/**
 * Get display name for an adapter type. Strips suffixes and capitalizes.
 */
function adapterDisplayName(adapterType) {
  const base = normalizeAdapterKey(adapterType);
  // map known base keys to display names
  const names = {
    openai: "OpenAI", anthropic: "Anthropic", google: "Gemini",
    deepseek: "DeepSeek", zhipu: "智谱", groq: "Groq",
    xai: "xAI", kimi: "Kimi", longcat: "LongCat",
    aihubmix: "AIHubMix", openrouter: "OpenRouter",
    azure: "Azure", dashscope: "百炼", ollama: "Ollama",
    nvidia: "NVIDIA", vllm: "vLLM", xinference: "Xinference",
    bailian: "百炼", volcengine: "火山引擎", fishaudio: "FishAudio",
    minimax: "MiniMax", siliconflow: "SiliconFlow", moonshot: "Moonshot",
    mistral: "Mistral", cohere: "Cohere", perplexity: "Perplexity",
    together: "Together", stepfun: "阶跃星辰", ppio: "PPIO",
    lmstudio: "LM Studio", elevenlabs: "ElevenLabs",
    edge: "Edge TTS", gemini: "Gemini", genie: "Genie",
    openrouter: "OpenRouter", aihubmix: "AIHubMix",
  };
  return names[base] || base;
}

/* ---- 构建 Provider 卡片 ---- */

/**
 * Build a provider card for a single provider source.
 * @param {string} groupKey - Card identity (provider id, used for data-type lookup).
 * @param {string} adapterType - Adapter type name from backend (e.g. "openai_chat_completion").
 * @param {Array} items - Provider objects (typically one per card when grouped by id).
 */
function buildGroupCard(groupKey, adapterType, items) {
  const card = document.createElement("article");
  card.className = "card";
  card.dataset.type = groupKey;

  // Resolve effective brand: check for sub-adapter (DeepSeek via OpenAI adapter, etc.)
  const subBrand = detectSubBrand(items, adapterType);
  const effectiveType = subBrand || adapterType;

  // 卡片头：图标 + 名称 + 元信息 + 状态
  const head = document.createElement("div");
  head.className = "card-head";

  const ico = adapterIcon(effectiveType);
  let icon;
  if (ico.type === "logo") {
    // SVG/PNG brand logo from CDN
    icon = document.createElement("img");
    icon.className = "provider-icon provider-icon-img";
    icon.src = ico.url;
    icon.alt = ico.alt;
    // Fall back to text tile if image fails to load
    icon.onerror = () => {
      const fb = adapterIcon(effectiveType);
      if (fb.type !== "logo") {
        icon.remove();
        const span = document.createElement("span");
        span.className = "provider-icon";
        span.style.background = fb.background;
        span.textContent = fb.text;
        head.insertBefore(span, head.firstChild);
      }
    };
  } else {
    // Fallback: gradient-tinted tile with first letter
    icon = document.createElement("span");
    icon.className = "provider-icon";
    icon.style.background = ico.background;
    icon.textContent = ico.text;
  }

  const info = document.createElement("div");
  info.className = "provider-info";

  // 第一行：原始提供商名称
  const nameLine = document.createElement("div");
  nameLine.className = "provider-name-line";
  const name = document.createElement("span");
  name.className = "provider-name";
  name.textContent = adapterDisplayName(effectiveType);
  nameLine.appendChild(name);

  // 第二行：实际服务商 + 模型名称（去掉原始提供商前缀避免重复）
  const first = items[0];
  let detail = first.id || "";
  // 如果 id 以检测到的子品牌开头，去掉该前缀
  if (subBrand && detail.toLowerCase().startsWith(subBrand)) {
    detail = detail.slice(subBrand.length).replace(/^[\/\-\s]+/, "");
  }
  // 如果模型名不包含在 detail 中，追加到后面
  if (first.model && !detail.includes(first.model)) {
    detail = detail ? `${detail} · ${first.model}` : first.model;
  }
  const subLine = document.createElement("div");
  subLine.className = "provider-sub";
  subLine.textContent = detail;

  const usingBadge = document.createElement("span");
  usingBadge.className = "provider-using-tag";
  usingBadge.textContent = "当前使用";
  usingBadge.hidden = !items.some((p) => p.is_using);

  const statusBadge = document.createElement("span");
  statusBadge.className = "model-status-badge status-unknown";
  statusBadge.textContent = "未检测";

  const btnDetect = document.createElement("button");
  btnDetect.type = "button";
  btnDetect.className = "btn btn-sm btn-detect";
  btnDetect.textContent = "检测";
  btnDetect.addEventListener("click", () => {
    for (const p of items) testOne(p.id);
  });

  const actionGroup = document.createElement("span");
  actionGroup.className = "card-actions";
  actionGroup.appendChild(statusBadge);
  actionGroup.appendChild(btnDetect);

  // 副标题：能力标签们 + 当前使用
  const caps = [...new Set(items.map((p) => p.label || p.type || adapterType))];
  const meta = document.createElement("div");
  meta.className = "provider-meta";
  meta.style.display = "flex";
  meta.style.alignItems = "center";
  meta.style.gap = "8px";
  meta.style.flexWrap = "wrap";
  const metaText = document.createTextNode(`${caps.join(" · ")} · ${items.length} models`);
  meta.appendChild(metaText);
  meta.appendChild(usingBadge);

  info.appendChild(nameLine);
  info.appendChild(subLine);
  info.appendChild(meta);
  head.appendChild(icon);
  head.appendChild(info);
  head.appendChild(actionGroup);
  card.appendChild(head);

  // 模型行
  for (const p of items) {
    card.appendChild(buildRow(p));
  }

  return card;
}

/* ---- 构建模型行 ---- */

function buildRow(p) {
  const row = document.createElement("div");
  row.className = "model-row";
  row.dataset.id = p.id;

  const main = document.createElement("div");
  main.className = "model-row-main";

  // 统计列
  const stats = document.createElement("div");
  stats.className = "model-stats";

  const availStat = createStatItem("可用性", "--");
  const latencyStat = createStatItem("当前延迟", "--");
  const avgStat = createStatItem("平均延迟", "--");
  const successStat = createStatItem("周成功次数", "--");

  stats.appendChild(availStat.container);
  stats.appendChild(latencyStat.container);
  stats.appendChild(avgStat.container);
  stats.appendChild(successStat.container);
  main.appendChild(stats);
  row.appendChild(main);

  // 柱状图（独立一行）
  const chartContainer = document.createElement("div");
  chartContainer.className = "model-chart";
  chartContainer.appendChild(buildBarChart(p.history || []));
  row.appendChild(chartContainer);

  // 错误面板
  const errorPanel = document.createElement("div");
  errorPanel.className = "panel error-panel";
  errorPanel.hidden = true;
  row.appendChild(errorPanel);

  return row;
}

function createStatItem(label, initialValue) {
  const container = document.createElement("div");
  container.className = "model-stat";

  const lbl = document.createElement("span");
  lbl.className = "model-stat-label";
  lbl.textContent = label;

  const val = document.createElement("span");
  val.className = "model-stat-value";
  val.textContent = initialValue;

  container.appendChild(lbl);
  container.appendChild(val);

  return { container, valueEl: val };
}

/* ---- 渲染单个卡片中的模型行 ---- */

function renderCard(p) {
  const card = els.cards.querySelector(`.card[data-type="${CSS.escape(p.id)}"]`);
  if (!card) return;
  const row = card.querySelector(`.model-row[data-id="${CSS.escape(p.id)}"]`);
  if (!row) return;

  const cls = classifyStatus(p);

  // 统计列: 可用性(0) 当前延迟(1) 平均延迟(2) 周成功次数(3)
  const statValues = row.querySelectorAll(".model-stat-value");
  const statLabels = row.querySelectorAll(".model-stat-label");
  const history = p.history || [];
  const total = history.length;
  const okCount = history.filter((h) => (h.status || h) === "ok" || (h.status || h) === "slow").length;

  // 如果是加载的历史数据,标签加「上次」前缀；检测后恢复原始
  if (p._fromHistory) {
    if (statLabels[0]) statLabels[0].textContent = "上次可用性";
    if (statLabels[1]) statLabels[1].textContent = "上次延迟";
  } else {
    if (statLabels[0]) statLabels[0].textContent = "可用性";
    if (statLabels[1]) statLabels[1].textContent = "当前延迟";
  }
  if (statLabels[2]) statLabels[2].textContent = "平均延迟";

  // 可用性
  if (total > 0 && statValues[0]) {
    statValues[0].textContent = `${Math.round((okCount / total) * 100)}%`;
    statValues[0].className = "model-stat-value " + (cls === "fail" ? "fail" : cls === "slow" ? "slow" : "ok");
  }

  // 当前延迟
  if (statValues[1]) {
    if (p.elapsed_ms != null) {
      statValues[1].textContent = `${p.elapsed_ms}ms`;
      statValues[1].className =
        "model-stat-value " + (cls === "fail" ? "fail" : cls === "slow" ? "slow" : "ok");
    } else {
      statValues[1].textContent = "--";
      statValues[1].className = "model-stat-value";
    }
  }

  // 平均延迟
  if (statValues[2]) {
    const latencies = history.filter((h) => h.latency != null).map((h) => h.latency);
    if (latencies.length > 0) {
      const avg = Math.round(latencies.reduce((a, b) => a + b, 0) / latencies.length);
      statValues[2].textContent = `${avg}ms`;
      statValues[2].className =
        "model-stat-value " + (avg > SLOW_THRESHOLD_MS ? "slow" : "ok");
    } else {
      statValues[2].textContent = "--";
      statValues[2].className = "model-stat-value";
    }
  }

  // 周成功次数
  if (statValues[3]) {
    if (total > 0) {
      statValues[3].textContent = `${okCount}/${total}`;
      statValues[3].className = "model-stat-value " + (cls === "fail" ? "fail" : cls === "slow" ? "slow" : "ok");
    } else {
      statValues[3].textContent = "--";
      statValues[3].className = "model-stat-value";
    }
  }

  // 状态徽章（在卡片头部）
  const statusBadge = card.querySelector(".model-status-badge");
  const STATUS_TEXT = { unknown: "未检测", running: "检测中", ok: "正常", slow: "较慢", fail: "失败" };
  if (statusBadge) {
    statusBadge.className = `model-status-badge status-${cls}`;
    statusBadge.textContent = STATUS_TEXT[cls] || STATUS_TEXT.unknown;
  }

  // 柱状图
  const chartContainer = row.querySelector(".model-chart");
  chartContainer.replaceChildren(buildBarChart(p.history || []));

  // 错误面板 - 放到卡片底部、所有模型行下方
  const errorPanel = row.querySelector(".error-panel");
  if (p.status === "fail" && p.error) {
    errorPanel.hidden = false;
    errorPanel.innerHTML =
      `<span class="error-text">检测失败: ${escapeHtml(p.error)}</span>` +
      '<button type="button" class="btn btn-sm error-disable-btn">禁用</button>';
    // 绑定禁用按钮事件
    const disableBtn = errorPanel.querySelector(".error-disable-btn");
    disableBtn.onclick = async () => {
      if (disableBtn.disabled) return;
      disableBtn.disabled = true;
      disableBtn.textContent = "禁用中...";
      try {
        await bridge.apiPost("disable", { id: p.id });
        // 直接移除已禁用的提供器，不动其他提供器的当前状态
        state.providers.delete(p.id);
        renderAll();
        for (const prov of state.providers.values()) {
          renderCard(prov);
        }
      } catch (err) {
        disableBtn.disabled = false;
        disableBtn.textContent = "禁用";
        alert(`禁用失败: ${err.message || err}`);
      }
    };
    // 移到卡片内部底部
    if (errorPanel.parentElement !== card) {
      card.appendChild(errorPanel);
    }
  } else {
    errorPanel.hidden = true;
    // 如果之前移到了卡片里，移回行内
    if (errorPanel.parentElement !== row) {
      row.appendChild(errorPanel);
    }
  }

  // 卡片头部检测按钮状态
  const cardBtn = card.querySelector(".btn-detect");
  if (cardBtn) cardBtn.disabled = p.status === "running";

  updateHeaderStats();
}

/* ---- 全局渲染 ---- */

function renderAll() {
  els.cards.replaceChildren();
  const groups = new Map();
  for (const p of state.providers.values()) {
    const key = p.id || p.type || "(未知适配器)";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(p);
  }
  for (const [key, items] of groups) {
    // Use each provider's actual adapter type for icon brand identity and card title.
    // If multiple providers share a card (unusual with id-based grouping), use the first.
    const adapterType = items[0].type || key;
    els.cards.appendChild(buildGroupCard(key, adapterType, items));
  }
  updateHeaderStats();
}

/* ---- 应用检测结果 ---- */

function applyResult(result) {
  const p = state.providers.get(result.id);
  if (!p) return;
  p.elapsed_ms = result.elapsed_ms ?? null;
  p.status = result.ok ? "ok" : "fail";
  p.error = result.error ?? null;

  // 添加到历史（记录状态和延迟）
  if (!p.history) p.history = [];
  const cls = classifyStatus(p);
  p.history.push({ status: cls, latency: p.elapsed_ms ?? null });
  // 限制历史长度
  if (p.history.length > CHART_MAX_BARS * 2) {
    p.history = p.history.slice(-CHART_MAX_BARS);
  }

  renderCard(p);
}

function setRunning(id) {
  const p = state.providers.get(id);
  if (!p) return;
  p.status = "running";
  p.error = null;
  p._fromHistory = false;
  // 不清除 elapsed_ms，让上一次的延迟继续保持显示
  renderCard(p);
}

/* ---- 单个检测 ---- */

async function testOne(id) {
  setRunning(id);
  state.totalChecks++;
  updateTimestamp();
  try {
    const result = await bridge.apiPost("test", { id, timeout: 45 });
    applyResult(result);
  } catch (error) {
    const p = state.providers.get(id);
    if (p) {
      p.status = "fail";
      p.error = error.message || String(error);
      p.elapsed_ms = null;
      if (!p.history) p.history = [];
      p.history.push({ status: "fail", latency: null });
      renderCard(p);
    }
  }
}

/* ---- 全部检测 (SSE) ---- */

async function testAll() {
  // 如果已有检测进行中，取消旧的 SSE 连接再重新发起
  if (state.subId) {
    bridge.unsubscribeSSE(state.subId);
    state.subId = null;
  }
  for (const p of state.providers.values()) {
    setRunning(p.id);
  }
  state.totalChecks++;
  updateTimestamp();
  showHint("正在检测全部模型提供器，请稍候...");
  try {
    state.subId = await bridge.subscribeSSE(
      "test_all",
      {
        onOpen() {},
        onMessage(event) {
          const msg = event.parsed;
          if (!msg) return;
          if (msg.type === "start") {
            // total reflected by card states
          } else if (msg.type === "result") {
            applyResult(msg.provider);
          } else if (msg.type === "done") {
            showHint(
              `检测完成：${msg.ok} 正常，${msg.fail} 失败（共 ${msg.total}）`,
              msg.fail > 0,
            );
          }
        },
        onError() {
          showHint("检测流连接中断，请重试。", true);
        },
      },
      { timeout: 45 },
    );
  } catch (error) {
    showHint(`发起检测失败：${error.message || error}`, true);
    for (const p of state.providers.values()) {
      if (p.status === "running") {
        p.status = "unknown";
        renderCard(p);
      }
    }
    state.subId = null;
  }
}

/* ---- 初始化 ---- */

async function init() {
  await bridge.ready();
  els.btnTestAll.addEventListener("click", testAll);
  window.addEventListener("beforeunload", () => {
    if (state.subId) {
      bridge.unsubscribeSSE(state.subId);
      state.subId = null;
    }
  });

  try {
    const data = await bridge.apiGet("list");
    state.providers.clear();
    for (const p of data?.providers ?? []) {
      p.history = p.history ?? [];
      // 从历史记录恢复上次检测状态
      if (p.history.length > 0) {
        const last = p.history[p.history.length - 1];
        p.status = last.status === "fail" ? "fail" : "ok";
        p.elapsed_ms = last.latency;
        p.error = null;
        p._fromHistory = true;
      } else {
        p.status = "unknown";
        p.error = null;
        p.elapsed_ms = null;
        p._fromHistory = false;
      }
      state.providers.set(p.id, p);
    }
    // 根据加载的历史记录恢复累计检测次数
    state.totalChecks = [...state.providers.values()].reduce(
      (sum, p) => sum + (p.history || []).length, 0,
    );
    renderAll();
    // 将历史数据渲染到已创建的 DOM 中
    for (const p of state.providers.values()) {
      if (p._fromHistory) {
        renderCard(p);
      }
    }
    // 找到最近一次检测时间并显示
    let latestTs = 0;
    for (const p of state.providers.values()) {
      const hist = p.history || [];
      for (const h of hist) {
        if (h.ts && h.ts > latestTs) latestTs = h.ts;
      }
    }
    if (latestTs) updateTimestamp(latestTs);
    if (state.providers.size === 0) {
      showHint("当前没有已加载的模型提供器，请先在「模型提供商」页面添加并启用。");
    }
  } catch (error) {
    showHint(`加载提供器列表失败：${error.message || error}`, true);
  }
}

init();
