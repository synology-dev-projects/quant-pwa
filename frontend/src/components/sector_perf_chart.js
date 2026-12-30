/**
 * High-DPI HTML5 Canvas multi-line chart for Sector Cumulative Performance (% return).
 */

export class SectorPerfChart {
  constructor(canvas, tooltipEl = null) {
    this.canvas = canvas;
    this.tooltipEl = tooltipEl;
    this.performance = { dates: [], series: {} };
    this.metaMap = new Map();
    this.visibleSymbols = new Set();
    this.layout = null;
    this._bindEvents();
  }

  _bindEvents() {
    if (!this.canvas || typeof this.canvas.addEventListener !== 'function') return;
    this.canvas.addEventListener('mousemove', (e) => this._handlePointer(e));
    this.canvas.addEventListener('mouseleave', () => this._hideTooltip());
  }

  setData(performance, metaMap, visibleSymbols) {
    this.performance = performance || { dates: [], series: {} };
    this.metaMap = metaMap instanceof Map ? metaMap : new Map();
    this.visibleSymbols = visibleSymbols instanceof Set ? visibleSymbols : new Set(Object.keys(this.performance.series || {}));
    this.draw();
  }

  draw() {
    if (!this.canvas || typeof this.canvas.getContext !== 'function') return;
    const parent = this.canvas.parentElement;
    const width = Math.max(260, parent ? parent.clientWidth : 640);
    const height = Math.max(220, parent ? parent.clientHeight : 360);
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;

    this.canvas.width = Math.round(width * dpr);
    this.canvas.height = Math.round(height * dpr);
    const ctx = this.canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = '#0b0f19';
    ctx.fillRect(0, 0, width, height);

    const dates = this.performance.dates || [];
    const series = this.performance.series || {};
    const activeSyms = Object.keys(series).filter((s) => this.visibleSymbols.has(s));

    if (!dates.length || !activeSyms.length) {
      ctx.font = '13px "Plus Jakarta Sans", sans-serif';
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('No sector performance data to display', width / 2, height / 2);
      this.layout = null;
      return;
    }

    let minY = -2;
    let maxY = 2;
    activeSyms.forEach((sym) => {
      (series[sym] || []).forEach((v) => {
        if (Number.isFinite(v)) {
          minY = Math.min(minY, v);
          maxY = Math.max(maxY, v);
        }
      });
    });

    const span = Math.max(4, maxY - minY);
    minY = Math.floor((minY - span * 0.08) / 5) * 5;
    maxY = Math.ceil((maxY + span * 0.08) / 5) * 5;

    const margin = { top: 20, right: 18, bottom: 34, left: 52 };
    const plotW = width - margin.left - margin.right;
    const plotH = height - margin.top - margin.bottom;

    const toX = (idx) => (dates.length === 1 ? margin.left + plotW / 2 : margin.left + (idx / (dates.length - 1)) * plotW);
    const toY = (val) => margin.top + ((maxY - val) / (maxY - minY)) * plotH;

    this.layout = { margin, plotW, plotH, dates, activeSyms, series, toX, toY };

    // Y gridlines & labels
    ctx.strokeStyle = 'rgba(51, 65, 85, 0.32)';
    ctx.lineWidth = 1;
    ctx.font = '10px "JetBrains Mono", monospace';
    ctx.fillStyle = '#64748b';
    const yTicks = 5;
    for (let i = 0; i <= yTicks; i++) {
      const val = minY + ((maxY - minY) * i) / yTicks;
      const y = toY(val);
      ctx.beginPath();
      ctx.moveTo(margin.left, y);
      ctx.lineTo(width - margin.right, y);
      ctx.stroke();

      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${val >= 0 ? '+' : ''}${Math.round(val)}%`, margin.left - 7, y);
    }

    // X date ticks
    const maxLabels = width < 480 ? 4 : 8;
    const step = Math.max(1, Math.floor((dates.length - 1) / Math.max(1, maxLabels - 1)));
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    for (let i = 0; i < dates.length; i += step) {
      const lbl = this._fmtDate(dates[i]);
      ctx.fillText(lbl, toX(i), height - margin.bottom + 8);
    }

    // 0% baseline
    if (minY < 0 && maxY > 0) {
      ctx.save();
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.5)';
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(margin.left, toY(0));
      ctx.lineTo(width - margin.right, toY(0));
      ctx.stroke();
      ctx.restore();
    }

    // Y axis title
    ctx.save();
    ctx.translate(12, margin.top + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.font = '500 10px "Plus Jakarta Sans", sans-serif';
    ctx.fillStyle = '#64748b';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText('Cumulative Return %', 0, 0);
    ctx.restore();

    // Draw lines
    activeSyms.forEach((sym) => {
      const vals = series[sym] || [];
      const meta = this.metaMap.get(sym);
      ctx.save();
      ctx.strokeStyle = (meta && meta.color) || '#38bdf8';
      ctx.lineWidth = 1.9;
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < vals.length; i++) {
        const v = vals[i];
        if (!Number.isFinite(v)) continue;
        const x = toX(i);
        const y = toY(v);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
      ctx.restore();
    });
  }

  _fmtDate(iso) {
    if (!iso) return '';
    const parts = String(iso).split('-');
    if (parts.length !== 3) return iso;
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const m = parseInt(parts[1], 10) - 1;
    return `${months[m] || parts[1]} ${parts[2]}`;
  }

  _handlePointer(e) {
    if (!this.tooltipEl || !this.layout) return;
    const rect = this.canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const { margin, plotW, dates, activeSyms, series } = this.layout;
    if (px < margin.left || px > margin.left + plotW || !dates.length) {
      this._hideTooltip();
      return;
    }

    const ratio = Math.min(1, Math.max(0, (px - margin.left) / plotW));
    const idx = Math.round(ratio * (dates.length - 1));
    const rows = activeSyms
      .map((sym) => ({
        sym,
        val: series[sym]?.[idx],
        color: this.metaMap.get(sym)?.color || '#38bdf8',
      }))
      .filter((r) => Number.isFinite(r.val))
      .sort((a, b) => b.val - a.val)
      .slice(0, 6);

    if (!rows.length) {
      this._hideTooltip();
      return;
    }

    const htmlRows = rows
      .map(
        (r) =>
          `<div style="display:flex;justify-content:space-between;gap:10px;">` +
          `<span style="color:${r.color};font-weight:700;">${r.sym}</span>` +
          `<span>${r.val >= 0 ? '+' : ''}${r.val.toFixed(1)}%</span></div>`
      )
      .join('');

    this.tooltipEl.innerHTML = `<div style="color:#94a3b8;margin-bottom:3px;font-weight:700;">${dates[idx]}</div>${htmlRows}`;
    const left = px > rect.width - 170 ? px - 165 : px + 12;
    this.tooltipEl.style.left = `${Math.max(8, left)}px`;
    this.tooltipEl.style.top = '14px';
    this.tooltipEl.classList.add('visible');
  }

  _hideTooltip() {
    if (this.tooltipEl) {
      this.tooltipEl.classList.remove('visible');
    }
  }
}
