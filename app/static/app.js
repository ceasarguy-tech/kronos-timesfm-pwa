/**
 * PulseForecast PWA client logic.
 * - IME-safe Enter submission (isComposing || keyCode === 229)
 * - Native <dialog closedby="any"> with light-dismiss fallback for browsers without closedBy
 * - Local-only API Key / Gemini API Key / Favorites / Color-mode persistence
 * - Standard PWA Service Worker registration & beforeinstallprompt support
 */
(function () {
  "use strict";

  const STORAGE_KEYS = {
    apiBase: "pf_api_base",
    appApiKey: "pf_app_api_key",
    geminiApiKey: "pf_gemini_api_key",
    colorMode: "pf_color_mode",
    favorites: "pf_favorites",
  };

  const DEFAULT_FAVORITES = ["2330", "0050", "2317", "2454", "NVDA", "AAPL", "TSLA", "SPY"];

  const els = {
    form: document.getElementById("forecastForm"),
    symbolInput: document.getElementById("symbolInput"),
    submitBtn: document.getElementById("submitBtn"),
    forceRefreshBtn: document.getElementById("forceRefreshBtn"),
    includeAiCheck: document.getElementById("includeAiCheck"),
    horizonBtns: Array.from(document.querySelectorAll(".seg-btn")),
    quickChips: document.getElementById("quickChips"),
    errorBanner: document.getElementById("errorBanner"),
    loadingBanner: document.getElementById("loadingBanner"),
    loadingText: document.getElementById("loadingText"),
    emptyState: document.getElementById("emptyState"),
    resultSection: document.getElementById("resultSection"),
    healthBadge: document.getElementById("healthBadge"),
    kronosStatusBadge: document.getElementById("kronosStatusBadge"),
    timesfmStatusBadge: document.getElementById("timesfmStatusBadge"),
    authStatusBadge: document.getElementById("authStatusBadge"),
    colorModeBtn: document.getElementById("colorModeBtn"),
    installBtn: document.getElementById("installBtn"),
    openSettingsBtn: document.getElementById("openSettingsBtn"),
    settingsDialog: document.getElementById("settingsDialog"),
    settingsForm: document.getElementById("settingsForm"),
    closeSettingsBtn: document.getElementById("closeSettingsBtn"),
    apiBaseInput: document.getElementById("apiBaseInput"),
    appApiKeyInput: document.getElementById("appApiKeyInput"),
    geminiApiKeyInput: document.getElementById("geminiApiKeyInput"),
    settingsStatus: document.getElementById("settingsStatus"),
    testConnBtn: document.getElementById("testConnBtn"),
    warmupBtn: document.getElementById("warmupBtn"),
    pinFavoriteBtn: document.getElementById("pinFavoriteBtn"),
    // Result elements
    resMarketBadge: document.getElementById("resMarketBadge"),
    resExchange: document.getElementById("resExchange"),
    resCacheBadge: document.getElementById("resCacheBadge"),
    resTitle: document.getElementById("resTitle"),
    resSubline: document.getElementById("resSubline"),
    resLastClose: document.getElementById("resLastClose"),
    resDayChange: document.getElementById("resDayChange"),
    resConfidenceBadge: document.getElementById("resConfidenceBadge"),
    resAgreement: document.getElementById("resAgreement"),
    resConsensusPrice: document.getElementById("resConsensusPrice"),
    resSpreadLine: document.getElementById("resSpreadLine"),
    resKronosDir: document.getElementById("resKronosDir"),
    resKronosPrice: document.getElementById("resKronosPrice"),
    resKronosPct: document.getElementById("resKronosPct"),
    resKronosBand: document.getElementById("resKronosBand"),
    resTimesfmDir: document.getElementById("resTimesfmDir"),
    resTimesfmPrice: document.getElementById("resTimesfmPrice"),
    resTimesfmPct: document.getElementById("resTimesfmPct"),
    resTimesfmBand: document.getElementById("resTimesfmBand"),
    resAiSourceBadge: document.getElementById("resAiSourceBadge"),
    resAiHeadline: document.getElementById("resAiHeadline"),
    resAiSummary: document.getElementById("resAiSummary"),
    resAiWatch: document.getElementById("resAiWatch"),
    resAiSignals: document.getElementById("resAiSignals"),
    resAiRisks: document.getElementById("resAiRisks"),
    resAiWarning: document.getElementById("resAiWarning"),
    chartHorizonLabel: document.getElementById("chartHorizonLabel"),
    dailyTableBody: document.getElementById("dailyTableBody"),
    resDisclaimer: document.getElementById("resDisclaimer"),
    resFooterMeta: document.getElementById("resFooterMeta"),
  };

  let activeHorizon = 5;
  let lastPayload = null;
  let deferredInstallPrompt = null;
  let isBusy = false;

  const chart = new window.DualForecastChart(
    document.getElementById("forecastCanvas"),
    document.getElementById("chartTooltip")
  );

  function getSettings() {
    const apiBase = (localStorage.getItem(STORAGE_KEYS.apiBase) || "").trim().replace(/\/+$/, "");
    const appApiKey = (localStorage.getItem(STORAGE_KEYS.appApiKey) || "").trim();
    const geminiApiKey = (localStorage.getItem(STORAGE_KEYS.geminiApiKey) || "").trim();
    return { apiBase, appApiKey, geminiApiKey };
  }

  function buildUrl(path) {
    const { apiBase } = getSettings();
    return apiBase ? `${apiBase}${path}` : path;
  }

  function getFavorites() {
    try {
      const raw = JSON.parse(localStorage.getItem(STORAGE_KEYS.favorites) || "null");
      if (Array.isArray(raw) && raw.length) return raw;
    } catch (_e) {}
    return [...DEFAULT_FAVORITES];
  }

  function saveFavorites(list) {
    localStorage.setItem(STORAGE_KEYS.favorites, JSON.stringify(list.slice(0, 14)));
    renderQuickChips();
  }

  function renderQuickChips() {
    const favs = getFavorites();
    els.quickChips.innerHTML = "";
    for (const code of favs) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip-btn";
      btn.textContent = code;
      btn.addEventListener("click", () => {
        els.symbolInput.value = code;
        runForecast(false);
      });
      els.quickChips.appendChild(btn);
    }
    updatePinButton();
  }

  function updatePinButton() {
    if (!lastPayload) return;
    const code = lastPayload.meta.displayCode;
    const favs = getFavorites();
    const pinned = favs.includes(code);
    els.pinFavoriteBtn.textContent = pinned ? "★ 已收藏" : "☆ 收藏";
  }

  function applyColorMode(mode) {
    const normalized = mode === "us" ? "us" : "tw";
    document.body.dataset.colorMode = normalized;
    localStorage.setItem(STORAGE_KEYS.colorMode, normalized);
    els.colorModeBtn.textContent = normalized === "tw" ? "紅漲綠跌" : "綠漲紅跌";
  }

  function formatPrice(val, currency) {
    if (val == null || Number.isNaN(Number(val))) return "--";
    const prefix = currency === "TWD" ? "NT$" : "$";
    return `${prefix}${Number(val).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function formatSignedPct(val) {
    if (val == null || Number.isNaN(Number(val))) return "--";
    const n = Number(val);
    return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  function directionClass(pct) {
    if (pct == null || Number.isNaN(Number(pct))) return "is-flat";
    if (pct >= 0.5) return "is-up";
    if (pct <= -0.5) return "is-down";
    return "is-flat";
  }

  function showError(msg) {
    els.errorBanner.textContent = msg;
    els.errorBanner.classList.remove("hidden");
  }

  function clearError() {
    els.errorBanner.textContent = "";
    els.errorBanner.classList.add("hidden");
  }

  function setLoading(loading, text) {
    isBusy = loading;
    els.submitBtn.disabled = loading;
    els.forceRefreshBtn.disabled = loading;
    if (loading) {
      els.loadingText.textContent = text || "正在抓取台美股日 K 並同步推演 Kronos 與 TimesFM 3.0…";
      els.loadingBanner.classList.remove("hidden");
    } else {
      els.loadingBanner.classList.add("hidden");
    }
  }

  function stateLabel(state) {
    const map = {
      ready: "就緒",
      loading: "載入中",
      not_loaded: "待喚醒",
      error: "異常",
      mock: "展示模式",
    };
    return map[state] || state || "--";
  }

  async function refreshHealth() {
    try {
      const resp = await fetch(buildUrl("/v1/health"), { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const h = await resp.json();
      els.healthBadge.textContent = h.status === "ok" ? "● 服務正常" : "● 部分異常";
      els.healthBadge.className = `status-dot ${h.status === "ok" ? "ok" : "error"}`;
      els.kronosStatusBadge.textContent = `Kronos: ${stateLabel(h.models?.kronos?.state)}`;
      els.timesfmStatusBadge.textContent = `TimesFM 3.0: ${stateLabel(h.models?.timesfm?.state)}`;
      const { appApiKey } = getSettings();
      if (!h.authRequired) {
        els.authStatusBadge.textContent = "API Key: 開放模式";
      } else {
        els.authStatusBadge.textContent = appApiKey ? "API Key: 已填寫" : "API Key: 未設定";
      }
      return h;
    } catch (_err) {
      els.healthBadge.textContent = "● 無法連線後端";
      els.healthBadge.className = "status-dot error";
      return null;
    }
  }

  function renderResult(data) {
    lastPayload = data;
    const { meta, kronos, timesfm, consensus, aiSummary, horizon } = data;
    const cur = meta.currency;

    els.emptyState.classList.add("hidden");
    els.resultSection.classList.remove("hidden");

    els.resMarketBadge.textContent = meta.market === "TW" ? "台股 TW" : "美股 US";
    els.resMarketBadge.className = `market-badge ${meta.market === "TW" ? "tw" : ""}`;
    els.resExchange.textContent = meta.exchange;
    els.resCacheBadge.textContent = data.cached
      ? `快取命中 · ${data.totalLatencySec}s`
      : `即時推演 · ${data.totalLatencySec}s`;

    els.resTitle.textContent = `${meta.displayCode} · ${meta.name}`;
    const covText = meta.covariateIndices?.length ? ` · 共變數 ${meta.covariateIndices.join("+")}` : "";
    els.resSubline.textContent = `基準日 ${meta.asOf} · 單日護欄 ±${meta.dailyLimitPct}%${covText}`;
    els.resLastClose.textContent = formatPrice(meta.lastClose, cur);
    els.resDayChange.textContent =
      meta.changePct != null ? `前日 ${formatSignedPct(meta.changePct)}` : "--";
    els.resDayChange.className = `hero-change ${directionClass(meta.changePct)}`;

    // Consensus KPI
    els.resConfidenceBadge.textContent = consensus.confidenceLabel;
    els.resAgreement.textContent = consensus.agreement;
    els.resAgreement.className = `kpi-main ${directionClass(consensus.avgExpectedPct)}`;
    els.resConsensusPrice.textContent =
      consensus.avgEndClose != null
        ? `平均目標 ${formatPrice(consensus.avgEndClose, cur)} (${formatSignedPct(consensus.avgExpectedPct)})`
        : "無可用平均目標";
    els.resSpreadLine.textContent =
      consensus.modelSpreadPct != null
        ? `雙模型預測差距 ${consensus.modelSpreadPct.toFixed(2)}%`
        : "單模型結果";

    // Kronos KPI
    if (kronos.status === "ok") {
      els.resKronosDir.textContent = kronos.direction || "--";
      els.resKronosPrice.textContent = formatPrice(kronos.endClose, cur);
      els.resKronosPct.textContent = `${horizon} 日 ${formatSignedPct(kronos.expectedPct)}`;
      els.resKronosPct.className = `kpi-sub ${directionClass(kronos.expectedPct)}`;
      els.resKronosBand.textContent = `15–85% 區間：${formatPrice(kronos.bandLowEnd, cur)} ～ ${formatPrice(kronos.bandHighEnd, cur)}`;
    } else {
      els.resKronosDir.textContent = "失敗";
      els.resKronosPrice.textContent = "暫不可用";
      els.resKronosPct.textContent = kronos.error || "推論發生錯誤";
      els.resKronosPct.className = "kpi-sub is-flat";
      els.resKronosBand.textContent = "--";
    }

    // TimesFM KPI
    if (timesfm.status === "ok") {
      els.resTimesfmDir.textContent = timesfm.direction || "--";
      els.resTimesfmPrice.textContent = formatPrice(timesfm.endClose, cur);
      els.resTimesfmPct.textContent = `${horizon} 日 ${formatSignedPct(timesfm.expectedPct)}`;
      els.resTimesfmPct.className = `kpi-sub ${directionClass(timesfm.expectedPct)}`;
      els.resTimesfmBand.textContent = `p10–p90 區間：${formatPrice(timesfm.bandLowEnd, cur)} ～ ${formatPrice(timesfm.bandHighEnd, cur)}`;
    } else {
      els.resTimesfmDir.textContent = "失敗";
      els.resTimesfmPrice.textContent = "暫不可用";
      els.resTimesfmPct.textContent = timesfm.error || "推論發生錯誤";
      els.resTimesfmPct.className = "kpi-sub is-flat";
      els.resTimesfmBand.textContent = "--";
    }

    // AI Summary
    els.resAiSourceBadge.textContent =
      aiSummary.source === "gemini"
        ? `Gemini (${aiSummary.model || "gemini-helium"})`
        : aiSummary.source === "rule_based"
        ? "規則版摘要"
        : "已關閉";
    els.resAiHeadline.textContent = aiSummary.headline;
    els.resAiSummary.textContent = aiSummary.plainSummary;

    if (aiSummary.watchLevels) {
      els.resAiWatch.textContent = `關鍵觀察區間｜${aiSummary.watchLevels}`;
      els.resAiWatch.classList.remove("hidden");
    } else {
      els.resAiWatch.classList.add("hidden");
    }

    els.resAiSignals.innerHTML = "";
    for (const sig of aiSummary.keySignals || []) {
      const li = document.createElement("li");
      li.textContent = sig;
      els.resAiSignals.appendChild(li);
    }

    els.resAiRisks.innerHTML = "";
    for (const r of aiSummary.riskNotes || []) {
      const li = document.createElement("li");
      li.textContent = r;
      els.resAiRisks.appendChild(li);
    }

    if (aiSummary.warning) {
      els.resAiWarning.textContent = `提醒：${aiSummary.warning}`;
      els.resAiWarning.classList.remove("hidden");
    } else {
      els.resAiWarning.classList.add("hidden");
    }

    // Chart
    els.chartHorizonLabel.textContent = String(horizon);
    chart.setData(data);

    // Daily Table
    els.dailyTableBody.innerHTML = "";
    const kDays = kronos.status === "ok" ? kronos.days || [] : [];
    const tDays = timesfm.status === "ok" ? timesfm.days || [] : [];
    const rowCount = Math.max(kDays.length, tDays.length);
    for (let i = 0; i < rowCount; i++) {
      const kd = kDays[i] || null;
      const td = tDays[i] || null;
      const tr = document.createElement("tr");

      const th = document.createElement("th");
      th.scope = "row";
      th.textContent = `D+${i + 1} · ${(kd && kd.date) || (td && td.date) || "--"}`;
      tr.appendChild(th);

      const tdK = document.createElement("td");
      tdK.textContent = kd ? formatPrice(kd.close, cur) : "--";
      tr.appendChild(tdK);

      const tdKBand = document.createElement("td");
      tdKBand.textContent = kd
        ? `${formatPrice(kd.bandLow, cur)} – ${formatPrice(kd.bandHigh, cur)}`
        : "--";
      tr.appendChild(tdKBand);

      const tdT = document.createElement("td");
      tdT.textContent = td ? formatPrice(td.close, cur) : "--";
      tr.appendChild(tdT);

      const tdTBand = document.createElement("td");
      tdTBand.textContent = td
        ? `${formatPrice(td.bandLow, cur)} – ${formatPrice(td.bandHigh, cur)}`
        : "--";
      tr.appendChild(tdTBand);

      els.dailyTableBody.appendChild(tr);
    }

    els.resDisclaimer.textContent = data.disclaimer;
    els.resFooterMeta.textContent = `生成時間 ${data.generatedAt} · Kronos ${kronos.latencySec ?? "--"}s · TimesFM ${timesfm.latencySec ?? "--"}s`;
    updatePinButton();
  }

  async function runForecast(forceRefresh = false) {
    if (isBusy) return;
    clearError();
    const symbol = els.symbolInput.value.trim();
    if (!symbol) {
      showError("請輸入台股或美股代號（例如 2330、0050、NVDA）。");
      els.symbolInput.focus();
      return;
    }

    const { appApiKey, geminiApiKey } = getSettings();
    const headers = { "Content-Type": "application/json" };
    if (appApiKey) headers["X-API-Key"] = appApiKey;
    if (geminiApiKey) headers["X-Gemini-API-Key"] = geminiApiKey;

    setLoading(
      true,
      `正在推演 ${symbol.toUpperCase()} 未來 ${activeHorizon} 日 Kronos ＋ TimesFM 3.0（首次喚醒約需 15–40 秒）…`
    );

    try {
      const resp = await fetch(buildUrl("/v1/forecast"), {
        method: "POST",
        headers,
        body: JSON.stringify({
          symbol,
          horizon: activeHorizon,
          include_ai_summary: els.includeAiCheck.checked,
          force_refresh: forceRefresh,
        }),
      });

      const body = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        if (resp.status === 401) {
          showError(body.detail || "API Key 無效或未填寫，請點右上角「⚙ 設定」輸入存取金鑰。");
          openSettings();
          return;
        }
        throw new Error(body.detail || `查詢失敗（HTTP ${resp.status}）`);
      }

      renderResult(body);
      refreshHealth();
    } catch (err) {
      showError(err instanceof Error ? err.message : "無法連線至預測伺服器，請稍後再試。");
    } finally {
      setLoading(false);
    }
  }

  function openSettings() {
    const { apiBase, appApiKey, geminiApiKey } = getSettings();
    els.apiBaseInput.value = apiBase;
    els.appApiKeyInput.value = appApiKey;
    els.geminiApiKeyInput.value = geminiApiKey;
    els.settingsStatus.textContent = "";
    els.settingsDialog.showModal();
  }

  // Mandatory light-dismiss fallback for browsers without <dialog closedby> support
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    els.settingsDialog.addEventListener("click", (event) => {
      if (event.target !== els.settingsDialog) return;
      const rect = els.settingsDialog.getBoundingClientRect();
      const inside =
        rect.top <= event.clientY &&
        event.clientY <= rect.top + rect.height &&
        rect.left <= event.clientX &&
        event.clientX <= rect.left + rect.width;
      if (!inside) {
        els.settingsDialog.close();
      }
    });
  }

  // IME-safe Enter handling for single-line search input (including Safari keyCode 229 fallback)
  els.symbolInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      if (event.isComposing || event.keyCode === 229) {
        return;
      }
      els.form.requestSubmit();
    }
  });

  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    runForecast(false);
  });

  els.forceRefreshBtn.addEventListener("click", () => {
    runForecast(true);
  });

  for (const btn of els.horizonBtns) {
    btn.addEventListener("click", () => {
      activeHorizon = Number(btn.dataset.horizon) === 10 ? 10 : 5;
      for (const other of els.horizonBtns) {
        const isActive = other === btn;
        other.classList.toggle("active", isActive);
        other.setAttribute("aria-pressed", String(isActive));
      }
      if (lastPayload && els.symbolInput.value.trim()) {
        runForecast(false);
      }
    });
  }

  els.colorModeBtn.addEventListener("click", () => {
    const next = document.body.dataset.colorMode === "tw" ? "us" : "tw";
    applyColorMode(next);
  });

  els.pinFavoriteBtn.addEventListener("click", () => {
    if (!lastPayload) return;
    const code = lastPayload.meta.displayCode;
    const favs = getFavorites();
    if (favs.includes(code)) {
      saveFavorites(favs.filter((x) => x !== code));
    } else {
      saveFavorites([code, ...favs]);
    }
  });

  els.openSettingsBtn.addEventListener("click", openSettings);
  els.closeSettingsBtn.addEventListener("click", () => els.settingsDialog.close());

  els.settingsForm.addEventListener("submit", () => {
    localStorage.setItem(STORAGE_KEYS.apiBase, els.apiBaseInput.value.trim());
    localStorage.setItem(STORAGE_KEYS.appApiKey, els.appApiKeyInput.value.trim());
    localStorage.setItem(STORAGE_KEYS.geminiApiKey, els.geminiApiKeyInput.value.trim());
    refreshHealth();
  });

  els.testConnBtn.addEventListener("click", async () => {
    localStorage.setItem(STORAGE_KEYS.apiBase, els.apiBaseInput.value.trim());
    localStorage.setItem(STORAGE_KEYS.appApiKey, els.appApiKeyInput.value.trim());
    els.settingsStatus.textContent = "測試連線中…";
    const h = await refreshHealth();
    if (h) {
      els.settingsStatus.textContent = `連線成功！Kronos=${stateLabel(h.models?.kronos?.state)}，TimesFM=${stateLabel(h.models?.timesfm?.state)}，Gemini=${h.geminiConfigured ? "後端已設定" : "未設定"}`;
    } else {
      els.settingsStatus.textContent = "連線失敗，請檢查伺服器網址或等待 Hugging Face Space 喚醒。";
    }
  });

  els.warmupBtn.addEventListener("click", async () => {
    localStorage.setItem(STORAGE_KEYS.apiBase, els.apiBaseInput.value.trim());
    localStorage.setItem(STORAGE_KEYS.appApiKey, els.appApiKeyInput.value.trim());
    const { appApiKey } = getSettings();
    els.settingsStatus.textContent = "正在通知後端預熱雙模型…";
    try {
      const resp = await fetch(buildUrl("/v1/models/warmup"), {
        method: "POST",
        headers: appApiKey ? { "X-API-Key": appApiKey } : {},
      });
      if (!resp.ok) {
        const b = await resp.json().catch(() => ({}));
        throw new Error(b.detail || `HTTP ${resp.status}`);
      }
      els.settingsStatus.textContent = "已送出預熱指令，背景載入約需 20–40 秒。";
      setTimeout(refreshHealth, 3500);
    } catch (err) {
      els.settingsStatus.textContent = `預熱失敗：${err instanceof Error ? err.message : "未知錯誤"}`;
    }
  });

  // Standard cross-browser PWA install prompt (Chrome Android)
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    els.installBtn.classList.remove("hidden");
  });

  els.installBtn.addEventListener("click", async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    await deferredInstallPrompt.userChoice;
    deferredInstallPrompt = null;
    els.installBtn.classList.add("hidden");
  });

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }

  // Init
  applyColorMode(localStorage.getItem(STORAGE_KEYS.colorMode) || "tw");
  renderQuickChips();
  refreshHealth();
})();
