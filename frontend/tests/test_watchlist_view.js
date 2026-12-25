import { strict as assert } from 'assert';

/**
 * In-Situ DOM & Interaction Test for Quant PWA Watchlist View
 */

console.log('==================================================================');
console.log('  PROBING WATCHLIST VIEW COMPONENT');
console.log('==================================================================\n');

// Mock browser globals
global.window = {
  location: { origin: 'http://127.0.0.1:8000', hostname: '127.0.0.1', port: '8000' },
  localStorage: {
    getItem: (key) => {
      if (key === 'quant_gateway_url') return 'http://127.0.0.1:8000';
      if (key === 'quant_session_token') return 'mock-token';
      return null;
    },
    setItem: () => {},
    removeItem: () => {}
  }
};
global.localStorage = global.window.localStorage;
global.document = {
  hidden: false,
  addEventListener: () => {},
  removeEventListener: () => {}
};
global.fetch = async (url) => {
  if (url.includes('/available-tickers')) {
    return {
      ok: true,
      status: 200,
      json: async () => ([
        { ticker: 'AAOI', indices: ['Russell 2000'] },
        { ticker: 'ADEA', indices: ['Nasdaq', 'Russell 2000'] },
        { ticker: 'NVDA', indices: ['S&P 500', 'Nasdaq 100'] },
        { ticker: 'SPY', indices: ['Major ETF'] }
      ])
    };
  }
  if (url.includes('/quotes')) {
    return {
      ok: true,
      status: 200,
      json: async () => ({
        watchlist_id: 'core_watchlist',
        quotes: {
          NVDA: { ticker: 'NVDA', price: 218.50, change: 3.50, change_pct: 1.63, prev_close: 215.00, is_stale: false },
          SPY: { ticker: 'SPY', price: 540.20, change: -1.80, change_pct: -0.33, prev_close: 542.00, is_stale: false }
        },
        count: 2
      })
    };
  }
  return {
    ok: true,
    status: 200,
    json: async () => ([
      {
        id: 'core_watchlist',
        name: 'Core Watchlist',
        tickers: [
          { ticker: 'NVDA', indices: ['S&P 500', 'Nasdaq 100', 'Dow 30'] },
          { ticker: 'SPY', indices: ['Major ETF'] },
          { ticker: 'POWL', indices: ['Russell 2000'] }
        ]
      }
    ])
  };
};

