import { fetchWithAuth } from '../state.js?v=30';

export function formatMacroEtTimestamp(timestampStr) {
  if (!timestampStr) return '';
  try {
    const dt = new Date(timestampStr);
    if (isNaN(dt.getTime())) return '';
    const datePart = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York',
      month: 'short',
      day: '2-digit'
    }).format(dt);
    const timePart = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/New_York',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false
    }).format(dt);
    return `${datePart}, ${timePart} ET`;
  } catch {
    return '';
  }
}

export class MacroView {
  constructor() {
    this.container = null;
    this.currentEvents = [];
    this.currencyFilter = 'USD'; // 'ALL' | 'USD' | 'EUR' | 'GBP' | 'JPY'
    this.impactFilter = 'HIGH';  // 'ALL' | 'HIGH'
    this.isLoading = false;
    this.pollInterval = null;
  }

  render(container) {
    this.container = container;
    this.container.innerHTML = `
      <div class="macro-view-container">
        <!-- Top Controls Header -->
        <div class="macro-header-bar">
          <div class="macro-title-group">
            <span class="macro-badge-icon">🌐</span>
            <h1 class="macro-title">Macroeconomic Events</h1>
            <span class="macro-session-tag">
              <span class="status-dot dot-live"></span>
              <span class="tag-text" id="macroEventCountTag">0 EVENTS</span>
            </span>
          </div>

          <div class="macro-controls-group">
            <button type="button" class="macro-refresh-btn" id="macroRefreshBtn" title="Refresh Economic Calendar">↻</button>
          </div>
        </div>

        <!-- Decoupled Currency & Impact Filter Bars -->
        <div class="macro-filter-bar macro-dual-filters">
          <div class="macro-filter-group" id="macroCurrencyFilters" role="group" aria-label="Currency Filter">
            <button type="button" class="macro-filter-chip" data-currency="ALL">All</button>
            <button type="button" class="macro-filter-chip active" data-currency="USD">🇺🇸 USD</button>
            <button type="button" class="macro-filter-chip" data-currency="EUR">🇪🇺 EUR</button>
            <button type="button" class="macro-filter-chip" data-currency="GBP">🇬🇧 GBP</button>
            <button type="button" class="macro-filter-chip" data-currency="JPY">🇯🇵 JPY</button>
          </div>
          <div class="macro-filter-group" id="macroImpactFilters" role="group" aria-label="Impact Filter">
            <button type="button" class="macro-filter-chip" data-impact="ALL">All Impact</button>
            <button type="button" class="macro-filter-chip filter-high active" data-impact="HIGH">🔥 High Impact</button>
          </div>
        </div>

        <!-- Event Cards Accordion Feed -->
        <div class="macro-events-feed" id="macroEventsFeed">
          <div class="macro-empty-state">Loading macroeconomic calendar...</div>
        </div>
      </div>
    `;

    this.bindEvents();
    this.loadEvents();
    this.startPolling();
  }

