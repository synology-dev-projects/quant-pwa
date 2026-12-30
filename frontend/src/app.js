import { AppState, fetchWithAuth } from './state.js?v=30';
import { TabManager } from './tabs/tab_manager.js?v=30';
import { OverviewView } from './tabs/overview_view.js?v=41';
import { CockpitView } from './tabs/cockpit_view.js?v=38';
import { RadarView } from './tabs/radar_view.js?v=38';
import { FlowView } from './tabs/flow_view.js?v=38';
import { WatchlistView } from './tabs/watchlist_view.js?v=39';
import { SectorsView } from './tabs/sectors_view.js?v=4';
import { Lightbox } from './components/lightbox.js?v=30';
import { LockScreen } from './components/lock_screen.js?v=30';
import { SettingsModal } from './components/settings_modal.js?v=38';
import { DiagnosticsModal } from './components/diagnostics_modal.js?v=30';
import { MarketStatusBar } from './components/market_status_bar.js?v=39';

class App {
  constructor() {
    this.overviewView = new OverviewView();
    this.cockpitView = new CockpitView();
    this.radarView = new RadarView();
    this.flowView = new FlowView();
    this.watchlistView = new WatchlistView();
    this.sectorsView = new SectorsView();
    this.lightbox = new Lightbox();
    window.quantLightbox = this.lightbox;

    this.diagnosticsModal = new DiagnosticsModal();
    window.quantDiagnostics = this.diagnosticsModal;
    window.quantApp = this;

    this.tabManager = null;
    this.lockScreen = null;
    this.settingsModal = null;
    this.marketStatusBar = null;

    this.init();
  }

  async init() {
    this.initMarketStatusBar();
    this.initTabs();
    this.initLockScreen();
    this.initSettingsModal();
    this.registerServiceWorker();
    this.checkUpdateBanner();

    // Check 6-hour session authentication
    const isAuthenticated = await this.lockScreen.checkAuthentication();
    if (isAuthenticated) {
      this.onUnlocked();
    }
  }

  checkUpdateBanner() {
    const updatedVer = sessionStorage.getItem('quant_update_banner');
    if (updatedVer) {
      sessionStorage.removeItem('quant_update_banner');
      const toast = document.createElement('div');
      toast.className = 'update-success-toast';
      toast.innerHTML = `<span class="status-dot dot-live"></span> <span><b>Quant AI Updated:</b> Build ${updatedVer} is active &amp; verified fresh.</span>`;
      document.body.appendChild(toast);
      setTimeout(() => {
        toast.classList.add('fade-out');
        setTimeout(() => toast.remove(), 400);
      }, 4000);
    }
  }

  initLockScreen() {
    this.lockScreen = new LockScreen(() => this.onUnlocked());
  }

  onUnlocked() {
    if (this.marketStatusBar) {
      this.marketStatusBar.start();
    }
    // Clear any stale unauthenticated caches
    if (this.cockpitView && this.cockpitView.dataCache) {
      this.cockpitView.dataCache.clear();
    }

    // If cockpit tab is active, re-fetch fresh data with valid session token
    if (AppState.getActiveTab() === 'cockpit' && this.cockpitView && this.cockpitView.currentTicker) {
      this.cockpitView.searchTicker(this.cockpitView.currentTicker);
    }
    if (this.radarView) {
      this.radarView.loadAvailableDates();
      if (AppState.getActiveTab() === 'radar') {
        this.radarView.loadScanData();
      }
    }
    if (this.flowView && AppState.getActiveTab() === 'flow') {
      this.flowView.loadFlowData();
    }
    if (this.sectorsView && AppState.getActiveTab() === 'sectors') {
      this.sectorsView.loadSectorData();
    }
    if (this.watchlistView) {
      this.watchlistView.loadAvailableTickers();
      if (AppState.getActiveTab() === 'watchlists') {
        this.watchlistView.loadWatchlists();
      }
    }
    if (this.overviewView && AppState.getActiveTab() === 'overview') {
      this.overviewView.loadCharts();
      this.overviewView.levelsView?.loadLevelsData();
      this.overviewView.macroView?.loadEvents();
    }
  }

