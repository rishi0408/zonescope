/* Small drawing helpers shared by the pages: sparklines, a range bar, a squarified treemap and session line charts. */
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
  W.dayOfEpoch = (t) => dayFmt.format(new Date(t * 1000));
  const dmFmt = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', timeZone: 'Asia/Kolkata' });
  W.dm = (t) => dmFmt.format(new Date(t * 1000));
  /** A price kept short: whole rupees from ₹1,000 up, paise below. */
  W.px = (v) => v == null ? '–' : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString('en-IN')
    : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  /** A price axis label: whole rupees from ₹1,000 up, otherwise no trailing zeros. */
  W.axisPx = (v) => Math.abs(v) >= 1000 ? Math.round(v).toLocaleString('en-IN') : String(+v.toFixed(2));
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

  // ---------------------------------------------------------------- line chart across the session
  const SESSION = 375 * 60;
  const hhmm = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
  W.hhmm = (t) => hhmm.format(new Date(t * 1000));

  /** About n round tick values covering lo..hi. */
  W.ticks = function (lo, hi, n) {
    if (!(hi > lo)) return [lo];
    const raw = (hi - lo) / Math.max(1, n || 4);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  };

  /** Compact numbers: 1.2 Cr, 4.5 L, 12.3 K. */
  W.compact = (v) => {
    if (v == null || isNaN(v)) return '–';
    const a = Math.abs(v), sgn = v < 0 ? '−' : '';
    const n = (x, d) => String(+x.toFixed(d));       // no trailing zeros: 5 L, 40 L, 1.88 L
    if (a >= 1e7) return sgn + n(a / 1e7, a >= 1e8 ? 1 : 2) + ' Cr';
    if (a >= 1e5) return sgn + n(a / 1e5, a >= 1e6 ? 1 : 2) + ' L';
    if (a >= 1e3) return sgn + n(a / 1e3, 1) + ' K';
    return sgn + n(a, a < 10 ? 2 : 0);
  };

  /**
   * Draw a session line chart into `el` (09:15–15:30 IST across the width).
   * spec: { t0, h, series: [{ name, cls, pts: [[t, v], ...], axis: 'l'|'r', dash, fmt }],
   *         fmtL, fmtR, mini, marks: [{ v, axis, cls, label }] }
   * Hovering shows a crosshair and every series' value at that 5-minute bar.
   */
  W.lineChart = function (el, spec) {
    const mini = !!spec.mini;
    const w = Math.max(120, el.clientWidth || 600);
    const h = spec.h || (mini ? 90 : 220);
    const series = (spec.series || []).filter((s) => s.pts && s.pts.length);
    const padL = mini ? 4 : 8, padT = mini ? 6 : 10, padB = mini ? 4 : 22;
    const hasR = series.some((s) => s.axis === 'r');
    const fmtL = spec.fmtL || W.compact, fmtR = spec.fmtR || W.compact;
    const range = (axis) => {
      let lo = Infinity, hi = -Infinity;
      series.filter((s) => (s.axis || 'l') === axis).forEach((s) => s.pts.forEach((p) => {
        if (p[1] != null) { lo = Math.min(lo, p[1]); hi = Math.max(hi, p[1]); }
      }));
      (spec.marks || []).filter((m) => (m.axis || 'l') === axis).forEach((m) => { lo = Math.min(lo, m.v); hi = Math.max(hi, m.v); });
      if (!isFinite(lo)) return null;
      if (hi - lo < Math.abs(hi) * 1e-6 + 1e-9) { const d = Math.abs(hi) * 0.01 || 1; lo -= d; hi += d; }
      const pad = (hi - lo) * 0.06;
      return [lo - pad, hi + pad];
    };
    const rl = range('l'), rr = hasR ? range('r') : null;
    const tl = rl && !mini ? W.ticks(rl[0], rl[1], 4) : [];
    const tr = rr && !mini ? W.ticks(rr[0], rr[1], 4) : [];
    const label = (f, v) => f(v);
    const textW = (arr, f) => arr.reduce((m, v) => Math.max(m, String(label(f, v)).length), 0) * 6.4 + 10;
    const padLeft = mini ? padL : Math.max(34, textW(tl, fmtL));
    const padRight = mini ? 4 : (hasR ? Math.max(34, textW(tr, fmtR)) : 10);
    const t0 = spec.t0 || (series[0] ? series[0].pts[0][0] : 0);
    const iw = w - padLeft - padRight, ih = h - padT - padB;
    // spec.dates (daily charts): one evenly spaced slot per session time in the list, so
    // weekends and holidays leave no gaps. Otherwise the x-axis is one session, 09:15-15:30.
    const cats = spec.dates && spec.dates.length ? spec.dates : null;
    const slot = cats ? new Map(cats.map((t, i) => [t, i])) : null;
    const span = cats ? Math.max(1, cats.length - 1) : SESSION;
    const frac = (t) => cats ? (slot.has(t) ? slot.get(t) : 0) / span : (t - t0) / SESSION;
    const x = (t) => padLeft + Math.max(0, Math.min(1, frac(t))) * iw;
    const tLabel = (t) => cats ? W.dayOfEpoch(t) : W.hhmm(t);
    const yOf = (r) => (v) => padT + (1 - (v - r[0]) / (r[1] - r[0])) * ih;
    const yl = rl ? yOf(rl) : null, yr = rr ? yOf(rr) : null;
    let g = '';
    if (!mini) {
      tl.forEach((v) => { const yy = yl(v).toFixed(1); g += `<line class="gl" x1="${padLeft}" x2="${w - padRight}" y1="${yy}" y2="${yy}"/><text class="ax" x="${padLeft - 6}" y="${yy}" dy="3.5" text-anchor="end">${label(fmtL, v)}</text>`; });
      tr.forEach((v) => { const yy = yr(v).toFixed(1); g += `<text class="ax r" x="${w - padRight + 6}" y="${yy}" dy="3.5">${label(fmtR, v)}</text>`; });
      if (cats) {
        const n = Math.min(cats.length, iw < 420 ? 3 : 5);
        for (let k = 0; k < n; k++) {
          const i = Math.round(k * (cats.length - 1) / Math.max(1, n - 1));
          const xx = x(cats[i]);
          if (k > 0 && k < n - 1) g += `<line class="gv" x1="${xx.toFixed(1)}" x2="${xx.toFixed(1)}" y1="${padT}" y2="${padT + ih}"/>`;
          g += `<text class="ax" x="${xx.toFixed(1)}" y="${h - 6}" text-anchor="${k === 0 ? 'start' : k === n - 1 ? 'end' : 'middle'}">${W.dm(cats[i])}</text>`;
        }
      } else {
        const hours = iw < 420 ? [0, 105, 225, 345] : [0, 45, 105, 165, 225, 285, 345];   // 09:15, then on the hour
        hours.forEach((m) => {
          const xx = x(t0 + m * 60);
          if (m > 0) g += `<line class="gv" x1="${xx.toFixed(1)}" x2="${xx.toFixed(1)}" y1="${padT}" y2="${padT + ih}"/>`;
          g += `<text class="ax" x="${xx.toFixed(1)}" y="${h - 6}" text-anchor="${m === 0 ? 'start' : 'middle'}">${W.hhmm(t0 + m * 60)}</text>`;
        });
        g += `<line class="gv" x1="${(padLeft + iw).toFixed(1)}" x2="${(padLeft + iw).toFixed(1)}" y1="${padT}" y2="${padT + ih}"/>`;   // 15:30 close
      }
    }
    (spec.marks || []).forEach((m) => {
      const yf = (m.axis === 'r' ? yr : yl);
      if (!yf) return;
      const yy = yf(m.v).toFixed(1);
      g += `<line class="mk ${m.cls || ''}" x1="${padLeft}" x2="${w - padRight}" y1="${yy}" y2="${yy}"/>` +
        (m.label && !mini ? `<text class="ax mk-l" x="${padLeft + 4}" y="${yy}" dy="-3">${m.label}</text>` : '');
    });
    series.forEach((s) => {
      const yf = s.axis === 'r' ? yr : yl;
      const pts = s.pts.filter((p) => p[1] != null).map((p) => `${x(p[0]).toFixed(1)},${yf(p[1]).toFixed(1)}`).join(' ');
      g += `<polyline class="ln ${s.cls || ''}${s.dash ? ' dash' : ''}" points="${pts}"/>`;
    });
    el.classList.add('lc');
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">${g}` +
      `<line class="xh" x1="0" x2="0" y1="${padT}" y2="${padT + ih}" visibility="hidden"/></svg>` +
      (series.length ? '' : `<div class="lc-empty">${spec.empty || 'No data yet'}</div>`) +
      (mini ? '' : '<div class="lc-read" hidden></div>');
    el._lc = { spec, series, x, t0, iw, padLeft, w, cats, span, tLabel };
    if (!el._lcBound && !mini) {
      el._lcBound = true;
      el.addEventListener('mousemove', (e) => {
        const c = el._lc;
        if (!c || !c.series.length) return;
        const box = el.getBoundingClientRect();
        const px = e.clientX - box.left;
        const f = Math.max(0, Math.min(1, (px - c.padLeft) / c.iw));
        const t = c.cats ? c.cats[Math.round(f * c.span)] : c.t0 + f * SESSION;
        const near = (pts) => {
          let best = null;
          for (const p of pts) { if (p[0] <= t + 150) best = p; else break; }
          return best;
        };
        const at = near(c.series[0].pts) || c.series[0].pts[0];
        const xh = el.querySelector('.xh');
        const xx = c.x(at[0]).toFixed(1);
        xh.setAttribute('x1', xx); xh.setAttribute('x2', xx); xh.setAttribute('visibility', 'visible');
        const rd = el.querySelector('.lc-read');
        const extra = c.spec.readout ? c.spec.readout(at[0]) : '';
        rd.innerHTML = `<b>${c.tLabel(at[0])}</b>` + c.series.map((s) => {
          const p = near(s.pts);
          const f = s.fmt || (s.axis === 'r' ? fmtRf(c.spec) : fmtLf(c.spec));
          return `<span><i class="sw ${s.cls || ''}${s.dash ? ' dash' : ''}"></i>${s.name} <b>${p && p[1] != null ? f(p[1]) : '–'}</b></span>`;
        }).join('') + extra;
        rd.hidden = false;
        const left = Math.min(Math.max(0, px + 12), c.w - rd.offsetWidth - 4);
        rd.style.left = (px + 12 + rd.offsetWidth > c.w ? Math.max(0, px - rd.offsetWidth - 12) : left) + 'px';
      });
      el.addEventListener('mouseleave', () => {
        const xh = el.querySelector('.xh'); if (xh) xh.setAttribute('visibility', 'hidden');
        const rd = el.querySelector('.lc-read'); if (rd) rd.hidden = true;
      });
    }
  };
  const fmtLf = (spec) => spec.fmtL || W.compact;
  const fmtRf = (spec) => spec.fmtR || W.compact;

  /**
   * A stock search box: suggests F&O symbols (fetched once) and calls onPick(SYMBOL) on Enter
   * or when a suggestion is chosen.
   */
  let symbolList = null;
  W.symbolBox = function (input, onPick) {
    let dl = document.getElementById('zs-syms');
    if (!dl) {
      dl = document.createElement('datalist');
      dl.id = 'zs-syms';
      document.body.appendChild(dl);
    }
    input.setAttribute('list', 'zs-syms');
    if (!symbolList) {
      symbolList = window.ZS.get('/api/symbols').then((list) => {
        dl.innerHTML = list.map((s) => `<option value="${s}"></option>`).join('');
        return list;
      }).catch(() => { symbolList = null; return []; });
    }
    const pick = async () => {
      const sym = input.value.trim().toUpperCase();
      if (!sym) return;
      const list = await (symbolList || Promise.resolve([]));
      if (!list.length || list.includes(sym)) {
        input.value = '';
        input.blur();
        onPick(sym);
      } else {
        input.setCustomValidity(`${sym} isn't an F&O stock`);
        input.reportValidity();
        setTimeout(() => input.setCustomValidity(''), 1500);
      }
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') pick(); });
    input.addEventListener('change', () => { if (symbolList) symbolList.then((l) => { if (l.includes(input.value.trim().toUpperCase())) pick(); }); });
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
