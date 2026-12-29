/**
 * High-DPI HTML5 Canvas renderer for Sector Relative Rotation Graph (RRG).
 * Plots 0%-centered RS-Ratio (X) vs RS-Momentum (Y) with dashed older / solid recent trails.
 */

export class SectorRrgChart {
  constructor(canvas, tooltipEl = null) {
    this.canvas = canvas;
    this.tooltipEl = tooltipEl;
    this.items = [];
    this.visibleSymbols = new Set();
    this.hitTargets = [];
    this._bindEvents();
  }

  _bindEvents() {
    if (!this.canvas || typeof this.canvas.addEventListener !== 'function') return;
    this.canvas.addEventListener('mousemove', (e) => this._handlePointer(e));
    this.canvas.addEventListener('mouseleave', () => this._hideTooltip());
    this.canvas.addEventListener('click', (e) => this._handlePointer(e));
  }

  setData(items, visibleSymbols) {
    this.items = Array.isArray(items) ? items : [];
    this.visibleSymbols = visibleSymbols instanceof Set ? visibleSymbols : new Set(this.items.map((i) => i.symbol));
    this.draw();
  }

  _computeBounds(activeItems) {
    let maxAbsX = 2.0;
    let maxAbsY = 2.0;

    activeItems.forEach((item) => {
      const pts = item.trail || [];
      pts.forEach((pt) => {
        if (Number.isFinite(pt.rs_ratio)) maxAbsX = Math.max(maxAbsX, Math.abs(pt.rs_ratio));
        if (Number.isFinite(pt.rs_momentum)) maxAbsY = Math.max(maxAbsY, Math.abs(pt.rs_momentum));
      });
    });

    const padX = Math.max(1.5, Math.ceil((maxAbsX * 1.18) * 2) / 2);
    const padY = Math.max(1.5, Math.ceil((maxAbsY * 1.22) * 2) / 2);
    return { minX: -padX, maxX: padX, minY: -padY, maxY: padY };
  }

  draw() {
    if (!this.canvas || typeof this.canvas.getContext !== 'function') return;
    const parent = this.canvas.parentElement;
    const width = Math.max(260, parent ? parent.clientWidth : 640);
    const height = Math.max(220, parent ? parent.clientHeight : 380);
    const dpr = (typeof window !== 'undefined' && window.devicePixelRatio) || 1;

    this.canvas.width = Math.round(width * dpr);
    this.canvas.height = Math.round(height * dpr);
    const ctx = this.canvas.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    ctx.fillStyle = '#0b0f19';
    ctx.fillRect(0, 0, width, height);

    const margin = { top: 24, right: 26, bottom: 38, left: 48 };
    const plotW = width - margin.left - margin.right;
    const plotH = height - margin.top - margin.bottom;

    const activeItems = this.items.filter((i) => this.visibleSymbols.has(i.symbol));
    const { minX, maxX, minY, maxY } = this._computeBounds(activeItems);

    const toX = (val) => margin.left + ((val - minX) / (maxX - minX)) * plotW;
    const toY = (val) => margin.top + ((maxY - val) / (maxY - minY)) * plotH;

    // Subtle grid lines
    ctx.strokeStyle = 'rgba(51, 65, 85, 0.32)';
    ctx.lineWidth = 1;
    ctx.font = '10px "JetBrains Mono", monospace';
    ctx.fillStyle = '#64748b';

    const ticks = 4;
    for (let i = 0; i <= ticks; i++) {
      const vx = minX + ((maxX - minX) * i) / ticks;
      const x = toX(vx);
      ctx.beginPath();
      ctx.moveTo(x, margin.top);
      ctx.lineTo(x, height - margin.bottom);
      ctx.stroke();

      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(`${vx.toFixed(1)}%`, x, height - margin.bottom + 7);

      const vy = minY + ((maxY - minY) * i) / ticks;
      const y = toY(vy);
      ctx.beginPath();
      ctx.moveTo(margin.left, y);
      ctx.lineTo(width - margin.right, y);
      ctx.stroke();

      ctx.textAlign = 'right';
      ctx.textBaseline = 'middle';
      ctx.fillText(`${vy.toFixed(1)}%`, margin.left - 7, y);
    }

    // Center 0.0% crosshairs
    const zeroX = toX(0);
    const zeroY = toY(0);
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.55)';
    ctx.lineWidth = 1.2;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(zeroX, margin.top);
    ctx.lineTo(zeroX, height - margin.bottom);
    ctx.moveTo(margin.left, zeroY);
    ctx.lineTo(width - margin.right, zeroY);
    ctx.stroke();
    ctx.restore();

