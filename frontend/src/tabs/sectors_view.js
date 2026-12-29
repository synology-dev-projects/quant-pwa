import { fetchWithAuth } from '../state.js?v=30';
import { SectorRrgChart } from '../components/sector_rrg_chart.js?v=1';
import { SectorPerfChart } from '../components/sector_perf_chart.js?v=1';

export function formatPct(val, decimals = 1, showArrow = false) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) {
    return { text: '—', cls: 'sector-val-flat' };
  }
  const num = Number(val);
  const absText = `${num >= 0 ? '+' : ''}${num.toFixed(decimals)}%`;
  if (num > 0) {
    return { text: showArrow ? `▲ ${absText}` : absText, cls: 'sector-val-bull' };
  }
  if (num < 0) {
    return { text: showArrow ? `▼ ${num.toFixed(decimals)}%` : absText, cls: 'sector-val-bear' };
  }
  return { text: showArrow ? `• ${absText}` : absText, cls: 'sector-val-flat' };
}

export function sortMomentumRows(rows, key, dir = 'desc') {
  if (!Array.isArray(rows)) return [];
  const mult = dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = a?.[key];
    const vb = b?.[key];
    if (key === 'name' || key === 'symbol') {
      return String(va || '').localeCompare(String(vb || '')) * mult;
    }
    const na = Number.isFinite(Number(va)) ? Number(va) : -Infinity;
    const nb = Number.isFinite(Number(vb)) ? Number(vb) : -Infinity;
    return (na - nb) * mult;
  });
}

export class SectorsView {
  constructor() {
    this.container = null;
    this.currentData = null;
    this.rrgWindow = '1w';
    this.perfWindow = '3m';
    this.rrgVisible = new Set();
    this.perfVisible = new Set();
    this.sortKey = 'ret_1w';
    this.sortDir = 'desc';
    this.rrgChart = null;
    this.perfChart = null;
    this._resizeBound = null;
  }