  initTabs() {
    const tabBar = document.getElementById('tabBar');
    const tabContent = document.getElementById('tabContent');

    this.tabManager = new TabManager(tabBar, tabContent, (tabId) => {
      AppState.setActiveTab(tabId);
      if (tabId === 'radar' && this.radarView) {
        if (!this.radarView.currentData || !this.radarView.currentData.rows) {
          this.radarView.loadAvailableDates();
          this.radarView.loadScanData();
        }
      }
      if (tabId === 'flow' && this.flowView) {
        if (!this.flowView.currentData) {
          this.flowView.loadFlowData();
        }
      }
      if (tabId === 'sectors' && this.sectorsView) {
        if (!this.sectorsView.currentData) {
          this.sectorsView.loadSectorData();
        } else {
          this.sectorsView._redrawCharts();
        }
      }
      if (tabId === 'overview' && this.overviewView) {
        if (!this.overviewView.charts || this.overviewView.charts.size === 0) {
          this.overviewView.loadCharts();
        }
        if (this.overviewView.levelsView && !this.overviewView.levelsView.currentData) {
          this.overviewView.levelsView.loadInitialData();
        }
        if (this.overviewView.macroView && (!this.overviewView.macroView.currentEvents || this.overviewView.macroView.currentEvents.length === 0)) {
          this.overviewView.macroView.loadEvents();
        }
      }
      if (tabId === 'watchlists' && this.watchlistView) {
        if (!this.watchlistView.watchlists || this.watchlistView.watchlists.length === 0) {
          this.watchlistView.loadAvailableTickers();
          this.watchlistView.loadWatchlists();
        } else {
          this.watchlistView.startQuotePolling();
        }
      } else if (this.watchlistView) {
        this.watchlistView.stopQuotePolling();
      }
    });

    // 1. Market Overview Tab (Charts + SPX Levels + Economic Events)
    this.tabManager.registerTab({
      id: 'overview',
      title: 'Overview',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="22 7 13.5 15.5 8.5 10.5 2 17"></polyline><polyline points="16 7 22 7 22 13"></polyline></svg>`,
      render: (container) => this.overviewView.render(container)
    });

    // 2. Options Flow Aggregate Tab
    this.tabManager.registerTab({
      id: 'flow',
      title: 'Flow',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"></path></svg>`,
      render: (container) => this.flowView.render(container)
    });

    // 3. Ticker Cockpit Tab
    this.tabManager.registerTab({
      id: 'cockpit',
      title: 'Cockpit',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="7" height="9"></rect><rect x="14" y="3" width="7" height="5"></rect><rect x="14" y="12" width="7" height="9"></rect><rect x="3" y="16" width="7" height="5"></rect></svg>`,
      render: (container) => this.cockpitView.render(container)
    });

    // 4. Confluence Radar Tab
    this.tabManager.registerTab({
      id: 'radar',
      title: 'Radar',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><path d="M12 2a10 10 0 0 1 10 10"></path><path d="M12 6a6 6 0 0 1 6 6"></path><circle cx="12" cy="2" r="2"></circle></svg>`,
      render: (container) => this.radarView.render(container)
    });

    // 5. Watchlists Tab
    this.tabManager.registerTab({
      id: 'watchlists',
      title: 'Watchlists',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"></path></svg>`,
      render: (container) => this.watchlistView.render(container)
    });

    // 6. Sectors Rotation RRG Tab
    this.tabManager.registerTab({
      id: 'sectors',
      title: 'Sectors',
      iconSvg: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"></circle><line x1="3" y1="12" x2="21" y2="12"></line><line x1="12" y1="3" x2="12" y2="21"></line><circle cx="16" cy="8" r="2"></circle></svg>`,
      render: (container) => this.sectorsView.render(container)
    });

    // Activate initial tab from localStorage
    const savedTab = AppState.getActiveTab();
    const validTabs = ['overview', 'flow', 'cockpit', 'radar', 'watchlists', 'sectors'];
    const activeTab = validTabs.includes(savedTab) ? savedTab : 'overview';
    this.tabManager.switchTab(activeTab);
  }

  initMarketStatusBar() {
    const mount = document.getElementById('marketStatusBar');
    if (mount) {
      this.marketStatusBar = new MarketStatusBar(mount);
    }
  }

  initSettingsModal() {
    this.settingsModal = new SettingsModal({
      onSettingsChanged: () => {},
      onLockApp: () => {
        this.marketStatusBar?.stop();
        this.lockScreen?.show();
      }
    });
  }

  handleUnauthorized(message) {
    this.marketStatusBar?.stop();
    AppState.clearSession();
    if (this.lockScreen) {
      this.lockScreen.show();
      this.lockScreen.showError(message || 'Session expired. Please unlock the app.');
    }
  }

  registerServiceWorker() {
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('./sw.js').then((reg) => {
          reg.update();
          reg.onupdatefound = () => {
            const installingWorker = reg.installing;
            if (installingWorker) {
              installingWorker.onstatechange = () => {
                if (installingWorker.state === 'installed' && navigator.serviceWorker.controller) {
                  // Promptly reload so user gets new tab
                  window.location.reload();
                }
              };
            }
          };
        }).catch((err) => {
          console.log('ServiceWorker registration failed: ', err);
        });
      });
    }
  }
}

// Bootstrap on DOM ready
document.addEventListener('DOMContentLoaded', () => {
  new App();
});
