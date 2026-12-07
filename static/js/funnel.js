/* ZoneScope Funnel view: every stock's path through the session flows into ranked
   tiers of contenders and ends in setup cards. Hover for every order-flow reading. */
(function () {
  'use strict';

  const $ = (s) => document.querySelector(s);
  const ZS = window.ZS;
  const { fmt, esc } = ZS;

  const st = { data: null, side: 'all', sort: 'score', sector: '', q: '', hover: null, inflight: false, last: 0, ends: {}, sectorsKey: '' };
  const body = $('#fn-body');
  const canvas = $('#fn-canvas');
  const linksSvg = $('#fn-links');
  const pop = $('#pop');
  // index ranges into each side's ranked rows, left to right: ranks 13-20, 8-12, 4-7, 1-3
  const TIERS = [[12, 20], [7, 12], [3, 7], [0, 3]];
  const TIER_LABEL = ['13–20', '8–12', '4–7', 'Top 3'];

  const active = () => ZS.view() === 'funnel';
  const wide = () => body.clientWidth >= 1080;
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const rgba = (hex, a) => {
    if (!hex || hex[0] !== '#' || hex.length !== 7) return hex;
    return `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})`;
  };
  const rowsBySym = () => {
    const m = {};
    if (st.data) for (const side of ['bull', 'bear']) for (const r of st.data[side].rows) m[r.symbol] = r;
    return m;
  };

  // ------------------------------------------------------------------ data
  function load(force) {
    if (!active()) return;
    const now = Date.now();
    if (st.inflight || (!force && now - st.last < 1500)) return;
    st.inflight = true;
    st.last = now;
    const q = new URLSearchParams({ sort: st.sort, sector: st.sector });
    fetch('/api/funnel?' + q)
      .then((r) => r.json())
      .then((d) => { st.data = d; render(); })
      .catch(() => {})
      .finally(() => { st.inflight = false; });
  }
  document.addEventListener('zs:snapshot', () => { renderSectorOptions(); if (active()) { renderSectorList(); load(false); } });
  document.addEventListener('zs:view', (e) => { if (e.detail === 'funnel') { renderSectorList(); load(true); } else hidePop(); });

  // ------------------------------------------------------------------ render
  function render() {
    const d = st.data;
    if (!d) return;
    $('#fn-n-all').textContent = d.bull.count + d.bear.count;
    $('#fn-n-bull').textContent = d.bull.count;
    $('#fn-n-bear').textContent = d.bear.count;
    $('#fn-t-bull').textContent = `▲ ${d.bull.count}`;
    $('#fn-t-bear').textContent = `▼ ${d.bear.count}`;
    renderTiers(d);
    renderCards(d);
    renderSectorList();
    applyFilters();
    requestAnimationFrame(() => { drawFlow(); drawLinks(); });
    if (st.hover && !pop.hidden) {
      const el = body.querySelector(`[data-sym="${CSS.escape(st.hover)}"]`);
      if (el) showPop(st.hover, el); else hidePop();
    }
  }

  function profileHtml(r) {
    const m = r.mini;
    if (!m) return '';
    let bars = '';
    for (let i = m.v.length - 1; i >= 0; i--) {
      bars += `<span style="width:${Math.max(2, m.v[i])}%"><em style="width:${m.b[i]}%"></em></span>`;
    }
    const pos = m.hi > m.lo ? Math.min(100, Math.max(0, (1 - (r.ltp - m.lo) / (m.hi - m.lo)) * 100)) : 50;
    return `<div class="ft-prof">${bars}<u style="top:${pos.toFixed(1)}%">${fmt.price(r.ltp)}</u></div>`;
  }

  function tile(r, side, ci) {
    let h = `<div class="fn-tile ${side} t${ci}" data-sym="${esc(r.symbol)}">`;
    h += `<div class="ft-top"><b>${esc(r.symbol)}</b><i>${String(r.frank).padStart(2, '0')}</i></div>`;
    h += `<div class="ft-chg ${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</div>`;
    if (ci >= 1 && r.buildup) h += `<div class="ft-tag">${esc(r.buildup)}</div>`;
    if (ci >= 1) h += profileHtml(r);
    return h + '</div>';
  }

  function renderTiers(d) {
    $('#fn-tiers').innerHTML = ['bull', 'bear'].map((side) => {
      const rows = d[side].rows;
      const cols = TIERS.map(([a, b], ci) => {
        const tiles = rows.slice(a, b).map((r) => tile(r, side, ci)).join('');
        return `<div class="fn-col c${ci}"><div class="fn-col-h">${TIER_LABEL[ci]}</div>${tiles || '<div class="fn-empty">–</div>'}</div>`;
      }).join('');
      return `<div class="fn-half ${side}">${cols}</div>`;
    }).join('');
  }

  function ring(score, side) {
    const C = 2 * Math.PI * 15;
    const len = (Math.max(0, Math.min(99, score)) / 99) * C;
    return `<svg class="fc-ring ${side}" viewBox="0 0 40 40" aria-label="Setup score ${score}">
      <circle cx="20" cy="20" r="15" class="bg"/><circle cx="20" cy="20" r="15" class="fg" stroke-dasharray="${len.toFixed(1)} ${C.toFixed(1)}"/>
      <text x="20" y="24" text-anchor="middle">${score}</text></svg>`;
  }

  function card(c, side) {
    const r = c.row, S = r.setup;
    const tag = r.buildup ? `<span class="fc-tag">${esc(r.buildup)}${r.oi_chg != null ? ' · OI ' + fmt.pct(r.oi_chg) : ''}</span>` : '';
    const next = S ? `${S.t1_proj ? 'none in range' : fmt.price(S.t1)}` : '–';
    const levels = S
      ? `<span>Stop <b>${fmt.price(S.stop)}</b></span><span>Zone <b>${fmt.price(S.block_bottom)}–${fmt.price(S.block_top)}</b></span><span>${side === 'bull' ? 'Next above' : 'Next below'} <b>${next}</b></span>`
      : '<span>No intact order block yet</span>';
    return `<div class="fn-card ${side}" data-sym="${esc(r.symbol)}">
      <div class="fc-left">
        <div class="fc-name"><span class="fc-badge">${esc(r.symbol.slice(0, 2))}</span><div><b>${esc(r.symbol)}</b><small>₹${fmt.price(r.ltp)} · ${esc(r.sector)}</small></div></div>
        <div class="fc-big ${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</div>
        <div class="fc-meta">${ring(r.score, side)}<span>${r.agree}/${r.known} flow checks<br>${S ? (S.retests ? S.retests + ' retest' + (S.retests > 1 ? 's' : '') : 'untested block') : 'no block'}</span></div>
      </div>
      <div class="fc-right">${tag}<canvas class="fc-chart"></canvas></div>
      <div class="fc-levels">${levels}</div>
    </div>`;
  }

  function renderCards(d) {
    const html = ['bull', 'bear'].map((side) => {
      const cards = d[side].cards.map((c) => card(c, side));
      while (cards.length < 3) cards.push(`<div class="fn-card ${side} empty"><span>No more ${side === 'bull' ? 'bullish' : 'bearish'} stocks here</span></div>`);
      return cards.join('');
    }).join('');
    const box = $('#fn-cards');
    box.innerHTML = html;
    const all = d.bull.cards.concat(d.bear.cards);
    box.querySelectorAll('.fn-card:not(.empty)').forEach((el, i) => drawMini(el.querySelector('canvas'), all[i], el.classList.contains('bull') ? 'bull' : 'bear'));
  }

  function drawMini(cv, c, side) {
    if (!cv || !c || !c.closes.length) return;
    const dpr = window.devicePixelRatio || 1;
    const W = cv.clientWidth, H = cv.clientHeight;
    if (!W || !H) return;
    cv.width = W * dpr; cv.height = H * dpr;
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const S = c.row.setup;
    const sideC = css(side === 'bull' ? '--bull' : '--bear');
    let lo = c.lo, hi = c.hi;
    const lv = S ? [S.z, S.stop, S.t1] : [];
    lv.forEach((v) => { lo = Math.min(lo, v); hi = Math.max(hi, v); });
    const pad = (hi - lo) * 0.08 || 1;
    lo -= pad; hi += pad;
    const labelW = 46;
    const pw = W - labelW - 2;
    const n = c.closes.length;
    const x = (i) => (n > 1 ? (i / (n - 1)) * pw : pw / 2);
    const y = (p) => 2 + (hi - p) / (hi - lo) * (H - 4);
    if (S) {
      g.fillStyle = rgba(sideC, 0.16);
      g.fillRect(0, y(S.block_top), pw, Math.max(2, y(S.block_bottom) - y(S.block_top)));
    }
    g.strokeStyle = css('--vwap'); g.lineWidth = 1; g.setLineDash([3, 3]);
    g.beginPath(); c.vwap.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v)))); g.stroke();
    g.setLineDash([]);
    g.strokeStyle = sideC; g.lineWidth = 1.5;
    g.beginPath(); c.closes.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v)))); g.stroke();
    if (!S) return;
    const tags = [['Z', S.z, css('--accent')], [side === 'bull' ? 'T1' : 'T1', S.t1, sideC], ['SL', S.stop, css(side === 'bull' ? '--bear' : '--bull')]]
      .map(([k, v, col]) => ({ k, v, col, y: y(v) })).sort((a, b) => a.y - b.y);
    for (let i = 1; i < tags.length; i++) if (tags[i].y < tags[i - 1].y + 12) tags[i].y = tags[i - 1].y + 12;
    g.font = '600 9.5px system-ui, sans-serif'; g.textBaseline = 'middle';
    for (const t of tags) {
      g.strokeStyle = rgba(t.col, 0.6); g.setLineDash([2, 2]);
      g.beginPath(); g.moveTo(0, y(t.v)); g.lineTo(pw, y(t.v)); g.stroke(); g.setLineDash([]);
      g.fillStyle = rgba(t.col, 0.18); g.fillRect(pw + 2, t.y - 6, labelW, 12);
      g.fillStyle = css('--text'); g.fillText(`${t.k} ${fmt.price(t.v)}`, pw + 4, t.y, labelW - 4);
    }
  }

  // ------------------------------------------------------------------ sectors
  function renderSectorOptions() {
    const s = ZS.snap();
    if (!s) return;
    const names = s.sectors.map((r) => r.name).sort();
    const key = names.join('|');
    if (key === st.sectorsKey) return;
    st.sectorsKey = key;
    const sel = $('#fn-sector');
    sel.innerHTML = '<option value="">All sectors</option>' + names.map((n) => `<option>${esc(n)}</option>`).join('');
    sel.value = st.sector;
  }

  function renderSectorList() {
    const s = ZS.snap();
    if (!s) return;
    const max = Math.max(0.5, ...s.sectors.map((r) => Math.abs(r.avg)));
    $('#fn-sectors').innerHTML = s.sectors.map((r) => {
      const w = (100 * Math.abs(r.avg) / max).toFixed(0);
      return `<button type="button" class="fs-row ${r.avg >= 0 ? 'bull' : 'bear'}${r.name === st.sector ? ' on' : ''}" data-sector="${esc(r.name)}" title="${esc(r.name)}: ${r.up} of ${r.n} up">
        <span class="fs-n">${esc(r.name)}</span><span class="fs-v ${fmt.cls(r.avg)}">${fmt.pct(r.avg)}</span><i style="width:${w}%"></i></button>`;
    }).join('');
  }
  $('#fn-sectors').addEventListener('click', (e) => {
    const b = e.target.closest('[data-sector]');
    if (!b) return;
    st.sector = st.sector === b.dataset.sector ? '' : b.dataset.sector;
    $('#fn-sector').value = st.sector;
    renderSectorList();
    load(true);
  });

  // ------------------------------------------------------------------ flow lines
  function drawFlow() {
    const d = st.data;
    const wrap = canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    const W = wrap.clientWidth, H = wrap.clientHeight;
    if (!d || !W || !H) return;
    canvas.width = W * dpr; canvas.height = H * dpr;
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    const flow = d.flow.filter((f) => st.side === 'all' || f.side === st.side);
    const n = Math.max(2, ...flow.map((f) => f.p.length));
    const ends = flow.map((f) => Math.abs(f.p[f.p.length - 1])).sort((a, b) => a - b);
    const robust = ends.length ? ends[Math.floor(ends.length * 0.97)] || ends[ends.length - 1] : 1;
    const M = Math.max(0.5, robust * 1.15);
    const right = W - 6, left = 30;
    const x = (i) => left + (i / (n - 1)) * (right - left);
    const y = (v) => H / 2 - (Math.max(-M, Math.min(M, v)) / M) * (H / 2 - 14);
    // axis
    g.strokeStyle = css('--line'); g.lineWidth = 1;
    g.beginPath(); g.moveTo(left, H / 2 + 0.5); g.lineTo(right, H / 2 + 0.5); g.stroke();
    g.fillStyle = css('--faint'); g.font = '10px system-ui, sans-serif'; g.textBaseline = 'middle'; g.textAlign = 'right';
    g.fillText('0%', left - 4, H / 2);
    g.fillText(fmt.pct(M).replace(/\.\d+%/, '%'), left - 4, y(M));
    g.fillText(fmt.pct(-M).replace(/\.\d+%/, '%'), left - 4, y(-M));
    const bull = css('--bull'), bear = css('--bear'), accent = css('--accent');
    const q = st.q;
    const layers = [flow.filter((f) => !f.f), flow.filter((f) => f.f)];
    st.ends = {};
    layers.forEach((layer, li) => {
      for (const f of layer) {
        const col = f.side === 'bull' ? bull : bear;
        const hit = st.hover === f.s || (q && f.s.startsWith(q));
        g.strokeStyle = hit ? accent : rgba(col, li ? (st.hover || q ? 0.35 : 0.7) : 0.12);
        g.lineWidth = hit ? 2.2 : li ? 1.1 : 0.8;
        g.beginPath();
        f.p.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v))));
        g.stroke();
        const last = f.p.length - 1;
        st.ends[f.s] = { x: x(last), y: y(f.p[last]) };
        if (li) { g.fillStyle = col; g.beginPath(); g.arc(x(last), y(f.p[last]), 1.8, 0, 6.3); g.fill(); }
      }
    });
    // redraw the highlighted one on top
    const top = flow.find((f) => f.s === st.hover) || (q ? flow.find((f) => f.s.startsWith(q)) : null);
    if (top) {
      g.strokeStyle = accent; g.lineWidth = 2.4; g.beginPath();
      top.p.forEach((v, i) => (i ? g.lineTo(x(i), y(v)) : g.moveTo(x(i), y(v))));
      g.stroke();
    }
  }

  function drawLinks() {
    if (!st.data || !wide()) { linksSvg.innerHTML = ''; return; }
    const b = body.getBoundingClientRect();
    const c = canvas.getBoundingClientRect();
    linksSvg.setAttribute('viewBox', `0 0 ${b.width} ${b.height}`);
    const bull = css('--bull'), bear = css('--bear'), accent = css('--accent');
    let out = '';
    body.querySelectorAll('.fn-tile[data-sym]').forEach((el) => {
      const sym = el.dataset.sym;
      const end = st.ends[sym];
      if (!end) return;
      const r = el.getBoundingClientRect();
      const x1 = c.left - b.left + end.x, y1 = c.top - b.top + end.y;
      const x2 = r.left - b.left, y2 = r.top - b.top + r.height / 2;
      const mx = x1 + (x2 - x1) * 0.5;
      const side = el.classList.contains('bull') ? bull : bear;
      const on = st.hover === sym;
      const dim = el.classList.contains('miss') || el.closest('.fn-half.off');
      out += `<path d="M${x1.toFixed(1)},${y1.toFixed(1)} C${mx.toFixed(1)},${y1.toFixed(1)} ${mx.toFixed(1)},${y2.toFixed(1)} ${x2.toFixed(1)},${y2.toFixed(1)}" stroke="${on ? accent : rgba(side, dim ? 0.06 : 0.32)}" stroke-width="${on ? 2 : 1}" fill="none"/>`;
    });
    linksSvg.innerHTML = out;
  }

  // ------------------------------------------------------------------ filters
  function applyFilters() {
    body.querySelectorAll('.fn-half, .fn-card').forEach((el) => {
      const side = el.classList.contains('bull') ? 'bull' : 'bear';
      el.classList.toggle('off', st.side !== 'all' && st.side !== side);
    });
    const q = st.q;
    let found = false;
    body.querySelectorAll('[data-sym]').forEach((el) => {
      const hit = q && el.dataset.sym.startsWith(q);
      found = found || hit;
      el.classList.toggle('hit', !!hit);
      el.classList.toggle('miss', !!q && !hit);
    });
    const hint = $('.fn-hint');
    const match = matchSymbol(q);
    if (q && !found && match) hint.textContent = `${match} isn't in the top 20 here. Press Enter to open its chart.`;
    else if (q && !found) hint.textContent = 'No stock matches.';
    else hint.textContent = 'Hover or tap a stock for every reading. Click to open its chart.';
  }

  function matchSymbol(q) {
    const snap = ZS.snap();
    if (!q || !snap) return null;
    const syms = snap.strip.map((p) => p.s).sort();
    return syms.find((s) => s === q) || syms.find((s) => s.startsWith(q)) || null;
  }

  $('#fn-side').addEventListener('click', (e) => {
    const b = e.target.closest('[data-side]');
    if (!b) return;
    st.side = b.dataset.side;
    $('#fn-side').querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
    applyFilters(); drawFlow(); drawLinks();
  });
  $('#fn-sector').addEventListener('change', (e) => { st.sector = e.target.value; renderSectorList(); load(true); });
  $('#fn-sort').addEventListener('change', (e) => { st.sort = e.target.value; load(true); });
  const search = $('#fn-search');
  search.addEventListener('input', () => { st.q = search.value.trim().toUpperCase(); applyFilters(); drawFlow(); drawLinks(); });
  search.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    const q = search.value.trim().toUpperCase();
    const first = body.querySelector('.hit');
    const sym = first ? first.dataset.sym : matchSymbol(q);
    if (sym) ZS.open(sym);
  });

  // ------------------------------------------------------------------ hover panel
  function showPop(sym, el) {
    const r = rowsBySym()[sym];
    if (!r) return;
    const S = r.setup;
    const sideWord = r.side === 'bull' ? 'bullish' : 'bearish';
    const unknown = r.checks.filter((c) => c.lean === null).length;
    const status = S ? (S.retests ? `Retested ${S.retests === 1 ? 'once' : S.retests + ' times'}` : 'Untested') : '';
    const dl = S ? [
      [`${r.side === 'bull' ? 'Bullish' : 'Bearish'} zone`, `${fmt.price(S.block_bottom)} – ${fmt.price(S.block_top)}`],
      ['Status', status],
      ['Distance from price', `${Math.abs(S.dist_pct).toFixed(2)}% (${S.dist_atr.toFixed(1)} ATR)`],
      ['Impulse that left it', `${S.impulse}× a usual candle`],
      ['Stop · R:R', `${fmt.price(S.stop)} · ${S.rr != null ? '1 : ' + S.rr.toFixed(1) : '–'}`],
    ] : [['Zone', 'No intact order block on this side yet']];
    dl.push(['Futures', r.buildup ? `${r.buildup}${r.oi_chg != null ? ' · OI ' + fmt.pct(r.oi_chg) : ''}` : 'No OI data']);
    dl.push(['POC · VWAP', `${fmt.price(r.poc)} · ${fmt.price(r.vwap)}`]);
    dl.push(['Value area (70%)', r.val ? `${fmt.price(r.val)} – ${fmt.price(r.vah)}` : '–']);
    pop.innerHTML = `
      <div class="pop-h"><div><small>${esc(r.sector)}</small><b>${esc(r.symbol)}</b></div>
        <div class="pop-px">${fmt.price(r.ltp)}<em class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</em></div></div>
      <p class="pop-sum"><b class="${r.side}">${r.agree} of ${r.known}</b> checks lean ${sideWord}.${unknown ? ` ${unknown === 1 ? 'One check' : unknown + ' checks'} could not be read from this source.` : ''}</p>
      <ul class="pop-checks">${r.checks.map((c) => `<li class="${c.lean || 'unk'}"><i></i><span>${esc(c.label)}</span><b>${esc(c.text)}</b></li>`).join('')}</ul>
      <div class="pop-sec">Order block</div>
      <dl>${dl.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
      <div class="pop-foot">Setup score ${r.score} · conviction ${r.conv} · click to open the chart</div>`;
    pop.hidden = false;
    const er = el.getBoundingClientRect();
    const pw = pop.offsetWidth, ph = pop.offsetHeight;
    let left = er.right + 10;
    if (left + pw > window.innerWidth - 8) left = er.left - pw - 10;
    if (left < 8) left = Math.max(8, Math.min(window.innerWidth - pw - 8, er.left));
    let top = er.top;
    if (top + ph > window.innerHeight - 8) top = window.innerHeight - ph - 8;
    pop.style.left = left + 'px';
    pop.style.top = Math.max(8, top) + 'px';
  }
  function hidePop() { pop.hidden = true; }
  function setHover(sym) {
    if (st.hover === sym) return;
    st.hover = sym;
    drawFlow(); drawLinks();
  }

  const touch = window.matchMedia('(hover: none)');
  body.addEventListener('mouseover', (e) => {
    if (touch.matches) return;
    const el = e.target.closest('.fn-tile[data-sym], .fn-card[data-sym]');
    if (!el) return;
    setHover(el.dataset.sym);
    showPop(el.dataset.sym, el);
  });
  body.addEventListener('mouseout', (e) => {
    if (touch.matches) return;
    const to = e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest('.fn-tile[data-sym], .fn-card[data-sym]');
    if (!to) { setHover(null); hidePop(); }
  });
  body.addEventListener('click', (e) => {
    const el = e.target.closest('.fn-tile[data-sym], .fn-card[data-sym]');
    if (!el) return;
    const sym = el.dataset.sym;
    if (touch.matches && (pop.hidden || st.hover !== sym)) {   // first tap shows the readings
      setHover(sym);
      showPop(sym, el);
      return;
    }
    hidePop();
    ZS.open(sym);
  });
  document.addEventListener('click', (e) => {
    if (!pop.hidden && !e.target.closest('#pop, .fn-tile, .fn-card')) { setHover(null); hidePop(); }
  });
  window.addEventListener('scroll', () => { if (!touch.matches) hidePop(); }, { passive: true });

  let raf = 0;
  new ResizeObserver(() => {
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => {
      if (!active() || !st.data) return;
      drawFlow(); drawLinks();
      const all = st.data.bull.cards.concat(st.data.bear.cards);
      document.querySelectorAll('#fn-cards .fn-card:not(.empty)').forEach((el, i) => drawMini(el.querySelector('canvas'), all[i], el.classList.contains('bull') ? 'bull' : 'bear'));
    });
  }).observe(body);

  $('#theme').addEventListener('click', () => requestAnimationFrame(() => { if (active()) render(); }));

  if (active()) { renderSectorOptions(); renderSectorList(); load(true); }
})();