  render(container) {
    this.container = container;
    container.innerHTML = `
      <div class="sectors-tab-container" id="sectorsTabRoot">
        <!-- Top 2-Sentence AI Summary Banner (FEAT-007) -->
        <section class="sector-ai-banner" aria-label="AI Sector Rotation Summary">
          <div class="sector-ai-banner-head">
            <div class="sector-ai-badges">
              <span class="sector-ai-pill">AI BRIEF</span>
              <span class="sector-ai-meta" id="sectorAiMeta">Loading latest sector rotation...</span>
            </div>
            <div class="sector-ai-actions">
              <button type="button" id="sectorRefreshBtn" class="sector-btn" title="Refresh sector data">↻ REFRESH</button>
              <button type="button" id="sectorSyncBtn" class="sector-btn" title="Fetch latest EOD bars into Postgres">SYNC EOD</button>
            </div>
          </div>
          <p class="sector-ai-text" id="sectorAiText">Analyzing SPY-relative sector leadership, RRG rotation trails, and volume shifts...</p>
        </section>

        <!-- Bloomberg 4-Tile KPI Strip -->
        <section class="sector-kpi-ribbon" id="sectorKpiRibbon" aria-label="Sector Rotation Snapshot">
          <div class="sector-kpi-tile">
            <span class="sector-kpi-label">QUADRANT BREADTH</span>
            <span class="sector-kpi-val" id="kpiBreadth">--</span>
            <span class="sector-kpi-sub" id="kpiBreadthSub">L / I / W / LG vs SPY</span>
          </div>
          <div class="sector-kpi-tile">
            <span class="sector-kpi-label">RS-RATIO LEADER</span>
            <span class="sector-kpi-val" id="kpiRsLeader">--</span>
            <span class="sector-kpi-sub" id="kpiRsLeaderSub">Relative strength</span>
          </div>
          <div class="sector-kpi-tile">
            <span class="sector-kpi-label">1W TOP MOVER</span>
            <span class="sector-kpi-val" id="kpiTop1w">--</span>
            <span class="sector-kpi-sub" id="kpiTop1wSub">5-session return</span>
          </div>
          <div class="sector-kpi-tile">
            <span class="sector-kpi-label">1W LAGGARD</span>
            <span class="sector-kpi-val" id="kpiBot1w">--</span>
            <span class="sector-kpi-sub" id="kpiBot1wSub">5-session return</span>
          </div>
        </section>

        <!-- Panel 1: Sector Relative Rotation Graph (RRG) -->
        <section class="sector-card">
          <div class="sector-card-header">
            <h2 class="sector-card-title">Sector Relative Rotation Graph (RRG)</h2>
            <div class="sector-card-controls">
              <select id="sectorRrgWindow" class="sector-select" aria-label="RRG lookback window">
                <option value="1w" selected>1 Week</option>
                <option value="2w">2 Weeks</option>
                <option value="1m">1 Month</option>
              </select>
              <span class="sector-benchmark-label">vs SPY Benchmark</span>
            </div>
          </div>
          <div class="sector-toggle-bar">
            <div class="sector-toggle-head">
              <span class="sector-toggle-caption">TOGGLE SECTORS:</span>
              <label class="sector-all-toggle"><input type="checkbox" id="rrgToggleAll" checked /> All</label>
            </div>
            <div class="sector-toggle-grid" id="rrgToggleGrid"></div>
          </div>
          <div class="sector-canvas-wrap">
            <canvas id="sectorRrgCanvas"></canvas>
            <div id="sectorRrgTooltip" class="sector-tooltip"></div>
          </div>
          <div class="sector-chart-footnote" id="sectorRrgFootnote">→ Trails show 1-week rotation path (daily plots) • Dashed lines = older movement • Solid lines = recent movement</div>
        </section>

        <!-- Panel 2: Sector Performance -->
        <section class="sector-card">
          <div class="sector-card-header">
            <h2 class="sector-card-title">Sector Performance</h2>
            <div class="sector-card-controls">
              <select id="sectorPerfWindow" class="sector-select" aria-label="Performance timeframe">
                <option value="1m">1 Month</option>
                <option value="3m" selected>3 Months</option>
                <option value="6m">6 Months</option>
                <option value="ytd">YTD</option>
                <option value="1y">1 Year</option>
              </select>
            </div>
          </div>
          <div class="sector-toggle-bar">
            <div class="sector-toggle-head">
              <span class="sector-toggle-caption">TOGGLE SECTORS:</span>
              <label class="sector-all-toggle"><input type="checkbox" id="perfToggleAll" checked /> All</label>
            </div>
            <div class="sector-toggle-grid" id="perfToggleGrid"></div>
          </div>
          <div class="sector-canvas-wrap">
            <canvas id="sectorPerfCanvas"></canvas>
            <div id="sectorPerfTooltip" class="sector-tooltip"></div>
          </div>
          <div class="sector-chart-footnote">↗ Cumulative % return from period start date</div>
        </section>

        <!-- Panel 3: Sector Momentum Table -->
        <section class="sector-card">
          <div class="sector-card-header">
            <h2 class="sector-card-title">Sector Momentum</h2>
            <span class="sector-benchmark-label" id="sectorTableMeta">Sorted by 1W return</span>
          </div>
          <div class="quant-table-wrapper">
            <table class="sector-momentum-table" id="sectorMomentumTable">
              <thead>
                <tr>
                  <th data-sort="name">SECTOR</th>
                  <th data-sort="symbol">SYM</th>
                  <th data-sort="quadrant">QUAD</th>
                  <th data-sort="price">PRICE</th>
                  <th data-sort="ret_1d">1D</th>
                  <th data-sort="ret_3d">3D</th>
                  <th data-sort="ret_1w" class="sort-active">1W</th>
                  <th data-sort="vol_1d_pct">VOL 1D</th>
                  <th data-sort="vol_3d_pct">VOL 3D</th>
                  <th data-sort="vol_1w_pct">VOL 1W</th>
                </tr>
              </thead>
              <tbody id="sectorMomentumBody">
                <tr><td colspan="10" class="sector-empty-state">Loading sector momentum metrics...</td></tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    `;

    this.rrgChart = new SectorRrgChart(
      container.querySelector('#sectorRrgCanvas'),
      container.querySelector('#sectorRrgTooltip')
    );
    this.perfChart = new SectorPerfChart(
      container.querySelector('#sectorPerfCanvas'),
      container.querySelector('#sectorPerfTooltip')
    );

    this._bindControls();
  }

