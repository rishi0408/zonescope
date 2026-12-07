/* ZoneChart: a small canvas chart for one session of 5-minute candles with
   order-block boxes, the setup's levels, VWAP and volume. No dependencies. */
(function () {
  'use strict';

  const timeFmt = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
  const hhmm = (t) => timeFmt.format(new Date(t * 1000));
  const price = (v) => v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function niceStep(raw) {
    const p = Math.pow(10, Math.floor(Math.log10(raw)));
    const n = raw / p;
    return (n < 1.5 ? 1 : n < 3 ? 2 : n < 7 ? 5 : 10) * p;
  }

  function alpha(color, a) {
    // color is #rrggbb from CSS variables
    const c = color.trim();
    if (c[0] !== '#' || c.length !== 7) return c;
    const r = parseInt(c.slice(1, 3), 16), g = parseInt(c.slice(3, 5), 16), b = parseInt(c.slice(5, 7), 16);
    return `rgba(${r},${g},${b},${a})`;
  }

  class ZoneChart {
    constructor(canvas, tip) {
      this.canvas = canvas;
      this.tip = tip;
      this.d = null;
      this.mouse = null;
      this.geom = null;
      new ResizeObserver(() => this.draw()).observe(canvas.parentElement);
      canvas.addEventListener('mousemove', (e) => {
        const r = canvas.getBoundingClientRect();
        this.mouse = { x: e.clientX - r.left, y: e.clientY - r.top };
        this.draw();
      });
      canvas.addEventListener('mouseleave', () => { this.mouse = null; this.draw(); });
    }

    setData(d) { this.d = d; this.draw(); }

    colors() {
      const cs = getComputedStyle(document.documentElement);
      const v = (n) => cs.getPropertyValue(n).trim();
      return {
        bull: v('--bull'), bear: v('--bear'), accent: v('--accent'), amber: v('--amber'),
        vwap: v('--vwap'), grid: v('--grid'), line: v('--line'), text: v('--text'),
        muted: v('--muted'), faint: v('--faint'), panel: v('--panel'), bg: v('--bg'),
      };
    }

    draw() {
      const c = this.canvas;
      const dpr = window.devicePixelRatio || 1;
      const W = c.clientWidth, H = c.clientHeight;
      if (!W || !H) return;
      if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
        c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
      }
      const g = c.getContext('2d');
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, W, H);
      const col = this.colors();
      const d = this.d;
      g.font = '11px system-ui, -apple-system, sans-serif';
      if (!d) return;

      const bars = d.bars.concat(d.partial ? [d.partial] : []);
      if (!bars.length) {
        g.fillStyle = col.muted; g.textAlign = 'center';
        g.fillText('Waiting for the first 5-minute candle', W / 2, H / 2);
        if (this.tip) this.tip.hidden = true;
        return;
      }
      const t0 = d.session_open, step = d.bar_seconds;
      const slotOf = (t) => Math.round((t - t0) / step);
      const lastSlot = slotOf(bars[bars.length - 1][0]);
      const nSlots = Math.max(lastSlot + 13, 36);
      const padL = 6, padR = 74, padT = 10, padB = 22;
      const plotW = W - padL - padR, plotH = H - padT - padB;
      const volH = Math.min(46, plotH * 0.15);
      const priceH = plotH - volH - 8;
      const sw = plotW / nSlots;
      const xL = (s) => padL + s * sw;
      const xC = (s) => padL + s * sw + sw / 2;
      const right = padL + plotW;

      const S = d.setup;
      let lo = Infinity, hi = -Infinity;
      for (const b of bars) { if (b[3] < lo) lo = b[3]; if (b[2] > hi) hi = b[2]; }
      if (S) for (const v of [S.z, S.stop, S.t1, S.t2]) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
      const span = hi - lo || hi * 0.004 || 1;
      lo -= span * 0.05; hi += span * 0.05;
      const yOf = (p) => padT + (hi - p) / (hi - lo) * priceH;
      const inRange = (p) => p != null && p >= lo && p <= hi;
      this.geom = { padL, padT, sw, plotW, priceH, lo, hi, nSlots, t0, step, bars, slotOf };

      // grid + price axis
      const stepP = niceStep((hi - lo) / 6);
      const gridLabels = [];
      g.strokeStyle = col.grid; g.lineWidth = 1;
      for (let p = Math.ceil(lo / stepP) * stepP; p <= hi; p += stepP) {
        const y = Math.round(yOf(p)) + 0.5;
        g.beginPath(); g.moveTo(padL, y); g.lineTo(right, y); g.stroke();
        gridLabels.push({ y, text: price(p) });
      }
      // time axis
      g.textAlign = 'center'; g.textBaseline = 'top'; g.fillStyle = col.faint;
      for (let s = 0; s < nSlots; s++) {
        if ((s * step / 60) % 30 !== 0) continue;
        const x = Math.round(xL(s)) + 0.5;
        g.beginPath(); g.moveTo(x, padT); g.lineTo(x, padT + plotH); g.stroke();
        if (x > padL + 14 && x < right - 14) g.fillText(hhmm(t0 + s * step), x, padT + plotH + 6);
      }

      g.save();
      g.beginPath(); g.rect(padL, padT, plotW, priceH); g.clip();

      const hline = (p, x1, color, dash, width) => {
        const y = Math.round(yOf(p)) + 0.5;
        g.strokeStyle = color; g.lineWidth = width || 1; g.setLineDash(dash || []);
        g.beginPath(); g.moveTo(x1, y); g.lineTo(right, y); g.stroke(); g.setLineDash([]);
        return y;
      };

      // opening range and previous close, faint
      if (inRange(d.prev_close)) hline(d.prev_close, padL, alpha(col.muted, 0.35), [2, 4]);
      if (d.or_high != null && bars.length > 3) {
        g.fillStyle = alpha(col.muted, 0.06);
        g.fillRect(xL(0), yOf(d.or_high), xL(3) - xL(0), yOf(d.or_low) - yOf(d.or_high));
        hline(d.or_high, xL(3), alpha(col.muted, 0.25), [1, 3]);
        hline(d.or_low, xL(3), alpha(col.muted, 0.25), [1, 3]);
      }

      // order blocks: earlier ones faint where they happened, the current one strong
      for (const b of d.blocks) {
        const color = b.side === 'bull' ? col.bull : col.bear;
        const x1 = xL(slotOf(b.t_ob));
        const x2 = b.t_end != null ? xL(slotOf(b.t_end) + 1) : (b.current ? right : xL(lastSlot + 1));
        const y1 = yOf(b.top), y2 = yOf(b.bottom);
        const h = Math.max(2, y2 - y1);
        g.fillStyle = alpha(color, b.current ? 0.20 : b.status === 'broken' ? 0.05 : 0.10);
        g.fillRect(x1, y1, x2 - x1, h);
        g.strokeStyle = alpha(color, b.current ? 0.95 : 0.35);
        g.lineWidth = 1;
        g.setLineDash(b.status === 'broken' ? [3, 3] : []);
        g.strokeRect(Math.round(x1) + 0.5, Math.round(y1) + 0.5, Math.round(x2 - x1), Math.round(h));
        g.setLineDash([]);
      }

      // VWAP
      if (d.vwap && d.vwap.length > 1) {
        g.strokeStyle = col.vwap; g.lineWidth = 1.3; g.setLineDash([5, 4]);
        g.beginPath();
        d.vwap.forEach(([t, v], i) => { const x = xC(slotOf(t)), y = yOf(v); i ? g.lineTo(x, y) : g.moveTo(x, y); });
        g.stroke(); g.setLineDash([]);
      }

      // setup levels
      const tags = [];
      if (S) {
        const side = S.side === 'bull' ? col.bull : col.bear;
        const against = S.side === 'bull' ? col.bear : col.bull;
        const x1 = xL(slotOf(S.formed_t));
        (S.extras || []).forEach((e, i) => {
          if (!inRange(e.price)) return;
          const y = hline(e.price, x1, alpha(col.amber, 0.8), [1, 3]);
          tags.push({ y, text: `L${i + 1} ${price(e.price)}`, color: col.amber, soft: true });
        });
        tags.push({ y: hline(S.t2, x1, side, S.t2_proj ? [6, 4] : [2, 3], 1.2), text: `T2 ${price(S.t2)}${S.t2_proj ? '*' : ''}`, color: side });
        tags.push({ y: hline(S.t1, x1, side, S.t1_proj ? [6, 4] : [2, 3], 1.2), text: `T1 ${price(S.t1)}${S.t1_proj ? '*' : ''}`, color: side });
        tags.push({ y: hline(S.stop, x1, against, [5, 3], 1.2), text: `STOP ${price(S.stop)}`, color: against });
        tags.push({ y: hline(S.z, x1, col.accent, [], 1.6), text: `Z ${price(S.z)}`, color: col.accent });
      }

      // candles
      const bw = Math.max(1, Math.min(14, sw * 0.62));
      bars.forEach((b, i) => {
        const [t, o, h, l, cl] = b;
        const x = xC(slotOf(t));
        const up = cl >= o;
        const color = up ? col.bull : col.bear;
        const isPartial = d.partial && i === bars.length - 1;
        g.globalAlpha = isPartial ? 0.55 : 1;
        g.strokeStyle = color; g.fillStyle = color; g.lineWidth = 1;
        g.beginPath(); g.moveTo(Math.round(x) + 0.5, yOf(h)); g.lineTo(Math.round(x) + 0.5, yOf(l)); g.stroke();
        const yo = yOf(o), yc = yOf(cl);
        g.fillRect(Math.round(x - bw / 2), Math.min(yo, yc), Math.round(bw), Math.max(1, Math.abs(yc - yo)));
      });
      g.globalAlpha = 1;

      // last price
      const ltp = d.row && d.row.ltp;
      if (inRange(ltp)) {
        const y = hline(ltp, padL, alpha(col.text, 0.35), [1, 2]);
        tags.push({ y, text: price(ltp), color: col.text, last: true });
      }
      g.restore();

      // volume
      const vmax = Math.max(...bars.map((b) => b[5]), 1);
      const vBase = padT + plotH;
      bars.forEach((b) => {
        const x = xC(slotOf(b[0]));
        const hh = (b[5] / vmax) * volH;
        g.fillStyle = alpha(b[4] >= b[1] ? col.bull : col.bear, 0.35);
        g.fillRect(Math.round(x - bw / 2), vBase - hh, Math.round(bw), hh);
      });
      g.strokeStyle = col.line; g.beginPath(); g.moveTo(padL, vBase + 0.5); g.lineTo(right, vBase + 0.5); g.stroke();

      // right-axis tags, nudged apart so they never overlap
      tags.sort((a, b) => a.y - b.y);
      for (let i = 1; i < tags.length; i++) if (tags[i].y < tags[i - 1].y + 15) tags[i].y = tags[i - 1].y + 15;
      // grid prices only where no level tag sits
      g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillStyle = col.faint;
      for (const gl of gridLabels) {
        if (!tags.some((tg) => Math.abs(tg.y - gl.y) < 13)) g.fillText(gl.text, right + 8, gl.y);
      }
      g.font = '600 10.5px system-ui, -apple-system, sans-serif';
      for (const tg of tags) {
        const w = g.measureText(tg.text).width + 10;
        const x = right + 2;
        g.fillStyle = tg.last ? col.text : tg.soft ? alpha(tg.color, 0.22) : tg.color;
        g.fillRect(x, tg.y - 7, Math.min(w, padR - 2), 14);
        const onColor = document.documentElement.dataset.theme === 'light' ? '#ffffff' : '#0a0d13';
        g.fillStyle = tg.last ? col.panel : tg.soft ? col.text : onColor;
        g.fillText(tg.text, x + 5, tg.y, padR - 10);
      }

      // crosshair + hover tip
      const m = this.mouse;
      if (m && m.x >= padL && m.x <= right && m.y >= padT && m.y <= padT + plotH) {
        g.strokeStyle = alpha(col.muted, 0.6); g.setLineDash([3, 3]); g.lineWidth = 1;
        g.beginPath(); g.moveTo(Math.round(m.x) + 0.5, padT); g.lineTo(Math.round(m.x) + 0.5, padT + plotH); g.stroke();
        if (m.y <= padT + priceH) {
          g.beginPath(); g.moveTo(padL, Math.round(m.y) + 0.5); g.lineTo(right, Math.round(m.y) + 0.5); g.stroke();
          const p = hi - (m.y - padT) / priceH * (hi - lo);
          g.setLineDash([]); g.fillStyle = col.muted; g.fillRect(right + 2, m.y - 7, padR - 4, 14);
          g.fillStyle = col.panel; g.font = '600 10.5px system-ui, sans-serif'; g.fillText(price(p), right + 7, m.y);
        }
        g.setLineDash([]);
        const s = Math.floor((m.x - padL) / sw);
        const bar = bars.find((b) => slotOf(b[0]) === s);
        if (bar && this.tip) {
          const [t, o, h, l, cl, v] = bar;
          const chg = ((cl / o - 1) * 100).toFixed(2);
          this.tip.innerHTML = `${hhmm(t)} &nbsp;O <b>${price(o)}</b> H <b>${price(h)}</b> L <b>${price(l)}</b> C <b>${price(cl)}</b> <span class="${cl >= o ? 'up' : 'dn'}">${chg}%</span> &nbsp;Vol <b>${v.toLocaleString('en-IN')}</b>`;
          this.tip.hidden = false;
        } else if (this.tip) this.tip.hidden = true;
      } else if (this.tip) this.tip.hidden = true;
    }
  }

  window.ZoneChart = ZoneChart;
})();