    // Quadrant labels
    ctx.font = '700 10px "JetBrains Mono", monospace';
    ctx.fillStyle = 'rgba(148, 163, 184, 0.42)';
    ctx.textAlign = 'left';
    ctx.textBaseline = 'top';
    ctx.fillText('IMPROVING', margin.left + 10, margin.top + 8);
    ctx.fillText('LAGGING', margin.left + 10, zeroY + 8);
    ctx.textAlign = 'right';
    ctx.fillText('LEADING', width - margin.right - 10, margin.top + 8);
    ctx.fillText('WEAKENING', width - margin.right - 10, zeroY + 8);

    // Axis titles
    ctx.font = '500 10px "Plus Jakarta Sans", sans-serif';
    ctx.fillStyle = '#64748b';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'bottom';
    ctx.fillText('RS-Ratio (Relative Strength)', margin.left + plotW / 2, height - 4);

    ctx.save();
    ctx.translate(12, margin.top + plotH / 2);
    ctx.rotate(-Math.PI / 2);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText('RS-Momentum (Change)', 0, 0);
    ctx.restore();

    // Draw trails & heads
    this.hitTargets = [];
    activeItems.forEach((item) => {
      const pts = (item.trail || []).filter((p) => Number.isFinite(p.rs_ratio) && Number.isFinite(p.rs_momentum));
      if (!pts.length) return;
      const color = item.color || '#38bdf8';
      const splitIdx = Math.max(0, pts.length - 3);

      // Older segment (dashed)
      if (splitIdx > 0) {
        ctx.save();
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.6;
        ctx.lineWidth = 1.6;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        pts.slice(0, splitIdx + 1).forEach((p, idx) => {
          const x = toX(p.rs_ratio);
          const y = toY(p.rs_momentum);
          if (idx === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.stroke();
        ctx.restore();
      }

      // Recent segment (solid)
      if (pts.length > 1) {
        ctx.save();
        ctx.strokeStyle = color;
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        pts.slice(splitIdx).forEach((p, idx) => {
          const x = toX(p.rs_ratio);
          const y = toY(p.rs_momentum);
          if (idx === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.stroke();
        ctx.restore();
      }

      // Intermediate trail dots
      pts.slice(0, -1).forEach((p) => {
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.7;
        ctx.beginPath();
        ctx.arc(toX(p.rs_ratio), toY(p.rs_momentum), 2.3, 0, Math.PI * 2);
        ctx.fill();
      });
      ctx.globalAlpha = 1.0;

      // Head marker
      const head = pts[pts.length - 1];
      const hx = toX(head.rs_ratio);
      const hy = toY(head.rs_momentum);
      ctx.beginPath();
      ctx.fillStyle = color;
      ctx.arc(hx, hy, 6.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = '#0b0f19';
      ctx.stroke();

      // Label above head
      ctx.font = '700 10.5px "JetBrains Mono", monospace';
      ctx.fillStyle = '#f8fafc';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'bottom';
      ctx.fillText(item.symbol, hx, hy - 8);

      this.hitTargets.push({ x: hx, y: hy, item, head });
    });
  }

  _handlePointer(e) {
    if (!this.tooltipEl || !this.hitTargets.length) return;
    const rect = this.canvas.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;

    let closest = null;
    let bestDist = 24;
    for (const target of this.hitTargets) {
      const dist = Math.hypot(px - target.x, py - target.y);
      if (dist < bestDist) {
        bestDist = dist;
        closest = target;
      }
    }

    if (!closest) {
      this._hideTooltip();
      return;
    }

    const { item, head } = closest;
    const rsStr = Number.isFinite(head.rs_ratio) ? `${head.rs_ratio >= 0 ? '+' : ''}${head.rs_ratio.toFixed(2)}%` : '—';
    const momStr = Number.isFinite(head.rs_momentum) ? `${head.rs_momentum >= 0 ? '+' : ''}${head.rs_momentum.toFixed(2)}%` : '—';

    this.tooltipEl.innerHTML =
      `<div style="font-weight:700;color:${item.color || '#38bdf8'};margin-bottom:3px;">${item.symbol} · ${item.name}</div>` +
      `<div>Quadrant: <b>${item.quadrant || '—'}</b></div>` +
      `<div>RS-Ratio: <b>${rsStr}</b></div>` +
      `<div>RS-Mom: <b>${momStr}</b></div>` +
      `<div style="color:#94a3b8;margin-top:2px;">As of ${head.date}</div>`;

    const left = Math.min(rect.width - 175, Math.max(8, closest.x + 12));
    const top = Math.max(8, closest.y - 78);
    this.tooltipEl.style.left = `${left}px`;
    this.tooltipEl.style.top = `${top}px`;
    this.tooltipEl.classList.add('visible');
  }

  _hideTooltip() {
    if (this.tooltipEl) {
      this.tooltipEl.classList.remove('visible');
    }
  }
}
