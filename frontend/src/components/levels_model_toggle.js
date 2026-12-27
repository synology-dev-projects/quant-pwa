/**
 * quant-pwa/frontend/src/components/levels_model_toggle.js
 *
 * Bloomberg-dark 44px touch-target switcher for FEAT-004:
 *   TE | MODEL | SHADOW
 * Plus compact Shadow Mode comparison ribbon & calibrated P(Close > Level) formatter.
 */

export const VALID_LEVEL_SOURCES = ['te', 'model', 'shadow'];

export function normalizeLevelSource(raw) {
  const s = String(raw || 'te').trim().toLowerCase();
  return VALID_LEVEL_SOURCES.includes(s) ? s : 'te';
}

export function renderModelToggleHtml(activeSource = 'te') {
  const cur = normalizeLevelSource(activeSource);
  const pills = [
    { id: 'te', label: 'TE', title: 'TradingEdge Levels' },
    { id: 'model', label: 'MODEL', title: 'Proprietary IV-Anchored SPX Model' },
    { id: 'shadow', label: 'SHADOW', title: 'Side-by-Side TE vs Proprietary Model' },
  ];
  return `
    <div class="levels-source-toggle" id="levelsSourceToggle" role="group" aria-label="Quant Levels Data Source" style="display:inline-flex;gap:4px;align-items:center;">
      ${pills.map((p) => `
        <button
          type="button"
          class="levels-step-btn levels-source-pill ${cur === p.id ? 'active' : ''}"
          data-level-source="${p.id}"
          aria-pressed="${cur === p.id ? 'true' : 'false'}"
          title="${p.title}"
          style="min-height:44px;min-width:44px;padding:0 10px;${cur === p.id ? 'border-color:#10b981;color:#10b981;font-weight:700;' : ''}"
        >${p.label}</button>
      `).join('')}
    </div>
  `;
}

export function formatCloseProbBadge(level) {
  if (!level || level.prob_close_above == null) return '';
  const pAbove = Math.round(Number(level.prob_close_above) * 100);
  const pBelow = Math.round(Number(level.prob_close_below ?? (1 - level.prob_close_above)) * 100);
  const isSell = String(level.type || '').toUpperCase() === 'SELL';
  const label = isSell ? `P(<Lvl) ${pBelow}%` : `P(>Lvl) ${pAbove}%`;
  return `<span class="levels-prob-badge" style="margin-left:6px;padding:2px 6px;border-radius:4px;font-size:11px;font-family:monospace;background:rgba(16,185,129,0.12);color:#10b981;border:1px solid rgba(16,185,129,0.35);">${label}</span>`;
}

export function renderShadowComparisonRibbon(container, shadowComparison) {
  if (!container) return;
  if (!shadowComparison) {
    container.style.display = 'none';
    container.innerHTML = '';
    return;
  }
  const mae = shadowComparison.mae_pts != null ? `${shadowComparison.mae_pts} pts` : 'N/A';
  const m10 = `${shadowComparison.match_10pt_pct ?? 0}%`;
  const ivPct = shadowComparison.iv_annual != null ? `${(shadowComparison.iv_annual * 100).toFixed(1)}%` : 'N/A';
  const rows = (shadowComparison.model_levels || []).slice(0, 6).map((lv) => `
    <span style="display:inline-flex;align-items:center;gap:4px;padding:3px 8px;border-radius:4px;background:#111827;border:1px solid #1f2937;font-family:monospace;font-size:11px;color:#e5e7eb;">
      <strong style="color:${lv.type === 'SELL' ? '#ef4444' : lv.type === 'BUY' ? '#10b981' : '#fbbf24'};">${lv.type}</strong>
      ${lv.price_display}
      ${formatCloseProbBadge(lv)}
    </span>
  `).join('');

  container.style.display = 'block';
  container.innerHTML = `
    <div style="background:#0b0f19;border:1px solid #1f2937;border-radius:8px;padding:10px 12px;margin:8px 0;">
      <div style="display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;font-size:12px;color:#9ca3af;">
        <span><strong style="color:#fbbf24;">SHADOW MODE (TE vs Proprietary)</strong> · MAE: <strong style="color:#e5e7eb;">${mae}</strong> · Within 10pts: <strong style="color:#10b981;">${m10}</strong> · IV: <strong style="color:#e5e7eb;">${ivPct}</strong></span>
        <span style="font-family:monospace;font-size:11px;">TE: ${shadowComparison.te_count} | Model: ${shadowComparison.model_count}</span>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:6px;">${rows}</div>
    </div>
  `;
}

export function bindModelToggle(container, onSourceChange) {
  const root = container ? container.querySelector('#levelsSourceToggle') : null;
  if (!root) return;
  root.addEventListener('click', (e) => {
    const btn = e.target?.closest?.('[data-level-source]');
    if (!btn) return;
    const next = normalizeLevelSource(btn.getAttribute('data-level-source'));
    root.querySelectorAll('[data-level-source]').forEach((b) => {
      const isAct = b.getAttribute('data-level-source') === next;
      b.classList.toggle('active', isAct);
      b.setAttribute('aria-pressed', isAct ? 'true' : 'false');
    });
    if (typeof onSourceChange === 'function') onSourceChange(next);
  });
}
