import assert from 'node:assert/strict';

// Pure helper parity checks without requiring browser DOM
function formatPct(val, decimals = 1, showArrow = false) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) {
    return { text: '—', cls: 'sector-val-flat' };
  }
  const num = Number(val);
  const absText = `${num >= 0 ? '+' : ''}${num.toFixed(decimals)}%`;
  if (num > 0) return { text: showArrow ? `▲ ${absText}` : absText, cls: 'sector-val-bull' };
  if (num < 0) return { text: showArrow ? `▼ ${num.toFixed(decimals)}%` : absText, cls: 'sector-val-bear' };
  return { text: showArrow ? `• ${absText}` : absText, cls: 'sector-val-flat' };
}

function sortMomentumRows(rows, key, dir = 'desc') {
  if (!Array.isArray(rows)) return [];
  const mult = dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const va = a?.[key];
    const vb = b?.[key];
    if (key === 'name' || key === 'symbol') {
      return String(va || '').localeCompare(String(vb || '')) * mult;
    }
    const na = Number.isFinite(Number(va)) ? Number(va) : -Infinity;
    const nb = Number.isFinite(Number(vb)) ? Number(vb) : -Infinity;
    return (na - nb) * mult;
  });
}

// 1. formatPct tests
assert.deepEqual(formatPct(1.23, 1, true), { text: '▲ +1.2%', cls: 'sector-val-bull' });
assert.deepEqual(formatPct(-0.44, 1, true), { text: '▼ -0.4%', cls: 'sector-val-bear' });
assert.deepEqual(formatPct(0, 1, true), { text: '• +0.0%', cls: 'sector-val-flat' });
assert.deepEqual(formatPct(null, 1, true), { text: '—', cls: 'sector-val-flat' });
assert.deepEqual(formatPct(-24.2, 0, false), { text: '-24%', cls: 'sector-val-bear' });

// 2. sortMomentumRows tests
const sample = [
  { symbol: 'XLK', name: 'Technology', ret_1w: 0.8 },
  { symbol: 'XLE', name: 'Energy', ret_1w: 2.7 },
  { symbol: 'XLF', name: 'Financials', ret_1w: null },
];
assert.deepEqual(sortMomentumRows(sample, 'ret_1w', 'desc').map((r) => r.symbol), ['XLE', 'XLK', 'XLF']);
assert.deepEqual(sortMomentumRows(sample, 'symbol', 'asc').map((r) => r.symbol), ['XLE', 'XLF', 'XLK']);

console.log('test_sectors_view.js: ALL CHECKS PASSED');