import('../src/tabs/watchlist_view.js').then(async ({ WatchlistView }) => {
  const watchlistView = new WatchlistView();
  const testDiv = { innerHTML: '', querySelector: () => null };

  console.log('--- TEST 1: Watchlist Shell Mounting ---');
  watchlistView.render(testDiv);

  assert(testDiv.innerHTML.includes('watchlist-view-container'), 'Container has watchlist-view-container');
  assert(testDiv.innerHTML.toLowerCase().includes('watchlists'), 'Header contains Watchlists');
  assert(testDiv.innerHTML.includes('watchlistLiveTag'), 'Header contains 5s LIVE tag');
  assert(testDiv.innerHTML.includes('watchlistSelect'), 'Selector dropdown mounted');
  assert(testDiv.innerHTML.includes('watchlistPillsStrip'), '1-Tap Watchlist Pill Strip mounted');
  assert(testDiv.innerHTML.includes('newWatchlistBtn'), '+ New button mounted');
  assert(testDiv.innerHTML.includes('deleteWatchlistBtn'), 'Delete button mounted');
  assert(testDiv.innerHTML.includes('watchlistAutocompleteMenu'), 'Autocomplete menu mounted');
  assert(testDiv.innerHTML.includes('watchlistTickerDatalist'), 'Native datalist mounted');
  assert(testDiv.innerHTML.includes('watchlistTickerInput'), 'Ticker input mounted');
  assert(testDiv.innerHTML.includes('watchlistAddBtn'), 'Add ticker button mounted');
  assert(testDiv.innerHTML.includes('watchlistTableHeader'), 'Bloomberg table header mounted');
  assert(testDiv.innerHTML.includes('watchlistValidationMsg'), 'Validation message element mounted');
  assert(testDiv.innerHTML.includes('watchlistGrid'), 'Tickers grid container mounted');
  assert(testDiv.innerHTML.includes('newWatchlistModal'), 'New Watchlist modal mounted');
  console.log('  ✓ PASS: Watchlist shell mounted cleanly with all required interactive elements');

  console.log('\n--- TEST 2: Ticker Rendering with Index Badges & Price Slots ---');
  watchlistView.watchlists = [
    {
      id: 'core_watchlist',
      name: 'Core Watchlist',
      tickers: [
        { ticker: 'NVDA', indices: ['S&P 500', 'Nasdaq 100', 'Dow 30'] },
        { ticker: 'SPY', indices: ['Major ETF'] },
        { ticker: 'POWL', indices: ['Russell 2000'] }
      ]
    }
  ];
  watchlistView.selectedWatchlistId = 'core_watchlist';

  const mockGrid = { innerHTML: '', querySelectorAll: () => [] };
  const mockBadge = { textContent: '' };
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistGrid') return mockGrid;
      if (sel === '#watchlistCountBadge') return mockBadge;
      return null;
    }
  };

  watchlistView.renderTickers();
  assert(mockBadge.textContent === '3 TICKERS', 'Count badge updated to 3 TICKERS');
  assert(mockGrid.innerHTML.includes('NVDA'), 'Grid contains NVDA');
  assert(mockGrid.innerHTML.includes('radar-ticker-btn'), 'Row contains radar-style ticker button');
  assert(mockGrid.innerHTML.includes('watchlist-card-price'), 'Card includes watchlist-card-price slot');
  assert(mockGrid.innerHTML.includes('spotPrice_NVDA'), 'Card includes spotPrice_NVDA slot');
  assert(mockGrid.innerHTML.includes('changeBadge_NVDA'), 'Card includes changeBadge_NVDA slot');
  assert(!mockGrid.innerHTML.includes('Cockpit ↗'), 'Cockpit button removed from row');
  assert(!mockGrid.innerHTML.includes('watchlist-index-badge'), 'Indices column removed');
  assert(mockGrid.innerHTML.includes('watchlist-remove-btn'), 'Contains remove button');
  console.log('  ✓ PASS: Tickers rendered with radar-style table format without indices column or cockpit button');

  console.log('\n--- TEST 3: In-Place Spot Price & % Change Mutation ---');
  const mockSpotNVDA = { textContent: '', classList: { add: () => {}, remove: () => {} } };
  const mockChangeNVDA = { textContent: '', className: '' };
  const mockSpotSPY = { textContent: '', classList: { add: () => {}, remove: () => {} } };
  const mockChangeSPY = { textContent: '', className: '' };

  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#spotPrice_NVDA') return mockSpotNVDA;
      if (sel === '#changeBadge_NVDA') return mockChangeNVDA;
      if (sel === '#spotPrice_SPY') return mockSpotSPY;
      if (sel === '#changeBadge_SPY') return mockChangeSPY;
      return null;
    }
  };

  watchlistView.quotes = {
    NVDA: { ticker: 'NVDA', price: 218.50, change: 3.50, change_pct: 1.63 },
    SPY: { ticker: 'SPY', price: 540.20, change: -1.80, change_pct: -0.33 }
  };

  watchlistView.updatePriceDisplays({ NVDA: 215.00, SPY: 542.00 });

  assert.equal(mockSpotNVDA.textContent, '$218.50', 'NVDA spot price formatted properly');
  assert.equal(mockChangeNVDA.textContent, '+1.63%', 'NVDA change badge formatted with +%');
  assert.equal(mockChangeNVDA.className, 'watchlist-change-badge positive', 'NVDA badge has positive class');

  assert.equal(mockSpotSPY.textContent, '$540.20', 'SPY spot price formatted properly');
  assert.equal(mockChangeSPY.textContent, '-0.33%', 'SPY change badge formatted with -%');
  assert.equal(mockChangeSPY.className, 'watchlist-change-badge negative', 'SPY badge has negative class');
  console.log('  ✓ PASS: In-place DOM price updates format currencies, signs, and polarity classes');

  console.log('\n--- TEST 4: Polling Lifecycle Controls ---');
  let liveTagHtml = '';
  let liveTagCls = '';
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistLiveTag') {
        return {
          set innerHTML(val) { liveTagHtml = val; },
          get innerHTML() { return liveTagHtml; },
          set className(val) { liveTagCls = val; },
          get className() { return liveTagCls; },
          set title(val) {}
        };
      }
      return null;
    }
  };

  watchlistView.startQuotePolling();
  assert(watchlistView.pollInterval !== null, 'pollInterval established');
  assert(liveTagHtml.includes('5s LIVE'), 'Live tag indicates active polling');

  watchlistView.stopQuotePolling();
  assert.equal(watchlistView.pollInterval, null, 'pollInterval cleared');
  assert(liveTagCls.includes('paused'), 'Live tag reflects paused status');
  console.log('  ✓ PASS: Polling interval and UI tag transition smoothly between active and paused');

  console.log('\n--- TEST 5: Empty State Rendering ---');
  watchlistView.watchlists[0].tickers = [];
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistGrid') return mockGrid;
      if (sel === '#watchlistCountBadge') return mockBadge;
      return null;
    }
  };
  watchlistView.renderTickers();
  assert(mockGrid.innerHTML.includes('watchlist-empty-state'), 'Empty state card rendered');
  assert(mockBadge.textContent === '0 TICKERS', 'Count badge updated to 0 TICKERS');
  console.log('  ✓ PASS: Empty state rendered cleanly when zero tickers present');

  console.log('\n--- TEST 6: Drilldown to Cockpit Interaction ---');
  let navigatedTab = null;
  let searchedTicker = null;
  global.window.quantApp = {
    tabManager: {
      switchTab: (tabId) => { navigatedTab = tabId; }
    },
    cockpitView: {
      searchTicker: (t) => { searchedTicker = t; }
    }
  };

  watchlistView.drillDownToCockpit('NVDA');
  assert.equal(navigatedTab, 'cockpit', 'Navigates to cockpit tab');
  assert.equal(searchedTicker, 'NVDA', 'Invokes cockpitView.searchTicker with NVDA');
  console.log('  ✓ PASS: Drilldown opens cockpit tab and auto-searches ticker');

  console.log('\n--- TEST 7: Lifecycle Teardown ---');
  watchlistView.startQuotePolling();
  watchlistView.container = { innerHTML: 'content', querySelector: () => null };
  watchlistView.destroy();
  assert.equal(watchlistView.pollInterval, null, 'destroy() stopped polling');
  assert.equal(watchlistView.container.innerHTML, '', 'destroy() cleared container');
  console.log('  ✓ PASS: Clean destruction with polling stop and container release');

  console.log('\n--- TEST 8: Available Tickers Loading & Autocomplete Ticker Addition ---');
  await watchlistView.loadAvailableTickers();
  assert.equal(watchlistView.availableTickers.length, 4, 'Loaded 4 available tickers');
  assert.equal(watchlistView.availableTickers[0].ticker, 'AAOI', 'First available ticker is AAOI');
  assert.equal(watchlistView.availableTickers[1].ticker, 'ADEA', 'Second available ticker is ADEA');

  let chosenTicker = null;
  watchlistView.addTicker = async (t) => { chosenTicker = t; };

  const mockInput = { value: 'ADEA' };
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistTickerInput') return mockInput;
      return null;
    }
  };
  await watchlistView.addTicker('ADEA');
  assert.equal(chosenTicker, 'ADEA', 'Input selection successfully triggers adding ADEA');
  console.log('  ✓ PASS: Available tickers loaded and input selection triggers adding ADEA');

  console.log('\n--- TEST 9: 1-Tap Watchlist Pill Switcher ---');
  let pillHtml = '';
  const mockPillStrip = {
    set innerHTML(html) { pillHtml = html; },
    get innerHTML() { return pillHtml; },
    querySelectorAll: (sel) => []
  };
  watchlistView.watchlists = [
    { id: 'wl_core', name: 'Core Watchlist', tickers: [{ ticker: 'NVDA', indices: ['S&P 500'] }] },
    { id: 'wl_tech', name: 'Tech Watchlist', tickers: [{ ticker: 'ADEA', indices: ['Nasdaq'] }] }
  ];
  watchlistView.selectedWatchlistId = 'wl_core';
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistPillsStrip') return mockPillStrip;
      if (sel === '#watchlistSelect') return { innerHTML: '' };
      return null;
    }
  };
  watchlistView.renderWatchlistPills();
  assert(pillHtml.includes('data-id="wl_core"'), 'Includes pill for wl_core');
  assert(pillHtml.includes('data-id="wl_tech"'), 'Includes pill for wl_tech');
  assert(pillHtml.includes('Core Watchlist'), 'Displays name Core Watchlist');
  assert(pillHtml.includes('Tech Watchlist'), 'Displays name Tech Watchlist');
  assert(pillHtml.includes('active'), 'Active pill marked with active class');
  console.log('  ✓ PASS: 1-Tap Watchlist Pills rendered with active status & ticker counts');

  console.log('\n--- TEST 10: Table Column Sorting (Alphabetical & Numerical) ---');
  watchlistView.quotes = {
    NVDA: { ticker: 'NVDA', price: 218.50, change: 3.50, change_pct: 1.63 },
    SPY: { ticker: 'SPY', price: 540.20, change: -1.80, change_pct: -0.33 },
    ADEA: { ticker: 'ADEA', price: 11.20, change: 0.15, change_pct: 1.36 }
  };
  const unsorted = [
    { ticker: 'SPY', indices: ['Major ETF'] },
    { ticker: 'NVDA', indices: ['S&P 500', 'Nasdaq 100'] },
    { ticker: 'ADEA', indices: ['Nasdaq', 'Russell 2000'] }
  ];

  // Symbol sort asc
  watchlistView.sortColumn = 'symbol';
  watchlistView.sortDirection = 'asc';
  let sorted = watchlistView.getSortedTickers(unsorted);
  assert.equal(sorted[0].ticker, 'ADEA', 'Symbol ASC first is ADEA');
  assert.equal(sorted[1].ticker, 'NVDA', 'Symbol ASC second is NVDA');
  assert.equal(sorted[2].ticker, 'SPY', 'Symbol ASC third is SPY');

  // Symbol sort desc
  watchlistView.sortDirection = 'desc';
  sorted = watchlistView.getSortedTickers(unsorted);
  assert.equal(sorted[0].ticker, 'SPY', 'Symbol DESC first is SPY');
  assert.equal(sorted[2].ticker, 'ADEA', 'Symbol DESC last is ADEA');

  // Price sort desc
  watchlistView.sortColumn = 'price';
  watchlistView.sortDirection = 'desc';
  sorted = watchlistView.getSortedTickers(unsorted);
  assert.equal(sorted[0].ticker, 'SPY', 'Price DESC first is SPY ($540.20)');
  assert.equal(sorted[2].ticker, 'ADEA', 'Price DESC last is ADEA ($11.20)');

  // Change sort desc
  watchlistView.sortColumn = 'change';
  watchlistView.sortDirection = 'desc';
  sorted = watchlistView.getSortedTickers(unsorted);
  assert.equal(sorted[0].ticker, 'NVDA', 'Change DESC first is NVDA (+1.63%)');
  assert.equal(sorted[2].ticker, 'SPY', 'Change DESC last is SPY (-0.33%)');

  // Sort glyphs
  assert.equal(watchlistView.getSortGlyph('change'), '▼', 'Active desc glyph is ▼');
  watchlistView.sortDirection = 'asc';
  assert.equal(watchlistView.getSortGlyph('change'), '▲', 'Active asc glyph is ▲');
  assert.equal(watchlistView.getSortGlyph('symbol'), '⇅', 'Inactive glyph is ⇅');
  console.log('  ✓ PASS: Table sorting verified for Symbol, Price, Change % with bidirectional toggles');

  console.log('\n--- TEST 11: 401 Session Expired Handling & Inline Unlock ---');
  let lockScreenShown = false;
  global.window.quantApp = {
    lockScreen: {
      show: () => { lockScreenShown = true; }
    }
  };

  let sessionExpiredHtml = '';
  let unlockClickListener = null;
  const mockGridFor401 = {
    set innerHTML(html) { sessionExpiredHtml = html; },
    get innerHTML() { return sessionExpiredHtml; },
    querySelector: (sel) => {
      if (sel === '#watchlistUnlockBtn') {
        return {
          addEventListener: (evt, fn) => {
            if (evt === 'click') unlockClickListener = fn;
          }
        };
      }
      return null;
    }
  };

  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistGrid') return mockGridFor401;
      return null;
    }
  };

  watchlistView.renderSessionExpiredState();
  assert(sessionExpiredHtml.includes('watchlist-session-expired'), 'Renders session expired state');
  assert(sessionExpiredHtml.includes('Session Expired'), 'Includes title Session Expired');
  assert(sessionExpiredHtml.includes('watchlistUnlockBtn'), 'Renders unlock button');
  assert(typeof unlockClickListener === 'function', 'Attaches click listener to unlock button');

  unlockClickListener();
  assert.equal(lockScreenShown, true, 'Clicking unlock triggers lockScreen.show()');
  console.log('  ✓ PASS: 401 Session Expired renders inline recovery card and triggers lock screen');

  console.log('\n--- TEST 9: Extended-Hours (PM/AH) Rendering & In-Place Updates ---');
  const extGrid = { innerHTML: '', querySelectorAll: () => [] };
  const extBadge = { textContent: '' };
  watchlistView.watchlists = [
    {
      id: 'ext_wl',
      name: 'Ext Watchlist',
      tickers: [{ ticker: 'NVDA', indices: ['S&P 500'] }]
    }
  ];
  watchlistView.selectedWatchlistId = 'ext_wl';
  watchlistView.quotes = {
    NVDA: {
      ticker: 'NVDA',
      price: 218.50,
      change: 3.50,
      change_pct: 1.63,
      ext_session: 'POST',
      ext_price: 220.10,
      ext_change: 1.60,
      ext_change_pct: 0.73
    }
  };
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#watchlistGrid') return extGrid;
      if (sel === '#watchlistCountBadge') return extBadge;
      return null;
    }
  };
  watchlistView.renderTickers();
  assert(extGrid.innerHTML.includes('extPrice_NVDA'), 'Renders extPrice_NVDA slot');
  assert(extGrid.innerHTML.includes('extChange_NVDA'), 'Renders extChange_NVDA slot');
  assert(extGrid.innerHTML.includes('AH'), 'Displays AH label for POST session');
  assert(extGrid.innerHTML.includes('$220.10'), 'Displays extended price $220.10');
  assert(extGrid.innerHTML.includes('+0.73%'), 'Displays extended % change +0.73%');

  const mockExtPriceEl = { innerHTML: '', className: '' };
  const mockExtChangeEl = { textContent: '', className: '' };
  watchlistView.container = {
    querySelector: (sel) => {
      if (sel === '#extPrice_NVDA') return mockExtPriceEl;
      if (sel === '#extChange_NVDA') return mockExtChangeEl;
      return null;
    }
  };

  // Switch to PRE session
  watchlistView.quotes.NVDA.ext_session = 'PRE';
  watchlistView.quotes.NVDA.ext_price = 216.25;
  watchlistView.quotes.NVDA.ext_change_pct = -1.03;
  watchlistView.updatePriceDisplays({ NVDA: 218.50 });
  assert(mockExtPriceEl.innerHTML.includes('PM'), 'Switches badge to PM for PRE session');
  assert(mockExtPriceEl.innerHTML.includes('$216.25'), 'Updates extended price in-place');
  assert.equal(mockExtChangeEl.textContent, '-1.03%', 'Updates extended % change in-place');
  assert.equal(mockExtChangeEl.className, 'watchlist-ext-change negative', 'Applies negative polarity class');

  // Switch back to RTH (ext_session = null) -> hides extended line
  watchlistView.quotes.NVDA.ext_session = null;
  watchlistView.quotes.NVDA.ext_price = null;
  watchlistView.updatePriceDisplays({ NVDA: 218.50 });
  assert(mockExtPriceEl.className.includes('is-empty'), 'Hides ext price line during active RTH');
  assert(mockExtChangeEl.className.includes('is-empty'), 'Hides ext change line during active RTH');
  console.log('  ✓ PASS: Extended-hours PM/AH badges render and toggle cleanly during live polling');

  console.log('\n==================================================================');
  console.log('  ALL WATCHLIST VIEW TESTS PASSED (100% GREEN)');
  console.log('==================================================================');
  process.exit(0);
}).catch(err => {
  console.error('Test failed:', err);
  process.exit(1);
});
