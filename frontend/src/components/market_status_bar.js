import { AppState, fetchWithAuth } from '../state.js?v=30';

export function getMarketSessionStatus(now = new Date()) {
  try {
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York',
      hour: '2-digit',
      minute: '2-digit',
      weekday: 'short',
      hour12: false
    });
    const parts = formatter.formatToParts(now);
    const map = {};
    for (const p of parts) map[p.type] = p.value;

    const weekday = map.weekday;
    const hour = parseInt(map.hour, 10) % 24;
    const minute = parseInt(map.minute, 10);
    const totalMins = hour * 60 + minute;
    const isWeekend = weekday === 'Sat' || weekday === 'Sun';

    if (isWeekend) {
      return { session: 'CLOSED', label: 'CLOSED', isActive: false };
    }
    if (totalMins >= 570 && totalMins < 960) {
      return { session: 'RTH', label: 'RTH LIVE', isActive: true };
    }
    if (totalMins >= 240 && totalMins < 570) {
      return { session: 'PRE', label: 'PRE-MKT', isActive: true };
    }
    if (totalMins >= 960 && totalMins < 1200) {
      return { session: 'AH', label: 'AFTER HRS', isActive: true };
    }
    return { session: 'CLOSED', label: 'CLOSED', isActive: false };
  } catch {
    return { session: 'CLOSED', label: 'CLOSED', isActive: false };
  }
}

export function formatEtTime(isoStr) {
  if (!isoStr) return '';
  try {
    const dt = new Date(isoStr);
    if (isNaN(dt.getTime())) return '';
    return new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false
    }).format(dt) + ' ET';
  } catch {
    return '';
  }
}

export function formatMacroCountdown(isoStr, nowMs = Date.now()) {
  if (!isoStr) return '';
  const targetMs = new Date(isoStr).getTime();
  if (isNaN(targetMs)) return '';
  const diffMs = targetMs - nowMs;
  if (diffMs <= 0) return 'NOW';

  const totalMins = Math.floor(diffMs / 60000);
  const days = Math.floor(totalMins / (60 * 24));
  const hours = Math.floor((totalMins % (60 * 24)) / 60);
  const mins = totalMins % 60;

  if (days > 0) return `in ${days}d ${hours}h`;
  if (hours > 0) return `in ${hours}h ${mins}m`;
  return `in ${mins}m`;
}

export function findNextHighImpactEvent(events, nowMs = Date.now()) {
  if (!Array.isArray(events) || events.length === 0) return null;
  const upcoming = events
    .filter((ev) => {
      if (!ev || !ev.event_timestamp) return false;
      const tier = String(ev.impact_tier || '').toLowerCase();
      const ctry = String(ev.country || '').toUpperCase();
      if (ctry && ctry !== 'USD') return false;
      if (tier && tier !== 'high') return false;
      const ts = new Date(ev.event_timestamp).getTime();
      return !isNaN(ts) && ts > nowMs;
    })
    .sort((a, b) => new Date(a.event_timestamp).getTime() - new Date(b.event_timestamp).getTime());
  return upcoming[0] || null;
}

export const BANNER_TICKERS = ['SPX', 'QQQ', 'VIX', 'BTC'];

export class MarketStatusBar {
  constructor(container) {
    this.container = container;
    this.quotes = { SPX: null, QQQ: null, VIX: null, BTC: null };
    this.nextEvent = null;
    this.quoteTimer = null;
    this.macroTimer = null;
    this.tickTimer = null;
    this._onVisibility = null;
    this.render();
  }

  render() {
    if (!this.container) return;
    const sess = getMarketSessionStatus();
    const sessCls = `sess-${sess.session.toLowerCase()}`;

    const tapeHtml = BANNER_TICKERS.map((sym) => this.formatQuoteChip(sym, this.quotes[sym])).join('');
    const macroHtml = this.formatMacroChip(this.nextEvent);

    this.container.innerHTML = `
      <div class="msb-left">
        <span class="msb-session-pill ${sessCls}" title="US Equities Session (ET)">
          <span class="msb-dot"></span>
          <span>${sess.label}</span>
        </span>
        <div class="msb-tape">
          ${tapeHtml}
        </div>
      </div>
      <div class="msb-right">
        ${macroHtml}
      </div>
    `;

    const macroBtn = this.container.querySelector('#msbMacroBtn');
    if (macroBtn) {
      macroBtn.addEventListener('click', () => {
        if (window.quantApp?.tabManager) {
          window.quantApp.tabManager.switchTab('overview');
          setTimeout(() => {
            const el = document.getElementById('overviewMacroSection');
            if (el && typeof el.scrollIntoView === 'function') {
              el.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }
          }, 80);
        }
      });
    }
  }

