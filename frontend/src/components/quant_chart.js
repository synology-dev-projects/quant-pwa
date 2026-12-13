/**
 * QuantChart - High Performance HTML5 Canvas Options Exposure Chart
 * Institutional double-sided stacked GEX & DEX charts with DTE filtering & semantic colors.
 *
 * Layout:
 * - Dual Panels: GEX (Left) & DEX (Right)
 * - Double-sided X-axis centered at 0:
 *   - CALLS on Left (Emerald/Cyan stacked bars extending LEFT from 0)
 *   - PUTS on Right (Rose/Amber stacked bars extending RIGHT from 0)
 * - Stacked by Expiration Date with DTE filter pills (All | 0DTE | Weekly | OPEX) & clickable legend
 * - Horizontal Key Level Lines across both panels:
 *   - Call Wall (Cyan dashed #00f5d4)
 *   - Spot Price (Blue dashed #3a86ff)
 *   - Put Wall (Magenta dashed #ff006e)
 * - Interactive crosshair and touch/mouse inspection tooltips
 */

const CALL_PALETTE = [
  '#10b981', // Emerald
  '#06b6d4', // Cyan
  '#14b8a6', // Teal
  '#22d3ee', // Sky Cyan
  '#34d399', // Mint
  '#0ea5e9', // Sky Blue
  '#2dd4bf', // Aqua
  '#38bdf8', // Light Blue
  '#6ee7b7', // Soft Emerald
  '#67e8f9'  // Soft Cyan
];

const PUT_PALETTE = [
  '#f43f5e', // Rose
  '#fb7185', // Soft Rose
  '#f97316', // Orange
  '#f59e0b', // Amber
  '#e11d48', // Crimson
  '#fb923c', // Light Orange
  '#ef4444', // Red
  '#fbbf24', // Gold
  '#be123c', // Deep Rose
  '#fdba74'  // Peach
];

export function getDteDays(expStr, refDate = new Date()) {
  if (!expStr || typeof expStr !== 'string') return null;
  const clean = expStr.trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(clean)) return null;
  const expMs = Date.parse(`${clean}T16:00:00Z`);
  if (isNaN(expMs)) return null;
  const todayStr = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York' }).format(refDate);
  const todayMs = Date.parse(`${todayStr}T16:00:00Z`);
  return Math.round((expMs - todayMs) / 86400000);
}

export function isMonthlyOpex(expStr) {
  if (!expStr || typeof expStr !== 'string') return false;
  const clean = expStr.trim().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(clean)) return false;
  const d = new Date(`${clean}T12:00:00Z`);
  if (isNaN(d.getTime())) return false;
  const day = d.getUTCDate();
  return d.getUTCDay() === 5 && day >= 15 && day <= 21;
}

export class QuantChart {
  constructor(container, data, options = {}) {
    this.container = container;
    this.data = data;
    this.options = options;
    this.mode = options.mode || 'both'; // 'both' | 'gex' | 'dex'
    this.dteFilter = options.dteFilter || 'all'; // 'all' | '0dte' | 'weekly' | 'opex'
    this.mutedExpirations = new Set();
    this.canvas = null;
    this.ctx = null;
    this.hoveredStrike = null;
    this.init();
  }

  setMode(mode) {
    if (!mode || this.mode === mode) return;
    this.mode = mode;
    this.updateHeaderTitle();
    requestAnimationFrame(() => this.draw());
  }

  updateHeaderTitle() {
    const titleEl = this.wrapper?.querySelector('.chart-main-title');
    if (!titleEl) return;
    const ticker = this.data?.ticker || 'QUANT';
    if (this.mode === 'gex') {
      titleEl.textContent = `${ticker} Gamma Exposure (GEX)`;
    } else if (this.mode === 'dex') {
      titleEl.textContent = `${ticker} Delta Exposure (DEX)`;
    } else {
      titleEl.textContent = `${ticker} GEX / DEX`;
    }
  }

