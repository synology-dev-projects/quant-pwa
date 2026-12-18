import { QuantChart, getDteDays } from '../components/quant_chart.js?v=39';
import { renderMarkdown, initInteractiveTables } from '../components/message_renderer.js?v=30';
import { AppState, fetchWithAuth } from '../state.js?v=30';

const QUICK_SUGGESTIONS = ['SPY', 'QQQ', 'NVDA', 'TSLA', 'AAPL', 'AMD'];
const RECENT_SEARCHES_KEY = 'quant_cockpit_recent';

export class CockpitView {
  constructor() {
    this.container = null;
    this.currentTicker = null;
    this.cockpitData = null;
    this.activeFilter = 'all'; // 'all' | 'whales' | 'calls' | 'puts' | 'unusual'
    this.activeHurdle = 0; // 0 | 250000 | 500000 | 1000000
    this.chartMode = (typeof localStorage !== 'undefined' && localStorage.getItem('quant_cockpit_chart_mode')) || 'both'; // 'both' | 'gex' | 'dex'
    this.activeDataSource = (typeof localStorage !== 'undefined' && localStorage.getItem('quant_cockpit_source_mode')) || 'tradingedge'; // 'tradingedge' | 'ibkr'
    this.activeAbortController = null;
    this.quantChartInstance = null;
    this.allFlowPrints = [];
    this.isStreaming = false;
    this.dataCache = new Map();
  }

  render(container) {
    this.container = container;
    container.innerHTML = `
      <div class="cockpit-container">
        <!-- Sticky Top Search Bar -->
        <div class="cockpit-search-sticky">
          <form class="cockpit-search-form" id="cockpitSearchForm">
            <div class="cockpit-search-input-wrapper">
              <svg class="cockpit-search-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="11" cy="11" r="8"></circle>
                <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
              </svg>
              <input
                type="text"
                id="cockpitSearchInput"
                class="cockpit-search-input"
                placeholder="Search Ticker (e.g. NVDA, SPY, TSLA)..."
                autofocus
                autocomplete="off"
                autocorrect="off"
                autocapitalize="characters"
              />
              <button type="button" id="cockpitSearchClear" class="cockpit-clear-btn" style="display:none" title="Clear">&times;</button>
            </div>
            <button type="submit" class="cockpit-search-btn" id="cockpitSearchBtn">
              <span class="btn-text">Search</span>
            </button>
          </form>

          <!-- Quick Suggestion & Recent Search Chips -->
          <div class="cockpit-chips-bar">
            <div class="cockpit-chips-group">
              <span class="chips-label">SUGGESTED:</span>
              <div class="chips-list" id="cockpitSuggestedChips"></div>
            </div>
            <div class="cockpit-chips-group recent-group" id="cockpitRecentGroup">
              <span class="chips-label">RECENT:</span>
              <div class="chips-list" id="cockpitRecentChips"></div>
            </div>
          </div>
        </div>

        <!-- 3-Panel Responsive Layout Stack -->
        <div class="cockpit-dashboard" id="cockpitDashboard">
          
          <!-- Panel 1: Synergized Synthesis (Hero Card) -->
          <section class="cockpit-panel panel-hero" id="cockpitPanelHero">
            <div class="panel-header">
              <div class="panel-title-group">
                <span class="panel-badge-icon">⚡</span>
                <h2 class="panel-title">Synergized Synthesis</h2>
                <span class="ticker-badge" id="heroTickerBadge">--</span>
              </div>
              <span class="panel-live-tag" id="panelLiveTag"><span class="status-dot dot-live"></span><span class="tag-text">READY</span></span>
            </div>

            <!-- Live SSE streaming content area -->
            <div class="synthesis-content-box" id="synthesisContentBox">
              <div class="markdown-body" id="synthesisMarkdown">
                <p class="cockpit-placeholder">Search for a ticker above or click a quick suggestion to load live institutional cockpit analytics.</p>
              </div>
            </div>
          </section>

          <!-- Panel 2: Interactive Exposure Chart -->
          <section class="cockpit-panel panel-chart" id="cockpitPanelChart">
            <div class="panel-header chart-panel-header">
              <div class="panel-title-group">
                <span class="panel-badge-icon">📊</span>
                <h2 class="panel-title">Interactive Options Exposure</h2>
                <span class="cockpit-provenance-badge" id="cockpitProvenanceBadge" style="display:none;"></span>
              </div>
              <div class="chart-controls-group">
                <!-- Source Toggle: TradingEdge vs IBKR -->
                <div class="source-toggle" id="sourceToggle">
                  <button type="button" class="toggle-btn ${this.activeDataSource === 'tradingedge' ? 'active' : ''}" data-source="tradingedge">TradingEdge</button>
                  <button type="button" class="toggle-btn ${this.activeDataSource === 'ibkr' ? 'active' : ''}" data-source="ibkr">IBKR</button>
                </div>
                <!-- Both | Net GEX | Net DEX Toggle Switch -->
                <div class="gex-dex-toggle" id="gexDexToggle">
                  <button type="button" class="toggle-btn ${this.chartMode === 'both' ? 'active' : ''}" data-mode="both">Both</button>
                  <button type="button" class="toggle-btn ${this.chartMode === 'gex' ? 'active' : ''}" data-mode="gex">Net GEX</button>
                  <button type="button" class="toggle-btn ${this.chartMode === 'dex' ? 'active' : ''}" data-mode="dex">Net DEX</button>
                </div>
                <!-- Force Refresh Chart Button -->
                <button type="button" class="cockpit-chart-refresh-btn" id="cockpitChartRefreshBtn" title="Force Refresh Options &amp; Chart Cache (15m)">
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M23 4v6h-6"></path>
                    <path d="M1 20v-6h6"></path>
                    <path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path>
                  </svg>
                  <span>Refresh</span>
                </button>
              </div>
            </div>

            <!-- Key Levels Strip (5-Cell Unified Strip with Distance & Regime) -->
            <div class="cockpit-key-levels" id="cockpitKeyLevels">
              <div class="key-level-item">
                <span class="kl-lbl">Spot Price</span>
                <span class="kl-val val-spot" id="klSpot">--</span>
              </div>
              <div class="key-level-item">
                <span class="kl-lbl">Net GEX</span>
                <span class="kl-val" id="klNetGex">--</span>
                <span class="kl-sub" id="klRegimePill"></span>
              </div>
              <div class="key-level-item">
                <span class="kl-lbl">Zero Flip</span>
                <span class="kl-val val-flip" id="klFlip">--</span>
                <span class="kl-sub" id="klFlipDist"></span>
              </div>
              <div class="key-level-item">
                <span class="kl-lbl">Call Wall</span>
                <span class="kl-val val-call" id="klCallWall">--</span>
                <span class="kl-sub" id="klCallDist"></span>
              </div>
              <div class="key-level-item">
                <span class="kl-lbl">Put Wall</span>
                <span class="kl-val val-put" id="klPutWall">--</span>
                <span class="kl-sub" id="klPutDist"></span>
              </div>
            </div>

            <!-- Research-Backed Momentum Microstructure KPI Strip (Option A: Pure IBKR) -->
            <div class="momentum-kpi-strip" id="cockpitMomentumKpis" aria-label="Research-Backed Momentum KPIs">
              <div class="momentum-kpi-card tone-muted" id="kpiOtmPutSmirk" data-kpi="otm_put_smirk">
                <div class="mkpi-header">
                  <span class="mkpi-title">OTM Put Smirk</span>
                  <button type="button" class="mkpi-info-btn" data-kpi-info="otm_put_smirk" aria-label="Explain OTM Put Smirk" aria-expanded="false">?</button>
                </div>
                <div class="mkpi-val" id="kpiOtmPutSmirkVal">--</div>
                <div class="mkpi-footer">
                  <span class="mkpi-status" id="kpiOtmPutSmirkStatus">AWAITING</span>
                  <span class="mkpi-sub" id="kpiOtmPutSmirkSub">Xing et al. (2010)</span>
                </div>
              </div>

              <div class="momentum-kpi-card tone-muted" id="kpiAtmIvSpread" data-kpi="atm_iv_spread">
                <div class="mkpi-header">
                  <span class="mkpi-title">ATM C–P IV Spread</span>
                  <button type="button" class="mkpi-info-btn" data-kpi-info="atm_iv_spread" aria-label="Explain ATM Call-Put IV Spread" aria-expanded="false">?</button>
                </div>
                <div class="mkpi-val" id="kpiAtmIvSpreadVal">--</div>
                <div class="mkpi-footer">
                  <span class="mkpi-status" id="kpiAtmIvSpreadStatus">AWAITING</span>
                  <span class="mkpi-sub" id="kpiAtmIvSpreadSub">Cremers &amp; Weinbaum (2010)</span>
                </div>
              </div>

              <div class="momentum-kpi-card tone-muted" id="kpiGexRegime" data-kpi="gex_regime">
                <div class="mkpi-header">
                  <span class="mkpi-title">Net GEX Regime</span>
                  <button type="button" class="mkpi-info-btn" data-kpi-info="gex_regime" aria-label="Explain Net GEX Regime" aria-expanded="false">?</button>
                </div>
                <div class="mkpi-val" id="kpiGexRegimeVal">--</div>
                <div class="mkpi-footer">
                  <span class="mkpi-status" id="kpiGexRegimeStatus">AWAITING</span>
                  <span class="mkpi-sub" id="kpiGexRegimeSub">Ni et al. (2021)</span>
                </div>
              </div>
            </div>

            <!-- Accessible Research Tooltip Popover Modal -->
            <div class="mkpi-tooltip-backdrop" id="momentumKpiTooltipModal" role="dialog" aria-modal="true" aria-labelledby="mkpiModalTitle" hidden>
              <div class="mkpi-tooltip-card">
                <div class="mkpi-tooltip-header">
                  <h3 class="mkpi-tooltip-title" id="mkpiModalTitle">--</h3>
                  <button type="button" class="mkpi-tooltip-close" id="mkpiTooltipCloseBtn" aria-label="Close explanation">&times;</button>
                </div>
                <div class="mkpi-tooltip-body" id="mkpiModalBody"></div>
              </div>
            </div>

            <!-- Canvas Chart Container Mount -->
            <div class="cockpit-chart-slot" id="cockpitChartSlot">
              <div class="chart-empty-state">
                <p>No active chart mounted. Select a ticker to render GEX &amp; DEX curves.</p>
              </div>
            </div>
          </section>

          <!-- Panel 3: 30-Day Options Flow Table -->
          <section class="cockpit-panel panel-flow" id="cockpitPanelFlow">
            <div class="panel-header flow-panel-header">
              <div class="panel-title-group">
                <span class="panel-badge-icon">🌊</span>
                <h2 class="panel-title">30-Day Options Flow</h2>
                <span class="flow-count-badge" id="flowCountBadge">0 PRINTS</span>
              </div>
              <!-- Quick Filter Chips & Hurdles -->
              <div class="flow-controls-stack">
                <div class="flow-filter-chips" id="flowFilterChips">
                  <button type="button" class="flow-chip active" data-filter="all">All</button>
                  <button type="button" class="flow-chip" data-filter="calls">Calls</button>
                  <button type="button" class="flow-chip" data-filter="puts">Puts</button>
                  <button type="button" class="flow-chip" data-filter="unusual">Unusual OI ⚠️</button>
                </div>
                <div class="flow-hurdle-chips" id="flowHurdleChips">
                  <button type="button" class="flow-chip active" data-hurdle="0">All $</button>
                  <button type="button" class="flow-chip" data-hurdle="250000">$250K+</button>
                  <button type="button" class="flow-chip" data-hurdle="500000">$500K+</button>
                  <button type="button" class="flow-chip" data-hurdle="1000000">$1M+</button>
                </div>
              </div>
            </div>

            <!-- Net Bullish vs. Bearish Flow Summary Bar -->
            <div class="cockpit-flow-summary" id="cockpitFlowSummaryBar" style="display:none;"></div>

            <!-- Bloomberg Table Container -->
            <div class="cockpit-flow-table-container" id="cockpitFlowTableContainer">
              <div class="flow-empty-state">
                <p>No options flow loaded. Search a ticker above to stream 30-day institutional prints.</p>
              </div>
            </div>
          </section>

        </div>
      </div>
    `;

    this.initSuggestedChips();
    this.renderRecentChips();
    this.bindEvents();

    // Auto-load last searched or default ticker if present
    const recents = this.getRecentSearches();
    if (recents.length > 0) {
      const defaultTicker = recents[0];
      const input = this.container.querySelector('#cockpitSearchInput');
      if (input) input.value = defaultTicker;
      this.searchTicker(defaultTicker);
    }
  }

