import { fetchWithAuth } from '../state.js?v=30';
import { CandlestickChart } from '../components/candlestick_chart.js?v=41';
import { LevelsView } from './levels_view.js?v=36';
import { MacroView } from './macro_view.js?v=38';

const STORAGE_KEY = 'quant_overview_tickers';
const TF_STORAGE_KEY = 'quant_overview_timeframes';
const DEFAULT_TICKERS = ['SPX', 'NDX', 'VIX', 'QQQ'];
const MAX_TICKERS = 12;

export class OverviewView {
  constructor() {
    this.container = null;
    this.tickers = this.loadSavedTickers();
    this.tickerTimeframes = this.loadSavedTimeframes();
    this.charts = new Map();
    this.spxLevelsData = null;
    this.isLoading = false;

    this.levelsView = new LevelsView({
      hideCandlestick: true,
      onLevelsLoaded: (data) => {
        this.spxLevelsData = data;
        const spxChart = this.charts.get('SPX');
        if (spxChart && this.getTickerTimeframe('SPX') === 'intraday' && data) {
          spxChart.updateData({
            levels: data.levels || [],
            spot_price: data.spot_price != null ? data.spot_price : spxChart.spotPrice
          });
        }
      }
    });
    this.macroView = new MacroView();
  }

  loadSavedTimeframes() {
    try {
      const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(TF_STORAGE_KEY) : null;
      if (raw) {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
          return parsed;
        }
      }
    } catch (e) {}
    return {};
  }

  saveTimeframes() {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(TF_STORAGE_KEY, JSON.stringify(this.tickerTimeframes));
      }
    } catch (e) {}
  }

  getTickerTimeframe(ticker) {
    const tf = this.tickerTimeframes?.[ticker];
    return tf === 'daily' ? 'daily' : 'intraday';
  }

  loadSavedTickers() {
    try {
      const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(STORAGE_KEY) : null;
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length > 0) {
          return parsed
            .map((t) => String(t).trim().toUpperCase())
            .filter((t) => /^[A-Z0-9^.=_-]{1,12}$/.test(t))
            .slice(0, MAX_TICKERS);
        }
      }
    } catch (e) {
      // Ignore storage errors
    }
    return [...DEFAULT_TICKERS];
  }

  saveTickers() {
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(this.tickers));
      }
    } catch (e) {
      // Ignore storage errors
    }
  }

  render(container) {
    this.container = container;
    this.destroyCharts();

    this.container.innerHTML = `
      <div class="overview-container" id="overviewContainer">
        <!-- Condensed Top Ticker Bar -->
        <div class="overview-toolbar">
          <div class="overview-tickers-bar">
            <div class="overview-chips-list" id="overviewChipsList"></div>
            <div class="overview-actions-compact">
              <form class="overview-add-form" id="overviewAddForm">
                <input
                  type="text"
                  class="overview-add-input"
                  id="overviewAddInput"
                  placeholder="+ Ticker"
                  maxlength="12"
                  aria-label="Add Ticker"
                />
                <button type="submit" class="overview-add-btn" id="overviewAddBtn">Add</button>
              </form>
              <button type="button" class="overview-refresh-btn" id="overviewRefreshBtn" title="Refresh Market Charts">↻</button>
            </div>
          </div>
        </div>

        <!-- 2x2 Responsive Candlestick Grid -->
        <div class="overview-charts-grid" id="overviewChartsGrid"></div>

        <!-- Integrated SPX Quant Levels -->
        <section class="overview-section" id="overviewLevelsSection">
          <div id="overviewLevelsMount"></div>
        </section>

        <!-- Integrated Economic Events -->
        <section class="overview-section" id="overviewMacroSection">
          <div id="overviewMacroMount"></div>
        </section>
      </div>
    `;

    this.renderTickerChips();
    this.bindEvents();

    const levelsMount = this.container.querySelector('#overviewLevelsMount');
    if (levelsMount) {
      this.levelsView.render(levelsMount);
    }

    const macroMount = this.container.querySelector('#overviewMacroMount');
    if (macroMount) {
      this.macroView.render(macroMount);
    }

    this.loadCharts();
  }

  renderTickerChips() {
    const list = this.container ? this.container.querySelector('#overviewChipsList') : null;
    if (!list) return;

    list.innerHTML = this.tickers.map((ticker) => `
      <span class="overview-ticker-chip" data-ticker="${ticker}">
        <span class="chip-symbol">${ticker}</span>
        ${this.tickers.length > 1 ? `<button type="button" class="chip-remove-btn" data-remove="${ticker}" aria-label="Remove ${ticker}">&times;</button>` : ''}
      </span>
    `).join('');

    list.querySelectorAll('.chip-remove-btn').forEach((btn) => {
      btn.addEventListener('click', (e) => {
        const target = e.currentTarget.getAttribute('data-remove');
        this.removeTicker(target);
      });
    });
  }

  bindEvents() {
    if (!this.container) return;

    const refreshBtn = this.container.querySelector('#overviewRefreshBtn');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => this.loadCharts());
    }

    const addForm = this.container.querySelector('#overviewAddForm');
    const addInput = this.container.querySelector('#overviewAddInput');
    if (addForm && addInput) {
      addForm.addEventListener('submit', (e) => {
        e.preventDefault();
        this.addTicker(addInput.value);
        addInput.value = '';
      });
    }
  }

  addTicker(rawTicker) {
    const clean = String(rawTicker || '').trim().toUpperCase();
    if (!clean || !/^[A-Z0-9^.=_-]{1,12}$/.test(clean)) return;
    if (this.tickers.includes(clean)) return;
    if (this.tickers.length >= MAX_TICKERS) return;

    this.tickers.push(clean);
    this.saveTickers();
    this.renderTickerChips();
    this.loadCharts();
  }

  removeTicker(ticker) {
    if (this.tickers.length <= 1) return;
    this.tickers = this.tickers.filter((t) => t !== ticker);
    this.saveTickers();
    this.renderTickerChips();
    this.loadCharts();
  }

  destroyCharts() {
    this.charts.forEach((chart) => {
      if (chart && typeof chart.destroy === 'function') {
        chart.destroy();
      }
    });
    this.charts.clear();
  }

  async handleTickerTimeframeChange(ticker, nextTf) {
    this.tickerTimeframes[ticker] = nextTf;
    this.saveTimeframes();
    const chart = this.charts.get(ticker);
    if (!chart) return;

    try {
      const qs = new URLSearchParams({ tickers: ticker, timeframe: nextTf });
      const resp = await fetchWithAuth(`/api/market/candles?${qs.toString()}`);
      if (!resp || !resp.ok) return;
      const data = await resp.json();
      const item = Array.isArray(data.results) ? data.results[0] : null;
      if (!item) return;

      const isSpxIntraday = ticker === 'SPX' && nextTf === 'intraday';
      const levels = isSpxIntraday && this.spxLevelsData ? (this.spxLevelsData.levels || []) : [];
      const spot = isSpxIntraday && this.spxLevelsData && this.spxLevelsData.spot_price != null
        ? this.spxLevelsData.spot_price
        : item.spot_price;

      const extQuote = (item.ext_session && item.ext_price != null)
        ? {
            session: item.ext_session,
            price: item.ext_price,
            change: item.ext_change,
            change_pct: item.ext_change_pct
          }
        : null;

      chart.updateData({
        ticker,
        timeframe: nextTf,
        showVwap: nextTf === 'intraday',
        candles: item.candles || [],
        levels,
        spot_price: spot,
        ext_quote: extQuote,
        as_of_date: item.as_of_date || ''
      });
    } catch (err) {
      console.warn(`[OverviewView] Failed switching ${ticker} to ${nextTf}:`, err);
    }
  }

  async loadCharts() {
    const grid = this.container ? this.container.querySelector('#overviewChartsGrid') : null;
    if (!grid || this.tickers.length === 0) return;

    this.isLoading = true;
    this.destroyCharts();

    grid.innerHTML = this.tickers.map((t) => {
      const tf = this.getTickerTimeframe(t);
      return `
        <div class="overview-chart-slot" id="overviewSlot_${t.replace(/[^A-Z0-9]/g, '_')}">
          <div class="candlestick-loading-placeholder">
            <div class="candlestick-pulse-spinner"></div>
            <span>Loading ${t} (${tf === 'daily' ? '1D' : '5m'})...</span>
          </div>
        </div>
      `;
    }).join('');

    try {
      const intradayTickers = this.tickers.filter((t) => this.getTickerTimeframe(t) === 'intraday');
      const dailyTickers = this.tickers.filter((t) => this.getTickerTimeframe(t) === 'daily');

      const fetches = [];
      if (intradayTickers.length > 0) {
        const qs = new URLSearchParams({ tickers: intradayTickers.join(','), timeframe: 'intraday' });
        fetches.push(fetchWithAuth(`/api/market/candles?${qs.toString()}`).then(async (r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const d = await r.json();
          return (d.results || []).map((item) => ({ ...item, _tf: 'intraday' }));
        }));
      }
      if (dailyTickers.length > 0) {
        const qs = new URLSearchParams({ tickers: dailyTickers.join(','), timeframe: 'daily' });
        fetches.push(fetchWithAuth(`/api/market/candles?${qs.toString()}`).then(async (r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          const d = await r.json();
          return (d.results || []).map((item) => ({ ...item, _tf: 'daily' }));
        }));
      }

      const batches = await Promise.all(fetches);
      const results = batches.flat();

      for (const item of results) {
        const tf = item._tf || this.getTickerTimeframe(item.ticker);
        const slotId = `overviewSlot_${item.ticker.replace(/[^A-Z0-9]/g, '_')}`;
        const slot = grid.querySelector(`#${slotId}`);
        if (!slot) continue;
        slot.innerHTML = '';

        const isSpxIntraday = item.ticker === 'SPX' && tf === 'intraday';
        const levels = isSpxIntraday && this.spxLevelsData ? (this.spxLevelsData.levels || []) : [];
        const spot = isSpxIntraday && this.spxLevelsData && this.spxLevelsData.spot_price != null
          ? this.spxLevelsData.spot_price
          : item.spot_price;

        const extQuote = (item.ext_session && item.ext_price != null)
          ? {
              session: item.ext_session,
              price: item.ext_price,
              change: item.ext_change,
              change_pct: item.ext_change_pct
            }
          : null;

        const chart = new CandlestickChart(slot, {
          ticker: item.ticker,
          timeframe: tf,
          showVwap: tf === 'intraday',
          candles: item.candles || [],
          levels,
          spot_price: spot,
          ext_quote: extQuote,
          as_of_date: item.as_of_date || '',
          onTimeframeChange: (nextTf) => this.handleTickerTimeframeChange(item.ticker, nextTf)
        });
        this.charts.set(item.ticker, chart);
      }
    } catch (err) {
      grid.innerHTML = `
        <div class="candlestick-card fallback" style="grid-column: 1 / -1;">
          <div class="candlestick-empty-overlay">
            <div class="candlestick-empty-icon">&#128200;</div>
            <div class="candlestick-empty-title">Market Charts Unavailable</div>
            <div class="candlestick-empty-desc">Unable to load market data (${err.message}).</div>
          </div>
        </div>
      `;
    } finally {
      this.isLoading = false;
    }
  }
}