  init() {
    if (!this.data || !this.data.strikes || this.data.strikes.length === 0) {
      this.renderFallback();
      return;
    }

    this.wrapper = document.createElement('div');
    this.wrapper.className = 'quant-chart-card';

    // 1. Compact Header & DTE Filter Bar (Cut 2: no duplicate Spot/Walls macro boxes)
    let cpRatio = Number(this.data.call_put_ratio || 0);

    // Cut 6: Derive Call/Put ratio strictly from Dollar Delta (DEX), never silently from GEX
    if (cpRatio <= 0 && Array.isArray(this.data.strikes) && this.data.strikes.length > 0) {
      let callDexSum = 0;
      let putDexSum = 0;
      for (const s of this.data.strikes) {
        callDexSum += Math.max(0, Number(s.call_dex || 0));
        putDexSum += Math.abs(Number(s.put_dex || 0));
      }
      if (putDexSum > 0 && callDexSum > 0) {
        cpRatio = callDexSum / putDexSum;
      }
    }

    const cpDisplay = cpRatio > 0 ? cpRatio.toFixed(2) : '—';
    const ticker = this.data.ticker || 'QUANT';

    let initialTitle = `${ticker} GEX / DEX`;
    if (this.mode === 'gex') initialTitle = `${ticker} Gamma Exposure (GEX)`;
    else if (this.mode === 'dex') initialTitle = `${ticker} Delta Exposure (DEX)`;

    const header = document.createElement('div');
    header.className = 'chart-card-header';
    header.innerHTML = `
      <div class="chart-compact-header">
        <div class="chart-title-cluster">
          <div class="chart-main-title">${initialTitle}</div>
          <span class="chart-cp-pill" title="Dollar Delta Call/Put Ratio (DEX)">C/P DEX: <strong>${cpDisplay}</strong></span>
        </div>
        <div class="chart-header-actions">
          <div class="chart-dte-filter" role="group" aria-label="Filter Expirations">
            <button type="button" class="dte-btn ${this.dteFilter === 'all' ? 'active' : ''}" data-dte="all">All</button>
            <button type="button" class="dte-btn ${this.dteFilter === '0dte' ? 'active' : ''}" data-dte="0dte">0DTE</button>
            <button type="button" class="dte-btn ${this.dteFilter === 'weekly' ? 'active' : ''}" data-dte="weekly">Weekly</button>
            <button type="button" class="dte-btn ${this.dteFilter === 'opex' ? 'active' : ''}" data-dte="opex">OPEX</button>
          </div>
          <button class="expand-btn" title="Expand Fullscreen">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <polyline points="15 3 21 3 21 9"></polyline>
              <polyline points="9 21 3 21 3 15"></polyline>
              <line x1="21" y1="3" x2="14" y2="10"></line>
              <line x1="3" y1="21" x2="10" y2="14"></line>
            </svg>
          </button>
        </div>
      </div>
    `;

    this.wrapper.appendChild(header);

    // 2. Canvas Container
    this.canvasContainer = document.createElement('div');
    this.canvasContainer.className = 'chart-canvas-container';

    this.canvas = document.createElement('canvas');
    this.canvas.className = 'quant-canvas';
    this.canvasContainer.appendChild(this.canvas);

    // Floating Tooltip
    this.tooltip = document.createElement('div');
    this.tooltip.className = 'chart-tooltip';
    this.tooltip.style.display = 'none';
    this.canvasContainer.appendChild(this.tooltip);

    this.wrapper.appendChild(this.canvasContainer);

    // 3. Interactive Clickable Expirations Legend
    const expirations = this.getAllExpirations();
    if (expirations.length > 0) {
      const legend = document.createElement('div');
      legend.className = 'chart-legend';
      legend.innerHTML = `<span class="legend-title">Expiries (tap to toggle):</span>`;
      expirations.slice(0, 10).forEach((exp, idx) => {
        const callColor = CALL_PALETTE[idx % CALL_PALETTE.length];
        const putColor = PUT_PALETTE[idx % PUT_PALETTE.length];
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'legend-item legend-toggle-btn';
        item.dataset.exp = exp;
        item.title = `Toggle ${exp}`;
        item.innerHTML = `<span class="legend-dot-split"><i style="background:${callColor}"></i><i style="background:${putColor}"></i></span><span>${exp}</span>`;
        legend.appendChild(item);
      });
      this.wrapper.appendChild(legend);
    }

    this.container.appendChild(this.wrapper);
    this.ctx = this.canvas.getContext('2d');

    this.bindEvents();

    // Instant initial draw on next animation frame after DOM layout
    requestAnimationFrame(() => this.draw());

    // Continuous auto-redraw whenever container geometry changes
    if (typeof ResizeObserver !== 'undefined') {
      this.resizeObserver = new ResizeObserver((entries) => {
        for (const entry of entries) {
          if (entry.contentRect.width > 0) {
            this.draw();
          }
        }
      });
      this.resizeObserver.observe(this.canvasContainer);
    } else {
      this._onWindowResize = () => this.draw();
      window.addEventListener('resize', this._onWindowResize);
    }
  }

  getAllExpirations() {
    if (Array.isArray(this.data?.expirations) && this.data.expirations.length > 0) {
      return this.data.expirations;
    }
    const first = this.data?.strikes?.[0];
    if (first?.exp_gex) return Object.keys(first.exp_gex);
    if (first?.exp_dex) return Object.keys(first.exp_dex);
    return [];
  }