  _bindControls() {
    const rrgSelect = this.container.querySelector('#sectorRrgWindow');
    const perfSelect = this.container.querySelector('#sectorPerfWindow');
    const refreshBtn = this.container.querySelector('#sectorRefreshBtn');
    const syncBtn = this.container.querySelector('#sectorSyncBtn');
    const rrgAll = this.container.querySelector('#rrgToggleAll');
    const perfAll = this.container.querySelector('#perfToggleAll');

    rrgSelect?.addEventListener('change', (e) => {
      this.rrgWindow = e.target.value;
      const fn = this.container.querySelector('#sectorRrgFootnote');
      const labelMap = { '1w': '1-week', '2w': '2-week', '1m': '1-month' };
      if (fn) {
        fn.textContent = `→ Trails show ${labelMap[this.rrgWindow] || this.rrgWindow} rotation path (daily plots) • Dashed lines = older movement • Solid lines = recent movement`;
      }
      this.loadSectorData();
    });

    perfSelect?.addEventListener('change', (e) => {
      this.perfWindow = e.target.value;
      this.loadSectorData();
    });

    refreshBtn?.addEventListener('click', () => this.loadSectorData(true));
    syncBtn?.addEventListener('click', () => this.triggerSync());

    rrgAll?.addEventListener('change', (e) => {
      const checked = Boolean(e.target.checked);
      this.rrgVisible = new Set(checked ? (this.currentData?.sectors || []).map((s) => s.symbol) : []);
      this._syncCheckboxes('#rrgToggleGrid', this.rrgVisible);
      this._redrawCharts();
    });

    perfAll?.addEventListener('change', (e) => {
      const checked = Boolean(e.target.checked);
      this.perfVisible = new Set(checked ? (this.currentData?.sectors || []).map((s) => s.symbol) : []);
      this._syncCheckboxes('#perfToggleGrid', this.perfVisible);
      this._redrawCharts();
    });

    this.container.querySelectorAll('#sectorMomentumTable th[data-sort]').forEach((th) => {
      th.addEventListener('click', () => {
        const key = th.getAttribute('data-sort');
        if (this.sortKey === key) {
          this.sortDir = this.sortDir === 'desc' ? 'asc' : 'desc';
        } else {
          this.sortKey = key;
          this.sortDir = key === 'name' || key === 'symbol' ? 'asc' : 'desc';
        }
        this._renderMomentumTable();
      });
    });

    if (!this._resizeBound && typeof window !== 'undefined') {
      this._resizeBound = () => this._redrawCharts();
      window.addEventListener('resize', this._resizeBound);
    }
  }

  _syncCheckboxes(gridSelector, visibleSet) {
    const grid = this.container?.querySelector(gridSelector);
    if (!grid) return;
    grid.querySelectorAll('label.sector-chip').forEach((lbl) => {
      const sym = lbl.getAttribute('data-symbol');
      const cb = lbl.querySelector('input[type="checkbox"]');
      const on = visibleSet.has(sym);
      if (cb) cb.checked = on;
      lbl.classList.toggle('is-hidden', !on);
    });
  }

  async loadSectorData(forceSummary = false) {
    if (!this.container) return;
    try {
      const qs = `rrg_window=${encodeURIComponent(this.rrgWindow)}&perf_window=${encodeURIComponent(this.perfWindow)}`;
      const overviewResp = await fetchWithAuth(`/api/sectors/overview?${qs}&live=true`);
      if (!overviewResp.ok) {
        throw new Error(`HTTP ${overviewResp.status}`);
      }
      const data = await overviewResp.json();
      this.currentData = data;

      const allSyms = (data.sectors || []).map((s) => s.symbol);
      if (this.rrgVisible.size === 0 && allSyms.length) {
        this.rrgVisible = new Set(allSyms);
      }
      if (this.perfVisible.size === 0 && allSyms.length) {
        this.perfVisible = new Set(allSyms);
      }

      this._renderKpiRibbon(data);
      this._renderToggleGrid('#rrgToggleGrid', '#rrgToggleAll', data.sectors || [], this.rrgVisible);
      this._renderToggleGrid('#perfToggleGrid', '#perfToggleAll', data.sectors || [], this.perfVisible);
      this._redrawCharts();
      this._renderMomentumTable();

      this.loadSummary(forceSummary);
    } catch (err) {
      const body = this.container.querySelector('#sectorMomentumBody');
      if (body) {
        body.innerHTML = `<tr><td colspan="10" class="sector-empty-state">Unable to load sector rotation data: ${err.message}</td></tr>`;
      }
    }
  }