  bindEvents() {
    const refreshBtn = this.container.querySelector('#macroRefreshBtn');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => this.loadEvents(true));
    }

    const currencyChips = this.container.querySelectorAll('#macroCurrencyFilters .macro-filter-chip');
    currencyChips.forEach(chip => {
      chip.addEventListener('click', (e) => {
        currencyChips.forEach(c => c.classList.remove('active'));
        e.currentTarget.classList.add('active');
        this.currencyFilter = e.currentTarget.getAttribute('data-currency') || 'ALL';
        this.renderEventCards();
      });
    });

    const impactChips = this.container.querySelectorAll('#macroImpactFilters .macro-filter-chip');
    impactChips.forEach(chip => {
      chip.addEventListener('click', (e) => {
        impactChips.forEach(c => c.classList.remove('active'));
        e.currentTarget.classList.add('active');
        this.impactFilter = e.currentTarget.getAttribute('data-impact') || 'ALL';
        this.renderEventCards();
      });
    });
  }

  startPolling() {
    if (this.pollInterval) clearInterval(this.pollInterval);
    this.pollInterval = setInterval(() => {
      this.loadEvents(false);
    }, 300000); // 5 minutes
  }

  stopPolling() {
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
      this.pollInterval = null;
    }
  }

  async loadEvents(force = false) {
    if (this.isLoading) return;
    this.isLoading = true;

    const refreshBtn = this.container?.querySelector('#macroRefreshBtn');
    if (refreshBtn) refreshBtn.classList.add('spin');

    try {
      const resp = await fetchWithAuth('/api/economic-events?limit=100');
      if (resp && resp.ok) {
        const data = await resp.json();
        this.currentEvents = data.events || [];
        this.renderEventCards();
      } else {
        const feed = this.container?.querySelector('#macroEventsFeed');
        if (feed) feed.innerHTML = `<div class="macro-error-state">Failed to load economic calendar.</div>`;
      }
    } catch (err) {
      console.error('Error loading macro events:', err);
      const feed = this.container?.querySelector('#macroEventsFeed');
      if (feed) feed.innerHTML = `<div class="macro-error-state">Network error loading events.</div>`;
    } finally {
      this.isLoading = false;
      if (refreshBtn) refreshBtn.classList.remove('spin');
    }
  }

  getFilteredEvents() {
    return (this.currentEvents || []).filter(e => {
      if (this.currencyFilter !== 'ALL' && (e.country || '').toUpperCase() !== this.currencyFilter) {
        return false;
      }
      if (this.impactFilter === 'HIGH' && (e.impact_tier || '').toLowerCase() !== 'high') {
        return false;
      }
      return true;
    });
  }

  formatCountdown(timestampStr) {
    if (!timestampStr) return 'UPCOMING';
    const eventTime = new Date(timestampStr).getTime();
    const now = Date.now();
    const diffMs = eventTime - now;

    if (diffMs <= 0) return 'RELEASED';

    const diffHours = Math.floor(diffMs / (1000 * 60 * 60));
    const diffDays = Math.floor(diffHours / 24);

    if (diffDays > 0) return `in ${diffDays}d ${diffHours % 24}h`;
    if (diffHours > 0) return `in ${diffHours}h`;
    const diffMins = Math.floor(diffMs / (1000 * 60));
    return `in ${diffMins}m`;
  }

  getCountryFlag(country) {
    const map = {
      USD: '🇺🇸',
      EUR: '🇪🇺',
      GBP: '🇬🇧',
      JPY: '🇯🇵',
      CAD: '🇨🇦',
      AUD: '🇦🇺',
      NZD: '🇳🇿',
      CHF: '🇨🇭',
      CNY: '🇨🇳',
      BRL: '🇧🇷'
    };
    return map[(country || '').toUpperCase()] || '🌐';
  }

  renderEventCards() {
    const feed = this.container?.querySelector('#macroEventsFeed');
    const countTag = this.container?.querySelector('#macroEventCountTag');
    if (!feed) return;

    const filtered = this.getFilteredEvents();
    if (countTag) countTag.textContent = `${filtered.length} EVENTS`;

    if (filtered.length === 0) {
      feed.innerHTML = `<div class="macro-empty-state">No events matching ${this.currencyFilter} · ${this.impactFilter} filter.</div>`;
      return;
    }

    feed.innerHTML = '';
    filtered.forEach((ev, idx) => {
      const card = document.createElement('div');
      const tier = (ev.impact_tier || 'Low').toLowerCase();
      card.className = `macro-event-card tier-${tier}`;
      card.id = `macroCard_${ev.event_id || idx}`;

      const flag = this.getCountryFlag(ev.country);
      const countdown = this.formatCountdown(ev.event_timestamp);
      const isReleased = Boolean(ev.actual);
      const tsFormatted = formatMacroEtTimestamp(ev.event_timestamp);

      card.innerHTML = `
        <div class="macro-card-header">
          <div class="macro-card-left">
            <span class="macro-flag">${flag}</span>
            <div class="macro-info-col">
              <span class="macro-card-title">${ev.title || 'Untitled Event'}</span>
              <span class="macro-card-ts">${tsFormatted}</span>
            </div>
          </div>
          <div class="macro-card-right">
            <span class="macro-tier-badge tier-${tier}">${ev.impact_tier || 'Low'}</span>
            <span class="macro-countdown-badge ${isReleased ? 'badge-released' : ''}">${countdown}</span>
          </div>
        </div>

        <div class="macro-card-metrics">
          <div class="metric-pill">
            <span class="metric-label">FORECAST</span>
            <span class="metric-val">${ev.forecast || '--'}</span>
          </div>
          <div class="metric-pill">
            <span class="metric-label">PREVIOUS</span>
            <span class="metric-val">${ev.previous || '--'}</span>
          </div>
          <div class="metric-pill">
            <span class="metric-label">ACTUAL</span>
            <span class="metric-val ${isReleased ? 'val-highlight' : ''}">${ev.actual || 'PENDING'}</span>
          </div>
        </div>

        <div class="macro-card-body">
          <div class="macro-summary-text">${ev.synthetic_summary || 'No summary available.'}</div>
        </div>
      `;

      // Toggle accordion expansion on card header click
      card.querySelector('.macro-card-header').addEventListener('click', () => {
        card.classList.toggle('expanded');
      });

      feed.appendChild(card);
    });
  }
}
