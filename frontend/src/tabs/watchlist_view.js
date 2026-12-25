import { AppState, fetchWithAuth } from '../state.js?v=30';

export class WatchlistView {
  constructor() {
    this.container = null;
    this.watchlists = [];
    this.selectedWatchlistId = null;
    this.isLoading = false;
    this.quotes = {};
    this.quantSnapshots = {};
    this.pollInterval = null;
    this.visibilityHandler = null;
    this.availableTickers = [];
    this.sortColumn = 'symbol';
    this.sortDirection = 'asc';
    this._sessionExpiredBound = false;
  }

  render(container) {
    this.container = container;
    this.container.innerHTML = `
      <div class="watchlist-view-container">
        <!-- Top Header: Title & 5s Live Streaming Status -->
        <div class="watchlist-header-bar">
          <div class="watchlist-title-group">
            <h1 class="watchlist-title">WATCHLISTS</h1>
            <span class="watchlist-count-badge" id="watchlistCountBadge">0 TICKERS</span>
            <span class="watchlist-live-tag" id="watchlistLiveTag" title="Live quote feed (updates every 5s)">
              <span class="dot-live"></span> 5s LIVE
            </span>
            <button type="button" class="watchlist-btn-sync-snapshot" id="watchlistSyncSnapshotBtn" title="Compute and refresh daily GEX/DEX Snapshot for all watchlists">
              ⚡ Sync GEX/DEX
            </button>
          </div>

          <!-- Hidden select preserved for test fixture compatibility -->
          <select id="watchlistSelect" class="watchlist-select" style="display:none;" aria-label="Select Watchlist"></select>
        </div>

        <!-- 1-Tap Watchlist Tabs Strip -->
        <div class="watchlist-pills-bar">
          <div class="watchlist-pills-strip" id="watchlistPillsStrip" role="tablist" aria-label="Watchlists tabs">
            <!-- Populated dynamically via renderWatchlistPills() -->
          </div>
          <div class="watchlist-pill-actions">
            <button type="button" class="watchlist-btn watchlist-btn-primary watchlist-btn-add-tab" id="newWatchlistBtn" title="Create New Watchlist" aria-label="Create New Watchlist">
              +
            </button>
            <button type="button" class="watchlist-btn watchlist-btn-danger" id="deleteWatchlistBtn" style="display:none;" aria-hidden="true" title="Delete Active Watchlist">
              &times;
            </button>
          </div>
        </div>

        <!-- Compact Command Bar: Ticker Entry -->
        <div class="watchlist-add-box">
          <form id="watchlistAddForm" class="watchlist-add-form" autocomplete="off">
            <div class="watchlist-input-wrapper">
              <input
                type="text"
                id="watchlistTickerInput"
                class="watchlist-input"
                placeholder="Search or add ticker (e.g. NVDA, SPY)..."
                maxlength="12"
                autocomplete="off"
                autocapitalize="characters"
                spellcheck="false"
                list="watchlistTickerDatalist"
              />
              <datalist id="watchlistTickerDatalist"></datalist>
              <div id="watchlistAutocompleteMenu" class="watchlist-autocomplete-menu" style="display:none;"></div>
            </div>
            <button type="submit" id="watchlistAddBtn" class="watchlist-btn-add">
              <span>+ Add</span>
            </button>
          </form>
          <div id="watchlistValidationMsg" class="watchlist-validation-msg" role="status" aria-live="polite"></div>
        </div>

        <!-- Watchlist Table Container -->
        <div id="watchlistGrid" class="watchlist-table-wrapper">
          <table class="radar-table watchlist-table">
            <thead class="watchlist-table-header" id="watchlistTableHeader">
              <tr>
                <th class="wth-col col-ticker sortable active" data-sort="symbol" scope="col" tabindex="0">
                  <div class="th-content">
                    <span>SYMBOL</span>
                    <span class="sort-glyph">▲</span>
                  </div>
                </th>
                <th class="wth-col col-num sortable" data-sort="price" scope="col" tabindex="0">
                  <div class="th-content">
                    <span>SPOT</span>
                    <span class="sort-glyph">⇅</span>
                  </div>
                </th>
                <th class="wth-col col-num sortable" data-sort="change" scope="col" tabindex="0">
                  <div class="th-content">
                    <span>1D CHG</span>
                    <span class="sort-glyph">⇅</span>
                  </div>
                </th>
                <th class="wth-col col-regime sortable" data-sort="regime" scope="col" tabindex="0">
                  <div class="th-content">
                    <span>REGIME</span>
                    <span class="sort-glyph">⇅</span>
                  </div>
                </th>
                <th class="wth-col col-num sortable" data-sort="cp_ratio" scope="col" tabindex="0">
                  <div class="th-content">
                    <span>C/P</span>
                    <span class="sort-glyph">⇅</span>
                  </div>
                </th>
                <th class="wth-col col-walls" scope="col">
                  <div class="th-content"><span>WALLS (CW / PW)</span></div>
                </th>
                <th class="wth-col col-actions" scope="col"></th>
              </tr>
            </thead>
            <tbody class="watchlist-table-body">
              <tr>
                <td colspan="7">
                  <div class="watchlist-empty-state">
                    <div class="watchlist-empty-icon">⏳</div>
                    <div class="watchlist-empty-title">Loading Watchlist...</div>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- New Watchlist Modal -->
      <div id="newWatchlistModal" class="watchlist-modal-overlay">
        <div class="watchlist-modal-card">
          <div class="watchlist-modal-header">
            <h3 class="watchlist-modal-title">New Watchlist</h3>
            <button type="button" id="closeWatchlistModalBtn" class="watchlist-modal-close" aria-label="Close modal">&times;</button>
          </div>
          <div class="watchlist-modal-body">
            <label for="newWatchlistNameInput" class="watchlist-modal-label">Watchlist Name</label>
            <input
              type="text"
              id="newWatchlistNameInput"
              class="watchlist-modal-input"
              placeholder="e.g. Tech Megacaps, Energy Momentum"
              maxlength="40"
            />
          </div>
          <div class="watchlist-modal-actions">
            <button type="button" id="cancelWatchlistModalBtn" class="watchlist-modal-btn-cancel">Cancel</button>
            <button type="button" id="confirmWatchlistModalBtn" class="watchlist-modal-btn-create">Create</button>
          </div>
        </div>
      </div>
    `;

    this.bindEvents();
    if (AppState && AppState.getSessionToken()) {
      this.loadWatchlists();
      this.loadAvailableTickers();
    } else {
      this.renderSessionExpiredState();
    }
  }

