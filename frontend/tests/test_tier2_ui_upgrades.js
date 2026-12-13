/**
 * Unit tests for Tier 2 Trader & Quant UI Upgrades:
 * - CockpitView flow hurdles, Net Bull/Bear summary, DTE & VOL/OI columns, no SYMBOL column
 * - WatchlistView 1D CHG, REGIME, C/P, WALLS columns
 * - MacroView ET timestamp formatting and decoupled Currency + Impact filtering
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { formatMacroEtTimestamp, MacroView } from '../src/tabs/macro_view.js';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const srcRoot = path.resolve(__dirname, '../src');

// 1. MacroView ET timestamp & dual filter logic
{
  const formatted = formatMacroEtTimestamp('2026-12-10T13:30:00Z');
  assert.ok(formatted.endsWith('ET'), `Expected ET suffix, got ${formatted}`);
  assert.ok(formatted.includes('08:30'), `Expected 08:30 ET for 13:30Z, got ${formatted}`);

  const mv = new MacroView();
  assert.equal(mv.currencyFilter, 'USD');
  assert.equal(mv.impactFilter, 'HIGH');
  mv.currentEvents = [
    { event_id: '1', country: 'USD', impact_tier: 'High', title: 'CPI' },
    { event_id: '2', country: 'USD', impact_tier: 'Low', title: 'Claims' },
    { event_id: '3', country: 'EUR', impact_tier: 'High', title: 'ECB' }
  ];
  const filtered = mv.getFilteredEvents();
  assert.equal(filtered.length, 1);
  assert.equal(filtered[0].event_id, '1');

  mv.impactFilter = 'ALL';
  assert.equal(mv.getFilteredEvents().length, 2);
}

// 2. CockpitView Flow Table upgrades & Cut 5
{
  const cockpitSrc = fs.readFileSync(path.join(srcRoot, 'tabs/cockpit_view.js'), 'utf8');
  assert.ok(cockpitSrc.includes('flowHurdleChips'));
  assert.ok(cockpitSrc.includes('cockpitFlowSummaryBar'));
  assert.ok(cockpitSrc.includes("'DTE'"));
  assert.ok(cockpitSrc.includes("'VOL/OI'"));
  assert.equal(cockpitSrc.includes("['DATE', 'EXP', 'SYMBOL'"), false, 'Redundant SYMBOL column must be removed');
}

// 3. WatchlistView Quant Monitor upgrades
{
  const wlSrc = fs.readFileSync(path.join(srcRoot, 'tabs/watchlist_view.js'), 'utf8');
  assert.equal(wlSrc.includes('24H CHG'), false, '24H CHG should be renamed to 1D CHG');
  assert.ok(wlSrc.includes('1D CHG'));
  assert.ok(wlSrc.includes('loadQuantSnapshots'));
  assert.ok(wlSrc.includes('wl-regime-pill'));
  assert.ok(wlSrc.includes('wl-walls-cell'));
}

console.log('✅ test_tier2_ui_upgrades.js passed');
