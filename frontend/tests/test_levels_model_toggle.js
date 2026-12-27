import assert from 'node:assert/strict';
import {
  formatCloseProbBadge,
  normalizeLevelSource,
  renderModelToggleHtml,
  renderShadowComparisonRibbon,
} from '../src/components/levels_model_toggle.js';

// 1. Source normalization
assert.equal(normalizeLevelSource('MODEL'), 'model');
assert.equal(normalizeLevelSource('shadow'), 'shadow');
assert.equal(normalizeLevelSource('invalid'), 'te');

// 2. Toggle HTML renders 3 pills with 44px touch targets
const html = renderModelToggleHtml('shadow');
assert.ok(html.includes('data-level-source="te"'));
assert.ok(html.includes('data-level-source="model"'));
assert.ok(html.includes('data-level-source="shadow"'));
assert.ok(html.includes('min-height:44px'));
assert.ok(html.includes('aria-pressed="true"'));

// 3. Probability badge formatting
const sellBadge = formatCloseProbBadge({ type: 'SELL', prob_close_above: 0.28, prob_close_below: 0.72 });
assert.ok(sellBadge.includes('P(&lt;Lvl) 72%') || sellBadge.includes('P(<Lvl) 72%'));
const buyBadge = formatCloseProbBadge({ type: 'BUY', prob_close_above: 0.76, prob_close_below: 0.24 });
assert.ok(buyBadge.includes('P(>Lvl) 76%'));
assert.equal(formatCloseProbBadge({ type: 'BUY' }), '');

// 4. Shadow ribbon rendering & hiding
const mockEl = { style: { display: '' }, innerHTML: '' };
renderShadowComparisonRibbon(mockEl, {
  te_count: 5,
  model_count: 6,
  mae_pts: 4.2,
  match_10pt_pct: 80,
  iv_annual: 0.16,
  model_levels: [{ type: 'SELL', price_display: '6,050.00', prob_close_above: 0.25, prob_close_below: 0.75 }],
});
assert.equal(mockEl.style.display, 'block');
assert.ok(mockEl.innerHTML.includes('4.2 pts'));
assert.ok(mockEl.innerHTML.includes('80%'));

renderShadowComparisonRibbon(mockEl, null);
assert.equal(mockEl.style.display, 'none');
assert.equal(mockEl.innerHTML, '');

console.log('✓ test_levels_model_toggle.js passed');