  formatQuoteChip(symbol, q) {
    if (!q || typeof q.price !== 'number') {
      return `<span class="msb-quote"><span class="msb-sym">${symbol}</span> <span class="msb-price">--</span></span>`;
    }
    const isBtc = symbol === 'BTC';
    const priceStr = isBtc
      ? `$${Math.round(q.price).toLocaleString('en-US')}`
      : q.price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    let chgHtml = '';
    if (typeof q.change_pct === 'number' && !isNaN(q.change_pct)) {
      const sign = q.change_pct > 0 ? '+' : '';
      const cls = q.change_pct > 0 ? 'bull' : q.change_pct < 0 ? 'bear' : 'flat';
      chgHtml = `<span class="msb-chg ${cls}">${sign}${q.change_pct.toFixed(1)}%</span>`;
    }
    return `<span class="msb-quote"><span class="msb-sym">${symbol}</span> <span class="msb-price">${priceStr}</span>${chgHtml}</span>`;
  }

  formatMacroChip(ev) {
    if (!ev) {
      return `<button type="button" id="msbMacroBtn" class="msb-macro-btn empty" title="View Macroeconomic Calendar">USD MACRO: CLEAR</button>`;
    }
    const etTime = formatEtTime(ev.event_timestamp);
    const countdown = formatMacroCountdown(ev.event_timestamp);
    const title = String(ev.title || 'Macro').slice(0, 28);
    return `
      <button type="button" id="msbMacroBtn" class="msb-macro-btn" title="${ev.title || ''} (${etTime})">
        <span class="msb-macro-tag">NEXT USD</span>
        <span class="msb-macro-title">${title}</span>
        <span class="msb-macro-time">${etTime} · <strong>${countdown}</strong></span>
      </button>
    `;
  }

  start() {
    this.stop();
    if (!AppState.getSessionToken()) return;

    this.fetchQuotes();
    this.fetchMacro();

    this.quoteTimer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      this.fetchQuotes();
    }, 60000);

    this.macroTimer = setInterval(() => {
      if (typeof document !== 'undefined' && document.hidden) return;
      this.fetchMacro();
    }, 300000);

    this.tickTimer = setInterval(() => {
      this.render();
    }, 30000);

    if (typeof document !== 'undefined' && !this._onVisibility) {
      this._onVisibility = () => {
        if (!document.hidden && AppState.getSessionToken()) {
          this.fetchQuotes();
          this.render();
        }
      };
      document.addEventListener('visibilitychange', this._onVisibility);
    }
  }

  stop() {
    if (this.quoteTimer) clearInterval(this.quoteTimer);
    if (this.macroTimer) clearInterval(this.macroTimer);
    if (this.tickTimer) clearInterval(this.tickTimer);
    this.quoteTimer = null;
    this.macroTimer = null;
    this.tickTimer = null;
  }

  async fetchQuotes() {
    try {
      const resp = await fetchWithAuth(`/api/market/candles?tickers=${BANNER_TICKERS.join(',')}&timeframe=intraday`);
      if (!resp || !resp.ok) return;
      const data = await resp.json();
      const results = Array.isArray(data.results) ? data.results : [];
      for (const item of results) {
        const sym = String(item.ticker || '').toUpperCase();
        if (!BANNER_TICKERS.includes(sym)) continue;
        const candles = Array.isArray(item.candles) ? item.candles : [];
        const lastClose = candles.length > 0 ? Number(candles[candles.length - 1].close) : null;
        const firstOpen = candles.length > 0 ? Number(candles[0].open) : null;
        const price = item.spot_price != null ? Number(item.spot_price) : lastClose;
        let changePct = item.session_change_pct != null ? Number(item.session_change_pct) : null;
        if (changePct === null && price != null && firstOpen != null && firstOpen > 0) {
          changePct = ((price - firstOpen) / firstOpen) * 100;
        }
        if (price != null && !isNaN(price)) {
          this.quotes[sym] = { price, change_pct: changePct };
        }
      }
      this.render();
    } catch {
      // Non-critical header tape failure
    }
  }

  async fetchMacro() {
    try {
      const resp = await fetchWithAuth('/api/economic-events?country=USD&min_impact=High&limit=15');
      if (!resp || !resp.ok) return;
      const data = await resp.json();
      this.nextEvent = findNextHighImpactEvent(data.events || []);
      this.render();
    } catch {
      // Non-critical header macro failure
    }
  }
}
