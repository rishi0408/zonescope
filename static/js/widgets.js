/* Small drawing helpers shared by the pages: sparklines, a range bar and a squarified treemap. */
(function () {
  'use strict';

  const ZS = window.ZS = window.ZS || {};
  const W = ZS.widgets = {};

  /** Rupees as crore (₹1 Cr = ₹10,000,000), compact. */
  W.crore = (v) => {
    if (v == null) return '–';
    const cr = v / 1e7;
    if (cr >= 1000) return '₹' + Math.round(cr).toLocaleString('en-IN') + ' Cr';
    if (cr >= 10) return '₹' + cr.toFixed(0) + ' Cr';
    return '₹' + cr.toFixed(1) + ' Cr';
  };

  /** "Tue 8 Dec" from an ISO date, read as an IST calendar day. */
  const dayFmt = new Intl.DateTimeFormat('en-IN', { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' });
  W.day = (iso) => dayFmt.format(new Date(iso + 'T12:00:00+05:30'));
  W.daysUntil = (iso, todayIso) => Math.round((Date.parse(iso + 'T00:00:00Z') - Date.parse(todayIso + 'T00:00:00Z')) / 86400000);

  /**
   * Sparkline SVG for [[t, close], ...] across the session (09:15–15:30 IST), with a dashed
   * previous-close line. `t0` is the session open (epoch seconds).
   */
  W.sparkline = function (bars, prevClose, t0, opts) {
    const o = Object.assign({ w: 200, h: 46, pad: 3 }, opts || {});
    if (!bars || bars.length < 2) return `<svg class="spark" viewBox="0 0 ${o.w} ${o.h}" preserveAspectRatio="none"></svg>`;
    const start = t0 || bars[0][0];
    const span = 375 * 60;
    let lo = Infinity, hi = -Infinity;
    bars.forEach((b) => { lo = Math.min(lo, b[1]); hi = Math.max(hi, b[1]); });
    if (prevClose) { lo = Math.min(lo, prevClose); hi = Math.max(hi, prevClose); }
    if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
    const x = (t) => o.pad + Math.max(0, Math.min(1, (t - start) / span)) * (o.w - 2 * o.pad);
    const y = (v) => o.pad + (1 - (v - lo) / (hi - lo)) * (o.h - 2 * o.pad);
    const pts = bars.map((b) => `${x(b[0]).toFixed(1)},${y(b[1]).toFixed(1)}`).join(' ');
    const last = bars[bars.length - 1][1];
    const cls = prevClose ? (last > prevClose ? 'up' : last < prevClose ? 'dn' : '') : '';
    const base = prevClose ? `<line class="pc" x1="${o.pad}" x2="${o.w - o.pad}" y1="${y(prevClose).toFixed(1)}" y2="${y(prevClose).toFixed(1)}"/>` : '';
    const area = `${x(bars[0][0]).toFixed(1)},${o.h} ${pts} ${x(bars[bars.length - 1][0]).toFixed(1)},${o.h}`;
    return `<svg class="spark ${cls}" viewBox="0 0 ${o.w} ${o.h}" preserveAspectRatio="none" aria-hidden="true">` +
      `<polygon class="area" points="${area}"/>${base}<polyline points="${pts}"/></svg>`;
  };

  /**
   * Day-range bar: low..high with the last price, the previous close and (optionally) the
   * option market's one-standard-deviation band for today.
   */
  W.rangeBar = function (ix, band) {
    const { low, high, ltp, prev_close: pc } = ix;
    if (low == null || high == null || ltp == null) return '<div class="rbar empty"></div>';
    let lo = Math.min(low, pc || low), hi = Math.max(high, pc || high);
    if (band) { lo = Math.min(lo, band[0]); hi = Math.max(hi, band[1]); }
    const span = Math.max(hi - lo, 1e-9);
    const p = (v) => (100 * (v - lo) / span).toFixed(2) + '%';
    const w = (a, b) => (100 * (b - a) / span).toFixed(2) + '%';
    return `<div class="rbar">` +
      (band ? `<i class="band" style="left:${p(band[0])};width:${w(band[0], band[1])}" title="Implied range for today"></i>` : '') +
      `<i class="day" style="left:${p(low)};width:${w(low, high)}"></i>` +
      (pc ? `<i class="pc" style="left:${p(pc)}" title="Previous close"></i>` : '') +
      `<i class="now" style="left:${p(ltp)}"></i></div>`;
  };

  /**
   * Squarified treemap (Bruls, Huizing & van Wijk). items: [{value, ...}] with value > 0.
   * Returns [{item, x, y, w, h}] filling the rectangle.
   */
  W.treemap = function (items, x, y, w, h) {
    const out = [];
    const list = items.filter((i) => i.value > 0).sort((a, b) => b.value - a.value);
    const total = list.reduce((s, i) => s + i.value, 0);
    if (!total || w <= 0 || h <= 0) return out;
    const scale = (w * h) / total;
    let rest = list.map((item) => ({ item, area: item.value * scale }));
    const worst = (row, side) => {
      let sum = 0, max = 0, min = Infinity;
      row.forEach((r) => { sum += r.area; max = Math.max(max, r.area); min = Math.min(min, r.area); });
      const s2 = sum * sum, side2 = side * side;
      return Math.max(side2 * max / s2, s2 / (side2 * min));
    };
    while (rest.length) {
      const side = Math.min(w, h);
      let n = 1;
      let best = worst(rest.slice(0, 1), side);
      while (n < rest.length) {
        const next = worst(rest.slice(0, n + 1), side);
        if (next > best) break;
        best = next;
        n += 1;
      }
      const row = rest.slice(0, n);
      const sum = row.reduce((s, r) => s + r.area, 0);
      if (w >= h) {
        const cw = sum / h;
        let cy = y;
        row.forEach((r) => { const ch = r.area / cw; out.push({ item: r.item, x, y: cy, w: cw, h: ch }); cy += ch; });
        x += cw; w -= cw;
      } else {
        const rh = sum / w;
        let cx = x;
        row.forEach((r) => { const cw = r.area / rh; out.push({ item: r.item, x: cx, y, w: cw, h: rh }); cx += cw; });
        y += rh; h -= rh;
      }
      rest = rest.slice(n);
    }
    return out;
  };

  /** Background for a value on a diverging red–neutral–green scale, capped at ±cap. */
  W.heat = function (v, cap) {
    if (v == null) return 'var(--panel-2)';
    const t = Math.max(-1, Math.min(1, v / cap));
    const pct = Math.round(18 + 70 * Math.abs(t));
    if (Math.abs(t) < 0.02) return 'var(--panel-2)';
    return `color-mix(in srgb, var(${t > 0 ? '--bull' : '--bear'}) ${pct}%, var(--panel-2))`;
  };
})();