  bindEvents() {
    if (!this.container) return;

    // Watchlist Dropdown Select (synchronized fallback)
    const select = this.container?.querySelector?.('#watchlistSelect');
    if (select) {
      select.addEventListener('change', (e) => {
        this.selectedWatchlistId = e.target.value;
        this.clearValidationMessage();
        this.renderWatchlistPills();
        this.renderTickers();
        this.fetchQuotes();
      });
    }

    // Add Ticker Form
    const form = this.container?.querySelector?.('#watchlistAddForm');
    if (form) {
      form.addEventListener('submit', async (e) => {
        e.preventDefault();
        const input = this.container?.querySelector?.('#watchlistTickerInput');
        if (!input) return;
        const ticker = input.value.trim().toUpperCase();
        if (!ticker) return;
        const autoMenu = this.container?.querySelector?.('#watchlistAutocompleteMenu');
        if (autoMenu) autoMenu.style.display = 'none';
        await this.addTicker(ticker);
      });
    }

    // Interactive Autocomplete Suggestions on Input
    const input = this.container?.querySelector?.('#watchlistTickerInput');
    const autoMenu = this.container?.querySelector?.('#watchlistAutocompleteMenu');
    if (input && autoMenu) {
      input.addEventListener('input', () => {
        const val = input.value.trim().toUpperCase();
        if (!val || !this.availableTickers || this.availableTickers.length === 0) {
          autoMenu.style.display = 'none';
          autoMenu.innerHTML = '';
          return;
        }
        const matches = this.availableTickers
          .filter(t => t.ticker.startsWith(val))
          .slice(0, 10);

        if (matches.length === 0) {
          autoMenu.style.display = 'none';
          autoMenu.innerHTML = '';
          return;
        }

        autoMenu.innerHTML = matches.map(m => `
          <div class="watchlist-autocomplete-item" data-ticker="${m.ticker}">
            <span class="auto-ticker">${m.ticker}</span>
            <span class="auto-indices">${(m.indices || []).join(' · ')}</span>
          </div>
        `).join('');
        autoMenu.style.display = 'block';

        autoMenu.querySelectorAll('.watchlist-autocomplete-item').forEach(item => {
          item.addEventListener('click', async () => {
            const t = item.getAttribute('data-ticker');
            if (t) {
              input.value = t;
              autoMenu.style.display = 'none';
              await this.addTicker(t);
            }
          });
        });
      });

      input.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && autoMenu) {
          autoMenu.style.display = 'none';
        }
      });

      if (typeof document !== 'undefined') {
        document.addEventListener('click', (e) => {
          if (!input.contains(e.target) && !autoMenu.contains(e.target)) {
            autoMenu.style.display = 'none';
          }
        });
      }
    }

    // New Watchlist Modal Triggers
    const newBtn = this.container?.querySelector?.('#newWatchlistBtn');
    const modal = this.container?.querySelector?.('#newWatchlistModal');
    const nameInput = this.container?.querySelector?.('#newWatchlistNameInput');
    const closeBtn = this.container?.querySelector?.('#closeWatchlistModalBtn');
    const cancelBtn = this.container?.querySelector?.('#cancelWatchlistModalBtn');
    const confirmBtn = this.container?.querySelector?.('#confirmWatchlistModalBtn');

    const openModal = () => {
      if (modal) {
        modal.classList.add('open');
        if (nameInput) {
          nameInput.value = '';
          setTimeout(() => nameInput.focus(), 50);
        }
      }
    };

    const closeModal = () => {
      if (modal) modal.classList.remove('open');
    };

    if (newBtn) newBtn.addEventListener('click', openModal);
    if (closeBtn) closeBtn.addEventListener('click', closeModal);
    if (cancelBtn) cancelBtn.addEventListener('click', closeModal);

    if (confirmBtn) {
      confirmBtn.addEventListener('click', async () => {
        const name = nameInput ? nameInput.value.trim() : '';
        if (!name) return;
        await this.createWatchlist(name);
        closeModal();
      });
    }

    if (nameInput) {
      nameInput.addEventListener('keydown', async (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          const name = nameInput.value.trim();
          if (!name) return;
          await this.createWatchlist(name);
          closeModal();
        } else if (e.key === 'Escape') {
          closeModal();
        }
      });
    }

    // Delete Watchlist Button
    const deleteBtn = this.container?.querySelector?.('#deleteWatchlistBtn');
    if (deleteBtn) {
      deleteBtn.addEventListener('click', async () => {
        if (!this.selectedWatchlistId) return;
        const current = this.watchlists.find(w => w.id === this.selectedWatchlistId);
        const name = current ? current.name : 'this watchlist';
        const ok = (typeof window !== 'undefined' && window.confirm)
          ? window.confirm(`Are you sure you want to delete "${name}"?`)
          : true;
        if (ok) {
          await this.deleteWatchlist(this.selectedWatchlistId);
        }
      });
    }

    // Sync Snapshot Button
    const syncSnapshotBtn = this.container?.querySelector?.('#watchlistSyncSnapshotBtn');
    if (syncSnapshotBtn) {
      syncSnapshotBtn.addEventListener('click', async () => {
        if (syncSnapshotBtn.disabled) return;
        syncSnapshotBtn.disabled = true;
        syncSnapshotBtn.classList.add('syncing');
        syncSnapshotBtn.textContent = '⚡ Syncing...';

        try {
          const res = await fetchWithAuth('/api/snapshot/sync', { method: 'POST' });
          if (res && res.ok) {
            const data = await res.json();
            this.showToast(`✓ GEX/DEX Snapshot refreshed: ${data.rows_upserted || 0} rows committed for session ${data.snapshot_date || 'current'}.`);
            this.loadQuantSnapshots();
          } else {
            const err = await res.json().catch(() => ({ detail: 'Snapshot sync failed' }));
            this.showToast(`⚠️ Sync failed: ${err.detail || 'Server error'}`);
          }
        } catch (ex) {
          console.error('[WatchlistView] Snapshot sync error:', ex);
          this.showToast(`⚠️ Sync failed: ${ex.message || 'Network error'}`);
        } finally {
          syncSnapshotBtn.disabled = false;
          syncSnapshotBtn.classList.remove('syncing');
          syncSnapshotBtn.textContent = '⚡ Sync GEX/DEX';
        }
      });
    }

    // Tab visibility handler for battery & network conservation
    if (!this.visibilityHandler && typeof document !== 'undefined') {
      this.visibilityHandler = () => {
        if (document.hidden) {
          this.stopQuotePolling();
        } else if (AppState && typeof AppState.getActiveTab === 'function' && AppState.getActiveTab() === 'watchlists') {
          this.startQuotePolling();
        }
      };
      document.addEventListener('visibilitychange', this.visibilityHandler);
    }

    // Session Expired Event Listeners
    if (!this._sessionExpiredBound && typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
      window.addEventListener('quant-session-expired', () => {
        this.stopQuotePolling();
        this.renderSessionExpiredState();
      });
      this._sessionExpiredBound = true;
    }
    if (AppState && typeof AppState.onSessionExpired === 'function') {
      AppState.onSessionExpired(() => {
        this.stopQuotePolling();
        this.renderSessionExpiredState();
      });
    }
  }

  showValidationMessage(msg, isError = false) {
    const el = this.container?.querySelector?.('#watchlistValidationMsg');
    if (!el) return;
    el.textContent = msg;
    el.className = `watchlist-validation-msg visible ${isError ? 'error' : 'success'}`;
  }

  clearValidationMessage() {
    const el = this.container?.querySelector?.('#watchlistValidationMsg');
    if (!el) return;
    el.textContent = '';
    el.className = 'watchlist-validation-msg';
  }

  async loadWatchlists() {
    this.isLoading = true;
    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists`);
      if (!res.ok) {
        throw new Error(`Failed to load watchlists (${res.status})`);
      }
      this.watchlists = await res.json();
      
      // Preserve selection or default to first
      if (!this.selectedWatchlistId || !this.watchlists.some(w => w.id === this.selectedWatchlistId)) {
        this.selectedWatchlistId = this.watchlists.length > 0 ? this.watchlists[0].id : null;
      }

      this.renderWatchlistSelect();
      this.renderTickers();
      this.startQuotePolling();
      this.loadQuantSnapshots();
    } catch (err) {
      console.error('[Watchlist] Error loading watchlists:', err);
      if (err.message && (err.message.includes('401') || err.message.includes('SessionExpired'))) {
        this.stopQuotePolling();
        this.renderSessionExpiredState();
      } else {
        this.showValidationMessage(`Unable to load watchlists: ${err.message}`, true);
      }
    } finally {
      this.isLoading = false;
    }
  }

  async loadQuantSnapshots() {
    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/radar/unified-table`);
      if (!res || !res.ok) return;
      const data = await res.json();
      const rows = Array.isArray(data?.rows) ? data.rows : [];
      const nextMap = {};
      for (const r of rows) {
        if (r && r.ticker) {
          nextMap[String(r.ticker).toUpperCase()] = r;
        }
      }
      this.quantSnapshots = nextMap;
      this.renderTickers();
    } catch {
      // Non-critical quant enrichment
    }
  }

  async loadAvailableTickers() {
    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists/available-tickers`);
      if (res && res.ok) {
        const data = await res.json();
        this.availableTickers = Array.isArray(data) ? data : [];
        this.populateTickerDropdown();
      }
    } catch (err) {
      console.warn('[Watchlist] Could not load available tickers:', err);
    }
  }

  populateTickerDropdown() {
    const datalist = this.container?.querySelector?.('#watchlistTickerDatalist');
    if (datalist) {
      datalist.innerHTML = this.availableTickers.map(item => {
        const indicesStr = item.indices && item.indices.length > 0 ? ` (${item.indices.join(' · ')})` : '';
        return `<option value="${item.ticker}">${item.ticker}${indicesStr}</option>`;
      }).join('');
    }
  }

  renderWatchlistSelect() {
    const select = this.container?.querySelector?.('#watchlistSelect');
    if (select) {
      if (this.watchlists.length === 0) {
        select.innerHTML = '<option value="">No watchlists</option>';
      } else {
        select.innerHTML = this.watchlists
          .map(w => `<option value="${w.id}" ${w.id === this.selectedWatchlistId ? 'selected' : ''}>${w.name}</option>`)
          .join('');
      }
    }
    this.renderWatchlistPills();
  }

  renderWatchlistPills() {
    const strip = this.container?.querySelector?.('#watchlistPillsStrip');
    if (!strip) return;

    if (this.watchlists.length === 0) {
      strip.innerHTML = '<span class="watchlist-empty-pills">No watchlists</span>';
      return;
    }

    strip.innerHTML = this.watchlists.map(w => {
      const isActive = w.id === this.selectedWatchlistId;
      const count = w.tickers ? w.tickers.length : 0;
      return `
        <div class="watchlist-pill ${isActive ? 'active' : ''}" data-id="${w.id}" role="tab" tabindex="0" aria-selected="${isActive}">
          <span class="watchlist-pill-name">${w.name}</span>
          <span class="watchlist-pill-count">${count}</span>
          <button type="button" class="watchlist-tab-del-btn" data-id="${w.id}" title="Delete ${w.name}" aria-label="Delete ${w.name}">&times;</button>
        </div>
      `;
    }).join('');

    strip.querySelectorAll('.watchlist-pill').forEach(pill => {
      pill.addEventListener('click', (e) => {
        if (e.target.closest('.watchlist-tab-del-btn')) return;
        const id = pill.getAttribute('data-id');
        if (id && id !== this.selectedWatchlistId) {
          this.selectedWatchlistId = id;
          this.clearValidationMessage();
          this.renderWatchlistSelect();
          this.renderTickers();
          this.fetchQuotes();
        }
      });
      pill.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          if (e.target.closest('.watchlist-tab-del-btn')) return;
          e.preventDefault();
          const id = pill.getAttribute('data-id');
          if (id && id !== this.selectedWatchlistId) {
            this.selectedWatchlistId = id;
            this.clearValidationMessage();
            this.renderWatchlistSelect();
            this.renderTickers();
            this.fetchQuotes();
          }
        }
      });
    });

    strip.querySelectorAll('.watchlist-tab-del-btn').forEach(delBtn => {
      delBtn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const id = delBtn.getAttribute('data-id');
        if (!id) return;
        const current = this.watchlists.find(w => w.id === id);
        const name = current ? current.name : 'this watchlist';
        const ok = (typeof window !== 'undefined' && window.confirm)
          ? window.confirm(`Are you sure you want to delete "${name}"?`)
          : true;
        if (ok) {
          await this.deleteWatchlist(id);
        }
      });
    });
  }

  renderSessionExpiredState() {
    const grid = this.container?.querySelector?.('#watchlistGrid');
    if (!grid) return;
    grid.innerHTML = `
      <div class="watchlist-empty-state watchlist-session-expired">
        <div class="watchlist-empty-icon">🔒</div>
        <div class="watchlist-empty-title">Session Expired</div>
        <div class="watchlist-empty-desc">
          Institutional access requires an active terminal session. Tap below to unlock live watchlists.
        </div>
        <button type="button" class="watchlist-btn watchlist-btn-primary watchlist-unlock-btn" id="watchlistUnlockBtn">
          Unlock Terminal
        </button>
      </div>
    `;
    const unlockBtn = grid.querySelector?.('#watchlistUnlockBtn');
    if (unlockBtn) {
      unlockBtn.addEventListener('click', () => {
        if (typeof window !== 'undefined' && window.quantApp?.lockScreen) {
          window.quantApp.lockScreen.show();
        }
      });
    }
  }

  getSortGlyph(column) {
    if (this.sortColumn !== column) return '⇅';
    return this.sortDirection === 'asc' ? '▲' : '▼';
  }

  getAriaSort(column) {
    if (this.sortColumn !== column) return 'none';
    return this.sortDirection === 'asc' ? 'ascending' : 'descending';
  }

  handleSort(col) {
    if (this.sortColumn === col) {
      this.sortDirection = this.sortDirection === 'asc' ? 'desc' : 'asc';
    } else {
      this.sortColumn = col;
      this.sortDirection = (col === 'price' || col === 'change' || col === 'cp_ratio' || col === 'regime') ? 'desc' : 'asc';
    }
    this.renderTickers();
  }

  getSortedTickers(tickers) {
    if (!Array.isArray(tickers)) return [];
    const list = [...tickers];
    const dir = this.sortDirection === 'desc' ? -1 : 1;

    list.sort((a, b) => {
      if (this.sortColumn === 'symbol') {
        return dir * (a.ticker || '').localeCompare(b.ticker || '');
      }
      if (this.sortColumn === 'price') {
        const qA = this.quotes[a.ticker]?.price;
        const qB = this.quotes[b.ticker]?.price;
        const valA = (typeof qA === 'number') ? qA : -Infinity;
        const valB = (typeof qB === 'number') ? qB : -Infinity;
        return dir * (valA - valB);
      }
      if (this.sortColumn === 'change') {
        const qA = this.quotes[a.ticker]?.change_pct;
        const qB = this.quotes[b.ticker]?.change_pct;
        const valA = (typeof qA === 'number') ? qA : -Infinity;
        const valB = (typeof qB === 'number') ? qB : -Infinity;
        return dir * (valA - valB);
      }
      if (this.sortColumn === 'regime') {
        const gA = this.quantSnapshots[a.ticker]?.net_gex;
        const gB = this.quantSnapshots[b.ticker]?.net_gex;
        const valA = (typeof gA === 'number') ? gA : -Infinity;
        const valB = (typeof gB === 'number') ? gB : -Infinity;
        return dir * (valA - valB);
      }
      if (this.sortColumn === 'cp_ratio') {
        const cA = parseFloat(this.quantSnapshots[a.ticker]?.call_put_ratio);
        const cB = parseFloat(this.quantSnapshots[b.ticker]?.call_put_ratio);
        const valA = !isNaN(cA) ? cA : -Infinity;
        const valB = !isNaN(cB) ? cB : -Infinity;
        return dir * (valA - valB);
      }
      return 0;
    });

    return list;
  }

  renderTickers() {
    const grid = this.container?.querySelector?.('#watchlistGrid');
    const badge = this.container?.querySelector?.('#watchlistCountBadge');
    if (!grid) return;

    const current = this.watchlists.find(w => w.id === this.selectedWatchlistId);
    const rawTickers = current?.tickers || [];
    const tickers = this.getSortedTickers(rawTickers);

    if (badge) {
      badge.textContent = `${tickers.length} TICKER${tickers.length === 1 ? '' : 'S'}`;
    }

    if (tickers.length === 0) {
      grid.innerHTML = `
        <div class="watchlist-empty-state">
          <div class="watchlist-empty-icon">📊</div>
          <div class="watchlist-empty-title">Watchlist is Empty</div>
          <div class="watchlist-empty-desc">
            Add constituent tickers to track institutional exposure and real-time quotes.
          </div>
        </div>
      `;
      return;
    }

    const rowsHtml = tickers.map(t => {
      const q = this.quotes[t.ticker];
      const hasQuote = Boolean(q && typeof q.price === 'number');
      const displayPrice = hasQuote ? `$${q.price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : '--';
      let changeClass = 'neutral';
      let displayChange = '--';
      if (hasQuote && typeof q.change_pct === 'number') {
        if (q.change_pct > 0) {
          changeClass = 'positive';
          displayChange = `+${q.change_pct.toFixed(2)}%`;
        } else if (q.change_pct < 0) {
          changeClass = 'negative';
          displayChange = `${q.change_pct.toFixed(2)}%`;
        } else {
          changeClass = 'neutral';
          displayChange = '0.00%';
        }
      }

      const snap = this.quantSnapshots[t.ticker];
      const spotNum = hasQuote ? q.price : Number(snap?.spot_price || 0);
      const netGex = snap?.net_gex;
      const zf = Number(snap?.zero_flip || 0);
      let regimeHtml = '<span class="wl-regime-pill neutral">--</span>';
      if (typeof netGex === 'number' && !isNaN(netGex) && netGex !== 0) {
        regimeHtml = netGex > 0
          ? '<span class="wl-regime-pill pos">+GEX</span>'
          : '<span class="wl-regime-pill neg">-GEX</span>';
      } else if (spotNum > 0 && zf > 0) {
        regimeHtml = spotNum >= zf
          ? '<span class="wl-regime-pill pos">+GEX</span>'
          : '<span class="wl-regime-pill neg">-GEX</span>';
      }

      const cpStr = (snap?.call_put_ratio && snap.call_put_ratio !== 'N/A') ? snap.call_put_ratio : '--';
      const cw = Number(snap?.call_wall || 0);
      const pw = Number(snap?.put_wall || 0);
      let wallsHtml = '<span class="wl-walls-na">--</span>';
      if (spotNum > 0 && (cw > 0 || pw > 0)) {
        const cwDist = cw > 0 ? `+${(((cw - spotNum) / spotNum) * 100).toFixed(1)}%` : '--';
        const pwDist = pw > 0 ? `${(((pw - spotNum) / spotNum) * 100).toFixed(1)}%` : '--';
        wallsHtml = `<span class="wl-walls-cell" title="Call Wall $${cw.toFixed(0)} / Put Wall $${pw.toFixed(0)}"><em class="cw">${cwDist}</em> / <em class="pw">${pwDist}</em></span>`;
      }

      const hasExt = Boolean(hasQuote && q.ext_session && typeof q.ext_price === 'number');
      const extLabel = q?.ext_session === 'PRE' ? 'PM' : 'AH';
      const extSessionClass = q?.ext_session === 'PRE' ? 'pre' : 'post';
      const extPriceStr = hasExt
        ? `$${q.ext_price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
        : '';
      let extChangeClass = 'neutral';
      let extChangeStr = '';
      if (hasExt && typeof q.ext_change_pct === 'number') {
        if (q.ext_change_pct > 0) {
          extChangeClass = 'positive';
          extChangeStr = `+${q.ext_change_pct.toFixed(2)}%`;
        } else if (q.ext_change_pct < 0) {
          extChangeClass = 'negative';
          extChangeStr = `${q.ext_change_pct.toFixed(2)}%`;
        } else {
          extChangeClass = 'neutral';
          extChangeStr = '0.00%';
        }
      }

      return `
        <tr class="watchlist-table-row" data-ticker="${t.ticker}" title="Open ${t.ticker} in Cockpit">
          <td class="col-ticker">
            <span class="flow-ticker-btn radar-ticker-btn watchlist-ticker-symbol" data-ticker="${t.ticker}" title="Open in Cockpit">${t.ticker}</span>
          </td>
          <td class="col-num">
            <div class="watchlist-card-price" id="watchlistPrice_${t.ticker}">
              <span class="watchlist-spot-price" id="spotPrice_${t.ticker}">${displayPrice}</span>
              <span class="watchlist-ext-line${hasExt ? '' : ' is-empty'}" id="extPrice_${t.ticker}">${hasExt ? `<span class="wl-ext-tag ${extSessionClass}">${extLabel}</span> <span class="wl-ext-val">${extPriceStr}</span>` : ''}</span>
            </div>
          </td>
          <td class="col-num">
            <div class="watchlist-change-stack">
              <span class="watchlist-change-badge ${changeClass}" id="changeBadge_${t.ticker}">${displayChange}</span>
              <span class="watchlist-ext-change ${extChangeClass}${hasExt ? '' : ' is-empty'}" id="extChange_${t.ticker}">${extChangeStr}</span>
            </div>
          </td>
          <td class="col-regime">${regimeHtml}</td>
          <td class="col-num"><span class="wl-cp-val">${cpStr}</span></td>
          <td class="col-walls">${wallsHtml}</td>
          <td class="col-actions">
            <button type="button" class="watchlist-remove-btn" data-ticker="${t.ticker}" title="Remove ${t.ticker}" aria-label="Remove ${t.ticker}">
              &times;
            </button>
          </td>
        </tr>
      `;
    }).join('');

    grid.innerHTML = `
      <table class="radar-table watchlist-table">
        <thead class="watchlist-table-header" id="watchlistTableHeader">
          <tr>
            <th class="wth-col col-ticker sortable ${this.sortColumn === 'symbol' ? 'active sort-' + this.sortDirection : ''}" data-sort="symbol" scope="col" tabindex="0" role="columnheader" aria-sort="${this.getAriaSort('symbol')}">
              <div class="th-content">
                <span>SYMBOL</span>
                <span class="sort-glyph">${this.getSortGlyph('symbol')}</span>
              </div>
            </th>
            <th class="wth-col col-num sortable ${this.sortColumn === 'price' ? 'active sort-' + this.sortDirection : ''}" data-sort="price" scope="col" tabindex="0" role="columnheader" aria-sort="${this.getAriaSort('price')}">
              <div class="th-content">
                <span>SPOT</span>
                <span class="sort-glyph">${this.getSortGlyph('price')}</span>
              </div>
            </th>
            <th class="wth-col col-num sortable ${this.sortColumn === 'change' ? 'active sort-' + this.sortDirection : ''}" data-sort="change" scope="col" tabindex="0" role="columnheader" aria-sort="${this.getAriaSort('change')}">
              <div class="th-content">
                <span>1D CHG</span>
                <span class="sort-glyph">${this.getSortGlyph('change')}</span>
              </div>
            </th>
            <th class="wth-col col-regime sortable ${this.sortColumn === 'regime' ? 'active sort-' + this.sortDirection : ''}" data-sort="regime" scope="col" tabindex="0" role="columnheader" aria-sort="${this.getAriaSort('regime')}">
              <div class="th-content">
                <span>REGIME</span>
                <span class="sort-glyph">${this.getSortGlyph('regime')}</span>
              </div>
            </th>
            <th class="wth-col col-num sortable ${this.sortColumn === 'cp_ratio' ? 'active sort-' + this.sortDirection : ''}" data-sort="cp_ratio" scope="col" tabindex="0" role="columnheader" aria-sort="${this.getAriaSort('cp_ratio')}">
              <div class="th-content">
                <span>C/P</span>
                <span class="sort-glyph">${this.getSortGlyph('cp_ratio')}</span>
              </div>
            </th>
            <th class="wth-col col-walls" scope="col" role="columnheader">
              <div class="th-content">
                <span>WALLS</span>
              </div>
            </th>
            <th class="wth-col col-actions" scope="col" role="columnheader"></th>
          </tr>
        </thead>
        <tbody class="watchlist-table-body">
          ${rowsHtml}
        </tbody>
      </table>
    `;

    // Attach sort header listeners
    grid.querySelectorAll?.('th.sortable')?.forEach(th => {
      th.addEventListener('click', () => {
        const col = th.getAttribute('data-sort');
        if (col) this.handleSort(col);
      });
      th.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          const col = th.getAttribute('data-sort');
          if (col) this.handleSort(col);
        }
      });
    });

    // Attach row / badge click listeners to drill down to Cockpit
    grid.querySelectorAll?.('.watchlist-table-row')?.forEach(row => {
      row.addEventListener('click', (e) => {
        if (e.target.closest('.watchlist-remove-btn')) return;
        const ticker = row.getAttribute('data-ticker');
        if (ticker) {
          this.drillDownToCockpit(ticker);
        }
      });
    });

    grid.querySelectorAll?.('.watchlist-remove-btn')?.forEach(btn => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const ticker = btn.getAttribute('data-ticker');
        if (ticker) {
          await this.removeTicker(ticker);
        }
      });
    });
  }

  startQuotePolling() {
    this.updateLiveTag(true);
    this.fetchQuotes();
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
    }
    this.pollInterval = setInterval(() => {
      this.fetchQuotes();
    }, 5000);
  }

  stopQuotePolling() {
    if (this.pollInterval) {
      clearInterval(this.pollInterval);
      this.pollInterval = null;
    }
    this.updateLiveTag(false);
  }

  updateLiveTag(isActive) {
    const tag = this.container?.querySelector?.('#watchlistLiveTag');
    if (!tag) return;
    if (isActive) {
      tag.className = 'watchlist-live-tag';
      tag.innerHTML = '<span class="dot-live"></span> 5s LIVE';
      tag.title = 'Live quote feed active (updates every 5s)';
    } else {
      tag.className = 'watchlist-live-tag paused';
      tag.innerHTML = '<span class="dot-live"></span> PAUSED';
      tag.title = 'Quote feed paused (inactive tab or backgrounded)';
    }
  }

  async fetchQuotes() {
    if (!this.selectedWatchlistId) return;
    if (typeof document !== 'undefined' && document.hidden) return;

    const current = this.watchlists.find(w => w.id === this.selectedWatchlistId);
    if (!current || !current.tickers || current.tickers.length === 0) return;

    const prevPrices = {};
    Object.keys(this.quotes).forEach(ticker => {
      if (this.quotes[ticker] && typeof this.quotes[ticker].price === 'number') {
        prevPrices[ticker] = this.quotes[ticker].price;
      }
    });

    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists/${this.selectedWatchlistId}/quotes`);
      if (!res.ok) return;

      const data = await res.json();
      if (data && data.quotes) {
        this.quotes = { ...this.quotes, ...data.quotes };
        this.updatePriceDisplays(prevPrices);
      }
    } catch (err) {
      if (err.message && (err.message.includes('401') || err.message.includes('SessionExpired'))) {
        this.stopQuotePolling();
        this.renderSessionExpiredState();
      }
    }
  }

  updatePriceDisplays(prevPrices = {}) {
    if (!this.container) return;

    Object.keys(this.quotes).forEach(ticker => {
      const q = this.quotes[ticker];
      if (!q || typeof q.price !== 'number') return;

      const spotEl = this.container?.querySelector?.(`#spotPrice_${ticker}`);
      const badgeEl = this.container?.querySelector?.(`#changeBadge_${ticker}`);

      if (spotEl) {
        const formattedPrice = `$${q.price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
        spotEl.textContent = formattedPrice;

        // Flash animation if price changed
        const prev = prevPrices[ticker];
        if (typeof prev === 'number') {
          if (q.price > prev) {
            spotEl.classList.remove('price-flash-green', 'price-flash-red');
            void spotEl.offsetWidth;
            spotEl.classList.add('price-flash-green');
          } else if (q.price < prev) {
            spotEl.classList.remove('price-flash-green', 'price-flash-red');
            void spotEl.offsetWidth;
            spotEl.classList.add('price-flash-red');
          }
        }
      }

      if (badgeEl && typeof q.change_pct === 'number') {
        if (q.change_pct > 0) {
          badgeEl.className = 'watchlist-change-badge positive';
          badgeEl.textContent = `+${q.change_pct.toFixed(2)}%`;
        } else if (q.change_pct < 0) {
          badgeEl.className = 'watchlist-change-badge negative';
          badgeEl.textContent = `${q.change_pct.toFixed(2)}%`;
        } else {
          badgeEl.className = 'watchlist-change-badge neutral';
          badgeEl.textContent = '0.00%';
        }
      }

      const extPriceEl = this.container?.querySelector?.(`#extPrice_${ticker}`);
      const extChangeEl = this.container?.querySelector?.(`#extChange_${ticker}`);
      const hasExt = Boolean(q.ext_session && typeof q.ext_price === 'number');

      if (extPriceEl) {
        if (hasExt) {
          const extLabel = q.ext_session === 'PRE' ? 'PM' : 'AH';
          const extSessionClass = q.ext_session === 'PRE' ? 'pre' : 'post';
          const extPriceStr = `$${q.ext_price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
          extPriceEl.className = 'watchlist-ext-line';
          extPriceEl.innerHTML = `<span class="wl-ext-tag ${extSessionClass}">${extLabel}</span> <span class="wl-ext-val">${extPriceStr}</span>`;
        } else {
          extPriceEl.className = 'watchlist-ext-line is-empty';
          extPriceEl.innerHTML = '';
        }
      }

      if (extChangeEl) {
        if (hasExt && typeof q.ext_change_pct === 'number') {
          if (q.ext_change_pct > 0) {
            extChangeEl.className = 'watchlist-ext-change positive';
            extChangeEl.textContent = `+${q.ext_change_pct.toFixed(2)}%`;
          } else if (q.ext_change_pct < 0) {
            extChangeEl.className = 'watchlist-ext-change negative';
            extChangeEl.textContent = `${q.ext_change_pct.toFixed(2)}%`;
          } else {
            extChangeEl.className = 'watchlist-ext-change neutral';
            extChangeEl.textContent = '0.00%';
          }
        } else {
          extChangeEl.className = 'watchlist-ext-change neutral is-empty';
          extChangeEl.textContent = '';
        }
      }
    });
  }

  async addTicker(ticker) {
    if (!this.selectedWatchlistId) {
      this.showValidationMessage('Please select or create a watchlist first.', true);
      return;
    }

    const input = this.container?.querySelector?.('#watchlistTickerInput');
    const addBtn = this.container?.querySelector?.('#watchlistAddBtn');

    if (addBtn) addBtn.disabled = true;
    this.clearValidationMessage();

    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists/${this.selectedWatchlistId}/tickers`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ticker })
      });

      const data = await res.json();

      if (res.status === 201) {
        if (input) input.value = '';
        const indexText = (data.indices && data.indices.length > 0) ? ` (${data.indices.join(' · ')})` : '';
        this.showValidationMessage(`✓ ${data.ticker} added successfully${indexText}.`, false);
        await this.loadWatchlists();
      } else if (res.status === 400) {
        this.showValidationMessage(`⚠ Validation Failed: ${data.detail || 'Symbol not in supported index.'}`, true);
      } else if (res.status === 409) {
        this.showValidationMessage(`⚠ ${ticker} is already present in this watchlist.`, true);
      } else {
        this.showValidationMessage(`⚠ ${data.detail || 'Error adding ticker.'}`, true);
      }
    } catch (err) {
      console.error('[Watchlist] Add ticker error:', err);
      this.showValidationMessage(`⚠ ${err.message}`, true);
    } finally {
      if (addBtn) addBtn.disabled = false;
    }
  }

  async removeTicker(ticker) {
    if (!this.selectedWatchlistId) return;

    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists/${this.selectedWatchlistId}/tickers/${encodeURIComponent(ticker)}`, {
        method: 'DELETE'
      });

      if (res.ok) {
        this.showValidationMessage(`Removed ${ticker}.`, false);
        await this.loadWatchlists();
      } else {
        const err = await res.json();
        this.showValidationMessage(`Error removing ticker: ${err.detail || res.statusText}`, true);
      }
    } catch (err) {
      console.error('[Watchlist] Remove ticker error:', err);
      this.showValidationMessage(`Error removing ticker: ${err.message}`, true);
    }
  }

  async createWatchlist(name) {
    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name })
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Failed to create watchlist');
      }

      const created = await res.json();
      this.selectedWatchlistId = created.id;
      this.showValidationMessage(`✓ Watchlist "${created.name}" created.`, false);
      await this.loadWatchlists();
    } catch (err) {
      console.error('[Watchlist] Create error:', err);
      this.showValidationMessage(`Error creating watchlist: ${err.message}`, true);
    }
  }

  async deleteWatchlist(id) {
    try {
      const gatewayUrl = AppState.getGatewayUrl();
      const res = await fetchWithAuth(`${gatewayUrl}/api/watchlists/${id}`, {
        method: 'DELETE'
      });

      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || 'Failed to delete watchlist');
      }

      this.selectedWatchlistId = null;
      this.showValidationMessage('Watchlist deleted.', false);
      await this.loadWatchlists();
    } catch (err) {
      console.error('[Watchlist] Delete error:', err);
      this.showValidationMessage(`Error deleting watchlist: ${err.message}`, true);
    }
  }

  drillDownToCockpit(ticker) {
    if (!ticker) return;
    if (typeof window !== 'undefined' && window.quantApp) {
      if (window.quantApp.tabManager) {
        window.quantApp.tabManager.switchTab('cockpit');
      }
      if (window.quantApp.cockpitView && typeof window.quantApp.cockpitView.searchTicker === 'function') {
        const input = (typeof document !== 'undefined' && typeof document.querySelector === 'function')
          ? document.querySelector('#cockpitSearchInput')
          : null;
        if (input) input.value = ticker;
        window.quantApp.cockpitView.searchTicker(ticker);
      }
    }
  }

  showToast(message) {
    if (typeof document === 'undefined') return;
    const existing = document.querySelector('.watchlist-toast');
    if (existing) existing.remove();
    const toast = document.createElement('div');
    toast.className = 'watchlist-toast';
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => {
      toast.classList.add('fade-out');
      setTimeout(() => toast.remove(), 400);
    }, 3500);
  }

  destroy() {
    this.stopQuotePolling();
    if (this.visibilityHandler && typeof document !== 'undefined') {
      document.removeEventListener('visibilitychange', this.visibilityHandler);
      this.visibilityHandler = null;
    }
    if (this.container) {
      this.container.innerHTML = '';
    }
  }
}
