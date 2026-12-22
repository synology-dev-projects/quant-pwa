/**
 * Shared zero-build DOM & formatting helpers for Quant PWA views.
 */

const HTML_ESCAPE_MAP = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;'
};

/**
 * Escapes untrusted text before inserting into HTML template literals.
 */
export function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value).replace(/[&<>"']/g, (ch) => HTML_ESCAPE_MAP[ch]);
}

/**
 * Formats a numeric value as USD currency (e.g. "$6,025.50").
 */
export function formatCurrency(value, decimals = 2) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '-';
  return `$${num.toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals
  })}`;
}

/**
 * Formats a numeric percentage with optional sign (e.g. "+1.25%").
 */
export function formatPct(value, decimals = 1, includeSign = true) {
  const num = Number(value);
  if (!Number.isFinite(num)) return '-';
  const sign = includeSign && num > 0 ? '+' : '';
  return `${sign}${num.toFixed(decimals)}%`;
}

/**
 * Returns a standardized empty/error table row with escaped message text.
 */
export function renderEmptyRow(colspan, message, isError = false) {
  const cls = isError ? 'flow-empty-state error' : 'flow-empty-state';
  return `<tr><td colspan="${Number(colspan) || 1}" class="${cls}">${escapeHtml(message)}</td></tr>`;
}
