/**
 * Unit tests for Tier 1 Trader & Quant UI Upgrades:
 * - MarketStatusBar helpers (ET session, countdown, next USD High-Impact filter)
 * - QuantChart DTE helpers (getDteDays, isMonthlyOpex)
 * - Structural invariants for CockpitView, RadarView, and FlowView
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  BANNER_TICKERS,
  getMarketSessionStatus,
  formatMacroCountdown,
  findNextHighImpactEvent
} from '../src/components/market_status_bar.js';
import { getDteDays } from '../src/components/quant_chart.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const srcRoot = path.resolve(__dirname, '../src');

// 1. MarketStatusBar session detection (ET)
{
  // Wednesday 10:30 AM ET -> RTH (2026-12-09T15:30:00Z is 10:30 EST)
  const rth = getMarketSessionStatus(new Date('2026-12-09T15:30:00Z'));
  assert.equal(rth.session, 'RTH');
  assert.equal(rth.isActive, true);

  // Wednesday 07:00 AM ET -> PRE (2026-12-09T12:00:00Z is 07:00 EST)
  const pre = getMarketSessionStatus(new Date('2026-12-09T12:00:00Z'));
  assert.equal(pre.session, 'PRE');
  assert.equal(pre.isActive, true);

  // Wednesday 17:30 ET -> AH (2026-12-09T22:30:00Z is 17:30 EST)
  const ah = getMarketSessionStatus(new Date('2026-12-09T22:30:00Z'));
  assert.equal(ah.session, 'AH');
  assert.equal(ah.isActive, true);

  // Saturday -> CLOSED
  const wknd = getMarketSessionStatus(new Date('2026-12-12T16:00:00Z'));
  assert.equal(wknd.session, 'CLOSED');
  assert.equal(wknd.isActive, false);
}

// 2. Next USD High-Impact Event selection & countdown
{
  const nowMs = Date.parse('2026-12-10T12:00:00Z');
  const events = [
    { event_id: '1', country: 'EUR', impact_tier: 'High', title: 'ECB', event_timestamp: '2026-12-10T12:30:00Z' },
    { event_id: '2', country: 'USD', impact_tier: 'Low', title: 'Claims Minor', event_timestamp: '2026-12-10T12:15:00Z' },
    { event_id: '3', country: 'USD', impact_tier: 'High', title: 'Past CPI', event_timestamp: '2026-12-10T11:00:00Z' },
    { event_id: '4', country: 'USD', impact_tier: 'High', title: 'FOMC Rate Decision', event_timestamp: '2026-12-10T14:15:00Z' }
  ];
  const next = findNextHighImpactEvent(events, nowMs);
  assert.ok(next);
  assert.equal(next.event_id, '4');
  assert.equal(formatMacroCountdown(next.event_timestamp, nowMs), 'in 2h 15m');
}

// 3. Banner Tickers & QuantChart DTE helper
{
  assert.deepEqual(BANNER_TICKERS, ['SPX', 'QQQ', 'VIX', 'BTC']);
  const ref = new Date('2026-12-14T15:00:00Z'); // Monday Dec 14, 2026 (10:00 ET)
  assert.equal(getDteDays('2026-12-14', ref), 0);
  assert.equal(getDteDays('2026-12-18', ref), 4);
}

// 4. Cut & Upgrade invariants across views
{
  const cockpitSrc = fs.readFileSync(path.join(srcRoot, 'tabs/cockpit_view.js'), 'utf8');
  assert.equal(cockpitSrc.includes('simulateSynthesisStream'), false, 'Fake synthesis fallback must be removed');
  assert.equal(cockpitSrc.includes('cockpitPanelHero'), false, 'Cockpit AI summary panel must be removed');
  assert.ok(cockpitSrc.includes('cockpitProvenanceBadge'));
  assert.ok(cockpitSrc.includes('klNetGex'));

  const chartSrc = fs.readFileSync(path.join(srcRoot, 'components/quant_chart.js'), 'utf8');
  assert.equal(chartSrc.includes('macro-box summary-box'), false, 'Duplicate QuantChart macro boxes must be removed');
  assert.ok(chartSrc.includes('CALL_PALETTE'));
  assert.ok(chartSrc.includes('PUT_PALETTE'));
  assert.equal(chartSrc.includes('chart-dte-filter'), false, 'DTE filter buttons must be removed');

  const radarSrc = fs.readFileSync(path.join(srcRoot, 'tabs/radar_view.js'), 'utf8');
  assert.equal(radarSrc.includes('radar-ribbon-hint'), false, 'Permanent radar hint banner must be removed');
  assert.ok(radarSrc.includes('renderWallGauge'));
  assert.ok(radarSrc.includes('net_premium_7d'));

  const flowSrc = fs.readFileSync(path.join(srcRoot, 'tabs/flow_view.js'), 'utf8');
  assert.equal(flowSrc.includes('flow-card-subtitle'), false, 'Verbose flow card subtitles must be removed');
  assert.equal(flowSrc.includes('Click any ticker to inspect in Cockpit'), false, 'Permanent flow hint must be removed');
}

console.log('✅ test_tier1_ui_upgrades.js passed');
