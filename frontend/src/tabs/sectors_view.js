import { fetchWithAuth } from '../state.js?v=30';
import { SectorRrgChart } from '../components/sector_rrg_chart.js?v=1';
import { SectorPerfChart } from '../components/sector_perf_chart.js?v=1';
import {
  buildSectorsTemplate,
  formatPct,
  renderMomentumRowsHtml,
  sortMomentumRows,
} from '../utils/sectors_helpers.js?v=1';

export { formatPct, sortMomentumRows };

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
    container.innerHTML = buildSectorsTemplate();
    this.rrgChart = new SectorRrgChart(container.querySelector('#sectorRrgCanvas'), container.querySelector('#sectorRrgTooltip'));
    this.perfChart = new SectorPerfChart(container.querySelector('#sectorPerfCanvas'), container.querySelector('#sectorPerfTooltip'));
    this._bindControls();
  }

  _bindControls() {
    const q = (sel) => this.container.querySelector(sel);
    q('#sectorRrgWindow')?.addEventListener('change', (e) => {
      this.rrgWindow = e.target.value;
      const fn = q('#sectorRrgFootnote');
      const labelMap = { '1w': '1-week', '2w': '2-week', '1m': '1-month' };
      if (fn) fn.textContent = `→ Trails show ${labelMap[this.rrgWindow] || this.rrgWindow} rotation path (daily plots) • Dashed lines = older movement • Solid lines = recent movement`;
      this.loadSectorData();
    });
    q('#sectorPerfWindow')?.addEventListener('change', (e) => {
      this.perfWindow = e.target.value;
      this.loadSectorData();
    });
    q('#sectorRefreshBtn')?.addEventListener('click', () => this.loadSectorData(true));
    q('#sectorSyncBtn')?.addEventListener('click', () => this.triggerSync());
    q('#rrgToggleAll')?.addEventListener('change', (e) => {
      this.rrgVisible = new Set(e.target.checked ? (this.currentData?.sectors || []).map((s) => s.symbol) : []);
      this._syncCheckboxes('#rrgToggleGrid', this.rrgVisible);
      this._redrawCharts();
    });
    q('#perfToggleAll')?.addEventListener('change', (e) => {
      this.perfVisible = new Set(e.target.checked ? (this.currentData?.sectors || []).map((s) => s.symbol) : []);
      this._syncCheckboxes('#perfToggleGrid', this.perfVisible);
      this._redrawCharts();
    });
    this.container.querySelectorAll('#sectorMomentumTable th[data-sort]').forEach((th) => {
      th.addEventListener('click', () => {
        const key = th.getAttribute('data-sort');
        this.sortDir = this.sortKey === key ? (this.sortDir === 'desc' ? 'asc' : 'desc') : (key === 'name' || key === 'symbol' || key === 'quadrant' ? 'asc' : 'desc');
        this.sortKey = key;
        this._renderMomentumTable();
      });
    });
    if (!this._resizeBound && typeof window !== 'undefined') {
      this._resizeBound = () => this._redrawCharts();
      window.addEventListener('resize', this._resizeBound);
    }
  }

  _syncCheckboxes(gridSelector, visibleSet) {
    this.container?.querySelector(gridSelector)?.querySelectorAll('label.sector-chip').forEach((lbl) => {
      const on = visibleSet.has(lbl.getAttribute('data-symbol'));
      const cb = lbl.querySelector('input[type="checkbox"]');
      if (cb) cb.checked = on;
      lbl.classList.toggle('is-hidden', !on);
    });
  }

  async loadSectorData(forceSummary = false) {
    if (!this.container) return;
    try {
      const qs = `rrg_window=${encodeURIComponent(this.rrgWindow)}&perf_window=${encodeURIComponent(this.perfWindow)}`;
      const resp = await fetchWithAuth(`/api/sectors/overview?${qs}&live=true`);
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      this.currentData = data;
      const allSyms = (data.sectors || []).map((s) => s.symbol);
      if (this.rrgVisible.size === 0 && allSyms.length) this.rrgVisible = new Set(allSyms);
      if (this.perfVisible.size === 0 && allSyms.length) this.perfVisible = new Set(allSyms);
      this._renderKpiRibbon(data);
      this._renderToggleGrid('#rrgToggleGrid', '#rrgToggleAll', data.sectors || [], this.rrgVisible);
      this._renderToggleGrid('#perfToggleGrid', '#perfToggleAll', data.sectors || [], this.perfVisible);
      this._redrawCharts();
      this._renderMomentumTable();
      this.loadSummary(forceSummary);
    } catch (err) {
      const body = this.container.querySelector('#sectorMomentumBody');
      if (body) body.innerHTML = `<tr><td colspan="10" class="sector-empty-state">Unable to load sector rotation data: ${err.message}</td></tr>`;
    }
  }

  _renderKpiRibbon(data) {
    const rrgItems = data?.rrg?.items || [];
    const rows = data?.momentum || [];
    const c = { LEADING: 0, IMPROVING: 0, WEAKENING: 0, LAGGING: 0 };
    rrgItems.forEach((i) => { if (i.quadrant in c) c[i.quadrant] += 1; });
    const q = (sel) => this.container?.querySelector(sel);
    if (q('#kpiBreadth')) q('#kpiBreadth').textContent = `${c.LEADING}L · ${c.IMPROVING}I · ${c.WEAKENING}W · ${c.LAGGING}LG`;
    if (q('#kpiBreadthSub')) q('#kpiBreadthSub').textContent = `${rrgItems.length} sectors vs ${data?.benchmark || 'SPY'}`;
    const byRs = [...rrgItems].filter((i) => Number.isFinite(i.rs_ratio)).sort((a, b) => b.rs_ratio - a.rs_ratio);
    if (q('#kpiRsLeader') && byRs[0]) {
      q('#kpiRsLeader').textContent = `${byRs[0].symbol} ${byRs[0].rs_ratio >= 0 ? '+' : ''}${byRs[0].rs_ratio.toFixed(2)}%`;
      q('#kpiRsLeader').className = `sector-kpi-val ${byRs[0].rs_ratio >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (q('#kpiRsLeaderSub') && byRs[0]) q('#kpiRsLeaderSub').textContent = `${byRs[0].name} (${byRs[0].quadrant || '—'})`;
    const by1w = [...rows].filter((r) => Number.isFinite(r.ret_1w)).sort((a, b) => b.ret_1w - a.ret_1w);
    if (q('#kpiTop1w') && by1w[0]) {
      q('#kpiTop1w').textContent = `${by1w[0].symbol} ${by1w[0].ret_1w >= 0 ? '+' : ''}${by1w[0].ret_1w.toFixed(1)}%`;
      q('#kpiTop1w').className = `sector-kpi-val ${by1w[0].ret_1w >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (q('#kpiTop1wSub') && by1w[0]) q('#kpiTop1wSub').textContent = by1w[0].name;
    const bot = by1w[by1w.length - 1];
    if (q('#kpiBot1w') && bot) {
      q('#kpiBot1w').textContent = `${bot.symbol} ${bot.ret_1w >= 0 ? '+' : ''}${bot.ret_1w.toFixed(1)}%`;
      q('#kpiBot1w').className = `sector-kpi-val ${bot.ret_1w >= 0 ? 'sector-val-bull' : 'sector-val-bear'}`;
    }
    if (q('#kpiBot1wSub') && bot) q('#kpiBot1wSub').textContent = bot.name;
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
    } catch {
      metaEl.textContent = 'Summary unavailable';
      textEl.textContent = 'Could not generate AI sector summary right now. Review RRG and momentum tables below.';
    }
  }

  async triggerSync() {
    const btn = this.container?.querySelector('#sectorSyncBtn');
    if (!btn) return;
    btn.disabled = true;
    btn.textContent = 'SYNCING...';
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
      btn.textContent = 'SYNC EOD';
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
      lbl.innerHTML = `<input type="checkbox" ${visibleSet.has(sec.symbol) ? 'checked' : ''} /><span class="sector-dot" style="background:${sec.color}"></span><span class="sector-chip-label">${sec.symbol} (${sec.name})</span>`;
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
    this.rrgChart?.setData(this.currentData.rrg?.items || [], this.rrgVisible);
    this.perfChart?.setData(this.currentData.performance || {}, metaMap, this.perfVisible);
  }

  _renderMomentumTable() {
    const tbody = this.container?.querySelector('#sectorMomentumBody');
    const metaLabel = this.container?.querySelector('#sectorTableMeta');
    if (!tbody || !this.currentData) return;
    this.container.querySelectorAll('#sectorMomentumTable th[data-sort]').forEach((th) => {
      th.classList.toggle('sort-active', th.getAttribute('data-sort') === this.sortKey);
    });
    if (metaLabel) metaLabel.textContent = `Sorted by ${this.sortKey.toUpperCase()} (${this.sortDir})`;
    const rows = sortMomentumRows(this.currentData.momentum || [], this.sortKey, this.sortDir);
    tbody.innerHTML = rows.length
      ? renderMomentumRowsHtml(rows)
      : '<tr><td colspan="10" class="sector-empty-state">No sector data available. Click SYNC EOD to populate Postgres.</td></tr>';
  }
}
