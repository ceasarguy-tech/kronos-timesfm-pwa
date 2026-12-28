/**
 * Local snapshot vault (localStorage) + HD PNG snapshot card generator + share/export helpers.
 * Enables instant offline recall of past queries, archival pinning, JSON backup,
 * and native Android PNG card sharing/downloading.
 */
(function (global) {
  "use strict";

  const VAULT_KEY = "pf_snapshot_vault_v1";
  const LAST_ID_KEY = "pf_last_snapshot_id_v1";
  const MAX_UNPINNED = 30;

  function makeSnapshotId(payload) {
    const m = payload?.meta || {};
    return `${m.market || "US"}:${m.symbol || m.displayCode || "UNK"}:h${payload?.horizon || 5}:${m.asOf || "latest"}`;
  }

  function formatNowShort() {
    const d = new Date();
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    const dd = String(d.getDate()).padStart(2, "0");
    const hh = String(d.getHours()).padStart(2, "0");
    const mi = String(d.getMinutes()).padStart(2, "0");
    return `${mm}/${dd} ${hh}:${mi}`;
  }

  function fmtPrice(val, currency) {
    if (val == null || Number.isNaN(Number(val))) return "--";
    const prefix = currency === "TWD" ? "NT$" : "$";
    return `${prefix}${Number(val).toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    })}`;
  }

  function fmtSignedPct(val) {
    if (val == null || Number.isNaN(Number(val))) return "--";
    const n = Number(val);
    return `${n >= 0 ? "+" : ""}${n.toFixed(2)}%`;
  }

  const SnapshotVault = {
    _readAll() {
      try {
        const raw = JSON.parse(localStorage.getItem(VAULT_KEY) || "[]");
        return Array.isArray(raw) ? raw : [];
      } catch (_e) {
        return [];
      }
    },

    _writeAll(items) {
      let list = [...items];
      if (list.length === 0) {
        try {
          localStorage.setItem(VAULT_KEY, "[]");
          return true;
        } catch (_e) {
          return false;
        }
      }
      while (list.length > 0) {
        try {
          localStorage.setItem(VAULT_KEY, JSON.stringify(list));
          return true;
        } catch (_e) {
          // Storage quota tight: drop oldest unpinned entry first
          const idx = [...list].reverse().findIndex((x) => !x.pinned);
          if (idx >= 0) {
            list.splice(list.length - 1 - idx, 1);
          } else {
            list.pop();
          }
        }
      }
      return false;
    },

    list() {
      return this._readAll().sort((a, b) => (b.savedTs || 0) - (a.savedTs || 0));
    },

    get(id) {
      return this._readAll().find((x) => x.id === id) || null;
    },

    save(payload) {
      const id = makeSnapshotId(payload);
      const all = this._readAll();
      const existing = all.find((x) => x.id === id);
      const entry = {
        id,
        pinned: Boolean(existing?.pinned),
        savedAt: formatNowShort(),
        savedTs: Date.now(),
        data: payload,
      };
      const filtered = all.filter((x) => x.id !== id);
      filtered.unshift(entry);

      // Keep all pinned items + at most MAX_UNPINNED recent unpinned items
      const pinnedItems = filtered.filter((x) => x.pinned);
      const unpinnedItems = filtered.filter((x) => !x.pinned).slice(0, MAX_UNPINNED);
      const merged = [...pinnedItems, ...unpinnedItems].sort(
        (a, b) => (b.savedTs || 0) - (a.savedTs || 0)
      );
      this._writeAll(merged);
      this.setLastId(id);
      return entry;
    },

    togglePin(id) {
      const all = this._readAll();
      let nextState = false;
      for (const item of all) {
        if (item.id === id) {
          item.pinned = !item.pinned;
          nextState = item.pinned;
          break;
        }
      }
      this._writeAll(all);
      return nextState;
    },

    remove(id) {
      const next = this._readAll().filter((x) => x.id !== id);
      this._writeAll(next);
      if (this.getLastId() === id) {
        this.setLastId(next[0]?.id || "");
      }
    },

    clearUnpinned() {
      const kept = this._readAll().filter((x) => x.pinned);
      this._writeAll(kept);
      if (!kept.some((x) => x.id === this.getLastId())) {
        this.setLastId(kept[0]?.id || "");
      }
    },

    getLastId() {
      return localStorage.getItem(LAST_ID_KEY) || "";
    },

    setLastId(id) {
      if (id) localStorage.setItem(LAST_ID_KEY, id);
      else localStorage.removeItem(LAST_ID_KEY);
    },

    exportJson() {
      return JSON.stringify(
        {
          app: "PulseForecast",
          version: 1,
          exportedAt: new Date().toISOString(),
          snapshots: this.list(),
        },
        null,
        2
      );
    },

    importJson(jsonText) {
      const parsed = JSON.parse(jsonText);
      const incoming = Array.isArray(parsed) ? parsed : parsed?.snapshots;
      if (!Array.isArray(incoming)) {
        throw new Error("備份檔格式不正確");
      }
      const map = new Map();
      for (const item of this._readAll()) {
        if (item?.id && item?.data?.meta) map.set(item.id, item);
      }
      let added = 0;
      for (const item of incoming) {
        if (item?.id && item?.data?.meta) {
          const prev = map.get(item.id);
          map.set(item.id, {
            id: String(item.id),
            pinned: Boolean(item.pinned || prev?.pinned),
            savedAt: String(item.savedAt || formatNowShort()),
            savedTs: Number(item.savedTs || Date.now()),
            data: item.data,
          });
          added += 1;
        }
      }
      const merged = Array.from(map.values()).sort((a, b) => (b.savedTs || 0) - (a.savedTs || 0));
      this._writeAll(merged);
      return added;
    },
  };

  function buildShareText(payload) {
    const { meta, horizon, kronos, timesfm, consensus, aiSummary } = payload;
    const cur = meta.currency;
    const lines = [
      `📈 PulseForecast｜${meta.displayCode} ${meta.name}（未來 ${horizon} 日雙模型推演）`,
      `基準日 ${meta.asOf} 收盤：${fmtPrice(meta.lastClose, cur)}（${meta.market === "TW" ? "台股" : "美股"}）`,
      `━━━━━━━━━━━━━━`,
      `🎯 雙模型共識：${consensus.agreement}（${consensus.confidenceLabel}）` +
        (consensus.avgEndClose != null
          ? `｜平均目標 ${fmtPrice(consensus.avgEndClose, cur)}（${fmtSignedPct(consensus.avgExpectedPct)}）`
          : ""),
    ];

    if (kronos?.status === "ok") {
      lines.push(
        `🟠 Kronos-small：${fmtPrice(kronos.endClose, cur)}（${fmtSignedPct(kronos.expectedPct)}，${kronos.direction}）｜15–85% 區間 ${fmtPrice(kronos.bandLowEnd, cur)}～${fmtPrice(kronos.bandHighEnd, cur)}`
      );
    }
    if (timesfm?.status === "ok") {
      lines.push(
        `🔵 TimesFM 3.0：${fmtPrice(timesfm.endClose, cur)}（${fmtSignedPct(timesfm.expectedPct)}，${timesfm.direction}）｜p10–p90 區間 ${fmtPrice(timesfm.bandLowEnd, cur)}～${fmtPrice(timesfm.bandHighEnd, cur)}`
      );
    }
    if (payload.structure_diagnosis) {
      const sd = payload.structure_diagnosis;
      lines.push(`━━━━━━━━━━━━━━`);
      lines.push(
        `☰ 易經位階：${sd.iching_stage.name}（${sd.iching_stage.action_hint}）`
      );
      const gann1x1Text =
        sd.gann_levels.gann_1x1_out_of_range || sd.gann_levels.gann_1x1_today == null
          ? "超出區間"
          : `${fmtPrice(sd.gann_levels.gann_1x1_today, cur)}（${sd.gann_levels.gann_1x1_status}）`;
      lines.push(
        `📐 江恩 50% ${fmtPrice(sd.gann_levels.p50, cur)}｜1×1 線 ${gann1x1Text}`
      );
      lines.push(
        `${sd.divergence_alert.emoji} ${sd.divergence_alert.title}：${sd.divergence_alert.conclusion}`
      );
    }
    if (aiSummary?.headline) {
      lines.push(`━━━━━━━━━━━━━━`);
      lines.push(`✦ ${aiSummary.headline}`);
      if (aiSummary.plainSummary) lines.push(aiSummary.plainSummary);
      if (aiSummary.watchLevels) lines.push(`關鍵觀察｜${aiSummary.watchLevels}`);
    }
    lines.push(`⚠️ 統計推演僅供個人研究參考，不構成投資建議。`);
    return lines.join("\n");
  }

  function wrapCjkLines(ctx, text, maxWidth) {
    const paragraphs = String(text || "").split(/\r?\n/);
    const lines = [];
    for (const para of paragraphs) {
      if (!para.trim()) continue;
      let cur = "";
      for (const ch of Array.from(para)) {
        const test = cur + ch;
        if (ctx.measureText(test).width > maxWidth && cur) {
          lines.push(cur);
          cur = ch;
        } else {
          cur = test;
        }
      }
      if (cur) lines.push(cur);
    }
    return lines;
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  function drawEmbeddedChart(ctx, payload, box) {
    const history = (payload.history || []).slice(-18);
    const kDays = payload.kronos?.status === "ok" ? payload.kronos.days || [] : [];
    const tDays = payload.timesfm?.status === "ok" ? payload.timesfm.days || [] : [];
    const horizon = Math.max(kDays.length, tDays.length);
    if (!history.length) return;

    const pad = { top: 26, right: 86, bottom: 34, left: 18 };
    const plotX = box.x + pad.left;
    const plotY = box.y + pad.top;
    const plotW = box.w - pad.left - pad.right;
    const plotH = box.h - pad.top - pad.bottom;

    const timeline = [];
    for (const h of history) {
      timeline.push({ kind: "history", date: h.date, histClose: Number(h.close) });
    }
    for (let i = 0; i < horizon; i++) {
      const kd = kDays[i] || null;
      const td = tDays[i] || null;
      timeline.push({
        kind: "forecast",
        date: (kd && kd.date) || (td && td.date) || `+${i + 1}D`,
        kClose: kd ? Number(kd.close) : null,
        kLow: kd ? Number(kd.bandLow) : null,
        kHigh: kd ? Number(kd.bandHigh) : null,
        tClose: td ? Number(td.close) : null,
        tLow: td ? Number(td.bandLow) : null,
        tHigh: td ? Number(td.bandHigh) : null,
      });
    }

    const vals = [];
    for (const p of timeline) {
      for (const v of [p.histClose, p.kClose, p.kLow, p.kHigh, p.tClose, p.tLow, p.tHigh]) {
        if (v != null && Number.isFinite(v)) vals.push(v);
      }
    }
    let minV = Math.min(...vals);
    let maxV = Math.max(...vals);
    if (maxV - minV < 1e-6) {
      minV *= 0.98;
      maxV *= 1.02;
    } else {
      const m = (maxV - minV) * 0.1;
      minV -= m;
      maxV += m;
    }

    const xFor = (idx) =>
      timeline.length <= 1 ? plotX + plotW / 2 : plotX + (idx / (timeline.length - 1)) * plotW;
    const yFor = (val) => plotY + ((maxV - val) / (maxV - minV)) * plotH;

    const splitIdx = history.length - 1;
    const splitX = xFor(splitIdx);
    const anchorClose = timeline[splitIdx].histClose;

    if (horizon > 0) {
      ctx.fillStyle = "rgba(56, 189, 248, 0.06)";
      ctx.fillRect(splitX, plotY, plotX + plotW - splitX, plotH);
    }

    // Horizontal grid & price axis
    ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
    ctx.lineWidth = 1.2;
    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 18px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (let r = 0; r <= 4; r++) {
      const y = plotY + (r / 4) * plotH;
      const v = maxV - (r / 4) * (maxV - minV);
      ctx.beginPath();
      ctx.moveTo(plotX, y);
      ctx.lineTo(plotX + plotW, y);
      ctx.stroke();
      ctx.fillText(v.toFixed(v >= 100 ? 1 : 2), plotX + plotW + 10, y);
    }

    // Split vertical line
    ctx.save();
    ctx.setLineDash([6, 6]);
    ctx.strokeStyle = "rgba(148, 163, 184, 0.42)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.moveTo(splitX, plotY);
    ctx.lineTo(splitX, plotY + plotH);
    ctx.stroke();
    ctx.restore();

    const drawBand = (lowKey, highKey, fillStyle) => {
      const fPts = timeline
        .map((p, idx) => ({ ...p, x: xFor(idx) }))
        .slice(splitIdx + 1)
        .filter((p) => p[lowKey] != null && p[highKey] != null);
      if (!fPts.length) return;
      ctx.beginPath();
      ctx.moveTo(splitX, yFor(anchorClose));
      for (const p of fPts) ctx.lineTo(p.x, yFor(p[highKey]));
      for (let i = fPts.length - 1; i >= 0; i--) ctx.lineTo(fPts[i].x, yFor(fPts[i][lowKey]));
      ctx.closePath();
      ctx.fillStyle = fillStyle;
      ctx.fill();
    };

    drawBand("tLow", "tHigh", "rgba(56, 189, 248, 0.18)");
    drawBand("kLow", "kHigh", "rgba(245, 158, 11, 0.20)");

    // History line
    ctx.beginPath();
    for (let i = 0; i <= splitIdx; i++) {
      const x = xFor(i);
      const y = yFor(timeline[i].histClose);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#cbd5e1";
    ctx.lineWidth = 3;
    ctx.stroke();

    const drawLine = (key, color, dashed) => {
      const fPts = timeline
        .map((p, idx) => ({ ...p, x: xFor(idx) }))
        .slice(splitIdx + 1)
        .filter((p) => p[key] != null);
      if (!fPts.length) return;
      ctx.save();
      if (dashed) ctx.setLineDash([8, 5]);
      ctx.beginPath();
      ctx.moveTo(splitX, yFor(anchorClose));
      for (const p of fPts) ctx.lineTo(p.x, yFor(p[key]));
      ctx.strokeStyle = color;
      ctx.lineWidth = 3.8;
      ctx.stroke();
      ctx.restore();
      const last = fPts[fPts.length - 1];
      ctx.beginPath();
      ctx.arc(last.x, yFor(last[key]), 6, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    };

    drawLine("tClose", "#38bdf8", false);
    drawLine("kClose", "#f59e0b", true);

    // X-axis labels with collision avoidance
    ctx.fillStyle = "#94a3b8";
    ctx.font = "600 17px ui-monospace, SFMono-Regular, Menlo, monospace";
    ctx.textBaseline = "top";
    const labelY = plotY + plotH + 10;
    const startLabel = String(timeline[0].date).slice(5);
    const splitLabel = String(timeline[splitIdx].date).slice(5);
    const endLabel = String(timeline[timeline.length - 1].date).slice(5);

    ctx.textAlign = "left";
    ctx.fillText(startLabel, plotX, labelY);
    const startRight = plotX + ctx.measureText(startLabel).width + 14;

    ctx.textAlign = "right";
    ctx.fillText(endLabel, plotX + plotW, labelY);
    const endLeft = plotX + plotW - ctx.measureText(endLabel).width - 14;

    if (splitIdx > 0 && splitIdx < timeline.length - 1) {
      const splitW = ctx.measureText(splitLabel).width;
      if (splitX - splitW / 2 > startRight && splitX + splitW / 2 < endLeft) {
        ctx.textAlign = "center";
        ctx.fillText(splitLabel, splitX, labelY);
      } else {
        const safeRight = Math.min(splitX - 6, endLeft);
        if (safeRight - splitW > startRight) {
          ctx.textAlign = "right";
          ctx.fillText(splitLabel, safeRight, labelY);
        }
      }
    }
  }

  async function renderSnapshotCardBlob(payload, colorMode = "tw") {
    const W = 1080;
    const PAD = 44;
    const INNER_W = W - PAD * 2;
    const upColor = colorMode === "us" ? "#10b981" : "#f43f5e";
    const downColor = colorMode === "us" ? "#f43f5e" : "#10b981";
    const neutralColor = "#94a3b8";
    const pctColor = (pct) => {
      if (pct == null || Number.isNaN(Number(pct))) return neutralColor;
      if (Number(pct) >= 0.5) return upColor;
      if (Number(pct) <= -0.5) return downColor;
      return neutralColor;
    };

    const { meta, horizon, kronos, timesfm, consensus, aiSummary } = payload;
    const cur = meta.currency;

    // Measure wrapped AI summary text first so card height fits dynamically without clipping
    const measureCanvas = document.createElement("canvas");
    const mCtx = measureCanvas.getContext("2d");
    const sansFont = '"Noto Sans TC", "PingFang TC", -apple-system, BlinkMacSystemFont, sans-serif';
    const monoFont = '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace';

    mCtx.font = `700 28px ${sansFont}`;
    const headlineLines = wrapCjkLines(mCtx, aiSummary?.headline || "雙模型預測摘要", INNER_W - 56);
    mCtx.font = `400 24px ${sansFont}`;
    const bodyLines = wrapCjkLines(mCtx, aiSummary?.plainSummary || "", INNER_W - 56);
    mCtx.font = `600 22px ${sansFont}`;
    const watchLines = aiSummary?.watchLevels
      ? wrapCjkLines(mCtx, `關鍵觀察｜${aiSummary.watchLevels}`, INNER_W - 84)
      : [];

    const aiBoxHeight =
      76 +
      headlineLines.length * 38 +
      14 +
      bodyLines.length * 36 +
      (watchLines.length ? 22 + watchLines.length * 32 + 24 : 0) +
      26;

    const chartBoxHeight = 380;
    const totalH = 98 + 150 + 18 + 206 + 20 + chartBoxHeight + 20 + aiBoxHeight + 82;

    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = totalH;
    const ctx = canvas.getContext("2d");

    // Background gradient
    const bgGrad = ctx.createLinearGradient(0, 0, W, totalH);
    bgGrad.addColorStop(0, "#0b1326");
    bgGrad.addColorStop(0.5, "#070c18");
    bgGrad.addColorStop(1, "#0d172c");
    ctx.fillStyle = bgGrad;
    ctx.fillRect(0, 0, W, totalH);

    // Top brand header
    let y = 34;
    const brandGrad = ctx.createLinearGradient(PAD, y, PAD + 64, y + 64);
    brandGrad.addColorStop(0, "#f59e0b");
    brandGrad.addColorStop(1, "#38bdf8");
    roundRectPath(ctx, PAD, y, 56, 56, 14);
    ctx.fillStyle = brandGrad;
    ctx.fill();
    ctx.fillStyle = "#07101f";
    ctx.font = `800 22px ${sansFont}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("K×T", PAD + 28, y + 29);

    ctx.textAlign = "left";
    ctx.fillStyle = "#f8fafc";
    ctx.font = `800 28px ${sansFont}`;
    ctx.fillText("PulseForecast", PAD + 72, y + 18);
    ctx.fillStyle = "#94a3b8";
    ctx.font = `500 20px ${sansFont}`;
    ctx.fillText(`Kronos ＋ TimesFM 3.0 · 未來 ${horizon} 日預測快照`, PAD + 72, y + 46);

    ctx.textAlign = "right";
    ctx.fillStyle = "#64748b";
    ctx.font = `600 19px ${monoFont}`;
    ctx.fillText(payload.generatedAt ? String(payload.generatedAt).slice(0, 16).replace("T", " ") : formatNowShort(), W - PAD, y + 28);

    // Stock Hero card
    y = 110;
    roundRectPath(ctx, PAD, y, INNER_W, 138, 22);
    ctx.fillStyle = "#131e33";
    ctx.fill();
    ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    // Market badge
    const mLabel = meta.market === "TW" ? "台股 TW" : "美股 US";
    roundRectPath(ctx, PAD + 26, y + 22, 108, 32, 8);
    ctx.fillStyle = meta.market === "TW" ? "rgba(245, 158, 11, 0.2)" : "rgba(56, 189, 248, 0.2)";
    ctx.fill();
    ctx.fillStyle = meta.market === "TW" ? "#fcd34d" : "#7dd3fc";
    ctx.font = `700 18px ${sansFont}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(mLabel, PAD + 80, y + 38);

    ctx.textAlign = "left";
    ctx.fillStyle = "#94a3b8";
    ctx.font = `600 18px ${monoFont}`;
    ctx.fillText(`${meta.exchange} · 基準日 ${meta.asOf} · 單日護欄 ±${meta.dailyLimitPct}%`, PAD + 148, y + 38);

    ctx.fillStyle = "#f8fafc";
    ctx.font = `800 36px ${sansFont}`;
    const titleStr = `${meta.displayCode} · ${meta.name}`;
    const truncatedTitle = titleStr.length > 20 ? titleStr.slice(0, 20) + "…" : titleStr;
    ctx.fillText(truncatedTitle, PAD + 26, y + 96);

    ctx.textAlign = "right";
    ctx.fillStyle = "#f8fafc";
    ctx.font = `800 40px ${monoFont}`;
    ctx.fillText(fmtPrice(meta.lastClose, cur), W - PAD - 26, y + 72);
    ctx.fillStyle = pctColor(meta.changePct);
    ctx.font = `700 22px ${monoFont}`;
    ctx.fillText(meta.changePct != null ? `前日 ${fmtSignedPct(meta.changePct)}` : "--", W - PAD - 26, y + 112);

    // 3 KPI Cards
    y += 156;
    const gap = 16;
    const cardW = (INNER_W - gap * 2) / 3;
    const kpiSpecs = [
      {
        border: "rgba(167, 139, 250, 0.45)",
        label: "雙模型共識",
        badge: consensus.confidenceLabel,
        main: consensus.agreement,
        mainColor: pctColor(consensus.avgExpectedPct),
        sub: consensus.avgEndClose != null ? `${fmtPrice(consensus.avgEndClose, cur)} (${fmtSignedPct(consensus.avgExpectedPct)})` : "--",
        subColor: "#e2e8f0",
        foot: consensus.modelSpreadPct != null ? `模型差距 ${consensus.modelSpreadPct.toFixed(2)}%` : "單模型參考",
      },
      {
        border: "rgba(245, 158, 11, 0.4)",
        label: "● Kronos-small",
        labelColor: "#fbbf24",
        badge: kronos.status === "ok" ? (kronos.direction || "--") : "失敗",
        main: kronos.status === "ok" ? fmtPrice(kronos.endClose, cur) : "暫不可用",
        mainColor: "#f8fafc",
        sub: kronos.status === "ok" ? `${horizon}日 ${fmtSignedPct(kronos.expectedPct)}` : "--",
        subColor: pctColor(kronos.expectedPct),
        foot: kronos.status === "ok" ? `${fmtPrice(kronos.bandLowEnd, cur)}~${fmtPrice(kronos.bandHighEnd, cur)}` : "--",
      },
      {
        border: "rgba(56, 189, 248, 0.4)",
        label: "● TimesFM 3.0",
        labelColor: "#38bdf8",
        badge: timesfm.status === "ok" ? (timesfm.direction || "--") : "失敗",
        main: timesfm.status === "ok" ? fmtPrice(timesfm.endClose, cur) : "暫不可用",
        mainColor: "#f8fafc",
        sub: timesfm.status === "ok" ? `${horizon}日 ${fmtSignedPct(timesfm.expectedPct)}` : "--",
        subColor: pctColor(timesfm.expectedPct),
        foot: timesfm.status === "ok" ? `${fmtPrice(timesfm.bandLowEnd, cur)}~${fmtPrice(timesfm.bandHighEnd, cur)}` : "--",
      },
    ];

    kpiSpecs.forEach((spec, i) => {
      const cx = PAD + i * (cardW + gap);
      roundRectPath(ctx, cx, y, cardW, 196, 18);
      ctx.fillStyle = "#131e33";
      ctx.fill();
      ctx.strokeStyle = spec.border;
      ctx.lineWidth = 1.5;
      ctx.stroke();

      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillStyle = spec.labelColor || "#cbd5e1";
      ctx.font = `700 20px ${sansFont}`;
      ctx.fillText(spec.label, cx + 20, y + 32);

      ctx.textAlign = "right";
      ctx.fillStyle = "#94a3b8";
      ctx.font = `700 17px ${sansFont}`;
      ctx.fillText(spec.badge || "", cx + cardW - 20, y + 32);

      ctx.textAlign = "left";
      ctx.fillStyle = spec.mainColor;
      ctx.font = `800 32px ${monoFont}`;
      ctx.fillText(spec.main, cx + 20, y + 88);

      ctx.fillStyle = spec.subColor;
      ctx.font = `700 21px ${monoFont}`;
      ctx.fillText(spec.sub, cx + 20, y + 130);

      ctx.fillStyle = "#94a3b8";
      ctx.font = `500 17px ${monoFont}`;
      ctx.fillText(spec.foot, cx + 20, y + 166);
    });

    // Chart Card
    y += 216;
    roundRectPath(ctx, PAD, y, INNER_W, chartBoxHeight, 22);
    ctx.fillStyle = "#131e33";
    ctx.fill();
    ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#f1f5f9";
    ctx.font = `700 23px ${sansFont}`;
    ctx.fillText(`歷史收盤 ＋ 未來 ${horizon} 日雙模型走勢`, PAD + 26, y + 34);

    ctx.textAlign = "right";
    ctx.font = `600 18px ${sansFont}`;
    ctx.fillStyle = "#cbd5e1";
    ctx.fillText("── 歷史   - - Kronos   ── TimesFM 3.0", W - PAD - 26, y + 34);

    drawEmbeddedChart(ctx, payload, {
      x: PAD + 14,
      y: y + 54,
      w: INNER_W - 28,
      h: chartBoxHeight - 66,
    });

    // AI Summary Card
    y += chartBoxHeight + 20;
    roundRectPath(ctx, PAD, y, INNER_W, aiBoxHeight, 22);
    const aiGrad = ctx.createLinearGradient(PAD, y, W - PAD, y + aiBoxHeight);
    aiGrad.addColorStop(0, "rgba(49, 46, 129, 0.45)");
    aiGrad.addColorStop(1, "#131e33");
    ctx.fillStyle = aiGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(167, 139, 250, 0.42)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#c4b5fd";
    ctx.font = `700 22px ${sansFont}`;
    const aiTag =
      aiSummary?.source === "gemini"
        ? `✦ Gemini 雙模型白話解讀（${aiSummary.model || "gemini-helium"}）`
        : "✦ 雙模型白話解讀摘要";
    ctx.fillText(aiTag, PAD + 28, y + 24);

    let ty = y + 66;
    ctx.fillStyle = "#f8fafc";
    ctx.font = `700 28px ${sansFont}`;
    for (const line of headlineLines) {
      ctx.fillText(line, PAD + 28, ty);
      ty += 38;
    }

    ty += 10;
    ctx.fillStyle = "#cbd5e1";
    ctx.font = `400 24px ${sansFont}`;
    for (const line of bodyLines) {
      ctx.fillText(line, PAD + 28, ty);
      ty += 36;
    }

    if (watchLines.length) {
      ty += 14;
      const wh = watchLines.length * 32 + 22;
      roundRectPath(ctx, PAD + 26, ty, INNER_W - 52, wh, 12);
      ctx.fillStyle = "rgba(56, 189, 248, 0.14)";
      ctx.fill();
      ctx.strokeStyle = "rgba(56, 189, 248, 0.35)";
      ctx.stroke();
      ctx.fillStyle = "#bae6fd";
      ctx.font = `600 22px ${sansFont}`;
      let wy = ty + 11;
      for (const line of watchLines) {
        ctx.fillText(line, PAD + 42, wy);
        wy += 32;
      }
    }

    // Footer disclaimer
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = "#64748b";
    ctx.font = `500 18px ${sansFont}`;
    ctx.fillText(
      "PulseForecast · Kronos & TimesFM 3.0 統計推演僅供個人研究參考，不構成任何投資建議",
      W / 2,
      totalH - 36
    );

    const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/png"));
    const safeCode = String(meta.displayCode || "STOCK").replace(/[^A-Za-z0-9._-]/g, "_");
    const filename = `PulseForecast_${safeCode}_${horizon}D_${meta.asOf}.png`;
    return { blob, filename };
  }

  global.PulseSnapshot = {
    SnapshotVault,
    makeSnapshotId,
    buildShareText,
    renderSnapshotCardBlob,
  };
})(window);
