export function formatPct(val, decimals = 1, showArrow = false) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) {
    return { text: '—', cls: 'sector-val-flat' };
  }
  const num = Number(val);
  const absText = `${num >= 0 ? '+' : ''}${num.toFixed(decimals)}%`;
  if (num > 0) return { text: showArrow ? `▲ ${absText}` : absText, cls: 'sector-val-bull' };
  if (num < 0) return { text: showArrow ? `▼ ${num.toFixed(decimals)}%` : absText, cls: 'sector-val-bear' };
  return { text: showArrow ? `• ${absText}` : absText, cls: 'sector-val-flat' };
}

export function sortMomentumRows(rows, key, dir = 'desc') {
  if (!Array.isArray(rows)) return [];
  const mult = dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = a?.[key];
    const vb = b?.[key];
    if (key === 'name' || key === 'symbol' || key === 'quadrant') {
      return String(va || '').localeCompare(String(vb || '')) * mult;
    }
    const na = Number.isFinite(Number(va)) ? Number(va) : -Infinity;
    const nb = Number.isFinite(Number(vb)) ? Number(vb) : -Infinity;
    return (na - nb) * mult;
  });
}

export function renderMomentumRowsHtml(rows) {
  return rows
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
      return `<tr>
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
      </tr>`;
    })
    .join('');
}

export function buildSectorsTemplate() {
  return `
    <div class="sectors-tab-container" id="sectorsTabRoot">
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
      <section class="sector-kpi-ribbon" id="sectorKpiRibbon" aria-label="Sector Rotation Snapshot">
        <div class="sector-kpi-tile"><span class="sector-kpi-label">QUADRANT BREADTH</span><span class="sector-kpi-val" id="kpiBreadth">--</span><span class="sector-kpi-sub" id="kpiBreadthSub">L / I / W / LG vs SPY</span></div>
        <div class="sector-kpi-tile"><span class="sector-kpi-label">RS-RATIO LEADER</span><span class="sector-kpi-val" id="kpiRsLeader">--</span><span class="sector-kpi-sub" id="kpiRsLeaderSub">Relative strength</span></div>
        <div class="sector-kpi-tile"><span class="sector-kpi-label">1W TOP MOVER</span><span class="sector-kpi-val" id="kpiTop1w">--</span><span class="sector-kpi-sub" id="kpiTop1wSub">5-session return</span></div>
        <div class="sector-kpi-tile"><span class="sector-kpi-label">1W LAGGARD</span><span class="sector-kpi-val" id="kpiBot1w">--</span><span class="sector-kpi-sub" id="kpiBot1wSub">5-session return</span></div>
      </section>
      <section class="sector-card">
        <div class="sector-card-header">
          <h2 class="sector-card-title">Sector Relative Rotation Graph (RRG)</h2>
          <div class="sector-card-controls">
            <select id="sectorRrgWindow" class="sector-select" aria-label="RRG lookback window"><option value="1w" selected>1 Week</option><option value="2w">2 Weeks</option><option value="1m">1 Month</option></select>
            <span class="sector-benchmark-label">vs SPY Benchmark</span>
          </div>
        </div>
        <div class="sector-toggle-bar"><div class="sector-toggle-head"><span class="sector-toggle-caption">TOGGLE SECTORS:</span><label class="sector-all-toggle"><input type="checkbox" id="rrgToggleAll" checked /> All</label></div><div class="sector-toggle-grid" id="rrgToggleGrid"></div></div>
        <div class="sector-canvas-wrap"><canvas id="sectorRrgCanvas"></canvas><div id="sectorRrgTooltip" class="sector-tooltip"></div></div>
        <div class="sector-chart-footnote" id="sectorRrgFootnote">→ Trails show 1-week rotation path (daily plots) • Dashed lines = older movement • Solid lines = recent movement</div>
      </section>
      <section class="sector-card">
        <div class="sector-card-header">
          <h2 class="sector-card-title">Sector Performance</h2>
          <div class="sector-card-controls"><select id="sectorPerfWindow" class="sector-select" aria-label="Performance timeframe"><option value="1m">1 Month</option><option value="3m" selected>3 Months</option><option value="6m">6 Months</option><option value="ytd">YTD</option><option value="1y">1 Year</option></select></div>
        </div>
        <div class="sector-toggle-bar"><div class="sector-toggle-head"><span class="sector-toggle-caption">TOGGLE SECTORS:</span><label class="sector-all-toggle"><input type="checkbox" id="perfToggleAll" checked /> All</label></div><div class="sector-toggle-grid" id="perfToggleGrid"></div></div>
        <div class="sector-canvas-wrap"><canvas id="sectorPerfCanvas"></canvas><div id="sectorPerfTooltip" class="sector-tooltip"></div></div>
        <div class="sector-chart-footnote">↗ Cumulative % return from period start date</div>
      </section>
      <section class="sector-card">
        <div class="sector-card-header"><h2 class="sector-card-title">Sector Momentum</h2><span class="sector-benchmark-label" id="sectorTableMeta">Sorted by 1W return</span></div>
        <div class="quant-table-wrapper">
          <table class="sector-momentum-table" id="sectorMomentumTable">
            <thead><tr><th data-sort="name">SECTOR</th><th data-sort="symbol">SYM</th><th data-sort="quadrant">QUAD</th><th data-sort="price">PRICE</th><th data-sort="ret_1d">1D</th><th data-sort="ret_3d">3D</th><th data-sort="ret_1w" class="sort-active">1W</th><th data-sort="vol_1d_pct">VOL 1D</th><th data-sort="vol_3d_pct">VOL 3D</th><th data-sort="vol_1w_pct">VOL 1W</th></tr></thead>
            <tbody id="sectorMomentumBody"><tr><td colspan="10" class="sector-empty-state">Loading sector momentum metrics...</td></tr></tbody>
          </table>
        </div>
      </section>
    </div>`;
}