  getActiveExpirations() {
    const allExps = this.getAllExpirations();
    return allExps.filter((exp) => {
      if (this.mutedExpirations.has(exp)) return false;
      if (this.dteFilter === 'all') return true;
      const dte = getDteDays(exp);
      if (this.dteFilter === '0dte') return dte !== null && dte <= 0;
      if (this.dteFilter === 'weekly') return dte !== null && dte >= 0 && dte <= 7;
      if (this.dteFilter === 'opex') return isMonthlyOpex(exp);
      return true;
    });
  }

  setDteFilter(filter) {
    if (!filter || this.dteFilter === filter) return;
    this.dteFilter = filter;
    const btns = this.wrapper?.querySelectorAll('.dte-btn') || [];
    btns.forEach((b) => b.classList.toggle('active', b.dataset.dte === filter));
    this.syncLegendVisuals();
    requestAnimationFrame(() => this.draw());
  }

  toggleExpiration(exp) {
    if (!exp) return;
    if (this.mutedExpirations.has(exp)) {
      this.mutedExpirations.delete(exp);
    } else {
      this.mutedExpirations.add(exp);
    }
    this.syncLegendVisuals();
    requestAnimationFrame(() => this.draw());
  }

  syncLegendVisuals() {
    const items = this.wrapper?.querySelectorAll('.legend-toggle-btn[data-exp]') || [];
    const activeSet = new Set(this.getActiveExpirations());
    items.forEach((el) => {
      const exp = el.dataset.exp;
      el.classList.toggle('muted', !activeSet.has(exp));
    });
  }

  destroy() {
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    if (this._onWindowResize) {
      window.removeEventListener('resize', this._onWindowResize);
      this._onWindowResize = null;
    }
    if (this.canvas) {
      if (this._onMove) {
        this.canvas.removeEventListener?.('mousemove', this._onMove);
        this.canvas.removeEventListener?.('touchstart', this._onMove);
      }
      if (this._onLeave) {
        this.canvas.removeEventListener?.('mouseleave', this._onLeave);
        this.canvas.removeEventListener?.('touchend', this._onLeave);
      }
    }
    const expandBtn = this.wrapper?.querySelector('.expand-btn');
    if (expandBtn && this._onExpandClick) {
      expandBtn.removeEventListener?.('click', this._onExpandClick);
    }
    if (this.ctx && this.canvas) {
      try {
        this.ctx.clearRect(0, 0, this.canvas.width || 0, this.canvas.height || 0);
      } catch (e) {}
    }
    this.canvas = null;
    this.ctx = null;
  }

  renderFallback() {
    const ticker = this.data?.ticker || 'QUANT';
    this.container.innerHTML = `
      <div class="quant-chart-card empty">
        <div class="chart-ticker-badge">${ticker} EXPOSURE</div>
        <p>No Active Options Chain for ${ticker}</p>
      </div>
    `;
  }

