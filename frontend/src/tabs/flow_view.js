import { fetchWithAuth } from '../state.js?v=30';
import { renderMarkdown } from '../components/message_renderer.js';

export class FlowView {
  constructor() {
    this.container = null;
    this.currentData = null;
    this.selectedDate = null;
    this.availableDates = [];
    this.activeDuration = '3d'; // '3d' | '1w'
    this.activeViewMode = 'rankings'; // 'rankings' | 'clusters'
    this.activeHurdle = 500000;
    this.clustersData = null;
    this.isLoadingClusters = false;
    this.dailyTapeData = null;
    this.isLoadingDailyTape = false;
    this.isLoading = false;
    this.isStreaming = false;
    this.streamAbortController = null;
  }

  render(container) {
    this.container = container;
    this.container.innerHTML = `
      <div class="flow-view-container">
        <!-- Top Controls & Session Header Bar -->
        <div class="flow-header-bar">
          <div class="flow-title-group">
            <span class="flow-badge-icon">🌊</span>
            <h1 class="flow-title">Options Flow Aggregate</h1>
            <span class="flow-session-tag" id="flowSessionTag">
              <span class="status-dot dot-live"></span>
              <span class="tag-text" id="flowSessionText">LOADING SESSIONS...</span>
            </span>
          </div>

          <div class="flow-controls-group">
            <!-- Session Stepper & Date Select -->
            <div class="flow-session-stepper" id="flowSessionStepper">
              <button type="button" class="flow-step-btn" id="flowPrevBtn" title="Previous Session (Older)">◄ Prev</button>
              <select class="flow-date-select" id="flowDateSelect" aria-label="Select Flow Session">
                <option value="">Latest Session</option>
              </select>
              <button type="button" class="flow-step-btn" id="flowNextBtn" title="Next Session (Newer)" disabled>Next ►</button>
            </div>

            <div class="flow-mode-toggle" id="flowModeToggle">
              <button type="button" class="flow-mode-btn active" data-mode="rankings">Rankings</button>
              <button type="button" class="flow-mode-btn" data-mode="tape">Daily Tape &amp; OI</button>
              <button type="button" class="flow-mode-btn" data-mode="clusters">Thematic Clusters</button>
            </div>
            <div class="flow-duration-toggle" id="flowDurationToggle">
              <button type="button" class="flow-duration-btn active" data-duration="3d">3 Days</button>
              <button type="button" class="flow-duration-btn" data-duration="1w">1 Week</button>
            </div>
            <button type="button" class="flow-refresh-btn" id="flowRefreshBtn" title="Reload Flow Aggregates">↻</button>
          </div>
        </div>

        <!-- Flow Hero Panel: Synergized Flow Synthesis -->
        <div class="flow-panel-hero" id="flowPanelHero">
          <div class="flow-hero-header">
            <div class="flow-hero-title-group">
              <span class="status-dot dot-live pulse"></span>
              <h3 class="flow-hero-title">Notable Flow Synthesis</h3>
            </div>
            <span class="flow-hero-session-date" id="flowHeroDate">SESSION: RESOLVING...</span>
          </div>
          <div class="synthesis-content-box" id="flowSynthesisMarkdown">
            <div class="cockpit-loading-block">
              <div class="typing-indicator"><span></span><span></span><span></span></div>
              <span class="loading-label">Synthesizing institutional flow thesis across market sessions...</span>
            </div>
          </div>
        </div>

        <!-- Info Ribbon with Included Dates -->
        <div class="flow-info-ribbon">
          <span>📅 Sessions: <strong class="flow-info-dates" id="flowDatesText">Resolving market days...</strong></span>
        </div>

        <!-- 3 Primary Ranking Sections Grid -->
        <div class="flow-sections-grid" id="flowSectionsGrid">
          
          <!-- Section 1: Top Bullish by Premium Spent -->
          <div class="flow-card card-premium" id="cardTopPremium">
            <div class="flow-card-header">
              <div class="flow-card-title-group">
                <span class="flow-card-icon">💰</span>
                <h3 class="flow-card-title">Top Bullish Premium</h3>
              </div>
              <span class="flow-card-badge badge-gold">TOP 5</span>
            </div>
            <div class="flow-table-wrapper">
              <table class="flow-table">
                <thead>
                  <tr>
                    <th style="width: 40px;">#</th>
                    <th>TICKER</th>
                    <th>PREMIUM SPENT</th>
                    <th>HITS</th>
                    <th>DAYS</th>
                  </tr>
                </thead>
                <tbody id="flowBodyPremium">
                  <tr><td colspan="5" class="flow-empty-state">Loading premium flow...</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Section 2: Top Bullish by Contract Hits -->
          <div class="flow-card card-bullish" id="cardTopBullish">
            <div class="flow-card-header">
              <div class="flow-card-title-group">
                <span class="flow-card-icon">🐂</span>
                <h3 class="flow-card-title">Top Bullish Contracts</h3>
              </div>
              <span class="flow-card-badge badge-green">TOP 5</span>
            </div>
            <div class="flow-table-wrapper">
              <table class="flow-table">
                <thead>
                  <tr>
                    <th style="width: 40px;">#</th>
                    <th>TICKER</th>
                    <th>BULLISH HITS</th>
                    <th>PREMIUM</th>
                    <th>DAYS</th>
                  </tr>
                </thead>
                <tbody id="flowBodyBullish">
                  <tr><td colspan="5" class="flow-empty-state">Loading bullish contracts...</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Section 3: Top Bearish by Premium Spent -->
          <div class="flow-card card-bearish-premium" id="cardTopBearishPremium">
            <div class="flow-card-header">
              <div class="flow-card-title-group">
                <span class="flow-card-icon">🩸</span>
                <h3 class="flow-card-title">Top Bearish Premium</h3>
              </div>
              <span class="flow-card-badge badge-blood">TOP 5</span>
            </div>
            <div class="flow-table-wrapper">
              <table class="flow-table">
                <thead>
                  <tr>
                    <th style="width: 40px;">#</th>
                    <th>TICKER</th>
                    <th>PREMIUM SPENT</th>
                    <th>HITS</th>
                    <th>DAYS</th>
                  </tr>
                </thead>
                <tbody id="flowBodyBearishPremium">
                  <tr><td colspan="5" class="flow-empty-state">Loading bearish premium flow...</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Section 4: Top Bearish by Contract Hits -->
          <div class="flow-card card-bearish" id="cardTopBearish">
            <div class="flow-card-header">
              <div class="flow-card-title-group">
                <span class="flow-card-icon">🐻</span>
                <h3 class="flow-card-title">Top Bearish Contracts</h3>
              </div>
              <span class="flow-card-badge badge-red">TOP 5</span>
            </div>
            <div class="flow-table-wrapper">
              <table class="flow-table">
                <thead>
                  <tr>
                    <th style="width: 40px;">#</th>
                    <th>TICKER</th>
                    <th>BEARISH HITS</th>
                    <th>PREMIUM</th>
                    <th>DAYS</th>
                  </tr>
                </thead>
                <tbody id="flowBodyBearish">
                  <tr><td colspan="5" class="flow-empty-state">Loading bearish contracts...</td></tr>
                </tbody>
              </table>
            </div>
          </div>

          <!-- Section 5: Top Net Premium (Bull vs Bear Split) -->
          <div class="flow-card card-net-premium" id="cardTopNetPremium">
            <div class="flow-card-header">
              <div class="flow-card-title-group">
                <span class="flow-card-icon">⚖️</span>
                <h3 class="flow-card-title">Top Net Premium (Bull vs Bear)</h3>
              </div>
              <span class="flow-card-badge badge-gold">TOP 10</span>
            </div>
            <div class="flow-table-wrapper">
              <table class="flow-table">
                <thead>
                  <tr>
                    <th style="width: 34px;">#</th>
                    <th>TICKER</th>
                    <th>NET PREM</th>
                    <th>BULL</th>
                    <th>BEAR</th>
                    <th>DAYS</th>
                  </tr>
                </thead>
                <tbody id="flowBodyNetPremium">
                  <tr><td colspan="6" class="flow-empty-state">Loading net premium flow...</td></tr>
                </tbody>
              </table>
            </div>
          </div>

        </div>

        <!-- Daily Flow Tape & Large OI Changes Container -->
        <div class="flow-daily-tape-container" id="flowDailyTapeContainer" style="display: none;">
          <div class="flow-daily-tape-grid" id="flowDailyTapeGrid">
            <div class="flow-card card-bullish" id="cardTapeCallsBought">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">📈</span>
                  <h3 class="flow-card-title">Calls Bought</h3>
                </div>
                <span class="flow-card-badge badge-green" id="badgeCallsBought">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>PREMIUM</th></tr></thead>
                  <tbody id="tapeCallsBought"><tr><td colspan="4" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>

            <div class="flow-card card-bullish" id="cardTapePutsSold">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">🛡️</span>
                  <h3 class="flow-card-title">Puts Sold</h3>
                </div>
                <span class="flow-card-badge badge-green" id="badgePutsSold">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>PREMIUM</th></tr></thead>
                  <tbody id="tapePutsSold"><tr><td colspan="4" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>

            <div class="flow-card card-bearish" id="cardTapePutsBought">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">📉</span>
                  <h3 class="flow-card-title">Puts Bought</h3>
                </div>
                <span class="flow-card-badge badge-red" id="badgePutsBought">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>PREMIUM</th></tr></thead>
                  <tbody id="tapePutsBought"><tr><td colspan="4" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>

            <div class="flow-card card-bearish" id="cardTapeCallsSold">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">🚧</span>
                  <h3 class="flow-card-title">Calls Sold</h3>
                </div>
                <span class="flow-card-badge badge-red" id="badgeCallsSold">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>PREMIUM</th></tr></thead>
                  <tbody id="tapeCallsSold"><tr><td colspan="4" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>

            <div class="flow-card card-premium" id="cardTapeOiIncrease">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">🟢</span>
                  <h3 class="flow-card-title">Large OI Increase</h3>
                </div>
                <span class="flow-card-badge badge-green" id="badgeOiIncrease">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>IOI</th><th>DAY %</th><th>ALL %</th></tr></thead>
                  <tbody id="tapeOiIncrease"><tr><td colspan="6" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>

            <div class="flow-card card-bearish-premium" id="cardTapeOiDecrease">
              <div class="flow-card-header">
                <div class="flow-card-title-group">
                  <span class="flow-card-icon">🔴</span>
                  <h3 class="flow-card-title">Large OI Decrease</h3>
                </div>
                <span class="flow-card-badge badge-blood" id="badgeOiDecrease">0</span>
              </div>
              <div class="flow-table-wrapper">
                <table class="flow-table">
                  <thead><tr><th>TICKER</th><th>STRIKE</th><th>EXP</th><th>IOI</th><th>DAY %</th><th>ALL %</th></tr></thead>
                  <tbody id="tapeOiDecrease"><tr><td colspan="6" class="flow-empty-state">Loading...</td></tr></tbody>
                </table>
              </div>
            </div>
          </div>
        </div>

        <!-- Thematic Semantic Flow Clusters Container -->
        <div class="flow-clusters-container" id="flowClustersContainer" style="display: none;">
          <div class="clusters-controls-bar">
            <div class="clusters-title-group">
              <span class="clusters-title-badge">10-K AI EMBEDDINGS</span>
              <span class="clusters-subtitle">Institutional flow grouped by SEC Form 10-K business model & macro risk vectors</span>
            </div>
            <div class="clusters-hurdle-group">
              <span class="clusters-hurdle-label">Min Premium:</span>
              <div class="clusters-hurdle-toggle" id="clustersHurdleToggle">
                <button type="button" class="clusters-hurdle-btn active" data-hurdle="500000">$500K</button>
                <button type="button" class="clusters-hurdle-btn" data-hurdle="1000000">$1.0M</button>
                <button type="button" class="clusters-hurdle-btn" data-hurdle="2500000">$2.5M</button>
              </div>
            </div>
          </div>
          <div class="clusters-cards-grid" id="clustersCardsGrid">
            <div class="flow-empty-state">Loading thematic flow clusters...</div>
          </div>
        </div>
      </div>
    `;

    this.bindEvents();
    this.loadFlowData();
  }