  _renderKpiRibbon(data) {
    const rrgItems = data?.rrg?.items || [];
    const rows = data?.momentum || [];
    const counts = { LEADING: 0, IMPROVING: 0, WEAKENING: 0, LAGGING: 0 };
    rrgItems.forEach((i) => {
      if (i.quadrant in counts) counts[i.quadrant] += 1;
    });

    const bEl = this.container?.querySelector('#kpiBreadth');
    const bSub = this.container?.querySelector('#kpiBreadthSub');
    if (bEl) bEl.textContent = `${counts.LEADING}L · ${counts.IMPROVING}I · ${counts.WEAKENING}W · ${counts.LAGGING}LG`;
    if (bSub) bSub.textContent = `${rrgItems.length} sectors vs ${data?.benchmark || 'SPY'}`;

    const byRs = [...rrgItems].filter((i) => Number.isFinite(i.rs_ratio)).sort((a, b) => b.rs_ratio - a.rs_ratio);
    const rsEl = this.container?.querySelector('#kpiRsLeader');
    const rsSub = this.container?.querySelector('#kpiRsLeaderSub');
    if (rsEl && byRs[0]) {
      rsEl.textContent = `${byRs[0].symbol} ${byRs[0].rs_ratio >= 0 ? '+' : ''}${byRs[0].rs_ratio.toFixed(2)}%`;
      rsEl.className = `sector-kpi-val ${byRs[0].rs_ratio >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (rsSub && byRs[0]) rsSub.textContent = `${byRs[0].name} (${byRs[0].quadrant || '—'})`;

    const by1w = [...rows].filter((r) => Number.isFinite(r.ret_1w)).sort((a, b) => b.ret_1w - a.ret_1w);
    const topEl = this.container?.querySelector('#kpiTop1w');
    const topSub = this.container?.querySelector('#kpiTop1wSub');
    if (topEl && by1w[0]) {
      topEl.textContent = `${by1w[0].symbol} ${by1w[0].ret_1w >= 0 ? '+' : ''}${by1w[0].ret_1w.toFixed(1)}%`;
      topEl.className = `sector-kpi-val ${by1w[0].ret_1w >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (topSub && by1w[0]) topSub.textContent = by1w[0].name;

    const bot = by1w[by1w.length - 1];
    const botEl = this.container?.querySelector('#kpiBot1w');
    const botSub = this.container?.querySelector('#kpiBot1wSub');
    if (botEl && bot) {
      botEl.textContent = `${bot.symbol} ${bot.ret_1w >= 0 ? '+' : ''}${bot.ret_1w.toFixed(1)}%`;
      botEl.className = `sector-kpi-val ${bot.ret_1w >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (botSub && bot) botSub.textContent = bot.name;
  }

  async loadSummary(force = false) {
    const textEl = this.container?.querySelector('#sectorAiText');
    const metaEl = this.container?.querySelector('#sectorAiMeta');
    if (!textEl || !metaEl) return;

    try {
      const qs = `rrg_window=${encodeURIComponent(this.rrgWindow)}&perf_window=${encodeURIComponent(this.perfWindow)}&force=${force ? 'true' : 'false'}`;
      const resp = await fetchWithAuth(`/api/sectors/summary?${qs}`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      textEl.textContent = data.summary || 'No sector summary available.';
      const srcLabel = data.source === 'gemini' ? 'Gemini 3.7 Flash' : 'Quant Engine';
      metaEl.textContent = data.as_of_date ? `${data.as_of_date} • ${srcLabel}${data.cached ? ' (cached)' : ''}` : srcLabel;
    } catch (err) {
      metaEl.textContent = 'Summary unavailable';
      textEl.textContent = 'Could not generate AI sector summary right now. Review RRG and momentum tables below.';
    }
  }

  async triggerSync() {
    const btn = this.container?.querySelector('#sectorSyncBtn');
    if (!btn) return;
    btn.disabled = true;
    btn.textContent = 'Syncing...';
    try {
      const resp = await fetchWithAuth('/api/sectors/sync', { method: 'POST' });
      if (!resp.ok) {
        const err = await resp.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${resp.status}`);
      }
      await this.loadSectorData(true);
    } catch (err) {
      const metaEl = this.container?.querySelector('#sectorAiMeta');
      if (metaEl) metaEl.textContent = `Sync error: ${err.message}`;
    } finally {
      btn.disabled = false;
      btn.textContent = 'Sync EOD';
    }
  }