  bindEvents() {
    this._onExpandClick = () => this.toggleFullscreen();
    const expandBtn = this.wrapper?.querySelector('.expand-btn');
    if (expandBtn) {
      expandBtn.addEventListener('click', this._onExpandClick);
    }

    this.wrapper?.querySelectorAll('.dte-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.setDteFilter(btn.dataset.dte);
      });
    });

    this.wrapper?.querySelectorAll('.legend-toggle-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.toggleExpiration(btn.dataset.exp);
      });
    });

    this._onMove = (e) => {
      if (!this.canvas) return;
      const rect = this.canvas.getBoundingClientRect();
      const clientX = e.touches ? e.touches[0].clientX : e.clientX;
      const clientY = e.touches ? e.touches[0].clientY : e.clientY;
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      this.handleHover(x, y);
    };

    this._onLeave = () => {
      this.hoveredStrike = null;
      if (this.tooltip) this.tooltip.style.display = 'none';
      this.draw();
    };

    if (this.canvas) {
      this.canvas.addEventListener('mousemove', this._onMove);
      this.canvas.addEventListener('mouseleave', this._onLeave);
      this.canvas.addEventListener('touchstart', this._onMove, { passive: true });
      this.canvas.addEventListener('touchend', this._onLeave);
    }
  }

  toggleFullscreen() {
    if (window.quantLightbox) {
      const modalContent = document.createElement('div');
      modalContent.className = 'modal-chart-wrapper';
      new QuantChart(modalContent, this.data, { mode: this.mode, dteFilter: this.dteFilter });
      window.quantLightbox.openCustom(modalContent);
    }
  }

  handleHover(x, y) {
    if (!this.strikesList || this.strikesList.length === 0) return;

    const dpr = window.devicePixelRatio || 1;
    const canvasH = this.canvas.height / dpr;
    const displayW = this.canvasContainer ? (this.canvasContainer.clientWidth || 380) : 380;
    const isMobile = displayW <= 480;
    const paddingTop = isMobile ? 24 : 45;
    const paddingBottom = isMobile ? 32 : 40;
    const chartH = canvasH - paddingTop - paddingBottom;

    const ratio = (y - paddingTop) / chartH;
    const clampedRatio = Math.max(0, Math.min(1, ratio));

    const strikeIdx = Math.round(clampedRatio * (this.strikesList.length - 1));
    const strikeData = this.strikesList[this.strikesList.length - 1 - strikeIdx];

    if (!strikeData) return;

    this.hoveredStrike = strikeData.strike;
    this.draw();

    // Render Detailed Tooltip
    const spot = this.data.spot_price || 0;
    const diffPct = spot > 0 ? (((strikeData.strike - spot) / spot) * 100).toFixed(1) : 0;
    const sign = diffPct > 0 ? '+' : '';
    const mode = this.mode || 'both';

    let expRowsHtml = '';
    const allExpirations = this.getAllExpirations();
    const activeSet = new Set(this.getActiveExpirations());
    const expMap = mode === 'dex' ? strikeData.exp_dex : strikeData.exp_gex;

    if (expMap && Object.keys(expMap).length > 0) {
      expRowsHtml = `<div class="tt-exp-breakdown">`;
      allExpirations.forEach((exp, idx) => {
        if (!activeSet.has(exp)) return;
        const info = expMap[exp];
        if (info && (info.call > 0 || info.put > 0)) {
          const cColor = CALL_PALETTE[idx % CALL_PALETTE.length];
          expRowsHtml += `
            <div class="tt-exp-row">
              <span style="color:${cColor}"><span class="legend-dot" style="display:inline-block;width:6px;height:6px;background:${cColor};border-radius:2px;margin-right:4px;vertical-align:middle;"></span>${exp}:</span>
              <span>C: $${this.formatCurrency(info.call)} / P: $${this.formatCurrency(info.put)}</span>
            </div>
          `;
        }
      });
      expRowsHtml += `</div>`;
    }

    let rowsHtml = '';
    if (mode === 'both' || mode === 'gex') {
      rowsHtml += `
        <div class="tt-row">
          <span style="color:#10b981">Call GEX:</span>
          <strong>$${this.formatCurrency(strikeData.call_gex)}</strong>
        </div>
        <div class="tt-row">
          <span style="color:#f43f5e">Put GEX:</span>
          <strong>$${this.formatCurrency(strikeData.put_gex)}</strong>
        </div>
      `;
    }
    if (mode === 'both' || mode === 'dex') {
      rowsHtml += `
        <div class="tt-row">
          <span style="color:#22d3ee">Call DEX:</span>
          <strong>$${this.formatCurrency(strikeData.call_dex)}</strong>
        </div>
        <div class="tt-row">
          <span style="color:#fb923c">Put DEX:</span>
          <strong>$${this.formatCurrency(strikeData.put_dex)}</strong>
        </div>
      `;
    }

    this.tooltip.innerHTML = `
      <div class="tt-header">
        <strong>Strike: $${strikeData.strike.toFixed(2)}</strong>
        <span class="tt-dist">(${sign}${diffPct}%)</span>
      </div>
      ${rowsHtml}
      ${expRowsHtml}
    `;

    this.tooltip.style.display = 'block';
    this.tooltip.style.left = `${Math.min(window.innerWidth - 220, Math.max(10, x - 100))}px`;
    this.tooltip.style.top = `${Math.max(10, y - 80)}px`;
  }

  formatCurrency(val) {
    const abs = Math.abs(val || 0);
    const sign = val < 0 ? '-' : '';
    if (abs >= 1e9) return `${sign}${(abs / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${sign}${(abs / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${sign}${(abs / 1e3).toFixed(0)}K`;
    return `${sign}${abs.toFixed(0)}`;
  }

  _drawStackedBars(ctx, s, y, barHeight, center, halfW, maxScaled, allExps, activeSet, expField, callFallbackField, putFallbackField, callFallbackColor, putFallbackColor) {
    const expObj = s[expField];
    const isFiltered = activeSet.size < allExps.length;

    // 1. CALLS (Left of Center — Emerald/Cyan spectrum)
    let callDrawn = false;
    if (expObj && Object.keys(expObj).length > 0 && allExps.length > 0) {
      let curLeft = center;
      allExps.forEach((exp, expIdx) => {
        if (!activeSet.has(exp)) return;
        const segVal = Math.abs(expObj[exp]?.call || 0);
        if (segVal > 0) {
          const segW = (segVal / maxScaled) * halfW;
          ctx.fillStyle = CALL_PALETTE[expIdx % CALL_PALETTE.length];
          ctx.fillRect(curLeft - segW, y, segW, barHeight);
          curLeft -= segW;
          callDrawn = true;
        }
      });
    }
    if (!callDrawn && !isFiltered && Math.abs(s[callFallbackField] || 0) > 0) {
      const w = (Math.abs(s[callFallbackField]) / maxScaled) * halfW;
      ctx.fillStyle = callFallbackColor;
      ctx.fillRect(center - w, y, w, barHeight);
    }

    // 2. PUTS (Right of Center — Rose/Amber spectrum)
    let putDrawn = false;
    if (expObj && Object.keys(expObj).length > 0 && allExps.length > 0) {
      let curRight = center;
      allExps.forEach((exp, expIdx) => {
        if (!activeSet.has(exp)) return;
        const segVal = Math.abs(expObj[exp]?.put || 0);
        if (segVal > 0) {
          const segW = (segVal / maxScaled) * halfW;
          ctx.fillStyle = PUT_PALETTE[expIdx % PUT_PALETTE.length];
          ctx.fillRect(curRight, y, segW, barHeight);
          curRight += segW;
          putDrawn = true;
        }
      });
    }
    if (!putDrawn && !isFiltered && Math.abs(s[putFallbackField] || 0) > 0) {
      const w = (Math.abs(s[putFallbackField]) / maxScaled) * halfW;
      ctx.fillStyle = putFallbackColor;
      ctx.fillRect(center, y, w, barHeight);
    }
  }

  _drawGexBars(ctx, s, y, barHeight, center, halfW, maxScaled, allExps, activeSet = new Set(allExps)) {
    this._drawStackedBars(ctx, s, y, barHeight, center, halfW, maxScaled, allExps, activeSet, 'exp_gex', 'call_gex', 'put_gex', '#10b981', '#f43f5e');
  }

  _drawDexBars(ctx, s, y, barHeight, center, halfW, maxScaled, allExps, activeSet = new Set(allExps)) {
    this._drawStackedBars(ctx, s, y, barHeight, center, halfW, maxScaled, allExps, activeSet, 'exp_dex', 'call_dex', 'put_dex', '#22d3ee', '#fb923c');
  }

  getYForStrike(strikeVal, paddingTop, chartH) {
    if (!this.strikesList || this.strikesList.length === 0 || typeof strikeVal !== 'number' || isNaN(strikeVal)) {
      return null;
    }
    const n = this.strikesList.length;
    const minStrike = this.strikesList[0].strike;
    const maxStrike = this.strikesList[n - 1].strike;

    if (strikeVal < minStrike || strikeVal > maxStrike) return null;

    const rowStep = chartH / n;

    // Piecewise strike search to handle non-uniform strike spacing accurately
    let k = 0;
    while (k < n - 1 && this.strikesList[k + 1].strike <= strikeVal) {
      k++;
    }

    let fractionalIdx = k;
    if (k < n - 1) {
      const s0 = this.strikesList[k].strike;
      const s1 = this.strikesList[k + 1].strike;
      const span = s1 - s0;
      if (span > 0) {
        fractionalIdx = k + (strikeVal - s0) / span;
      }
    }

    return paddingTop + (n - 1 - fractionalIdx) * rowStep + rowStep / 2;
  }

  _drawRefLines(ctx, lefts, rights, paddingTop, chartH) {
    const n = this.strikesList ? this.strikesList.length : 0;
    if (n === 0) return;

    const drawRefLine = (strikeVal, color, label) => {
      const y = this.getYForStrike(strikeVal, paddingTop, chartH);
      if (y === null) return;

      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 4]);

      ctx.beginPath();
      for (let i = 0; i < lefts.length; i++) {
        ctx.moveTo(lefts[i], y);
        ctx.lineTo(rights[i], y);
      }
      ctx.stroke();

      // Label Tag on First Panel
      ctx.fillStyle = color;
      ctx.font = 'bold 9px sans-serif';
      ctx.textAlign = 'left';
      ctx.fillText(`${label} $${strikeVal.toFixed(2)}`, lefts[0] + 4, y - 3);
      ctx.restore();
    };

    if (this.data.call_wall) drawRefLine(this.data.call_wall, '#00f5d4', 'CALL WALL');
    if (this.data.spot_price) drawRefLine(this.data.spot_price, '#3a86ff', 'SPOT');
    if (this.data.put_wall) drawRefLine(this.data.put_wall, '#ff006e', 'PUT WALL');
  }

  draw() {
    if (!this.canvas || !this.ctx || !this.data || !this.data.strikes) return;

    const dpr = window.devicePixelRatio || 1;
    const displayW = this.canvasContainer.clientWidth || 380;
    const isMobile = displayW <= 480;
    const minH = isMobile ? 320 : 420;
    const maxH = isMobile ? 360 : 560;
    const strikeMultiplier = isMobile ? 13.5 : 18;
    const displayH = Math.max(minH, Math.min(maxH, this.data.strikes.length * strikeMultiplier));

    this.canvas.width = displayW * dpr;
    this.canvas.height = displayH * dpr;
    this.canvas.style.width = `${displayW}px`;
    this.canvas.style.height = `${displayH}px`;

    const ctx = this.ctx;
    ctx.resetTransform();
    ctx.scale(dpr, dpr);

    // Deep Dark Navy Background
    ctx.fillStyle = '#0a0e17';
    ctx.fillRect(0, 0, displayW, displayH);

    const paddingTop = isMobile ? 24 : 45;
    const paddingBottom = isMobile ? 32 : 40;
    const chartH = displayH - paddingTop - paddingBottom;
    const mode = this.mode || 'both';

    // Strikes Sorting (Top = Highest Strike, Bottom = Lowest Strike)
    this.strikesList = [...this.data.strikes].sort((a, b) => a.strike - b.strike);
    const n = this.strikesList.length;
    if (n === 0) return;

    const expirations = this.getAllExpirations();
    const activeExpirations = this.getActiveExpirations();
    const activeSet = new Set(activeExpirations);
    const isFiltered = activeSet.size < expirations.length;

    // Calculate maximum magnitude for scaling based on active filtered expirations
    let maxGex = 1;
    let maxDex = 1;
    this.strikesList.forEach(s => {
      if (isFiltered && s.exp_gex) {
        let cg = 0, pg = 0;
        activeExpirations.forEach((exp) => {
          cg += Math.abs(s.exp_gex[exp]?.call || 0);
          pg += Math.abs(s.exp_gex[exp]?.put || 0);
        });
        maxGex = Math.max(maxGex, cg, pg);
      } else {
        maxGex = Math.max(maxGex, Math.abs(s.call_gex || 0), Math.abs(s.put_gex || 0));
      }

      if (isFiltered && s.exp_dex) {
        let cd = 0, pd = 0;
        activeExpirations.forEach((exp) => {
          cd += Math.abs(s.exp_dex[exp]?.call || 0);
          pd += Math.abs(s.exp_dex[exp]?.put || 0);
        });
        maxDex = Math.max(maxDex, cd, pd);
      } else {
        maxDex = Math.max(maxDex, Math.abs(s.call_dex || 0), Math.abs(s.put_dex || 0));
      }
    });

    const maxGexScaled = maxGex * 1.15;
    const maxDexScaled = maxDex * 1.15;
    const rowStep = chartH / n;
    const barHeight = Math.max(3, rowStep * 0.65);

    if (mode === 'both') {
      // Dual-Panel Layout
      const paddingLeft = 44;
      const paddingRight = 14;
      const gap = 38;
      const usableW = displayW - paddingLeft - paddingRight - gap;
      const panelW = usableW / 2;

      const p1_left = paddingLeft;
      const p1_right = p1_left + panelW;
      const p1_center = p1_left + panelW / 2;

      const p2_left = p1_right + gap;
      const p2_right = p2_left + panelW;
      const p2_center = p2_left + panelW / 2;

      // Panel Backgrounds
      ctx.fillStyle = '#0f1422';
      ctx.fillRect(p1_left, paddingTop, panelW, chartH);
      ctx.fillRect(p2_left, paddingTop, panelW, chartH);

      // Panel Borders
      ctx.strokeStyle = '#1e293b';
      ctx.lineWidth = 1;
      ctx.strokeRect(p1_left, paddingTop, panelW, chartH);
      ctx.strokeRect(p2_left, paddingTop, panelW, chartH);

      // Subtitles
      const subY = isMobile ? displayH - 8 : displayH - 12;
      ctx.font = isMobile ? 'bold 9.5px system-ui, sans-serif' : 'bold 11px system-ui, -apple-system, sans-serif';
      ctx.fillStyle = '#e2e8f0';
      ctx.textAlign = 'center';
      ctx.fillText('Gamma Exposure (GEX)', p1_center, subY);
      ctx.fillText('Delta Exposure (DEX)', p2_center, subY);

      // CALLS / PUTS headers
      const headerY = isMobile ? paddingTop - 7 : paddingTop - 12;
      ctx.font = isMobile ? 'bold 8.5px sans-serif' : 'bold 10px sans-serif';
      ctx.fillStyle = '#10b981';
      ctx.fillText('CALLS', p1_left + panelW * 0.25, headerY);
      ctx.fillStyle = '#f43f5e';
      ctx.fillText('PUTS', p1_left + panelW * 0.75, headerY);
      ctx.fillStyle = '#22d3ee';
      ctx.fillText('CALLS', p2_left + panelW * 0.25, headerY);
      ctx.fillStyle = '#fb923c';
      ctx.fillText('PUTS', p2_left + panelW * 0.75, headerY);

      // Draw Bars
      this.strikesList.forEach((s, idx) => {
        const y = paddingTop + (n - 1 - idx) * rowStep + (rowStep - barHeight) / 2;
        const centerY = y + barHeight / 2;

        ctx.save();
        ctx.strokeStyle = '#172033';
        ctx.lineWidth = 0.5;
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(p1_left, centerY);
        ctx.lineTo(p1_right, centerY);
        ctx.moveTo(p2_left, centerY);
        ctx.lineTo(p2_right, centerY);
        ctx.stroke();
        ctx.restore();

        if (this.hoveredStrike === s.strike) {
          ctx.fillStyle = 'rgba(58, 134, 255, 0.18)';
          ctx.fillRect(0, y - 2, displayW, barHeight + 4);
        }

        // Panel 1: GEX
        this._drawGexBars(ctx, s, y, barHeight, p1_center, panelW / 2, maxGexScaled, expirations, activeSet);
        // Panel 2: DEX
        this._drawDexBars(ctx, s, y, barHeight, p2_center, panelW / 2, maxDexScaled, expirations, activeSet);

        // Strike labels
        const isTick = idx % Math.max(1, Math.floor(n / 16)) === 0 || this.hoveredStrike === s.strike;
        if (isTick) {
          ctx.fillStyle = this.hoveredStrike === s.strike ? '#ffffff' : '#94a3b8';
          ctx.font = this.hoveredStrike === s.strike
            ? (isMobile ? 'bold 9px monospace' : 'bold 10px monospace')
            : (isMobile ? '8px monospace' : '9px monospace');
          ctx.textAlign = 'right';
          ctx.fillText(`$${s.strike.toFixed(0)}`, paddingLeft - 5, y + barHeight - 1);
          ctx.textAlign = 'center';
          ctx.fillText(`$${s.strike.toFixed(0)}`, p1_right + gap / 2, y + barHeight - 1);
        }
      });

      // Zero Axis Center Lines
      ctx.strokeStyle = '#64748b';
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(p1_center, paddingTop);
      ctx.lineTo(p1_center, paddingTop + chartH);
      ctx.moveTo(p2_center, paddingTop);
      ctx.lineTo(p2_center, paddingTop + chartH);
      ctx.stroke();

      // X-Axis Symmetric Ticks
      const tickY = isMobile ? displayH - 20 : displayH - 26;
      ctx.font = isMobile ? '8px monospace' : '9px monospace';
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'center';
      ctx.fillText(`${this.formatCurrency(maxGex)}`, p1_left + 15, tickY);
      ctx.fillText(`${this.formatCurrency(maxGex / 2)}`, p1_left + panelW * 0.25, tickY);
      ctx.fillText('0', p1_center, tickY);
      ctx.fillText(`${this.formatCurrency(maxGex / 2)}`, p1_left + panelW * 0.75, tickY);
      ctx.fillText(`${this.formatCurrency(maxGex)}`, p1_right - 15, tickY);

      ctx.fillText(`${this.formatCurrency(maxDex)}`, p2_left + 15, tickY);
      ctx.fillText(`${this.formatCurrency(maxDex / 2)}`, p2_left + panelW * 0.25, tickY);
      ctx.fillText('0', p2_center, tickY);
      ctx.fillText(`${this.formatCurrency(maxDex / 2)}`, p2_left + panelW * 0.75, tickY);
      ctx.fillText(`${this.formatCurrency(maxDex)}`, p2_right - 15, tickY);

      // Ref Lines across both panels
      this._drawRefLines(ctx, [p1_left, p2_left], [p1_right, p2_right], paddingTop, chartH);
    } else {
      // Single Full-Width Panel Layout (GEX or DEX)
      const paddingLeft = 48;
      const paddingRight = 20;
      const panelW = displayW - paddingLeft - paddingRight;
      const p_left = paddingLeft;
      const p_right = p_left + panelW;
      const p_center = p_left + panelW / 2;
      const isGex = mode === 'gex';
      const maxScaled = isGex ? maxGexScaled : maxDexScaled;
      const maxVal = isGex ? maxGex : maxDex;

      // Panel Background & Border
      ctx.fillStyle = '#0f1422';
      ctx.fillRect(p_left, paddingTop, panelW, chartH);
      ctx.strokeStyle = '#1e293b';
      ctx.lineWidth = 1;
      ctx.strokeRect(p_left, paddingTop, panelW, chartH);

      // Subtitle
      const subY = isMobile ? displayH - 8 : displayH - 12;
      ctx.font = isMobile ? 'bold 10px system-ui, sans-serif' : 'bold 12px system-ui, -apple-system, sans-serif';
      ctx.fillStyle = '#e2e8f0';
      ctx.textAlign = 'center';
      ctx.fillText(isGex ? 'Gamma Exposure (GEX) — Full Curve' : 'Delta Exposure (DEX) — Full Curve', p_center, subY);

      // CALLS / PUTS headers
      const headerY = isMobile ? paddingTop - 7 : paddingTop - 12;
      ctx.font = isMobile ? 'bold 9px sans-serif' : 'bold 11px sans-serif';
      ctx.fillStyle = isGex ? '#10b981' : '#22d3ee';
      ctx.fillText('CALLS (Left of 0)', p_left + panelW * 0.25, headerY);
      ctx.fillStyle = isGex ? '#f43f5e' : '#fb923c';
      ctx.fillText('PUTS (Right of 0)', p_left + panelW * 0.75, headerY);

      // Draw Bars
      this.strikesList.forEach((s, idx) => {
        const y = paddingTop + (n - 1 - idx) * rowStep + (rowStep - barHeight) / 2;
        const centerY = y + barHeight / 2;

        ctx.save();
        ctx.strokeStyle = '#172033';
        ctx.lineWidth = 0.5;
        ctx.setLineDash([2, 4]);
        ctx.beginPath();
        ctx.moveTo(p_left, centerY);
        ctx.lineTo(p_right, centerY);
        ctx.stroke();
        ctx.restore();

        if (this.hoveredStrike === s.strike) {
          ctx.fillStyle = 'rgba(58, 134, 255, 0.18)';
          ctx.fillRect(0, y - 2, displayW, barHeight + 4);
        }

        if (isGex) {
          this._drawGexBars(ctx, s, y, barHeight, p_center, panelW / 2, maxScaled, expirations, activeSet);
        } else {
          this._drawDexBars(ctx, s, y, barHeight, p_center, panelW / 2, maxScaled, expirations, activeSet);
        }

        // Strike labels on left axis
        const isTick = idx % Math.max(1, Math.floor(n / 16)) === 0 || this.hoveredStrike === s.strike;
        if (isTick) {
          ctx.fillStyle = this.hoveredStrike === s.strike ? '#ffffff' : '#94a3b8';
          ctx.font = this.hoveredStrike === s.strike
            ? (isMobile ? 'bold 9px monospace' : 'bold 10px monospace')
            : (isMobile ? '8px monospace' : '9px monospace');
          ctx.textAlign = 'right';
          ctx.fillText(`$${s.strike.toFixed(0)}`, paddingLeft - 6, y + barHeight - 1);
        }
      });

      // Zero Axis Center Line
      ctx.strokeStyle = '#64748b';
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(p_center, paddingTop);
      ctx.lineTo(p_center, paddingTop + chartH);
      ctx.stroke();

      // X-Axis Symmetric Ticks
      const tickY = isMobile ? displayH - 20 : displayH - 26;
      ctx.font = isMobile ? '8.5px monospace' : '10px monospace';
      ctx.fillStyle = '#64748b';
      ctx.textAlign = 'center';
      ctx.fillText(`${this.formatCurrency(maxVal)}`, p_left + 24, tickY);
      ctx.fillText(`${this.formatCurrency(maxVal / 2)}`, p_left + panelW * 0.25, tickY);
      ctx.fillText('0', p_center, tickY);
      ctx.fillText(`${this.formatCurrency(maxVal / 2)}`, p_left + panelW * 0.75, tickY);
      ctx.fillText(`${this.formatCurrency(maxVal)}`, p_right - 24, tickY);

      // Ref Lines across single panel
      this._drawRefLines(ctx, [p_left], [p_right], paddingTop, chartH);
    }
  }
}