  bindEvents() {
    if (!this.container) return;

    // Session Stepper Controls (◄ Prev / Next ►)
    const prevBtn = this.container.querySelector('#flowPrevBtn');
    if (prevBtn) {
      prevBtn.addEventListener('click', () => {
        this.stepSession(-1);
      });
    }

    const nextBtn = this.container.querySelector('#flowNextBtn');
    if (nextBtn) {
      nextBtn.addEventListener('click', () => {
        this.stepSession(1);
      });
    }

    // Session Date Select Dropdown
    const dateSelect = this.container.querySelector('#flowDateSelect');
    if (dateSelect) {
      dateSelect.addEventListener('change', (e) => {
        const val = e.target.value;
        this.onDateSelectChange(val);
      });
    }

    // Mode Switcher (Rankings vs Thematic Clusters)
    const modeBtns = this.container.querySelectorAll('#flowModeToggle .flow-mode-btn');
    modeBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        modeBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.switchViewMode(btn.dataset.mode || 'rankings');
      });
    });

    // Clusters Hurdle Switcher ($500K, $1M, $2.5M)
    const hurdleBtns = this.container.querySelectorAll('#clustersHurdleToggle .clusters-hurdle-btn');
    hurdleBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        hurdleBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.activeHurdle = parseFloat(btn.dataset.hurdle) || 500000;
        this.loadThematicClusters();
      });
    });

    // Duration Switcher (3D vs 7D)
    const toggleBtns = this.container.querySelectorAll('#flowDurationToggle .flow-duration-btn');
    toggleBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        toggleBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        this.activeDuration = btn.dataset.duration || '3d';
        this.renderActiveTables();
      });
    });

    // Refresh Button
    const refreshBtn = this.container.querySelector('#flowRefreshBtn');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => {
        if (this.activeViewMode === 'clusters') {
          this.loadThematicClusters();
        } else if (this.activeViewMode === 'tape') {
          this.loadDailyTape(this.selectedDate);
        } else {
          this.loadFlowData(this.selectedDate);
        }
      });
    }

    // Row Click Delegation for Cockpit Drill-Down
    for (const sel of ['#flowSectionsGrid', '#flowDailyTapeGrid']) {
      const grid = this.container.querySelector(sel);
      if (grid) {
        grid.addEventListener('click', (e) => {
          const tr = e.target.closest ? e.target.closest('tr[data-ticker]') : null;
          if (tr && tr.dataset.ticker) {
            this.drillDownToCockpit(tr.dataset.ticker);
          }
        });
      }
    }

    // Notable Flow Card Click Delegation for Cockpit Drill-Down
    const hero = this.container.querySelector('#flowPanelHero');
    if (hero) {
      hero.addEventListener('click', (e) => {
        const row = e.target.closest ? e.target.closest('.notable-flow-row[data-ticker]') : null;
        if (row && row.dataset.ticker) {
          this.drillDownToCockpit(row.dataset.ticker);
        }
      });
    }

    // Clusters Card Accordion & Cockpit Drill-Down Delegation
    const clustersContainer = this.container.querySelector('#flowClustersContainer');
    if (clustersContainer) {
      clustersContainer.addEventListener('click', (e) => {
        const tickerBtn = e.target.closest ? e.target.closest('.cluster-ticker-btn, [data-ticker]') : null;
        if (tickerBtn && tickerBtn.dataset.ticker) {
          if (typeof e.stopPropagation === 'function') e.stopPropagation();
          this.drillDownToCockpit(tickerBtn.dataset.ticker);
          return;
        }

        const cardHeader = e.target.closest ? e.target.closest('.cluster-card-header') : null;
        if (cardHeader) {
          const card = cardHeader.closest('.cluster-card');
          if (card) {
            const body = card.querySelector('.cluster-card-body');
            const chevron = card.querySelector('.cluster-chevron');
            const isCollapsed = card.classList.toggle('collapsed');
            if (body) {
              body.style.display = isCollapsed ? 'none' : 'block';
            }
            if (chevron) {
              chevron.textContent = isCollapsed ? '▼' : '▲';
            }
          }
        }
      });
    }
  }

  stepSession(direction) {
    if (!this.availableDates || this.availableDates.length === 0) return;

    const currDate = this.selectedDate || this.availableDates[0];
    const currIdx = this.availableDates.indexOf(currDate);

    if (direction < 0) {
      // ◄ Prev (older date -> higher index in DESC list)
      if (currIdx !== -1 && currIdx < this.availableDates.length - 1) {
        this.selectedDate = this.availableDates[currIdx + 1];
      } else if (currIdx === -1) {
        const older = this.availableDates.find(d => d < currDate);
        this.selectedDate = older || this.availableDates[this.availableDates.length - 1];
      } else {
        return; // At oldest session
      }
    } else if (direction > 0) {
      // Next ► (newer date -> lower index in DESC list)
      if (currIdx > 0) {
        this.selectedDate = this.availableDates[currIdx - 1];
      } else {
        return; // Already at latest session
      }
    }

    this.updateDateControls();
    if (this.activeViewMode === 'clusters') {
      this.loadThematicClusters();
    } else if (this.activeViewMode === 'tape') {
      this.loadDailyTape(this.selectedDate);
    } else {
      this.loadFlowData(this.selectedDate);
    }
  }

  onDateSelectChange(targetDate) {
    this.selectedDate = targetDate || null;
    this.updateDateControls();
    if (this.activeViewMode === 'clusters') {
      this.loadThematicClusters();
    } else if (this.activeViewMode === 'tape') {
      this.loadDailyTape(this.selectedDate);
    } else {
      this.loadFlowData(this.selectedDate);
    }
  }

  updateDateControls() {
    if (!this.container) return;
    const dateSelect = this.container.querySelector('#flowDateSelect');
    if (dateSelect && this.availableDates.length > 0) {
      dateSelect.value = this.selectedDate || this.availableDates[0] || '';
    }

    const prevBtn = this.container.querySelector('#flowPrevBtn');
    const nextBtn = this.container.querySelector('#flowNextBtn');

    if (this.availableDates.length > 0) {
      const activeDate = this.selectedDate || this.availableDates[0];
      const idx = this.availableDates.indexOf(activeDate);

      if (prevBtn) {
        prevBtn.disabled = (idx >= this.availableDates.length - 1);
      }
      if (nextBtn) {
        nextBtn.disabled = (idx <= 0);
      }
    }
  }

  renderDateSelect() {
    if (!this.container) return;
    const select = this.container.querySelector('#flowDateSelect');
    if (!select) return;

    if (!this.availableDates || this.availableDates.length === 0) {
      select.innerHTML = '<option value="">Latest Session</option>';
      return;
    }

    const activeDate = this.selectedDate || this.availableDates[0];
    select.innerHTML = this.availableDates.map((d, i) => {
      const label = (i === 0) ? `${d} (LATEST)` : d;
      const isSelected = d === activeDate;
      return `<option value="${d}" ${isSelected ? 'selected' : ''}>${label}</option>`;
    }).join('');
  }

  async loadFlowData(targetDate = null) {
    if (this.isLoading) return;
    this.isLoading = true;

    try {
      const dateParam = targetDate || this.selectedDate;
      const url = dateParam ? `/api/flow/aggregate?as_of_date=${encodeURIComponent(dateParam)}` : '/api/flow/aggregate';
      const res = await fetchWithAuth(url);
      if (res && res.ok) {
        const data = await res.json();
        this.currentData = data;
        if (data.available_dates && Array.isArray(data.available_dates) && data.available_dates.length > 0) {
          this.availableDates = data.available_dates;
        }
        if (data.as_of_date) {
          this.selectedDate = data.as_of_date;
        }
        this.renderDateSelect();
        this.updateDateControls();
        this.renderSessionHeader();
        this.renderActiveTables();
        if (data && data.synthesis_markdown) {
          const synthBox = this.container.querySelector('#flowSynthesisMarkdown');
          if (synthBox) {
            synthBox.innerHTML = renderMarkdown(data.synthesis_markdown);
          }
        } else {
          this.streamFlowSynthesis(this.selectedDate);
        }
      } else {
        throw new Error(`Server returned HTTP ${res?.status || 500}`);
      }
    } catch (e) {
      console.error('Failed to load options flow aggregates:', e);
      this.renderErrorState();
    } finally {
      this.isLoading = false;
    }
  }

  renderSessionHeader() {
    if (!this.container || !this.currentData) return;
    const asOf = this.currentData.as_of_date || this.currentData.latest_market_day || 'CURRENT';
    const isLatest = this.availableDates.length > 0 && asOf === this.availableDates[0];
    const sessionText = this.container.querySelector('#flowSessionText');
    if (sessionText) {
      sessionText.textContent = isLatest ? `LIVE AS OF ${asOf}` : `HISTORICAL AS OF ${asOf}`;
    }
    const sessionTag = this.container.querySelector('#flowSessionTag');
    if (sessionTag) {
      const dot = sessionTag.querySelector('.status-dot');
      if (dot) {
        dot.className = isLatest ? 'status-dot dot-live' : 'status-dot dot-stale';
      }
    }
    const heroDate = this.container.querySelector('#flowHeroDate');
    if (heroDate) {
      heroDate.textContent = `SESSION: ${asOf}`;
    }
  }

  async streamFlowSynthesis(targetDate = null) {
    if (!this.container) return;
    const synthBox = this.container.querySelector('#flowSynthesisMarkdown');
    if (!synthBox) return;

    if (this.streamAbortController) {
      this.streamAbortController.abort();
    }
    this.streamAbortController = new AbortController();

    this.isStreaming = true;
    synthBox.innerHTML = `
      <div class="cockpit-loading-block">
        <div class="typing-indicator"><span></span><span></span><span></span></div>
        <span class="loading-label">Synthesizing institutional flow thesis across market sessions...</span>
      </div>
    `;

    try {
      const asOf = targetDate || this.selectedDate || this.currentData?.as_of_date || '';
      const url = asOf ? `/api/flow/synthesis/stream?as_of_date=${encodeURIComponent(asOf)}` : '/api/flow/synthesis/stream';
      const response = await fetchWithAuth(url, {
        method: 'POST',
        signal: this.streamAbortController.signal
      });

      if (response && response.ok && response.body) {
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let accumulatedText = '';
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
        await this.simulateFlowSynthesisStream(synthBox);
      }
    } catch (err) {
      if (err.name === 'AbortError') return;
      await this.simulateFlowSynthesisStream(synthBox);
    } finally {
      this.isStreaming = false;
    }
  }

  async simulateFlowSynthesisStream(synthBox) {
    if (!synthBox) return;
    const topPrem = this.currentData?.window_3d?.top_premium_bullish || [];
    const leader = topPrem[0];
    const topPremLine = leader
      ? `    - ${leader.symbol} ${leader.formatted_premium} PREMIUM (1st)`
      : `    - NONE FOUND`;

    const thesisMarkdown = `
### Market Flow Snapshot
• **Notable Flow**:
  • **TOP PREMIUM**:
${topPremLine}
  • **NOTABLE OTM**:
    - NONE FOUND
    `.trim();

    synthBox.innerHTML = renderMarkdown(thesisMarkdown);
  }

  renderActiveTables() {
    if (!this.container || !this.currentData) return;

    const windowKey = (this.activeDuration === '1w' || this.activeDuration === '7d')
      ? (this.currentData.window_1w ? 'window_1w' : 'window_7d')
      : 'window_3d';
    const windowData = this.currentData[windowKey] || {
      market_dates: [],
      top_premium_bullish: [],
      top_hits_bullish: [],
      top_premium_bearish: [],
      top_hits_bearish: []
    };

    // Update Dates text in info ribbon
    const datesText = this.container.querySelector('#flowDatesText');
    if (datesText) {
      const mDates = windowData.market_dates || [];
      datesText.textContent = mDates.length > 0 ? mDates.join(', ') : 'None';
    }

    // Render Table 1: Top Bullish Premium
    const bodyPremium = this.container.querySelector('#flowBodyPremium');
    if (bodyPremium) {
      const rows = windowData.top_premium_bullish || [];
      if (rows.length === 0) {
        bodyPremium.innerHTML = `<tr><td colspan="5" class="flow-empty-state">No qualifying bullish premium prints found.</td></tr>`;
      } else {
        bodyPremium.innerHTML = rows.map(r => `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-rank-pill flow-rank-${r.rank}">${r.rank}</span></td>
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td><strong class="flow-metric-primary metric-gold">${r.formatted_premium}</strong></td>
            <td><span class="flow-metric-secondary">${r.contract_count} prints</span></td>
            <td><span class="flow-days-pill">${r.active_days}d</span></td>
          </tr>
        `).join('');
      }
    }

    // Render Table 2: Top Bullish Hits
    const bodyBullish = this.container.querySelector('#flowBodyBullish');
    if (bodyBullish) {
      const rows = windowData.top_hits_bullish || [];
      if (rows.length === 0) {
        bodyBullish.innerHTML = `<tr><td colspan="5" class="flow-empty-state">No qualifying bullish hits found.</td></tr>`;
      } else {
        bodyBullish.innerHTML = rows.map(r => `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-rank-pill flow-rank-${r.rank}">${r.rank}</span></td>
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td><strong class="flow-metric-primary metric-green">${r.contract_count} prints</strong></td>
            <td><span class="flow-metric-secondary">${r.formatted_premium}</span></td>
            <td><span class="flow-days-pill">${r.active_days}d</span></td>
          </tr>
        `).join('');
      }
    }

    // Render Table 3: Top Bearish Premium
    const bodyBearishPremium = this.container.querySelector('#flowBodyBearishPremium');
    if (bodyBearishPremium) {
      const rows = windowData.top_premium_bearish || [];
      if (rows.length === 0) {
        bodyBearishPremium.innerHTML = `<tr><td colspan="5" class="flow-empty-state">No qualifying bearish premium prints found.</td></tr>`;
      } else {
        bodyBearishPremium.innerHTML = rows.map(r => `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-rank-pill flow-rank-${r.rank}">${r.rank}</span></td>
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td><strong class="flow-metric-primary metric-blood">${r.formatted_premium}</strong></td>
            <td><span class="flow-metric-secondary">${r.contract_count} prints</span></td>
            <td><span class="flow-days-pill">${r.active_days}d</span></td>
          </tr>
        `).join('');
      }
    }

    // Render Table 4: Top Bearish Hits
    const bodyBearish = this.container.querySelector('#flowBodyBearish');
    if (bodyBearish) {
      const rows = windowData.top_hits_bearish || [];
      if (rows.length === 0) {
        bodyBearish.innerHTML = `<tr><td colspan="5" class="flow-empty-state">No qualifying bearish hits found.</td></tr>`;
      } else {
        bodyBearish.innerHTML = rows.map(r => `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-rank-pill flow-rank-${r.rank}">${r.rank}</span></td>
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td><strong class="flow-metric-primary metric-red">${r.contract_count} prints</strong></td>
            <td><span class="flow-metric-secondary">${r.formatted_premium}</span></td>
            <td><span class="flow-days-pill">${r.active_days}d</span></td>
          </tr>
        `).join('');
      }
    }

    // Render Table 5: Top Net Premium (Bull vs Bear)
    const bodyNet = this.container.querySelector('#flowBodyNetPremium');
    if (bodyNet) {
      const rows = windowData.top_net_premium || [];
      if (rows.length === 0) {
        bodyNet.innerHTML = `<tr><td colspan="6" class="flow-empty-state">No net premium data found.</td></tr>`;
      } else {
        bodyNet.innerHTML = rows.map(r => {
          const netCls = r.net_premium >= 0 ? 'metric-green' : 'metric-red';
          return `
            <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
              <td><span class="flow-rank-pill flow-rank-${r.rank}">${r.rank}</span></td>
              <td><span class="flow-ticker-btn">${r.symbol}</span></td>
              <td><strong class="flow-metric-primary ${netCls}">${r.formatted_net}</strong></td>
              <td><span class="flow-metric-secondary metric-green">${r.formatted_bull}</span></td>
              <td><span class="flow-metric-secondary metric-red">${r.formatted_bear}</span></td>
              <td><span class="flow-days-pill">${r.active_days}d</span></td>
            </tr>
          `;
        }).join('');
      }
    }
  }

  renderErrorState() {
    if (!this.container) return;
    for (const id of ['#flowBodyPremium', '#flowBodyBullish', '#flowBodyBearishPremium', '#flowBodyBearish']) {
      const el = this.container.querySelector(id);
      if (el) {
        el.innerHTML = `<tr><td colspan="5" class="flow-empty-state error">Failed to load options flow aggregates.</td></tr>`;
      }
    }
  }

  drillDownToCockpit(ticker) {
    if (!ticker) return;
    if (typeof window !== 'undefined' && window.quantApp) {
      if (window.quantApp.tabManager) {
        window.quantApp.tabManager.switchTab('cockpit');
      }
      if (window.quantApp.cockpitView && typeof window.quantApp.cockpitView.searchTicker === 'function') {
        const input = document.querySelector('#cockpitSearchInput');
        if (input) input.value = ticker;
        window.quantApp.cockpitView.searchTicker(ticker);
      }
    }
  }

  switchViewMode(mode) {
    this.activeViewMode = mode;
    if (!this.container) return;
    const rankingsGrid = this.container.querySelector('#flowSectionsGrid');
    const clustersContainer = this.container.querySelector('#flowClustersContainer');
    const tapeContainer = this.container.querySelector('#flowDailyTapeContainer');
    const durationToggle = this.container.querySelector('#flowDurationToggle');

    if (mode === 'clusters') {
      if (rankingsGrid) rankingsGrid.style.display = 'none';
      if (tapeContainer) tapeContainer.style.display = 'none';
      if (clustersContainer) clustersContainer.style.display = 'block';
      if (durationToggle) durationToggle.style.display = 'none';
      if (!this.clustersData) {
        this.loadThematicClusters();
      }
    } else if (mode === 'tape') {
      if (rankingsGrid) rankingsGrid.style.display = 'none';
      if (clustersContainer) clustersContainer.style.display = 'none';
      if (tapeContainer) tapeContainer.style.display = 'block';
      if (durationToggle) durationToggle.style.display = 'none';
      this.loadDailyTape(this.selectedDate);
    } else {
      if (rankingsGrid) rankingsGrid.style.display = 'grid';
      if (clustersContainer) clustersContainer.style.display = 'none';
      if (tapeContainer) tapeContainer.style.display = 'none';
      if (durationToggle) durationToggle.style.display = 'flex';
    }
  }

  async loadDailyTape(targetDate = null) {
    if (!this.container || this.isLoadingDailyTape) return;
    this.isLoadingDailyTape = true;
    try {
      const asOf = targetDate || this.selectedDate || '';
      const url = asOf ? `/api/flow/daily-tape?as_of_date=${encodeURIComponent(asOf)}` : '/api/flow/daily-tape';
      const res = await fetchWithAuth(url);
      if (!res || !res.ok) throw new Error(`HTTP ${res?.status || 500}`);
      this.dailyTapeData = await res.json();
      this.renderDailyTape(this.dailyTapeData);
    } catch (err) {
      console.error('Failed loading daily flow tape:', err);
      for (const id of ['#tapeCallsBought', '#tapePutsSold', '#tapePutsBought', '#tapeCallsSold']) {
        const el = this.container?.querySelector(id);
        if (el) el.innerHTML = `<tr><td colspan="4" class="flow-empty-state error">Failed to load tape.</td></tr>`;
      }
      for (const id of ['#tapeOiIncrease', '#tapeOiDecrease']) {
        const el = this.container?.querySelector(id);
        if (el) el.innerHTML = `<tr><td colspan="6" class="flow-empty-state error">Failed to load OI changes.</td></tr>`;
      }
    } finally {
      this.isLoadingDailyTape = false;
    }
  }

  renderDailyTape(data) {
    if (!this.container || !data) return;
    const renderFlowSide = (tbodyId, badgeId, rows, premClass) => {
      const tbody = this.container.querySelector(tbodyId);
      const badge = this.container.querySelector(badgeId);
      const list = Array.isArray(rows) ? rows : [];
      if (badge) badge.textContent = `${list.length}`;
      if (!tbody) return;
      if (list.length === 0) {
        tbody.innerHTML = `<tr><td colspan="4" class="flow-empty-state">No prints for session ${data.session_date || ''}.</td></tr>`;
        return;
      }
      tbody.innerHTML = list.map(r => {
        const otmStr = r.strike_otm_pct != null ? ` (${r.strike_otm_pct >= 0 ? '+' : ''}${Number(r.strike_otm_pct).toFixed(0)}%)` : '';
        return `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td>$${Number(r.strike_price || 0).toFixed(2)}${otmStr}</td>
            <td>${r.expiration_date || '-'}</td>
            <td><strong class="flow-metric-primary ${premClass}">${r.formatted_premium}</strong></td>
          </tr>
        `;
      }).join('');
    };

    renderFlowSide('#tapeCallsBought', '#badgeCallsBought', data.calls_bought, 'metric-green');
    renderFlowSide('#tapePutsSold', '#badgePutsSold', data.puts_sold, 'metric-green');
    renderFlowSide('#tapePutsBought', '#badgePutsBought', data.puts_bought, 'metric-red');
    renderFlowSide('#tapeCallsSold', '#badgeCallsSold', data.calls_sold, 'metric-red');

    const renderOiSide = (tbodyId, badgeId, rows, pctClass) => {
      const tbody = this.container.querySelector(tbodyId);
      const badge = this.container.querySelector(badgeId);
      const list = Array.isArray(rows) ? rows : [];
      if (badge) badge.textContent = `${list.length}`;
      if (!tbody) return;
      if (list.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" class="flow-empty-state">No large OI shifts recorded for ${data.session_date || 'session'}.</td></tr>`;
        return;
      }
      tbody.innerHTML = list.map(r => {
        const otmStr = r.strike_otm_pct != null ? ` (${r.strike_otm_pct >= 0 ? '+' : ''}${Number(r.strike_otm_pct).toFixed(0)}%)` : '';
        const dPct = r.daily_pct != null ? `${Number(r.daily_pct).toFixed(0)}%` : '-';
        const oPct = r.overall_pct != null ? `${Number(r.overall_pct).toFixed(0)}%` : '-';
        return `
          <tr data-ticker="${r.symbol}" title="Open ${r.symbol} in Cockpit">
            <td><span class="flow-ticker-btn">${r.symbol}</span></td>
            <td>$${Number(r.strike_price || 0).toFixed(2)}${otmStr}</td>
            <td>${r.expiration_date || '-'}</td>
            <td><strong>${Number(r.ioi || 0).toLocaleString()}</strong></td>
            <td class="${pctClass}">${dPct}</td>
            <td>${oPct}</td>
          </tr>
        `;
      }).join('');
    };

    renderOiSide('#tapeOiIncrease', '#badgeOiIncrease', data.oi_increases, 'metric-green');
    renderOiSide('#tapeOiDecrease', '#badgeOiDecrease', data.oi_decreases, 'metric-red');
  }

  async loadThematicClusters() {
    if (!this.container) return;
    this.isLoadingClusters = true;
    const grid = this.container.querySelector('#clustersCardsGrid');
    if (grid) {
      grid.innerHTML = `
        <div class="cockpit-loading-block">
          <div class="typing-indicator"><span></span><span></span><span></span></div>
          <span class="loading-label">Clustering institutional flow across 10-K risk vectors...</span>
        </div>
      `;
    }

    try {
      let url = `/api/flow/thematic-clusters?min_premium=${encodeURIComponent(this.activeHurdle)}&max_distance=0.35`;
      if (this.selectedDate) {
        url += `&trade_date=${encodeURIComponent(this.selectedDate)}`;
      }
      const res = await fetchWithAuth(url);
      if (res && res.ok) {
        const data = await res.json();
        this.clustersData = data.clusters || [];
        this.renderThematicClusters(this.clustersData);
      } else {
        throw new Error(`Server returned HTTP ${res?.status || 500}`);
      }
    } catch (err) {
      console.error('Failed to load thematic flow clusters:', err);
      if (grid) {
        grid.innerHTML = `<div class="flow-empty-state error">Failed to load thematic clusters from gateway.</div>`;
      }
    } finally {
      this.isLoadingClusters = false;
    }
  }

  renderThematicClusters(clusters) {
    if (!this.container) return;
    const grid = this.container.querySelector('#clustersCardsGrid');
    if (!grid) return;

    if (!clusters || clusters.length === 0) {
      grid.innerHTML = `
        <div class="flow-empty-state">
          No multi-ticker thematic clusters detected above the ${this.formatCurrency(this.activeHurdle)} capital hurdle.
        </div>
      `;
      return;
    }

    grid.innerHTML = clusters.map((c, idx) => {
      const isExpanded = idx < 3;
      const netSent = (c.net_sentiment || 'BULLISH').toUpperCase();
      const callPrem = c.call_premium || 0;
      const putPrem = c.put_premium || 0;
      const totPrem = (callPrem + putPrem) || c.combined_premium || 1;
      const callPct = Math.round((callPrem / totPrem) * 100);
      const putPct = 100 - callPct;
      const similarityPct = Math.round((c.avg_similarity != null ? c.avg_similarity : (1.0 - (c.avg_cosine_distance || 0))) * 100);

      const tickerRows = (c.tickers || []).map(t => `
        <tr class="cluster-ticker-row" data-ticker="${t.ticker}">
          <td><span class="flow-ticker-btn cluster-ticker-btn" data-ticker="${t.ticker}">${t.ticker}</span></td>
          <td class="cluster-company-cell">${t.company_name || t.ticker}</td>
          <td><strong class="flow-metric-primary ${t.sentiment === 'BULLISH' ? 'metric-green' : 'metric-red'}">${this.formatCurrency(t.premium)}</strong></td>
          <td><span class="flow-sentiment-tag tag-${(t.sentiment || '').toLowerCase()}">${t.sentiment}</span></td>
          <td><span class="flow-metric-secondary">${t.call_put_ratio != null ? `${t.call_put_ratio}x` : '-'}</span></td>
          <td><span class="flow-days-pill">${t.trade_count || 0} prints</span></td>
          <td><button type="button" class="cluster-inspect-btn cluster-ticker-btn" data-ticker="${t.ticker}" title="Inspect in Cockpit">Cockpit ↗</button></td>
        </tr>
      `).join('');

      return `
        <div class="cluster-card ${isExpanded ? '' : 'collapsed'}" data-cluster-id="${c.cluster_id}">
          <div class="cluster-card-header">
            <div class="cluster-header-main">
              <div class="cluster-title-line">
                <span class="cluster-theme-icon">🔬</span>
                <h3 class="cluster-theme-title">${c.theme_name}</h3>
                <span class="cluster-sector-pill">${c.dominant_sector || 'Thematic Equities'}</span>
              </div>
              <div class="cluster-meta-line">
                <span class="cluster-meta-item">
                  <strong class="cluster-premium-val">${this.formatCurrency(c.combined_premium)}</strong>
                  <span class="cluster-meta-label">Capital</span>
                </span>
                <span class="cluster-meta-separator">•</span>
                <span class="cluster-meta-item">
                  <strong class="cluster-similarity-val">${similarityPct}%</strong>
                  <span class="cluster-meta-label">Similarity</span>
                </span>
                <span class="cluster-meta-separator">•</span>
                <span class="cluster-meta-item">
                  <strong class="cluster-count-val">${c.ticker_count}</strong>
                  <span class="cluster-meta-label">Tickers</span>
                </span>
              </div>
            </div>
            <div class="cluster-header-actions">
              <span class="cluster-sentiment-badge badge-${netSent.toLowerCase()}">${netSent}</span>
              <button type="button" class="cluster-expand-btn" aria-label="Toggle cluster details">
                <span class="cluster-chevron">${isExpanded ? '▲' : '▼'}</span>
              </button>
            </div>
          </div>
          <div class="cluster-card-body" style="${isExpanded ? 'display: block;' : 'display: none;'}">
            <div class="cluster-breakdown-bar">
              <div class="cluster-bar-label">Flow Split:</div>
              <div class="cluster-bar-track">
                <div class="cluster-bar-fill-call" style="width: ${callPct}%;" title="Calls: ${this.formatCurrency(callPrem)}"></div>
                <div class="cluster-bar-fill-put" style="width: ${putPct}%;" title="Puts: ${this.formatCurrency(putPrem)}"></div>
              </div>
              <div class="cluster-bar-stats">
                <span class="stat-calls">Calls: ${this.formatCurrency(callPrem)} (${callPct}%)</span>
                <span class="stat-puts">Puts: ${this.formatCurrency(putPrem)} (${putPct}%)</span>
              </div>
            </div>
            <div class="cluster-tickers-table-wrapper">
              <table class="cluster-tickers-table">
                <thead>
                  <tr>
                    <th>TICKER</th>
                    <th>COMPANY</th>
                    <th>PREMIUM</th>
                    <th>SENTIMENT</th>
                    <th>C/P RATIO</th>
                    <th>SWEEPS</th>
                    <th>ACTION</th>
                  </tr>
                </thead>
                <tbody>
                  ${tickerRows}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      `;
    }).join('');
  }

  formatCurrency(val) {
    if (typeof val !== 'number' || isNaN(val)) return '$0';
    if (val >= 1e9) return `$${(val / 1e9).toFixed(2)}B`;
    if (val >= 1e6) return `$${(val / 1e6).toFixed(1)}M`;
    if (val >= 1e3) return `$${(val / 1e3).toFixed(0)}K`;
    return `$${Math.round(val).toLocaleString()}`;
  }
}
