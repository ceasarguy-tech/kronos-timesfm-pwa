/**
 * PulseForecast PWA client logic.
 * - IME-safe Enter submission (isComposing || keyCode === 229)
 * - Native <dialog closedby="any"> with light-dismiss fallback for browsers without closedBy
 * - Local Snapshot Vault (auto-save + auto-restore + pin archive + JSON backup)
 * - Native Android PNG Snapshot Card Share (Web Share API) + Direct Download + Copy Summary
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
  const { SnapshotVault, makeSnapshotId, buildShareText, renderSnapshotCardBlob } =
    window.PulseSnapshot;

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
    // Vault & snapshot controls
    vaultDetails: document.getElementById("vaultDetails"),
    vaultCountBadge: document.getElementById("vaultCountBadge"),
    vaultFilterBtns: Array.from(document.querySelectorAll("[data-vault-filter]")),
    vaultList: document.getElementById("vaultList"),
    vaultEmptyHint: document.getElementById("vaultEmptyHint"),
    exportVaultBtn: document.getElementById("exportVaultBtn"),
    importVaultBtn: document.getElementById("importVaultBtn"),
    importVaultFile: document.getElementById("importVaultFile"),
    clearVaultBtn: document.getElementById("clearVaultBtn"),
    shareCardBtn: document.getElementById("shareCardBtn"),
    downloadCardBtn: document.getElementById("downloadCardBtn"),
    copySummaryBtn: document.getElementById("copySummaryBtn"),
    archiveSnapshotBtn: document.getElementById("archiveSnapshotBtn"),
    shareSummarySource: document.getElementById("shareSummarySource"),
    toastBar: document.getElementById("toastBar"),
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
    resAiStructNote: document.getElementById("resAiStructNote"),
    resAiWatch: document.getElementById("resAiWatch"),
    resAiSignals: document.getElementById("resAiSignals"),
    resAiRisks: document.getElementById("resAiRisks"),
    resAiWarning: document.getElementById("resAiWarning"),
    chartHorizonLabel: document.getElementById("chartHorizonLabel"),
    overlayChips: Array.from(document.querySelectorAll(".overlay-chip")),
    structureCard: document.getElementById("structureCard"),
    structWindowToggle: document.getElementById("structWindowToggle"),
    structWindowBtns: Array.from(document.querySelectorAll("[data-struct-window]")),
    structModeBadge: document.getElementById("structModeBadge"),
    structBarsBadge: document.getElementById("structBarsBadge"),
    structActionHint: document.getElementById("structActionHint"),
    structStageName: document.getElementById("structStageName"),
    structStageTrack: document.getElementById("structStageTrack"),
    structStageReason: document.getElementById("structStageReason"),
    structAnchorQuality: document.getElementById("structAnchorQuality"),
    structAnchorLabel: document.getElementById("structAnchorLabel"),
    structAnchorVal: document.getElementById("structAnchorVal"),
    structP50Label: document.getElementById("structP50Label"),
    structP50Val: document.getElementById("structP50Val"),
    structGann1x1Val: document.getElementById("structGann1x1Val"),
    structTimeBalText: document.getElementById("structTimeBalText"),
    structTimeBalBar: document.getElementById("structTimeBalBar"),
    structPriceBalText: document.getElementById("structPriceBalText"),
    structPriceBalBar: document.getElementById("structPriceBalBar"),
    structGannFoot: document.getElementById("structGannFoot"),
    structAlertBox: document.getElementById("structAlertBox"),
    structWindowBadge: document.getElementById("structWindowBadge"),
    structAlertTitle: document.getElementById("structAlertTitle"),
    structAlertConclusion: document.getElementById("structAlertConclusion"),
    structAlertDetail: document.getElementById("structAlertDetail"),
    structDataNote: document.getElementById("structDataNote"),
    dailyTableBody: document.getElementById("dailyTableBody"),
    resDisclaimer: document.getElementById("resDisclaimer"),
    resFooterMeta: document.getElementById("resFooterMeta"),
  };

  let activeHorizon = 5;
  let activeStructWindow = "65";
  let lastPayload = null;
  let activeSnapshotId = "";
  let vaultFilter = "all";
  let deferredInstallPrompt = null;
  let isBusy = false;
  let toastTimer = null;

  const chart = new window.DualForecastChart(
    document.getElementById("forecastCanvas"),
    document.getElementById("chartTooltip")
  );

  function showToast(msg) {
    if (!els.toastBar) return;
    clearTimeout(toastTimer);
    els.toastBar.textContent = msg;
    els.toastBar.classList.add("visible");
    toastTimer = setTimeout(() => {
      els.toastBar.classList.remove("visible");
    }, 2600);
  }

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
    els.pinFavoriteBtn.textContent = pinned ? "★ 已在快選" : "☆ 加到快選";
  }

  function updateArchiveButton() {
    if (!activeSnapshotId) return;
    const entry = SnapshotVault.get(activeSnapshotId);
    const archived = Boolean(entry?.pinned);
    els.archiveSnapshotBtn.textContent = archived ? "📌 已封存" : "📌 封存快照";
    els.archiveSnapshotBtn.classList.toggle("is-archived", archived);
  }

  function setHorizonUI(horizon) {
    activeHorizon = Number(horizon) === 10 ? 10 : 5;
    for (const btn of els.horizonBtns) {
      const isActive = Number(btn.dataset.horizon) === activeHorizon;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    }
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
      els.healthBadge.textContent = "● 離線／待喚醒";
      els.healthBadge.className = "status-dot error";
      return null;
    }
  }

  function renderVault() {
    const all = SnapshotVault.list();
    const pinnedCount = all.filter((x) => x.pinned).length;
    els.vaultCountBadge.textContent =
      pinnedCount > 0 ? `${all.length} 筆（📌 ${pinnedCount}）` : `${all.length} 筆`;

    const visible = vaultFilter === "pinned" ? all.filter((x) => x.pinned) : all;
    els.vaultList.innerHTML = "";
    els.vaultEmptyHint.classList.toggle("hidden", visible.length > 0);
    if (!visible.length) {
      els.vaultEmptyHint.textContent =
        vaultFilter === "pinned"
          ? "目前沒有已封存的快照。點擊結果頁的「📌 封存快照」即可永久保留。"
          : "尚未有查詢紀錄。每次預測完成後會自動存入本機，點一下即可離線秒開重看。";
      return;
    }

    for (const item of visible) {
      const d = item.data;
      const meta = d.meta || {};
      const cons = d.consensus || {};
      const row = document.createElement("div");
      row.className = "vault-item";
      if (item.id === activeSnapshotId) row.classList.add("is-active");
      if (item.pinned) row.classList.add("is-pinned");

      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "vault-open-btn";
      openBtn.addEventListener("click", () => {
        SnapshotVault.setLastId(item.id);
        renderResult(d, { fromLocalVault: true, savedAt: item.savedAt });
        els.symbolInput.value = meta.displayCode || "";
        setHorizonUI(d.horizon || 5);
        els.vaultDetails.open = false;
        showToast(`已載入 ${meta.displayCode}（${d.horizon}日）本機快照`);
      });

      const top = document.createElement("div");
      top.className = "vault-item-top";
      const codeEl = document.createElement("span");
      codeEl.className = "vault-code";
      codeEl.textContent = `${meta.displayCode || "--"} ${meta.name && meta.name !== meta.displayCode ? meta.name : ""}`.trim();
      const hEl = document.createElement("span");
      hEl.className = "vault-horizon";
      hEl.textContent = `${d.horizon || 5}日`;
      top.append(codeEl, hEl);

      const mid = document.createElement("div");
      mid.className = "vault-item-mid";
      const agEl = document.createElement("span");
      agEl.className = directionClass(cons.avgExpectedPct);
      agEl.textContent = `${cons.agreement || "--"} ${formatSignedPct(cons.avgExpectedPct)}`;
      const priceEl = document.createElement("span");
      priceEl.textContent = formatPrice(meta.lastClose, meta.currency);
      mid.append(agEl, priceEl);

      const metaLine = document.createElement("div");
      metaLine.className = "vault-item-meta";
      metaLine.textContent = `基準 ${meta.asOf || "--"} · 存於 ${item.savedAt || "--"}`;

      openBtn.append(top, mid, metaLine);

      const actions = document.createElement("div");
      actions.className = "vault-item-actions";

      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = `vault-icon-btn ${item.pinned ? "pinned" : ""}`;
      pinBtn.title = item.pinned ? "取消封存" : "封存永久保留";
      pinBtn.setAttribute("aria-label", item.pinned ? "取消封存此快照" : "封存此快照");
      pinBtn.textContent = item.pinned ? "📌" : "☆";
      pinBtn.addEventListener("click", () => {
        const next = SnapshotVault.togglePin(item.id);
        renderVault();
        updateArchiveButton();
        showToast(next ? "已封存快照（不會被自動清除）" : "已取消封存");
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "vault-icon-btn";
      delBtn.title = "刪除紀錄";
      delBtn.setAttribute("aria-label", "刪除此筆快照");
      delBtn.textContent = "✕";
      delBtn.addEventListener("click", () => {
        SnapshotVault.remove(item.id);
        renderVault();
        updateArchiveButton();
      });

      actions.append(pinBtn, delBtn);
      row.append(openBtn, actions);
      els.vaultList.appendChild(row);
    }
  }

  function renderResult(data, opts = {}) {
    lastPayload = data;
    activeSnapshotId = makeSnapshotId(data);
    const { meta, kronos, timesfm, consensus, aiSummary, horizon } = data;
    const cur = meta.currency;

    els.emptyState.classList.add("hidden");
    els.resultSection.classList.remove("hidden");

    els.resMarketBadge.textContent = meta.market === "TW" ? "台股 TW" : "美股 US";
    els.resMarketBadge.className = `market-badge ${meta.market === "TW" ? "tw" : ""}`;
    els.resExchange.textContent = meta.exchange;
    if (opts.fromLocalVault) {
      els.resCacheBadge.textContent = `本機記憶 · ${opts.savedAt || "離線可用"}`;
    } else {
      els.resCacheBadge.textContent = data.cached
        ? `伺服器快取 · ${data.totalLatencySec}s`
        : `即時推演 · ${data.totalLatencySec}s`;
    }

    els.resTitle.textContent = `${meta.displayCode} · ${meta.name}`;
    const covText = meta.covariateIndices?.length ? ` · 共變數 ${meta.covariateIndices.join("+")}` : "";
    els.resSubline.textContent = `基準日 ${meta.asOf} · 單日護欄 ±${meta.dailyLimitPct}%${covText}`;
    els.resLastClose.textContent = formatPrice(meta.lastClose, cur);
    els.resDayChange.textContent =
      meta.changePct != null ? `前日 ${formatSignedPct(meta.changePct)}` : "--";
    els.resDayChange.className = `hero-change ${directionClass(meta.changePct)}`;

    // Keep shareable text summary synced in hidden textarea for declarative --copy command
    els.shareSummarySource.value = buildShareText(data);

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

    // Chart & I-Ching Six-Line x Gann Structure Diagnosis (default 65-day quarterly window)
    activeStructWindow = "65";
    els.chartHorizonLabel.textContent = String(horizon);
    chart.setData(data);
    updateWindowToggleUI(data);
    applyActiveStructureWindow();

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
    updateArchiveButton();
    renderVault();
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

      SnapshotVault.save(body);
      renderResult(body, { fromLocalVault: false });
      refreshHealth();
    } catch (err) {
      showError(err instanceof Error ? err.message : "無法連線至預測伺服器，請稍後再試。");
    } finally {
      setLoading(false);
    }
  }

  function triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
  }

  async function handleShareCard() {
    const payload = getEffectivePayload();
    if (!payload) return;
    els.shareCardBtn.disabled = true;
    try {
      const colorMode = document.body.dataset.colorMode || "tw";
      const { blob, filename } = await renderSnapshotCardBlob(payload, colorMode);
      if (!blob) throw new Error("無法產生快照圖卡");

      const file = new File([blob], filename, { type: "image/png" });
      const shareText = buildShareText(payload);
      const shareTitle = `PulseForecast｜${payload.meta.displayCode} 未來 ${payload.horizon} 日雙模型預測`;

      if (navigator.canShare && navigator.canShare({ files: [file] }) && navigator.share) {
        await navigator.share({
          title: shareTitle,
          text: shareText,
          files: [file],
        });
        showToast("已開啟分享選單");
      } else {
        triggerBlobDownload(blob, filename);
        try {
          await navigator.clipboard.writeText(shareText);
          showToast("已儲存圖卡並複製摘要文字");
        } catch (_e) {
          showToast(`已儲存快照圖卡：${filename}`);
        }
      }
    } catch (err) {
      if (err && err.name === "AbortError") return;
      showToast("分享取消或裝置不支援直接分享，請改用「儲存圖卡」");
    } finally {
      els.shareCardBtn.disabled = false;
    }
  }

  async function handleDownloadCard() {
    const payload = getEffectivePayload();
    if (!payload) return;
    els.downloadCardBtn.disabled = true;
    try {
      const colorMode = document.body.dataset.colorMode || "tw";
      const { blob, filename } = await renderSnapshotCardBlob(payload, colorMode);
      if (!blob) throw new Error("無法產生快照圖卡");
      triggerBlobDownload(blob, filename);
      showToast(`已儲存圖卡：${filename}`);
    } catch (_err) {
      showToast("產生圖卡失敗，請稍後再試");
    } finally {
      els.downloadCardBtn.disabled = false;
    }
  }

  // Modern Web Guidance copy-button: Invoker Commands + fallback + live region + VoiceOver repeat fix
  const copyTimers = new WeakMap();
  let lastCopyAnnouncement = "";

  function reportCopy(button, ok) {
    const tip = button.nextElementSibling;
    const icon = button.querySelector(".copy-icon");
    clearTimeout(copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");

    let message = ok ? "已複製摘要" : "複製失敗";
    if (message === lastCopyAnnouncement) message += "\u00A0";
    lastCopyAnnouncement = message;

    if (tip) tip.textContent = "";
    void button.offsetWidth;
    button.setAttribute(ok ? "data-copied" : "data-failed", "");
    if (icon) icon.textContent = ok ? "✓" : "!";
    requestAnimationFrame(() => {
      if (tip) tip.textContent = message;
    });

    copyTimers.set(
      button,
      setTimeout(() => {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        if (icon) icon.textContent = "📋";
        if (tip) tip.textContent = "";
      }, 2000)
    );
  }

  async function copyFromTarget(button, target) {
    const text = target.matches("input, textarea")
      ? target.value.trim()
      : target.innerText.trim();
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      reportCopy(button, true);
    } catch (_err) {
      reportCopy(button, false);
    }
  }

  document.addEventListener(
    "command",
    (event) => {
      if (event.command === "--copy") {
        copyFromTarget(event.source, event.target);
      }
    },
    true
  );

  if (!("CommandEvent" in window)) {
    document.addEventListener("click", (event) => {
      if (event.defaultPrevented) return;
      const button = event.target.closest('button[command="--copy"]');
      if (!button) return;
      const target = document.getElementById(button.getAttribute("commandfor"));
      if (target) copyFromTarget(button, target);
    });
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
      setHorizonUI(btn.dataset.horizon);
      if (lastPayload && els.symbolInput.value.trim()) {
        runForecast(false);
      }
    });
  }

  function getActiveStructure(data) {
    if (!data) return null;
    const map = data.structure_diagnosis_by_window;
    if (map && map[activeStructWindow]) {
      return map[activeStructWindow];
    }
    return data.structure_diagnosis || null;
  }

  function getEffectivePayload() {
    if (!lastPayload) return null;
    const sd = getActiveStructure(lastPayload);
    if (!sd || sd === lastPayload.structure_diagnosis) return lastPayload;
    return { ...lastPayload, structure_diagnosis: sd };
  }

  function updateWindowToggleUI(data) {
    if (!els.structWindowToggle) return;
    const map = data?.structure_diagnosis_by_window;
    const hasBoth = Boolean(map && map["65"] && map["45"]);
    els.structWindowToggle.classList.toggle("hidden", !hasBoth);
    for (const btn of els.structWindowBtns) {
      const isActive = btn.dataset.structWindow === activeStructWindow;
      btn.classList.toggle("active", isActive);
      btn.setAttribute("aria-pressed", String(isActive));
    }
  }

  function syncAiSummaryForWindow(data, sd) {
    if (!data || !data.aiSummary) return;
    const { aiSummary, consensus, meta } = data;
    const cur = meta.currency;
    const baseSd = data.structure_diagnosis_by_window?.["65"] || data.structure_diagnosis;

    if (aiSummary.source === "disabled" && sd?.enhanced_summary) {
      els.resAiSummary.textContent = sd.enhanced_summary;
      if (els.resAiStructNote) els.resAiStructNote.classList.add("hidden");
    } else if (
      aiSummary.source === "rule_based" &&
      sd?.enhanced_summary &&
      baseSd?.enhanced_summary &&
      aiSummary.plainSummary.includes(baseSd.enhanced_summary)
    ) {
      els.resAiSummary.textContent = aiSummary.plainSummary.replace(
        baseSd.enhanced_summary,
        sd.enhanced_summary
      );
      if (els.resAiStructNote) els.resAiStructNote.classList.add("hidden");
    } else {
      els.resAiSummary.textContent = aiSummary.plainSummary;
      if (els.resAiStructNote) {
        if (sd?.enhanced_summary && activeStructWindow !== "65") {
          els.resAiStructNote.textContent = `短波 ${sd.window_bars || 45} 日結構對照｜${sd.enhanced_summary}`;
          els.resAiStructNote.classList.remove("hidden");
        } else {
          els.resAiStructNote.classList.add("hidden");
        }
      }
    }

    // Update watch levels bar cleanly when switching between 65-day and 45-day windows
    if (sd && sd.gann_levels) {
      const aiPart =
        consensus.overlapBandLow != null && consensus.overlapBandHigh != null
          ? `AI 重疊區間 ${formatPrice(consensus.overlapBandLow, cur)}～${formatPrice(consensus.overlapBandHigh, cur)}`
          : `AI 綜合區間 ${formatPrice(consensus.combinedRangeLow, cur)}～${formatPrice(consensus.combinedRangeHigh, cur)}`;
      const gl = sd.gann_levels;
      const p50Label = sd.anchor?.mode === "bearish_rebound" ? "反彈 50% 壓力" : "江恩 50% 平衡";
      const gann1x1Txt =
        gl.gann_1x1_out_of_range || gl.gann_1x1_today == null
          ? "超出區間"
          : formatPrice(gl.gann_1x1_today, cur);
      const winLabel = sd.window_bars ? `${sd.window_bars}日 ` : "";
      els.resAiWatch.textContent = `關鍵觀察區間｜${aiPart} ｜ ${winLabel}${p50Label} ${formatPrice(gl.p50, cur)} ／ 1×1 線 ${gann1x1Txt}`;
      els.resAiWatch.classList.remove("hidden");
    }

    // Keep shareable text summary synced with active window
    const effective = getEffectivePayload();
    if (effective) {
      els.shareSummarySource.value = buildShareText(effective);
    }
  }

  function applyActiveStructureWindow() {
    if (!lastPayload) return;
    const sd = getActiveStructure(lastPayload);
    const cur = lastPayload.meta.currency;
    chart.setStructureDiagnosis(sd);
    renderStructureDiagnosis(sd, cur);
    syncAiSummaryForWindow(lastPayload, sd);
  }

  function renderStructureDiagnosis(sd, currency) {
    if (!els.structureCard) return;
    if (!sd || !sd.iching_stage || !sd.gann_levels) {
      els.structureCard.classList.add("hidden");
      return;
    }

    els.structureCard.classList.remove("hidden");
    const { anchor, gann_levels: gl, balance_status: bs, iching_stage: st, divergence_alert: al } = sd;

    els.structModeBadge.textContent = anchor.mode_label || "結構診斷";
    els.structBarsBadge.textContent = sd.window_bars
      ? `${sd.window_bars} 日視窗`
      : `${sd.bars_analyzed} 日計算`;

    // Left: I-Ching Stage
    els.structStageName.textContent = st.name;
    els.structActionHint.textContent = st.action_hint;
    els.structActionHint.className = "action-pill";
    if (st.stage_id === 6) els.structActionHint.classList.add("is-defend");
    else if (st.stage_id === 1 || st.stage_id === 2 || st.stage_id === 4) {
      els.structActionHint.classList.add("is-caution");
    } else {
      els.structActionHint.classList.add("is-bull");
    }

    const stageNodes = els.structStageTrack.querySelectorAll("[data-stage]");
    for (const node of stageNodes) {
      const sNum = Number(node.dataset.stage);
      node.className = "";
      if (sNum < st.stage_id) node.classList.add("is-passed");
      if (sNum === st.stage_id) {
        node.classList.add("is-current");
        if (sNum === 6) node.classList.add("is-stage-6");
      }
    }
    els.structStageReason.textContent = st.reason;

    // Middle: Gann Balance Ruler
    els.structAnchorQuality.textContent = anchor.anchor_quality;
    if (anchor.mode === "bearish_rebound") {
      els.structAnchorLabel.textContent = "區間高低點";
      els.structAnchorVal.textContent = `${formatPrice(anchor.peak_price, currency)} → ${formatPrice(anchor.p0, currency)}`;
      els.structP50Label.textContent = "反彈 50% 壓力";
    } else {
      els.structAnchorLabel.textContent = "起錨點 P0";
      els.structAnchorVal.textContent = `${formatPrice(anchor.p0, currency)} (${anchor.t0_date.slice(5)})`;
      els.structP50Label.textContent = "江恩 50% 平衡位";
    }
    els.structP50Val.textContent = formatPrice(gl.p50, currency);
    els.structGann1x1Val.textContent =
      gl.gann_1x1_out_of_range || gl.gann_1x1_today == null
        ? "超出區間（急殺失真）"
        : `${formatPrice(gl.gann_1x1_today, currency)} · ${gl.gann_1x1_status}`;

    // Time balance bar
    if (anchor.mode === "bearish_rebound") {
      const pTag = bs.peak_window_match != null ? `（近 ${bs.peak_window_match} 日窗）` : "";
      const tTag = bs.trough_window_match != null ? `（近 ${bs.trough_window_match} 日窗）` : "";
      els.structTimeBalText.textContent = `空方反彈觀察中 · 跌 ${bs.days_from_peak ?? bs.d_now} 日${pTag} ／ 彈 ${bs.days_from_trough ?? 0} 日${tTag}`;
      els.structTimeBalText.className = "bal-val";
      els.structTimeBalBar.style.width = `${Math.min(100, (bs.days_from_trough ?? 0) * 8)}%`;
      els.structTimeBalBar.className = "bal-fill";
    } else if (bs.D_max != null && bs.D_max > 0) {
      const tPct = Math.min(100, Math.round((bs.d_now / bs.D_max) * 100));
      els.structTimeBalText.textContent = `${bs.d_now} / ${bs.D_max} 日（${bs.time_overbalance ? "超越平衡" : "平衡內"}）`;
      els.structTimeBalText.className = `bal-val ${bs.time_overbalance ? "is-overbalance" : ""}`;
      els.structTimeBalBar.style.width = `${tPct}%`;
      els.structTimeBalBar.className = `bal-fill ${bs.time_overbalance ? "is-overbalance" : ""}`;
    } else {
      els.structTimeBalText.textContent = `距高點 ${bs.d_now} 日（首段推進中）`;
      els.structTimeBalText.className = "bal-val";
      els.structTimeBalBar.style.width = `${Math.min(100, bs.d_now * 10)}%`;
      els.structTimeBalBar.className = "bal-fill";
    }

    // Price balance bar
    if (bs.R_max != null && bs.R_max > 0) {
      const pPct = Math.min(100, Math.round((bs.r_now / bs.R_max) * 100));
      els.structPriceBalText.textContent = `${bs.r_now.toFixed(1)}% / ${bs.R_max.toFixed(1)}%（${bs.price_overbalance ? "超越平衡" : "平衡內"}）`;
      els.structPriceBalText.className = `bal-val ${bs.price_overbalance ? "is-overbalance" : ""}`;
      els.structPriceBalBar.style.width = `${pPct}%`;
      els.structPriceBalBar.className = `bal-fill ${bs.price_overbalance ? "is-overbalance" : ""}`;
    } else {
      els.structPriceBalText.textContent = `距高點回落 ${bs.r_now.toFixed(1)}%`;
      els.structPriceBalText.className = "bal-val";
      els.structPriceBalBar.style.width = `${Math.min(100, Math.round(bs.r_now * 5))}%`;
      els.structPriceBalBar.className = "bal-fill";
    }

    const footParts =
      anchor.mode === "bearish_rebound"
        ? [
            `自高點下跌 ${bs.days_from_peak ?? bs.days_from_anchor} 日／低點反彈 ${bs.days_from_trough ?? 0} 日`,
          ]
        : [`距起錨 ${bs.days_from_anchor} 交易日`];
    if (bs.dual_window_resonance) {
      footParts.push("雙重時間窗共振");
    }
    if (gl.resistance_tests > 0) {
      footParts.push(
        `近 60 日測前高 ${gl.resistance_tests} 次${gl.fourth_test_breakout_hint ? "（第 4 次↑突破率升）" : ""}`
      );
    }
    els.structGannFoot.textContent = footParts.join(" · ");

    // Right: AI x Structure Alert
    els.structAlertBox.className = `struct-col struct-alert level-${al.level}`;
    els.structAlertTitle.textContent = `${al.emoji} ${al.title}`;
    els.structAlertConclusion.textContent = al.conclusion;
    els.structAlertDetail.textContent = al.detail;

    if (bs.dual_window_resonance) {
      els.structWindowBadge.textContent = `⏳ 雙重時間窗共振（T${bs.peak_window_match}／T${bs.trough_window_match}）`;
      els.structWindowBadge.classList.remove("hidden");
    } else if (bs.in_time_window && bs.matched_window) {
      els.structWindowBadge.textContent = `⏳ 第 ${bs.matched_window} 日變盤窗`;
      els.structWindowBadge.classList.remove("hidden");
    } else if (bs.upcoming_windows?.length) {
      const nextW = bs.upcoming_windows[0];
      els.structWindowBadge.textContent = `⏳ +${nextW.day_offset}日臨 T${nextW.window_day} 窗`;
      els.structWindowBadge.classList.remove("hidden");
    } else {
      els.structWindowBadge.classList.add("hidden");
    }

    if (sd.data_note) {
      els.structDataNote.textContent = `註：${sd.data_note}`;
      els.structDataNote.classList.remove("hidden");
    } else {
      els.structDataNote.classList.add("hidden");
    }
  }

  for (const btn of els.structWindowBtns) {
    btn.addEventListener("click", () => {
      const target = btn.dataset.structWindow;
      if (!target || target === activeStructWindow) return;
      if (!lastPayload?.structure_diagnosis_by_window?.[target]) return;
      activeStructWindow = target;
      updateWindowToggleUI(lastPayload);
      applyActiveStructureWindow();
    });
  }

  for (const chip of els.overlayChips) {
    chip.addEventListener("click", () => {
      const key = chip.dataset.overlay;
      if (!key) return;
      const nextActive = !chip.classList.contains("active");
      chip.classList.toggle("active", nextActive);
      chip.setAttribute("aria-pressed", String(nextActive));
      chart.setOverlays({ [key]: nextActive });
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
      showToast(`已從快選移除 ${code}`);
    } else {
      saveFavorites([code, ...favs]);
      showToast(`已將 ${code} 加入快選`);
    }
  });

  els.archiveSnapshotBtn.addEventListener("click", () => {
    if (!lastPayload) return;
    if (!SnapshotVault.get(activeSnapshotId)) {
      SnapshotVault.save(lastPayload);
    }
    const pinned = SnapshotVault.togglePin(activeSnapshotId);
    updateArchiveButton();
    renderVault();
    showToast(pinned ? "已封存至本機快照收納庫" : "已取消封存");
  });

  els.shareCardBtn.addEventListener("click", handleShareCard);
  els.downloadCardBtn.addEventListener("click", handleDownloadCard);

  for (const btn of els.vaultFilterBtns) {
    btn.addEventListener("click", () => {
      vaultFilter = btn.dataset.vaultFilter === "pinned" ? "pinned" : "all";
      for (const other of els.vaultFilterBtns) {
        const active = other === btn;
        other.classList.toggle("active", active);
        other.setAttribute("aria-pressed", String(active));
      }
      renderVault();
    });
  }

  els.exportVaultBtn.addEventListener("click", () => {
    const list = SnapshotVault.list();
    if (!list.length) {
      showToast("目前沒有可匯出的本機快照");
      return;
    }
    const blob = new Blob([SnapshotVault.exportJson()], { type: "application/json" });
    const stamp = new Date().toISOString().slice(0, 10);
    triggerBlobDownload(blob, `PulseForecast_backup_${stamp}.json`);
    showToast(`已匯出 ${list.length} 筆快照備份`);
  });

  els.importVaultBtn.addEventListener("click", () => {
    els.importVaultFile.value = "";
    els.importVaultFile.click();
  });

  els.importVaultFile.addEventListener("change", async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const count = SnapshotVault.importJson(text);
      renderVault();
      showToast(`已匯入 ${count} 筆本機快照`);
    } catch (_err) {
      showToast("匯入失敗，請確認檔案為 PulseForecast JSON 備份檔");
    }
  });

  els.clearVaultBtn.addEventListener("click", () => {
    SnapshotVault.clearUnpinned();
    renderVault();
    updateArchiveButton();
    showToast("已清除未封存的暫存紀錄（保留已封存快照）");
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
      els.settingsStatus.textContent = "連線失敗，請檢查伺服器網址或等待後端容器喚醒。";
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

  // Init: restore preferences, vault list, and auto-restore last viewed snapshot
  applyColorMode(localStorage.getItem(STORAGE_KEYS.colorMode) || "tw");
  renderQuickChips();
  renderVault();

  const lastId = SnapshotVault.getLastId();
  const lastEntry = lastId ? SnapshotVault.get(lastId) : SnapshotVault.list()[0];
  if (lastEntry?.data?.meta) {
    els.symbolInput.value = lastEntry.data.meta.displayCode || "";
    setHorizonUI(lastEntry.data.horizon || 5);
    renderResult(lastEntry.data, { fromLocalVault: true, savedAt: lastEntry.savedAt });
  }

  refreshHealth();
})();