  _renderToggleGrid(gridSelector, allSelector, sectors, visibleSet) {
    const grid = this.container?.querySelector(gridSelector);
    if (!grid) return;
    grid.innerHTML = '';

    sectors.forEach((sec) => {
      const lbl = document.createElement('label');
      lbl.className = `sector-chip ${visibleSet.has(sec.symbol) ? '' : 'is-hidden'}`;
      lbl.setAttribute('data-symbol', sec.symbol);
      lbl.innerHTML =
        `<input type="checkbox" ${visibleSet.has(sec.symbol) ? 'checked' : ''} />` +
        `<span class="sector-dot" style="background:${sec.color}"></span>` +
        `<span class="sector-chip-label">${sec.symbol} (${sec.name})</span>`;

      lbl.querySelector('input').addEventListener('change', (e) => {
        if (e.target.checked) visibleSet.add(sec.symbol);
        else visibleSet.delete(sec.symbol);
        lbl.classList.toggle('is-hidden', !e.target.checked);
        const allCb = this.container?.querySelector(allSelector);
        if (allCb) allCb.checked = visibleSet.size === sectors.length;
        this._redrawCharts();
      });

      grid.appendChild(lbl);
    });
  }

  _redrawCharts() {
    if (!this.currentData) return;
    const metaMap = new Map((this.currentData.sectors || []).map((s) => [s.symbol, s]));
    if (this.rrgChart) {
      this.rrgChart.setData(this.currentData.rrg?.items || [], this.rrgVisible);
    }
    if (this.perfChart) {
      this.perfChart.setData(this.currentData.performance || {}, metaMap, this.perfVisible);
    }
  }

  _renderMomentumTable() {
    const tbody = this.container?.querySelector('#sectorMomentumBody');
    const metaLabel = this.container?.querySelector('#sectorTableMeta');
    if (!tbody || !this.currentData) return;

    this.container.querySelectorAll('#sectorMomentumTable th[data-sort]').forEach((th) => {
      th.classList.toggle('sort-active', th.getAttribute('data-sort') === this.sortKey);
    });
    if (metaLabel) {
      metaLabel.textContent = `Sorted by ${this.sortKey.toUpperCase()} (${this.sortDir})`;
    }

    const rows = sortMomentumRows(this.currentData.momentum || [], this.sortKey, this.sortDir);
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="10" class="sector-empty-state">No sector data available. Click SYNC EOD to populate Postgres.</td></tr>';
      return;
    }

    tbody.innerHTML = rows
      .map((row) => {
        const d1 = formatPct(row.ret_1d, 1, true);
        const d3 = formatPct(row.ret_3d, 1, true);
        const w1 = formatPct(row.ret_1w, 1, true);
        const v1 = formatPct(row.vol_1d_pct, 0, false);
        const v3 = formatPct(row.vol_3d_pct, 0, false);
        const vw = formatPct(row.vol_1w_pct, 0, false);
        const liveDot = row.is_live ? '<span class="sector-live-dot" title="Live quote overlay"></span>' : '';
        const q = (row.quadrant || '').toUpperCase();
        const qShort = q === 'LEADING' ? 'LEAD' : q === 'IMPROVING' ? 'IMPR' : q === 'WEAKENING' ? 'WEAK' : q === 'LAGGING' ? 'LAG' : '—';
        const qCls = q ? `q-badge q-badge-${q.toLowerCase()}` : 'q-badge';
        return `
          <tr>
            <td><div class="sector-name-cell"><span class="sector-dot" style="background:${row.color}"></span><span>${row.name}</span></div></td>
            <td class="sector-sym-cell">${row.symbol}</td>
            <td><span class="${qCls}">${qShort}</span></td>
            <td class="sector-price-cell">$${Number(row.price || 0).toFixed(2)}${liveDot}</td>
            <td class="sector-val-cell ${d1.cls}">${d1.text}</td>
            <td class="sector-val-cell ${d3.cls}">${d3.text}</td>
            <td class="sector-val-cell ${w1.cls}">${w1.text}</td>
            <td class="sector-val-cell ${v1.cls}">${v1.text}</td>
            <td class="sector-val-cell ${v3.cls}">${v3.text}</td>
            <td class="sector-val-cell ${vw.cls}">${vw.text}</td>
          </tr>
        `;
      })
      .join('');
  }
}
