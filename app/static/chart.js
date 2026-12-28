/**
 * Responsive high-DPI HTML5 Canvas chart for History + Kronos + TimesFM 3.0 forecast bands.
 * Supports touch scrubbing and mouse hover on Android & desktop browsers.
 */
(function (global) {
  "use strict";

  class DualForecastChart {
    constructor(canvas, tooltipEl) {
      this.canvas = canvas;
      this.tooltipEl = tooltipEl;
      this.ctx = canvas.getContext("2d");
      this.data = null;
      this.hoverIndex = null;
      this.points = [];
      this.overlays = { p50: true, gann1x1: true, anchorWindow: true };
      this._bindEvents();
    }

    setOverlays(next) {
      this.overlays = { ...this.overlays, ...next };
      this.render();
    }

    _bindEvents() {
      const handlePointer = (clientX) => {
        if (!this.points.length) return;
        const rect = this.canvas.getBoundingClientRect();
        const relX = clientX - rect.left;
        let bestIdx = 0;
        let bestDist = Infinity;
        for (let i = 0; i < this.points.length; i++) {
          const dist = Math.abs(this.points[i].x - relX);
          if (dist < bestDist) {
            bestDist = dist;
            bestIdx = i;
          }
        }
        this.hoverIndex = bestIdx;
        this.render();
        this._updateTooltip(this.points[bestIdx]);
      };

      this.canvas.addEventListener("mousemove", (e) => handlePointer(e.clientX));
      this.canvas.addEventListener("mouseleave", () => {
        this.hoverIndex = null;
        this.render();
        this._resetTooltip();
      });

      this.canvas.addEventListener(
        "touchstart",
        (e) => {
          if (e.touches && e.touches.length) {
            handlePointer(e.touches[0].clientX);
          }
        },
        { passive: true }
      );
      this.canvas.addEventListener(
        "touchmove",
        (e) => {
          if (e.touches && e.touches.length) {
            handlePointer(e.touches[0].clientX);
          }
        },
        { passive: true }
      );

      if (typeof ResizeObserver !== "undefined") {
        const ro = new ResizeObserver(() => this.render());
        ro.observe(this.canvas.parentElement || this.canvas);
      } else {
        window.addEventListener("resize", () => this.render());
      }
    }

    setData(payload) {
      this.data = payload;
      this.activeStructure = payload?.structure_diagnosis || null;
      this.hoverIndex = null;
      this.render();
      this._resetTooltip();
    }

    setStructureDiagnosis(sd) {
      this.activeStructure = sd || null;
      this.render();
    }

    _fmtPrice(val) {
      if (val == null || Number.isNaN(val)) return "--";
      const cur = this.data?.meta?.currency === "TWD" ? "NT$" : "$";
      return `${cur}${Number(val).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
      })}`;
    }

    _resetTooltip() {
      if (!this.tooltipEl || !this.data) return;
      const last = this.data.meta;
      this.tooltipEl.textContent = `基準 ${last.asOf} 收盤 ${this._fmtPrice(last.lastClose)} · 滑動圖表查看每日雙模型預測`;
    }

    _updateTooltip(pt) {
      if (!this.tooltipEl || !pt) return;
      if (pt.kind === "history") {
        this.tooltipEl.textContent = `${pt.date}（歷史） 收盤 ${this._fmtPrice(pt.histClose)}`;
        return;
      }
      const chunks = [`${pt.date}（預測）`];
      if (pt.kClose != null) {
        chunks.push(`Kronos ${this._fmtPrice(pt.kClose)} [${this._fmtPrice(pt.kLow)}–${this._fmtPrice(pt.kHigh)}]`);
      }
      if (pt.tClose != null) {
        chunks.push(`TimesFM ${this._fmtPrice(pt.tClose)} [${this._fmtPrice(pt.tLow)}–${this._fmtPrice(pt.tHigh)}]`);
      }
      this.tooltipEl.textContent = chunks.join(" · ");
    }

    render() {
      if (!this.data) return;
      const parent = this.canvas.parentElement;
      const width = Math.max(280, Math.floor((parent ? parent.clientWidth : 340)));
      const height = Math.max(220, Math.floor((parent ? parent.clientHeight : 280)));
      const dpr = Math.min(window.devicePixelRatio || 1, 2);

      this.canvas.width = Math.floor(width * dpr);
      this.canvas.height = Math.floor(height * dpr);
      const ctx = this.ctx;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const historyLimit = width < 460 ? 18 : 30;
      const history = (this.data.history || []).slice(-historyLimit);
      const kDays = this.data.kronos?.status === "ok" ? this.data.kronos.days || [] : [];
      const tDays = this.data.timesfm?.status === "ok" ? this.data.timesfm.days || [] : [];
      const horizon = Math.max(kDays.length, tDays.length);
      if (!history.length) return;

      const pad = { top: 18, right: 64, bottom: 28, left: 10 };
      const plotW = width - pad.left - pad.right;
      const plotH = height - pad.top - pad.bottom;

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

      const allVals = [];
      for (const p of timeline) {
        for (const v of [p.histClose, p.kClose, p.kLow, p.kHigh, p.tClose, p.tLow, p.tHigh]) {
          if (v != null && Number.isFinite(v)) allVals.push(v);
        }
      }
      let minV = Math.min(...allVals);
      let maxV = Math.max(...allVals);
      if (maxV - minV < 1e-6) {
        minV *= 0.98;
        maxV *= 1.02;
      } else {
        const margin = (maxV - minV) * 0.1;
        minV -= margin;
        maxV += margin;
      }

      const xFor = (idx) =>
        timeline.length <= 1
          ? pad.left + plotW / 2
          : pad.left + (idx / (timeline.length - 1)) * plotW;
      const yFor = (val) => pad.top + ((maxV - val) / (maxV - minV)) * plotH;

      this.points = timeline.map((p, idx) => ({ ...p, x: xFor(idx) }));
      const splitIdx = history.length - 1;
      const splitX = xFor(splitIdx);

      // Forecast zone background tint
      if (horizon > 0) {
        ctx.fillStyle = "rgba(56, 189, 248, 0.05)";
        ctx.fillRect(splitX, pad.top, pad.left + plotW - splitX, plotH);
      }

      // Horizontal grid lines + right price axis
      ctx.strokeStyle = "rgba(148, 163, 184, 0.14)";
      ctx.lineWidth = 1;
      ctx.fillStyle = "#94a3b8";
      ctx.font = "11px JetBrains Mono, monospace";
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      const gridRows = 4;
      for (let r = 0; r <= gridRows; r++) {
        const y = pad.top + (r / gridRows) * plotH;
        const val = maxV - (r / gridRows) * (maxV - minV);
        ctx.beginPath();
        ctx.moveTo(pad.left, y);
        ctx.lineTo(pad.left + plotW, y);
        ctx.stroke();
        ctx.fillText(val.toFixed(val >= 100 ? 1 : 2), pad.left + plotW + 6, y);
      }

      // Vertical divider between history and forecast
      ctx.save();
      ctx.setLineDash([4, 4]);
      ctx.strokeStyle = "rgba(148, 163, 184, 0.35)";
      ctx.beginPath();
      ctx.moveTo(splitX, pad.top);
      ctx.lineTo(splitX, pad.top + plotH);
      ctx.stroke();
      ctx.restore();

      const anchorClose = timeline[splitIdx].histClose;

      // Helper to draw probability band polygon
      const drawBand = (lowKey, highKey, fillStyle) => {
        const forecastPts = this.points.slice(splitIdx + 1).filter((p) => p[lowKey] != null && p[highKey] != null);
        if (!forecastPts.length) return;
        ctx.beginPath();
        ctx.moveTo(splitX, yFor(anchorClose));
        for (const p of forecastPts) ctx.lineTo(p.x, yFor(p[highKey]));
        for (let i = forecastPts.length - 1; i >= 0; i--) {
          ctx.lineTo(forecastPts[i].x, yFor(forecastPts[i][lowKey]));
        }
        ctx.closePath();
        ctx.fillStyle = fillStyle;
        ctx.fill();
      };

      // Draw TimesFM p10-p90 band and Kronos 15-85% band
      drawBand("tLow", "tHigh", "rgba(56, 189, 248, 0.16)");
      drawBand("kLow", "kHigh", "rgba(245, 158, 11, 0.18)");

      // Draw history line
      ctx.beginPath();
      for (let i = 0; i <= splitIdx; i++) {
        const x = this.points[i].x;
        const y = yFor(this.points[i].histClose);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = "#cbd5e1";
      ctx.lineWidth = 2;
      ctx.stroke();

      // Helper to draw forecast line
      const drawForecastLine = (key, color, dashed) => {
        const forecastPts = this.points.slice(splitIdx + 1).filter((p) => p[key] != null);
        if (!forecastPts.length) return;
        ctx.save();
        if (dashed) ctx.setLineDash([5, 3]);
        ctx.beginPath();
        ctx.moveTo(splitX, yFor(anchorClose));
        for (const p of forecastPts) ctx.lineTo(p.x, yFor(p[key]));
        ctx.strokeStyle = color;
        ctx.lineWidth = 2.4;
        ctx.stroke();
        ctx.restore();

        // End dot
        const last = forecastPts[forecastPts.length - 1];
        ctx.beginPath();
        ctx.arc(last.x, yFor(last[key]), 4, 0, Math.PI * 2);
        ctx.fillStyle = color;
        ctx.fill();
      };

      drawForecastLine("tClose", "#38bdf8", false);
      drawForecastLine("kClose", "#f59e0b", true);

      // Structure overlays (Gann 50%, ATR 1x1 line, Anchor P0 & Upcoming Time Windows)
      const sd = this.activeStructure || this.data.structure_diagnosis;
      if (sd && sd.gann_levels) {
        const gl = sd.gann_levels;
        const dateToPoint = new Map();
        for (const p of this.points) {
          dateToPoint.set(String(p.date), p);
        }

        // 1. Upcoming Gann Time Windows (faint vertical markers in forecast zone)
        if (this.overlays.anchorWindow && sd.balance_status?.upcoming_windows?.length) {
          ctx.save();
          ctx.setLineDash([2, 4]);
          ctx.strokeStyle = "rgba(192, 132, 252, 0.48)";
          ctx.fillStyle = "#d8b4fe";
          ctx.font = "600 9.5px JetBrains Mono, monospace";
          ctx.textAlign = "center";
          ctx.textBaseline = "top";
          for (const win of sd.balance_status.upcoming_windows) {
            const pt = dateToPoint.get(String(win.date));
            if (!pt) continue;
            ctx.beginPath();
            ctx.moveTo(pt.x, pad.top);
            ctx.lineTo(pt.x, pad.top + plotH);
            ctx.stroke();
            ctx.fillText(`T${win.window_day}`, pt.x, pad.top + 2);
          }
          ctx.restore();
        }

        // 2. Gann 50% Balance Level (horizontal dashed line + right tag)
        if (this.overlays.p50 && gl.p50 != null && Number.isFinite(Number(gl.p50))) {
          const p50Val = Number(gl.p50);
          if (p50Val >= minV && p50Val <= maxV) {
            const y50 = yFor(p50Val);
            ctx.save();
            ctx.setLineDash([6, 4]);
            ctx.strokeStyle = "rgba(192, 132, 252, 0.85)";
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(pad.left, y50);
            ctx.lineTo(pad.left + plotW, y50);
            ctx.stroke();

            const tag = `50% ${p50Val.toFixed(p50Val >= 100 ? 1 : 2)}`;
            ctx.font = "700 9.5px JetBrains Mono, monospace";
            const tw = ctx.measureText(tag).width + 8;
            const bx = pad.left + plotW + 2;
            ctx.fillStyle = "rgba(88, 28, 135, 0.9)";
            ctx.fillRect(bx, y50 - 8, Math.min(tw, pad.right - 4), 16);
            ctx.fillStyle = "#f3e8ff";
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillText(tag, bx + 4, y50);
            ctx.restore();
          }
        }

        // 3. ATR 1x1 Gann Angle Line (sloped dashed line extending into forecast zone)
        // Guard: Y-axis is anchored strictly to history + AI forecast bands; only render 1x1 points within ±35% of visible range.
        if (this.overlays.gann1x1 && Array.isArray(gl.gann_1x1_series) && gl.gann_1x1_series.length) {
          const saneMin = Math.min(minV, anchorClose) * 0.65;
          const saneMax = Math.max(maxV, anchorClose) * 1.35;
          const mapped = [];
          for (const gp of gl.gann_1x1_series) {
            const pt = dateToPoint.get(String(gp.date));
            const val = Number(gp.value);
            if (pt && Number.isFinite(val) && val >= saneMin && val <= saneMax) {
              mapped.push({ x: pt.x, y: yFor(val), val });
            }
          }
          if (mapped.length >= 2) {
            ctx.save();
            ctx.beginPath();
            ctx.rect(pad.left, pad.top, plotW, plotH);
            ctx.clip();
            ctx.setLineDash([5, 4]);
            ctx.strokeStyle = "rgba(52, 211, 153, 0.82)";
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            mapped.forEach((m, i) => {
              if (i === 0) ctx.moveTo(m.x, m.y);
              else ctx.lineTo(m.x, m.y);
            });
            ctx.stroke();
            ctx.restore();
          }
        }

        // 4. Anchor Point P0 marker on history line (if inside visible window)
        if (this.overlays.anchorWindow && gl.anchor_point?.date) {
          const ap = dateToPoint.get(String(gl.anchor_point.date));
          const apPrice = Number(gl.anchor_point.price);
          if (ap && Number.isFinite(apPrice) && apPrice >= minV && apPrice <= maxV) {
            const ay = yFor(apPrice);
            ctx.save();
            ctx.beginPath();
            ctx.arc(ap.x, ay, 5, 0, Math.PI * 2);
            ctx.fillStyle = "#34d399";
            ctx.fill();
            ctx.strokeStyle = "#070c18";
            ctx.lineWidth = 1.8;
            ctx.stroke();
            ctx.fillStyle = "#a7f3d0";
            ctx.font = "700 10px JetBrains Mono, monospace";
            ctx.textAlign = "center";
            ctx.textBaseline = "top";
            ctx.fillText("P0", ap.x, Math.min(pad.top + plotH - 12, ay + 7));
            ctx.restore();
          }
        }
      }

      // X-axis date labels (start, split, end) with collision avoidance for narrow mobile screens
      ctx.fillStyle = "#64748b";
      ctx.font = "10.5px JetBrains Mono, monospace";
      ctx.textBaseline = "top";
      const labelY = pad.top + plotH + 8;
      const startPt = this.points[0];
      const splitPt = this.points[splitIdx];
      const endPt = this.points[timeline.length - 1];

      const startLabel = String(startPt.date).slice(5);
      const splitLabel = String(splitPt.date).slice(5);
      const endLabel = String(endPt.date).slice(5);

      ctx.textAlign = "left";
      ctx.fillText(startLabel, startPt.x, labelY);
      const startRightEdge = startPt.x + ctx.measureText(startLabel).width + 8;

      let endLeftEdge = Infinity;
      if (timeline.length > 1) {
        ctx.textAlign = "right";
        ctx.fillText(endLabel, endPt.x, labelY);
        endLeftEdge = endPt.x - ctx.measureText(endLabel).width - 8;
      }

      if (splitIdx > 0 && splitIdx < timeline.length - 1) {
        const splitW = ctx.measureText(splitLabel).width;
        const centeredLeft = splitPt.x - splitW / 2;
        const centeredRight = splitPt.x + splitW / 2;
        if (centeredLeft > startRightEdge && centeredRight < endLeftEdge) {
          ctx.textAlign = "center";
          ctx.fillText(splitLabel, splitPt.x, labelY);
        } else {
          // Place cleanly to the left of the split line or right-clamped before endLabel
          const safeRight = Math.min(splitPt.x - 4, endLeftEdge);
          if (safeRight - splitW > startRightEdge) {
            ctx.textAlign = "right";
            ctx.fillText(splitLabel, safeRight, labelY);
          }
        }
      }

      // Active crosshair highlight
      if (this.hoverIndex != null && this.points[this.hoverIndex]) {
        const pt = this.points[this.hoverIndex];
        ctx.save();
        ctx.strokeStyle = "rgba(248, 250, 252, 0.55)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(pt.x, pad.top);
        ctx.lineTo(pt.x, pad.top + plotH);
        ctx.stroke();
        ctx.restore();

        const dotSpecs = [
          { val: pt.histClose, color: "#f8fafc" },
          { val: pt.kClose, color: "#f59e0b" },
          { val: pt.tClose, color: "#38bdf8" },
        ];
        for (const d of dotSpecs) {
          if (d.val != null) {
            ctx.beginPath();
            ctx.arc(pt.x, yFor(d.val), 4.5, 0, Math.PI * 2);
            ctx.fillStyle = d.color;
            ctx.fill();
            ctx.strokeStyle = "#070c18";
            ctx.lineWidth = 1.5;
            ctx.stroke();
          }
        }
      }
    }
  }

  global.DualForecastChart = DualForecastChart;
})(window);