  initSuggestedChips() {
    const list = this.container.querySelector('#cockpitSuggestedChips');
    if (!list) return;

    list.innerHTML = QUICK_SUGGESTIONS.map(sym => 
      `<button type="button" class="cockpit-chip suggestion-chip" data-ticker="${sym}">${sym}</button>`
    ).join('');
  }

  getRecentSearches() {
    try {
      const raw = localStorage.getItem(RECENT_SEARCHES_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  saveRecentSearch(ticker) {
    if (!ticker) return;
    const clean = ticker.trim().toUpperCase();
    let recents = this.getRecentSearches().filter(s => s !== clean);
    recents.unshift(clean);
    recents = recents.slice(0, 8);
    try {
      localStorage.setItem(RECENT_SEARCHES_KEY, JSON.stringify(recents));
    } catch (e) {
      console.warn('Failed to save recent search to localStorage', e);
    }
    this.renderRecentChips();
  }

  renderRecentChips() {
    const list = this.container?.querySelector('#cockpitRecentChips');
    const group = this.container?.querySelector('#cockpitRecentGroup');
    if (!list) return;

    const recents = this.getRecentSearches();
    if (recents.length === 0) {
      if (group) group.style.display = 'none';
      list.innerHTML = '';
      return;
    }

    if (group) group.style.display = 'flex';
    list.innerHTML = recents.map(sym => 
      `<button type="button" class="cockpit-chip recent-chip" data-ticker="${sym}">${sym}</button>`
    ).join('');
  }

  bindEvents() {
    if (!this.container) return;

    // Search Form Submit
    const form = this.container.querySelector('#cockpitSearchForm');
    const input = this.container.querySelector('#cockpitSearchInput');
    const clearBtn = this.container.querySelector('#cockpitSearchClear');

    if (form && input) {
      form.addEventListener('submit', (e) => {
        e.preventDefault();
        const sym = input.value.trim().toUpperCase();
        if (sym) {
          this.searchTicker(sym);
        }
      });

      input.addEventListener('input', () => {
        if (clearBtn) {
          clearBtn.style.display = input.value.trim() ? 'block' : 'none';
        }
      });
    }

    if (clearBtn && input) {
      clearBtn.addEventListener('click', () => {
        input.value = '';
        clearBtn.style.display = 'none';
        input.focus();
      });
    }

    // Suggested & Recent Chip Clicks (Event Delegation)
    this.container.addEventListener('click', (e) => {
      const chip = e.target.closest ? e.target.closest('.cockpit-chip[data-ticker]') : null;
      if (chip && this.container.contains(chip)) {
        const sym = chip.dataset.ticker;
        if (sym) {
          if (input) {
            input.value = sym;
            if (clearBtn) clearBtn.style.display = 'block';
          }
          this.searchTicker(sym);
        }
        return;
      }

      // Chart Refresh Button Click
      const chartRefreshBtn = e.target.closest ? e.target.closest('#cockpitChartRefreshBtn') : null;
      if (chartRefreshBtn && this.container.contains(chartRefreshBtn)) {
        if (this.currentTicker) {
          chartRefreshBtn.classList.add('loading');
          this.searchTicker(this.currentTicker, true).finally(() => {
            chartRefreshBtn.classList.remove('loading');
          });
        }
        return;
      }

      // Source Toggle: TradingEdge vs IBKR
      const sourceBtn = e.target.closest ? e.target.closest('#sourceToggle .toggle-btn') : null;
      if (sourceBtn && this.container.contains(sourceBtn)) {
        const src = sourceBtn.dataset.source;
        this.setDataSource(src);
        return;
      }

      // Net GEX | Net DEX Toggle
      const toggleBtn = e.target.closest ? e.target.closest('#gexDexToggle .toggle-btn') : null;
      if (toggleBtn && this.container.contains(toggleBtn)) {
        const mode = toggleBtn.dataset.mode;
        this.setChartMode(mode);
        return;
      }

      // Flow Filter Chips
      const flowChip = e.target.closest ? e.target.closest('#flowFilterChips .flow-chip') : null;
      if (flowChip && this.container.contains(flowChip)) {
        const filter = flowChip.dataset.filter;
        this.setFlowFilter(filter);
        return;
      }

      // Flow Hurdle Chips
      const hurdleChip = e.target.closest ? e.target.closest('#flowHurdleChips .flow-chip') : null;
      if (hurdleChip && this.container.contains(hurdleChip)) {
        const hurdle = Number(hurdleChip.dataset.hurdle || 0);
        this.setFlowHurdle(hurdle);
        return;
      }

      // Notable Flow Row Click
      const notableRow = e.target.closest ? e.target.closest('.notable-flow-row[data-ticker]') : null;
      if (notableRow && this.container.contains(notableRow) && notableRow.dataset.ticker) {
        this.searchTicker(notableRow.dataset.ticker);
        return;
      }

      // Momentum KPI Info (?) Button Click
      const infoBtn = e.target.closest ? e.target.closest('.mkpi-info-btn[data-kpi-info]') : null;
      if (infoBtn && this.container.contains(infoBtn)) {
        this.openMomentumKpiTooltip(infoBtn.dataset.kpiInfo);
        return;
      }

      // Momentum KPI Tooltip Close / Backdrop Click
      const closeBtn = e.target.closest ? e.target.closest('#mkpiTooltipCloseBtn') : null;
      if (closeBtn && this.container.contains(closeBtn)) {
        this.closeMomentumKpiTooltip();
        return;
      }
      if (e.target && e.target.id === 'momentumKpiTooltipModal') {
        this.closeMomentumKpiTooltip();
        return;
      }
    });

    if (typeof document !== 'undefined' && !this._escBound) {
      this._escBound = true;
      document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') this.closeMomentumKpiTooltip();
      });
    }
  }

  setDataSource(source) {
    if (!source || this.activeDataSource === source) return;
    this.activeDataSource = source;
    try {
      localStorage.setItem('quant_cockpit_source_mode', source);
    } catch (e) {}

    const btns = this.container?.querySelectorAll('#sourceToggle .toggle-btn') || [];
    btns.forEach(b => {
      b.classList.toggle('active', b.dataset.source === source);
    });

    if (this.cockpitData) {
      this.renderExposureChart(this.cockpitData);
      this.renderMomentumKpis(this.cockpitData);
    }
  }

  setChartMode(mode) {
    if (!mode || this.chartMode === mode) return;
    this.chartMode = mode;
    try {
      localStorage.setItem('quant_cockpit_chart_mode', mode);
    } catch (e) {}

    const btns = this.container?.querySelectorAll('#gexDexToggle .toggle-btn') || [];
    btns.forEach(b => {
      b.classList.toggle('active', b.dataset.mode === mode);
    });

    const chartSlot = this.container?.querySelector('#cockpitChartSlot');
    if (chartSlot) {
      chartSlot.classList.toggle('mode-both', mode === 'both');
      chartSlot.classList.toggle('mode-dex', mode === 'dex');
      chartSlot.classList.toggle('mode-gex', mode === 'gex');
    }

    if (this.quantChartInstance && this.quantChartInstance.setMode) {
      this.quantChartInstance.setMode(mode);
    }
  }

  setFlowFilter(filter) {
    if (!filter) return;
    this.activeFilter = filter;

    const chips = this.container?.querySelectorAll('#flowFilterChips .flow-chip') || [];
    chips.forEach(c => {
      c.classList.toggle('active', c.dataset.filter === filter);
    });

    this.renderFlowTable();
  }

  setFlowHurdle(hurdle) {
    this.activeHurdle = Number(hurdle) || 0;
    const chips = this.container?.querySelectorAll('#flowHurdleChips .flow-chip') || [];
    chips.forEach(c => {
      c.classList.toggle('active', Number(c.dataset.hurdle || 0) === this.activeHurdle);
    });
    this.renderFlowTable();
  }

  async searchTicker(ticker, forceRefresh = false) {
    const cleanTicker = String(ticker || '').trim().toUpperCase();
    if (!cleanTicker) return;

    this.currentTicker = cleanTicker;
    this.saveRecentSearch(cleanTicker);

    // Cancel prior requests
    if (this.activeAbortController) {
      this.activeAbortController.abort();
    }
    this.activeAbortController = new AbortController();

    // Instant 0ms memory switch if valid cached data exists and forceRefresh is false
    const cached = this.dataCache.get(cleanTicker);
    if (!forceRefresh && cached && cached.gex && Array.isArray(cached.gex.strikes) && cached.gex.strikes.length > 0 && cached.gex.spot_price > 0) {
      this.cockpitData = cached;
      this.renderDataPanels(cached);
      
      const badge = this.container?.querySelector('#heroTickerBadge');
      if (badge) badge.textContent = cleanTicker;

      if (!cached.synthesis_markdown) {
        const liveTag = this.container?.querySelector('#panelLiveTag');
        if (liveTag) {
          liveTag.innerHTML = `<span class="status-dot dot-live pulse"></span><span class="tag-text">STREAMING</span>`;
        }

        const synthBox = this.container?.querySelector('#synthesisMarkdown');
        if (synthBox) {
          synthBox.innerHTML = `
            <div class="cockpit-loading-block">
              <div class="typing-indicator"><span></span><span></span><span></span></div>
              <span class="loading-label">Synthesizing quantitative confluence thesis for ${cleanTicker}...</span>
            </div>
          `;
        }
      }
    } else {
      if (forceRefresh) {
        this.dataCache.delete(cleanTicker);
      }
      // 1. Reset UI to loading states
      this.setLoadingState(cleanTicker);
    }

    // 2. Sequential Single-Payload Pipeline:
    // First, retrieve the calculated GEX + Flow data (1 server calculation)
    const data = await this.loadCockpitData(cleanTicker, forceRefresh);

    // Second, stream the quantitative thesis passing the pre-computed payload (fallback if not bundled)
    if (this.currentTicker === cleanTicker && (!data || !data.synthesis_markdown)) {
      await this.streamSynthesis(cleanTicker, data);
    }
  }

  setLoadingState(ticker) {
    if (!this.container) return;

    // Header badge
    const badge = this.container.querySelector('#heroTickerBadge');
    if (badge) badge.textContent = ticker;

    const liveTag = this.container.querySelector('#panelLiveTag');
    if (liveTag) {
      liveTag.innerHTML = `<span class="status-dot dot-live pulse"></span><span class="tag-text">STREAMING</span>`;
    }

    // Synthesis loading typing indicator
    const synthBox = this.container.querySelector('#synthesisMarkdown');
    if (synthBox) {
      synthBox.innerHTML = `
        <div class="cockpit-loading-block">
          <div class="typing-indicator"><span></span><span></span><span></span></div>
          <span class="loading-label">Synthesizing quantitative confluence thesis for ${ticker}...</span>
        </div>
      `;
    }

    // Chart Slot Loading
    const chartSlot = this.container.querySelector('#cockpitChartSlot');
    if (chartSlot) {
      chartSlot.innerHTML = `
        <div class="chart-loading-slot">
          <div class="cockpit-spinner"></div>
          <span>Mounting Options Exposure Surface for ${ticker}...</span>
        </div>
      `;
    }

    // Flow Table Loading
    const flowContainer = this.container.querySelector('#cockpitFlowTableContainer');
    if (flowContainer) {
      flowContainer.innerHTML = `
        <div class="flow-loading-slot">
          <div class="cockpit-spinner"></div>
          <span>Retrieving 30-day institutional prints for ${ticker}...</span>
        </div>
      `;
    }
  }

  async loadCockpitData(ticker, forceRefresh = false) {
    const gatewayBase = AppState.getGatewayUrl() || '';
    let data = null;
    try {
      const res = await fetchWithAuth(`${gatewayBase}/api/cockpit/data?force_refresh=${forceRefresh}&_t=${Date.now()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        cache: 'no-store',
        body: JSON.stringify({ ticker, force_refresh: forceRefresh }),
        signal: this.activeAbortController?.signal
      });

      if (res.ok) {
        data = await res.json();
        if (data && data.gex && Array.isArray(data.gex.strikes) && data.gex.strikes.length > 0 && data.gex.spot_price > 0) {
          this.dataCache.set(ticker, data);
        }
      } else {
        let errBody = '';
        try {
          errBody = await res.text();
        } catch (_) {}
        console.warn(`Cockpit data fetch returned status ${res.status} for ${ticker}`);
        data = this.buildErrorPayload(
          ticker,
          `HTTP_${res.status}`,
          `Gateway returned HTTP ${res.status} ${res.statusText || ''} for ${ticker}.`.trim(),
          errBody || `POST /api/cockpit/data failed with HTTP ${res.status}`
        );
      }
    } catch (err) {
      if (err.name === 'AbortError') return;
      if (err.message && err.message.includes('SessionExpired')) {
        console.warn('Session expired during cockpit data fetch');
        return;
      }
      console.warn(`Cockpit data network error for ${ticker}:`, err);
      data = this.buildErrorPayload(
        ticker,
        'NETWORK_ERROR',
        err.message || `Network error fetching cockpit data for ${ticker}.`,
        err.stack || String(err)
      );
    }

    if (data && this.currentTicker === ticker) {
      this.cockpitData = data;
      this.renderDataPanels(data);
    }
    return data;
  }

  async streamSynthesis(ticker, precomputedPayload = null) {
    const gatewayBase = AppState.getGatewayUrl() || '';
    const synthBox = this.container?.querySelector('#synthesisMarkdown');
    let accumulatedText = '';
    let streamFailed = false;
    let failReason = '';
    this.isStreaming = true;

    try {
      const res = await fetchWithAuth(`${gatewayBase}/api/cockpit/synthesis/stream?_t=${Date.now()}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        cache: 'no-store',
        body: JSON.stringify({
          ticker,
          payload: precomputedPayload || this.cockpitData || null
        }),
        signal: this.activeAbortController?.signal
      });

      if (res.ok && res.body) {
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;

          buffer += decoder.decode(value, { stream: true });
          const blocks = buffer.split('\n\n');
          buffer = blocks.pop();

          for (const block of blocks) {
            if (!block.trim()) continue;
            let dataStr = '';
            const lines = block.split('\n');
            for (const line of lines) {
              if (line.startsWith('data:')) {
                dataStr += (dataStr ? '\n' : '') + line.slice(5).trim();
              }
            }
            if (dataStr) {
              if (dataStr.trim() === '[DONE]' || dataStr.includes('[DONE]')) {
                break;
              }
              try {
                const parsed = JSON.parse(dataStr);
                if (parsed.type === 'error') {
                  streamFailed = true;
                  failReason = parsed.message || 'Synthesis stream error';
                  break;
                }
                const tokenChunk = parsed.content || parsed.text || parsed.token || '';
                if (tokenChunk && tokenChunk !== '[DONE]') {
                  accumulatedText += tokenChunk;
                  if (synthBox) synthBox.innerHTML = renderMarkdown(accumulatedText.replace(/\[DONE\]/g, ''));
                }
              } catch {
                if (!dataStr.includes('[DONE]')) {
                  accumulatedText += dataStr;
                  if (synthBox) synthBox.innerHTML = renderMarkdown(accumulatedText.replace(/\[DONE\]/g, ''));
                }
              }
            }
          }
        }
      } else {
        streamFailed = true;
        failReason = `HTTP ${res.status || 'ERROR'}`;
      }
    } catch (err) {
      if (err.name === 'AbortError') return;
      if (err.message && err.message.includes('SessionExpired')) {
        console.warn('Session expired during synthesis stream');
        return;
      }
      streamFailed = true;
      failReason = err.message || 'Network error';
    } finally {
      this.isStreaming = false;
      const liveTag = this.container?.querySelector('#panelLiveTag');
      if (streamFailed && !accumulatedText.trim()) {
        this.renderSynthesisUnavailable(ticker, synthBox, failReason);
        if (liveTag) {
          liveTag.innerHTML = `<span class="status-dot dot-degraded"></span><span class="tag-text">DEGRADED</span>`;
        }
      } else if (liveTag) {
        liveTag.innerHTML = `<span class="status-dot dot-live"></span><span class="tag-text">LIVE</span>`;
      }
    }
  }

  renderSynthesisUnavailable(ticker, synthBox, reason = '') {
    if (!synthBox) return;
    const safeReason = this.escapeHtml(reason || 'Synthesis stream unavailable');
    synthBox.innerHTML = `
      <div class="synthesis-degraded-state" role="alert">
        <p class="degraded-title">Quantitative synthesis unavailable for ${this.escapeHtml(ticker)}</p>
        <p class="degraded-reason">${safeReason}</p>
        <button type="button" class="cockpit-retry-btn" id="cockpitSynthRetryBtn">Retry Synthesis</button>
      </div>
    `;
    const retryBtn = synthBox.querySelector('#cockpitSynthRetryBtn');
    if (retryBtn) {
      retryBtn.addEventListener('click', () => {
        this.searchTicker(ticker, true);
      });
    }
  }

  renderDataPanels(data) {
    if (!this.container || !data) return;

    // Instant Deterministic Synthesis: Render immediately if provided in main payload (< 20ms Time-to-First-Paint)
    if (data.synthesis_markdown) {
      const synthBox = this.container.querySelector('#synthesisMarkdown');
      if (synthBox) synthBox.innerHTML = renderMarkdown(data.synthesis_markdown);
      const liveTag = this.container.querySelector('#panelLiveTag');
      if (liveTag) {
        liveTag.innerHTML = `<span class="status-dot dot-live"></span><span class="tag-text">LIVE</span>`;
      }
    }

    // 1. Key Levels Strip, Momentum KPIs & QuantChart in Panel 2
    this.renderExposureChart(data);
    this.renderMomentumKpis(data);

    // 2. 30-Day Options Flow Table in Panel 3
    const flowObj = data.flow || {};
    this.allFlowPrints = flowObj.records || data.flow_prints || [];
    this.renderFlowTable();
  }

  formatGexCompact(val) {
    if (typeof val !== 'number' || isNaN(val)) return 'N/A';
    const sign = val >= 0 ? '+' : '-';
    const abs = Math.abs(val);
    if (abs >= 1e9) return `${sign}$${(abs / 1e9).toFixed(2)}B`;
    if (abs >= 1e6) return `${sign}$${(abs / 1e6).toFixed(1)}M`;
    if (abs >= 1e3) return `${sign}$${Math.round(abs / 1e3)}K`;
    return `${sign}$${abs.toFixed(0)}`;
  }

  renderMomentumKpis(data) {
    if (!this.container) return;
    const mk = (data && data.momentum_kpis) || {};
    this._activeMomentumTooltips = mk.tooltips || this._getDefaultMomentumTooltips();

    const applyCard = (cardId, valId, statusId, subId, kpi, fmtVal) => {
      const card = this.container.querySelector(`#${cardId}`);
      const valEl = this.container.querySelector(`#${valId}`);
      const statusEl = this.container.querySelector(`#${statusId}`);
      const subEl = this.container.querySelector(`#${subId}`);
      if (!card || !valEl || !statusEl || !subEl) return;

      const tone = (kpi && kpi.tone) || 'muted';
      card.className = `momentum-kpi-card tone-${tone}`;
      valEl.textContent = (kpi && kpi.value !== null && kpi.value !== undefined && !isNaN(kpi.value))
        ? fmtVal(Number(kpi.value))
        : 'N/A';
      statusEl.textContent = (kpi && kpi.status) || 'N/A';
      subEl.textContent = (kpi && kpi.sublabel) || 'Data unavailable';
    };

    applyCard(
      'kpiOtmPutSmirk', 'kpiOtmPutSmirkVal', 'kpiOtmPutSmirkStatus', 'kpiOtmPutSmirkSub',
      mk.otm_put_smirk,
      (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)} pts`
    );
    applyCard(
      'kpiAtmIvSpread', 'kpiAtmIvSpreadVal', 'kpiAtmIvSpreadStatus', 'kpiAtmIvSpreadSub',
      mk.atm_iv_spread,
      (v) => `${v >= 0 ? '+' : ''}${v.toFixed(2)} pts`
    );
    const activeRegime = this.activeDataSource === 'ibkr'
      ? (mk.gex_regime_ibkr || mk.gex_regime_te)
      : (mk.gex_regime_te || mk.gex_regime_ibkr);
    applyCard(
      'kpiGexRegime', 'kpiGexRegimeVal', 'kpiGexRegimeStatus', 'kpiGexRegimeSub',
      activeRegime,
      (v) => this.formatGexCompact(v)
    );
  }

  _getDefaultMomentumTooltips() {
    return {
      otm_put_smirk: {
        title: 'OTM Put Smirk (IV Skew)',
        purpose: 'Measures how much richer out-of-the-money (OTM) Puts trade versus ATM options in implied volatility (vol points).',
        how_to_read: [
          { band: '<= +4.0 pts', label: 'FLAT / FAVORABLE', tone: 'bull', desc: 'Low downside fear; historically favorable multi-week drift.' },
          { band: '+4.0 to +8.0 pts', label: 'NORMAL SKEW', tone: 'neutral', desc: 'Typical equity put skew pricing.' },
          { band: '> +8.0 pts', label: 'STEEP PUT FEAR', tone: 'bear', desc: 'Heavy OTM put bidding; historically lags over subsequent weeks.' },
        ],
        citation: 'Xing, Zhang, & Zhao (2010), JFQA (~10.9%/yr risk-adjusted spread, up to 6 months).',
      },
      atm_iv_spread: {
        title: 'ATM Call-Put IV Spread',
        purpose: 'Measures liquid same-strike Call IV minus Put IV within +/-5% of spot (put-call parity deviations).',
        how_to_read: [
          { band: '>= +1.0 pts', label: 'CALLS BID', tone: 'bull', desc: 'Calls priced richer than matched puts; historically positive 1-week drift.' },
          { band: '-1.0 to +1.0 pts', label: 'BALANCED', tone: 'neutral', desc: 'Near put-call parity; no strong skew imbalance.' },
          { band: '<= -1.0 pts', label: 'PUTS BID', tone: 'bear', desc: 'Puts priced richer than matched calls; historically softer 1-week drift.' },
        ],
        citation: 'Cremers & Weinbaum (2010), JFQA (~50 bps/week predictability).',
      },
      gex_regime: {
        title: 'Net GEX Regime (Momentum Speed Limit)',
        purpose: 'Measures aggregate dealer gamma posture (1%-move standard) to gauge whether dealer hedging dampens or amplifies momentum.',
        how_to_read: [
          { band: 'Net GEX < 0', label: 'TREND / AMPLIFY', tone: 'warn', desc: 'Negative dealer gamma; delta-hedging chases moves and fuels momentum.' },
          { band: 'Net GEX >= 0', label: 'PIN / DAMPEN', tone: 'cool', desc: 'Positive dealer gamma; delta-hedging cushions swings and favors pinning.' },
        ],
        citation: 'Ni, Pearson, Poteshman, & White (2021), RFS; Barbon & Buraschi, Gamma Fragility.',
      },
    };
  }

  openMomentumKpiTooltip(key) {
    if (!this.container || !key) return;
    const tooltips = this._activeMomentumTooltips || this._getDefaultMomentumTooltips();
    const info = tooltips[key];
    if (!info) return;

    const modal = this.container.querySelector('#momentumKpiTooltipModal');
    const titleEl = this.container.querySelector('#mkpiModalTitle');
    const bodyEl = this.container.querySelector('#mkpiModalBody');
    if (!modal || !titleEl || !bodyEl) return;

    titleEl.textContent = info.title || key;
    const bandsHtml = (info.how_to_read || []).map(b => `
      <div class="mkpi-band-row tone-${this.escapeHtml(b.tone || 'neutral')}">
        <span class="mkpi-band-range">${this.escapeHtml(b.band)}</span>
        <span class="mkpi-band-label">${this.escapeHtml(b.label)}</span>
        <span class="mkpi-band-desc">${this.escapeHtml(b.desc)}</span>
      </div>
    `).join('');

    bodyEl.innerHTML = `
      <div class="mkpi-section">
        <div class="mkpi-section-lbl">PURPOSE</div>
        <p class="mkpi-section-text">${this.escapeHtml(info.purpose || '')}</p>
      </div>
      <div class="mkpi-section">
        <div class="mkpi-section-lbl">HOW TO READ</div>
        <div class="mkpi-bands-list">${bandsHtml}</div>
      </div>
      <div class="mkpi-section">
        <div class="mkpi-section-lbl">RESEARCH BACKING</div>
        <p class="mkpi-citation">${this.escapeHtml(info.citation || '')}</p>
      </div>
    `;

    this.container.querySelectorAll('.mkpi-info-btn').forEach(btn => {
      btn.setAttribute('aria-expanded', btn.dataset.kpiInfo === key ? 'true' : 'false');
    });
    modal.hidden = false;
  }

  closeMomentumKpiTooltip() {
    if (!this.container) return;
    const modal = this.container.querySelector('#momentumKpiTooltipModal');
    if (modal) modal.hidden = true;
    this.container.querySelectorAll('.mkpi-info-btn').forEach(btn => {
      btn.setAttribute('aria-expanded', 'false');
    });
  }

  renderExposureChart(data) {
    let gex = data.gex || {};
    if (this.activeDataSource === 'ibkr') {
      gex = data.ibkr_gex || data.gex || {};
    }
    const metrics = data.metrics || {};

    // Key levels
    const spot = Number(gex.spot_price || metrics.spot_price || data.spot_price || 0);
    const flip = Number(gex.zero_gex_level || metrics.zero_gamma_flip || data.zero_flip || spot);
    const callWall = Number(gex.call_wall || metrics.call_wall || data.call_wall || 0);
    const putWall = Number(gex.put_wall || metrics.put_wall || data.put_wall || 0);
    const netGex = Number(gex.net_gex ?? metrics.net_gex ?? 0);
    const cpRatio = Number(gex.call_put_ratio || data.call_put_ratio || 0);

    const fmtDist = (level) => {
      if (!(spot > 0 && level > 0)) return '';
      const pct = ((level - spot) / spot) * 100;
      const sign = pct > 0 ? '+' : '';
      return `${sign}${pct.toFixed(1)}%`;
    };

    const klSpot = this.container.querySelector('#klSpot');
    const klNetGex = this.container.querySelector('#klNetGex');
    const klRegimePill = this.container.querySelector('#klRegimePill');
    const klFlip = this.container.querySelector('#klFlip');
    const klFlipDist = this.container.querySelector('#klFlipDist');
    const klCall = this.container.querySelector('#klCallWall');
    const klCallDist = this.container.querySelector('#klCallDist');
    const klPut = this.container.querySelector('#klPutWall');
    const klPutDist = this.container.querySelector('#klPutDist');

    if (klSpot) klSpot.textContent = spot > 0 ? `$${spot.toFixed(2)}` : '--';
    if (klNetGex) {
      klNetGex.textContent = netGex !== 0 ? this.formatDollarAmount(netGex) : '--';
      klNetGex.className = `kl-val ${netGex > 0 ? 'val-call' : netGex < 0 ? 'val-put' : ''}`;
    }
    if (klRegimePill) {
      const isPosGex = netGex > 0 || (spot > 0 && flip > 0 && spot >= flip && netGex === 0);
      const hasRegime = netGex !== 0 || (spot > 0 && flip > 0);
      klRegimePill.textContent = hasRegime ? (isPosGex ? '+GEX (Dampened)' : '-GEX (Volatile)') : '';
      klRegimePill.className = `kl-sub ${hasRegime ? (isPosGex ? 'sub-bull' : 'sub-bear') : ''}`;
    }
    if (klFlip) klFlip.textContent = flip > 0 ? `$${flip.toFixed(2)}` : '--';
    if (klFlipDist) klFlipDist.textContent = fmtDist(flip);
    if (klCall) klCall.textContent = callWall > 0 ? `$${callWall.toFixed(2)}` : '--';
    if (klCallDist) klCallDist.textContent = fmtDist(callWall);
    if (klPut) klPut.textContent = putWall > 0 ? `$${putWall.toFixed(2)}` : '--';
    if (klPutDist) klPutDist.textContent = fmtDist(putWall);

    // Data Provenance & Freshness Badge
    const provBadge = this.container.querySelector('#cockpitProvenanceBadge');
    const sourceLabel = gex.data_source_label || (this.activeDataSource === 'ibkr' ? 'IBKR' : 'TradingEdge');
    const rawTs = gex.captured_at || gex.as_of_timestamp || data.as_of_timestamp || '';
    const cacheAgeSec = (typeof gex.cache_age_seconds === 'number' && !isNaN(gex.cache_age_seconds)) ? gex.cache_age_seconds : null;
    const isStale = Boolean(gex.is_stale);
    if (provBadge) {
      let ageStr = '';
      if (cacheAgeSec !== null) {
        if (cacheAgeSec < 60) ageStr = 'just now';
        else if (cacheAgeSec < 3600) ageStr = `${Math.floor(cacheAgeSec / 60)}m ago`;
        else ageStr = `${Math.round(cacheAgeSec / 3600)}h ago`;
      }
      let etStr = '';
      if (rawTs) {
        try {
          const dt = new Date(rawTs);
          if (!isNaN(dt.getTime())) {
            etStr = new Intl.DateTimeFormat('en-US', {
              timeZone: 'America/New_York',
              hour: '2-digit',
              minute: '2-digit',
              hour12: false
            }).format(dt) + ' ET';
          }
        } catch (_) {}
      }
      provBadge.classList.remove('prov-live', 'prov-stale');
      if (isStale) {
        const suffix = this.activeDataSource === 'ibkr' ? ' — IBKR OFFLINE' : '';
        provBadge.textContent = ageStr ? `STALE · ${ageStr}${suffix}` : `STALE · ${sourceLabel}${suffix}`;
        provBadge.classList.add('prov-stale');
        provBadge.setAttribute('role', 'status');
        provBadge.title = etStr ? `Last captured ${etStr}. Data exceeded freshness threshold.` : 'Data exceeded freshness threshold.';
      } else if (ageStr) {
        provBadge.textContent = `LIVE · ${ageStr} · ${sourceLabel}`;
        provBadge.classList.add('prov-live');
        provBadge.setAttribute('role', 'status');
        provBadge.title = etStr ? `Captured ${etStr}` : sourceLabel;
      } else {
        provBadge.textContent = etStr ? `As-Of ${etStr} · ${sourceLabel}` : sourceLabel;
        provBadge.title = sourceLabel;
      }
      provBadge.style.display = 'inline-flex';
    }

    // Mount QuantChart HTML5 Canvas or Honest Empty State
    const chartSlot = this.container.querySelector('#cockpitChartSlot');
    if (!chartSlot) return;

    let strikes = (gex.strikes && Array.isArray(gex.strikes)) ? gex.strikes : (data.strikes || []);
    const ticker = data.ticker || gex.ticker || this.currentTicker || 'QUANT';

    if (strikes.length === 0) {
      if (this.quantChartInstance && this.quantChartInstance.destroy) {
        this.quantChartInstance.destroy();
        this.quantChartInstance = null;
      }
      const errCode = this.escapeHtml(gex.error_code || 'UPSTREAM_NO_DATA');
      const errMsg = this.escapeHtml(
        gex.error_message || gex.error || `Real-time options open interest and dealer exposure surfaces are currently unavailable from ${sourceLabel} for ${ticker}.`
      );
      const errTrace = gex.error_traceback ? this.escapeHtml(gex.error_traceback) : '';
      const traceBlock = errTrace
        ? `<details class="cockpit-error-details" open><summary>Stack Trace</summary><pre class="cockpit-error-traceback">${errTrace}</pre></details>`
        : '';

      chartSlot.innerHTML = `
        <div class="chart-empty-state cockpit-error-panel" role="alert">
          <div class="cockpit-error-header">
            <span class="cockpit-error-code-badge">${errCode}</span>
            <span class="cockpit-error-source">${this.escapeHtml(sourceLabel)}</span>
          </div>
          <h3>Unable to Load ${this.escapeHtml(sourceLabel)} GEX/DEX for ${this.escapeHtml(ticker)}</h3>
          <p class="cockpit-error-message">${errMsg}</p>
          ${traceBlock}
          <button type="button" class="cockpit-retry-btn" id="cockpitChartRetryBtn">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"></polyline><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"></path></svg>
            <span>Retry Feed</span>
          </button>
        </div>
      `;
      const retryBtn = chartSlot.querySelector('#cockpitChartRetryBtn');
      if (retryBtn) {
        retryBtn.addEventListener('click', () => {
          this.searchTicker(ticker, true);
        });
      }
      return;
    }

    chartSlot.innerHTML = '';
    const chartWrapper = document.createElement('div');
    chartWrapper.className = 'cockpit-canvas-wrapper';
    chartSlot.appendChild(chartWrapper);

    const expirations = (gex.expirations && gex.expirations.length > 0)
      ? gex.expirations
      : (data.expirations || ['Front Expiry', 'Next Expiry']);

    const chartPayload = {
      ticker: ticker,
      spot_price: spot,
      zero_flip: flip,
      call_wall: callWall,
      put_wall: putWall,
      call_put_ratio: cpRatio,
      expirations: expirations,
      strikes: strikes
    };

    if (this.quantChartInstance && this.quantChartInstance.destroy) {
      this.quantChartInstance.destroy();
    }
    this.quantChartInstance = new QuantChart(chartWrapper, chartPayload, { mode: this.chartMode });
  }

  renderFlowTable() {
    const flowContainer = this.container?.querySelector('#cockpitFlowTableContainer');
    const countBadge = this.container?.querySelector('#flowCountBadge');
    if (!flowContainer) return;

    const filtered = this.filterFlowPrints(this.allFlowPrints, this.activeFilter, this.activeHurdle);
    if (countBadge) {
      countBadge.textContent = `${filtered.length} PRINTS`;
    }

    this.renderFlowSummaryBar(filtered);

    if (filtered.length === 0) {
      flowContainer.innerHTML = `
        <div class="flow-empty-state">
          <p>No prints match the selected "${this.activeFilter}" filter for ${this.currentTicker || 'ticker'}.</p>
        </div>
      `;
      return;
    }

    const markdownTable = this.buildFlowTableMarkdown(filtered);
    const html = renderMarkdown(markdownTable);
    flowContainer.innerHTML = html;

    initInteractiveTables(flowContainer);
  }

  computeFlowSummary(prints) {
    let bullPrem = 0;
    let bearPrem = 0;
    for (const p of prints || []) {
      const oType = String(p.ORDER_ACTION || p.ORDER_TYPE || p.order_type || p.type || '').replace(/_/g, ' ').toUpperCase();
      const rawPrem = p.PREMIUM !== undefined ? p.PREMIUM : (p.premium !== undefined ? p.premium : 0);
      const prem = typeof rawPrem === 'number' ? rawPrem : parseFloat(String(rawPrem || '0').replace(/[^0-9\.-]/g, ''));
      if (isNaN(prem) || prem <= 0) continue;
      if (oType.includes('BUY CALL') || oType.includes('SELL PUT')) {
        bullPrem += prem;
      } else if (oType.includes('BUY PUT') || oType.includes('SELL CALL')) {
        bearPrem += prem;
      } else if (oType.includes('CALL')) {
        bullPrem += prem;
      } else if (oType.includes('PUT')) {
        bearPrem += prem;
      }
    }
    const total = bullPrem + bearPrem;
    const netPrem = bullPrem - bearPrem;
    const bullPct = total > 0 ? (bullPrem / total) * 100 : 50;
    return { bullPrem, bearPrem, netPrem, bullPct, total };
  }

  renderFlowSummaryBar(prints) {
    const bar = this.container?.querySelector('#cockpitFlowSummaryBar');
    if (!bar) return;
    if (!prints || prints.length === 0) {
      bar.style.display = 'none';
      return;
    }
    const { bullPrem, bearPrem, netPrem, bullPct } = this.computeFlowSummary(prints);
    const netSign = netPrem > 0 ? '+' : '';
    const netCls = netPrem > 0 ? 'bull' : netPrem < 0 ? 'bear' : 'flat';
    bar.style.display = 'block';
    bar.innerHTML = `
      <div class="flow-sum-metrics">
        <span class="sum-bull">BULL: <strong>${this.formatDollarAmount(bullPrem)}</strong></span>
        <span class="sum-net ${netCls}">NET: <strong>${netSign}${this.formatDollarAmount(netPrem)}</strong></span>
        <span class="sum-bear">BEAR: <strong>${this.formatDollarAmount(bearPrem)}</strong></span>
      </div>
      <div class="flow-sum-track">
        <div class="flow-sum-bull-fill" style="width:${bullPct.toFixed(1)}%"></div>
      </div>
    `;
  }

  filterFlowPrints(prints, filter, minPremium = this.activeHurdle) {
    if (!prints || prints.length === 0) return [];

    // Always filter out invalid zero or negative strike prints (e.g. phantom aggregate footer rows)
    const validPrints = prints.filter(p => {
      const rawStrike = p.STRIKE_PRICE !== undefined ? p.STRIKE_PRICE : (p.STRIKE !== undefined ? p.STRIKE : (p.strike_price !== undefined ? p.strike_price : p.strike));
      if (rawStrike === null || rawStrike === undefined || rawStrike === '') return false;
      const numStrike = typeof rawStrike === 'number' ? rawStrike : parseFloat(String(rawStrike).replace(/[^0-9\.]/g, ''));
      return !isNaN(numStrike) && numStrike > 0;
    });

    const hurdle = Number(minPremium || 0);
    return validPrints.filter(p => {
      const oType = String(p.ORDER_ACTION || p.ORDER_TYPE || p.order_type || p.type || '').toUpperCase();
      const rawPrem = p.PREMIUM !== undefined ? p.PREMIUM : (p.premium !== undefined ? p.premium : 0);
      const prem = typeof rawPrem === 'number' ? rawPrem : parseFloat(String(rawPrem || '0').replace(/[^0-9\.]/g, ''));
      if (hurdle > 0 && (isNaN(prem) || prem < hurdle)) return false;

      if (filter === 'all') return true;
      const rawOi = p.OPEN_INTEREST !== undefined ? p.OPEN_INTEREST : (p.open_interest !== undefined ? p.open_interest : (p.oi || ''));
      const isUnusual = Boolean(p.IS_UNUSUAL_OI || p.is_unusual_oi || String(rawOi).includes('⚠️'));

      if (filter === 'calls') return oType.includes('CALL');
      if (filter === 'puts') return oType.includes('PUT');
      if (filter === 'unusual') return isUnusual;
      return true;
    });
  }

  buildFlowTableMarkdown(prints) {
    const headers = ['DATE', 'EXP', 'DTE', 'TYPE', 'STRIKE', 'SPOT', '%OTM', 'PREMIUM', 'SIZE', 'OI', 'VOL/OI'];
    const rows = prints.map(p => {
      const rawDate = p.TRADE_DATE || p.trade_date || p.DATE || p.date || '';
      const date = rawDate ? String(rawDate).slice(0, 10) : '-';
      const exp = p.EXPIRATION_DATE || p.EXPIRATION || p.expiration || p.exp || '2026-09-18';
      const dteNum = getDteDays(String(exp));
      const dte = dteNum !== null ? `${Math.max(0, dteNum)}D` : '-';
      const type = String(p.ORDER_ACTION || p.ORDER_TYPE || p.order_type || p.type || 'BUY CALL').replace(/_/g, ' ').toUpperCase();
      
      const rawStrike = p.STRIKE_PRICE !== undefined ? p.STRIKE_PRICE : (p.STRIKE !== undefined ? p.STRIKE : (p.strike_price !== undefined ? p.strike_price : (p.strike || 0)));
      const strike = typeof rawStrike === 'number' ? `$${rawStrike.toFixed(2)}` : (String(rawStrike).startsWith('$') ? rawStrike : `$${rawStrike}`);
      
      const rawSpot = p.SPOT_PRICE !== undefined ? p.SPOT_PRICE : (p.SPOT !== undefined ? p.SPOT : (p.spot_price !== undefined ? p.spot_price : (p.spot || 0)));
      const spot = rawSpot ? (typeof rawSpot === 'number' ? `$${rawSpot.toFixed(2)}` : (String(rawSpot).startsWith('$') ? rawSpot : `$${rawSpot}`)) : '-';
      
      const rawOtm = p.OTM_PCT !== undefined ? p.OTM_PCT : (p.STRIKE_OTM_PCT !== undefined ? p.STRIKE_OTM_PCT : (p.strike_otm_pct !== undefined ? p.strike_otm_pct : (p.otm_pct !== undefined ? p.otm_pct : p.otm)));
      let otm = '+0.0%';
      if (typeof rawOtm === 'number') {
        otm = `${rawOtm >= 0 ? '+' : ''}${rawOtm.toFixed(1)}%`;
      } else if (rawOtm) {
        otm = String(rawOtm);
      }

      const rawPrem = p.PREMIUM !== undefined ? p.PREMIUM : (p.premium !== undefined ? p.premium : 0);
      const prem = typeof rawPrem === 'number' ? this.formatDollarAmount(rawPrem) : String(rawPrem);

      const rawSize = p.VOLUME !== undefined ? p.VOLUME : (p.SIZE !== undefined ? p.SIZE : (p.size !== undefined ? p.size : (p.volume || 1000)));
      const numSize = typeof rawSize === 'number' ? rawSize : parseFloat(String(rawSize).replace(/[^0-9\.]/g, ''));
      const size = typeof rawSize === 'number' ? rawSize.toLocaleString() : String(rawSize);

      const rawOi = p.OPEN_INTEREST !== undefined ? p.OPEN_INTEREST : (p.open_interest !== undefined ? p.open_interest : (p.oi || 5000));
      const oiCleanStr = String(rawOi).replace('⚠️', '').trim();
      const numOi = typeof rawOi === 'number' ? rawOi : parseFloat(oiCleanStr.replace(/[^0-9\.]/g, ''));
      const oiNum = typeof rawOi === 'number' ? rawOi.toLocaleString() : oiCleanStr;
      const unusualTag = (p.IS_UNUSUAL_OI || p.is_unusual_oi || String(rawOi).includes('⚠️')) ? ' ⚠️' : '';
      const oi = `${oiNum}${unusualTag}`;

      const volOi = (!isNaN(numSize) && !isNaN(numOi) && numOi > 0) ? `${(numSize / numOi).toFixed(2)}x` : '-';

      return `| ${date} | ${exp} | ${dte} | ${type} | ${strike} | ${spot} | ${otm} | ${prem} | ${size} | ${oi} | ${volOi} |`;
    });

    const headerLine = `| ${headers.join(' | ')} |`;
    const sepLine = `| ${headers.map(() => ':---').join(' | ')} |`;
    return [headerLine, sepLine, ...rows].join('\n');
  }

  formatDollarAmount(val) {
    if (val === null || val === undefined) return '$0.00';
    const num = typeof val === 'number' ? val : parseFloat(String(val).replace(/[^0-9\.-]/g, ''));
    if (isNaN(num)) return String(val);

    const abs = Math.abs(num);
    const sign = num < 0 ? '-' : '';
    if (abs >= 1_000_000_000) return `${sign}$${(abs / 1_000_000_000).toFixed(2)}B`;
    if (abs >= 1_000_000) return `${sign}$${(abs / 1_000_000).toFixed(2)}M`;
    if (abs >= 1_000) return `${sign}$${(abs / 1_000).toFixed(0)}K`;
    return `${sign}$${abs.toFixed(2)}`;
  }

  escapeHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  buildErrorPayload(ticker, errorCode, errorMessage, errorTraceback) {
    const sym = (ticker || 'QUANT').toUpperCase();
    const errNode = {
      ticker: sym,
      spot_price: 0,
      zero_gex_level: 0,
      call_wall: 0,
      put_wall: 0,
      call_put_ratio: 0,
      gamma_regime: 'Error',
      expirations: [],
      strikes: [],
      is_fallback: false,
      error_code: errorCode,
      error_message: errorMessage,
      error_traceback: errorTraceback || ''
    };
    return {
      ticker: sym,
      status: 'error',
      gex: { ...errNode },
      ibkr_gex: { ...errNode },
      flow: { records: [], total_count: 0 },
      metrics: {}
    };
  }
}
