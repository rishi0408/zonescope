/* Screens page: futures basis, RSI on four timeframes, trend, breakouts and quiet (range-bound) stocks. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="screens"]');
  const signed = (v, d = 2, unit = '%') => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(d) + unit;
  const gap = (a, b) => (a && b ? (a / b - 1) * 100 : null);
  const TF = [['5m', '5 min'], ['15m', '15 min'], ['60m', '1 hour'], ['1d', 'Daily']];
  const rsiVals = (r) => TF.map(([k]) => r.rsi[k]).filter((v) => v != null);

  // Each screen: title, what it shows, its filters (label, test) and its columns.
  // A column is [label, cell(r), sortValue(r), class].
  const SCREENS = {
    basis: {
      title: 'Futures basis',
      about: 'Near-month future against the stock. Fair carry is what the future "should" cost from interest alone (6.5% a year to expiry); ' +
        'the gap is the basis above or below that. A big negative gap often means a dividend before expiry, or heavy shorting.',
      filters: [
        ['Premium', (r) => r.basis > 0], ['Discount', (r) => r.basis < 0],
        ['Above fair carry', (r) => r.carry_gap != null && r.carry_gap > 0.25], ['Below fair carry', (r) => r.carry_gap != null && r.carry_gap < -0.25],
      ],
      sort: [(r) => r.basis, -1],
      cols: [
        ['Future', (r) => fmt.price(r.fut), (r) => r.fut, 'r'],
        ['Basis', (r) => `<b class="${fmt.cls(r.basis)}">${signed(r.basis, 2)}</b>`, (r) => r.basis, 'r'],
        ['Fair carry', (r) => signed(r.fair, 2), (r) => r.fair, 'r'],
        ['Gap to fair', (r) => `<span class="heatc" style="background:${W.heat(r.carry_gap, 1)}">${signed(r.carry_gap, 2)}</span>`, (r) => r.carry_gap, 'r'],
        ['A year', (r) => signed(r.basis_ann, 1), (r) => r.basis_ann, 'r'],
        ['Days left', (r) => r.days ?? '–', (r) => r.days, 'r'],
        ['OI change', (r) => `<span class="${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</span>`, (r) => r.oi_chg, 'r'],
        ['Build-up', (r) => r.buildup ? esc(r.buildup) : '<span class="faint">–</span>', (r) => r.buildup, ''],
      ],
    },
    rsi: {
      title: 'RSI on four timeframes',
      about: '14-bar RSI on 5-minute, 15-minute, hourly and daily bars, the forming bar included. ' +
        'Above 70 or below 30 is stretched; the same reading on every timeframe is the strongest kind.',
      filters: [
        ['Above 70 everywhere', (r) => { const v = rsiVals(r); return v.length >= 2 && v.every((x) => x >= 70); }],
        ['Below 30 everywhere', (r) => { const v = rsiVals(r); return v.length >= 2 && v.every((x) => x <= 30); }],
        ['Above 60 everywhere', (r) => { const v = rsiVals(r); return v.length >= 2 && v.every((x) => x >= 60); }],
        ['Below 40 everywhere', (r) => { const v = rsiVals(r); return v.length >= 2 && v.every((x) => x <= 40); }],
        ['Short and long disagree', (r) => r.rsi['5m'] != null && r.rsi['1d'] != null && (r.rsi['5m'] - 50) * (r.rsi['1d'] - 50) < 0 && Math.abs(r.rsi['5m'] - r.rsi['1d']) > 25],
      ],
      sort: [(r) => r.rsi['1d'], -1],
      cols: TF.map(([k, l]) => [l, (r) => rsiCell(r.rsi[k]), (r) => r.rsi[k], 'r']),
    },
    trend: {
      title: 'Trend',
      about: 'Price against its 20- and 50-day exponential averages and the 200-day average, the daily MACD, and 50/200-day crossovers in the last 20 sessions. ' +
        'An up stack is price over the 20-day, over the 50-day, over the 200-day.',
      filters: [
        ['Up stack', (r) => r.stack === 'up'], ['Down stack', (r) => r.stack === 'down'],
        ['MACD crossed up today', (r) => r.macd && r.macd.cross === 'up'], ['MACD crossed down today', (r) => r.macd && r.macd.cross === 'down'],
        ['50 crossed above 200', (r) => r.ma_cross && r.ma_cross.kind === 'golden'], ['50 crossed below 200', (r) => r.ma_cross && r.ma_cross.kind === 'death'],
        ['Above 200-day', (r) => r.above200 === true], ['Below 200-day', (r) => r.above200 === false],
      ],
      sort: [(r) => (r.stack === 'up' ? 2 : r.stack === 'down' ? 0 : 1) * 1000 + (r.score || 0), -1],
      cols: [
        ['vs 20-day', (r) => pctCell(gap(r.ltp, r.ema20)), (r) => gap(r.ltp, r.ema20), 'r'],
        ['vs 50-day', (r) => pctCell(gap(r.ltp, r.ema50)), (r) => gap(r.ltp, r.ema50), 'r'],
        ['vs 200-day', (r) => pctCell(gap(r.ltp, r.sma200)), (r) => gap(r.ltp, r.sma200), 'r'],
        ['MACD', (r) => r.macd ? `<span class="${fmt.cls(r.macd.hist)}">${r.macd.hist > 0 ? 'above' : 'below'} signal</span>${r.macd.cross ? ` <span class="tagx ${r.macd.cross === 'up' ? 'up' : 'dn'}">crossed ${r.macd.cross}</span>` : ''}` : '–', (r) => r.macd && r.macd.hist, ''],
        ['50 / 200', (r) => r.ma_cross ? `<span class="tagx ${r.ma_cross.kind === 'golden' ? 'up' : 'dn'}">${r.ma_cross.kind === 'golden' ? 'crossed above' : 'crossed below'}</span> <small class="faint">${r.ma_cross.ago === 0 ? 'last session' : r.ma_cross.ago + 1 + ' sessions ago'}</small>` : '<span class="faint">–</span>', (r) => r.ma_cross ? (r.ma_cross.kind === 'golden' ? 1 : -1) * (40 - r.ma_cross.ago) : 0, ''],
        ['Stack', (r) => r.stack ? `<span class="tagx ${r.stack === 'up' ? 'up' : 'dn'}">${r.stack}</span>` : '<span class="faint">mixed</span>', (r) => r.stack === 'up' ? 1 : r.stack === 'down' ? -1 : 0, ''],
      ],
    },
    breakouts: {
      title: 'Breakouts',
      about: 'Today against the last 20 sessions, the last 52 weeks and the first 15 minutes (opening range). ' +
        'Volume is today\'s so far against the 20-day average for a whole day, so it grows through the session.',
      filters: [
        ['New 52-week high', (r) => r.new_52w === 'high'], ['New 52-week low', (r) => r.new_52w === 'low'],
        ['Above 20-day high', (r) => r.brk20 === '20-day high'], ['Below 20-day low', (r) => r.brk20 === '20-day low'],
        ['Above opening range', (r) => r.or === 'above'], ['Below opening range', (r) => r.or === 'below'],
        ['Volume past a full day', (r) => r.vol_ratio != null && r.vol_ratio >= 1],
      ],
      sort: [(r) => (r.new_52w ? 2 : 0) + (r.brk20 ? 1 : 0) + (r.vol_ratio || 0) / 100, -1],
      cols: [
        ['20-day range', (r) => r.hi20 ? `${fmt.price(r.lo20)} – ${fmt.price(r.hi20)}` : '–', (r) => r.hi20, 'r'],
        ['20-day', (r) => r.brk20 ? `<span class="tagx ${r.brk20 === '20-day high' ? 'up' : 'dn'}">${r.brk20 === '20-day high' ? 'above high' : 'below low'}</span>` : '<span class="faint">inside</span>', (r) => r.brk20 === '20-day high' ? 1 : r.brk20 ? -1 : 0, ''],
        ['52-week', (r) => r.new_52w ? `<span class="tagx ${r.new_52w === 'high' ? 'up' : 'dn'}">new ${r.new_52w}</span>` : `<small class="faint">${signed(r.from_high, 1)} from high</small>`, (r) => r.from_high, ''],
        ['From 52w low', (r) => signed(r.from_low, 1), (r) => r.from_low, 'r'],
        ['Opening range', (r) => r.or ? `<span class="${r.or === 'above' ? 'up' : r.or === 'below' ? 'dn' : 'faint'}">${r.or}</span>` : '–', (r) => r.or === 'above' ? 1 : r.or === 'below' ? -1 : 0, ''],
        ['Volume vs avg', (r) => r.vol_ratio == null ? '–' : `<span class="volbar"><i style="width:${Math.min(100, r.vol_ratio * 50)}%"></i></span> ${r.vol_ratio.toFixed(2)}×`, (r) => r.vol_ratio, 'r'],
      ],
    },
    quiet: {
      title: 'Quiet stocks',
      about: 'Stocks trading in a tight range compared with their own last few months. Three readings, each 0–100 (100 = as tight as it has been): ' +
        'Bollinger band width, the 10-day high–low box, and 5-day against 40-day average true range. The score is their average. ' +
        'NR7: the last session\'s range was the smallest of 7. Tight ranges often come before bigger moves, in either direction.',
      filters: [
        ['Score 75+', (r) => r.quiet.score >= 75], ['NR7', (r) => r.quiet.nr7],
        ['At the box top', (r) => r.ltp >= r.quiet.box_hi - (r.quiet.box_hi - r.quiet.box_lo) * 0.1],
        ['At the box bottom', (r) => r.ltp <= r.quiet.box_lo + (r.quiet.box_hi - r.quiet.box_lo) * 0.1],
        ['Out of the box today', (r) => r.ltp > r.quiet.box_hi || r.ltp < r.quiet.box_lo],
      ],
      sort: [(r) => r.quiet.score, -1],
      cols: [
        ['Quiet score', (r) => `<span class="scorebar"><i style="width:${r.quiet.score}%"></i></span> <b>${r.quiet.score}</b>`, (r) => r.quiet.score, 'r'],
        ['Band', (r) => r.quiet.band, (r) => r.quiet.band, 'r'],
        ['Box', (r) => r.quiet.range, (r) => r.quiet.range, 'r'],
        ['ATR', (r) => `${r.quiet.atr} <small class="faint">${r.quiet.atr_ratio}×</small>`, (r) => r.quiet.atr, 'r'],
        ['10-day box', (r) => `${fmt.price(r.quiet.box_lo)} – ${fmt.price(r.quiet.box_hi)} <small class="faint">${r.quiet.box_pct.toFixed(1)}%</small>`, (r) => r.quiet.box_pct, 'r'],
        ['Price in box', (r) => boxCell(r), (r) => boxPos(r), ''],
        ['NR7', (r) => r.quiet.nr7 ? '<span class="tagx">NR7</span>' : '', (r) => r.quiet.nr7 ? 1 : 0, ''],
      ],
    },
  };
  const ORDER = ['basis', 'rsi', 'trend', 'breakouts', 'quiet'];
  const ui = { name: 'rsi', filter: -1, sector: '', sort: null, dir: -1 };
  const cache = {};

  function rsiCell(v) {
    if (v == null) return '<span class="faint">–</span>';
    const cls = v >= 70 ? 'hot' : v <= 30 ? 'cold' : v >= 60 ? 'warm' : v <= 40 ? 'cool' : '';
    return `<span class="rsi ${cls}">${v.toFixed(0)}</span>`;
  }
  function pctCell(v) { return `<span class="${fmt.cls(v)}">${signed(v, 1)}</span>`; }
  function boxPos(r) {
    const q = r.quiet, span = q.box_hi - q.box_lo;
    return span > 0 ? (r.ltp - q.box_lo) / span : 0.5;
  }
  function boxCell(r) {
    const p = boxPos(r);
    const out = p > 1 ? ' up' : p < 0 ? ' dn' : '';
    return `<span class="boxpos${out}"><i style="left:${Math.max(0, Math.min(100, p * 100)).toFixed(0)}%"></i></span>`;
  }

  root.innerHTML = `
    <div class="pg-head">
      <h1>Screens</h1>
      <span class="pill sim" id="sc-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="sc-asof"></span>
    </div>
    <div class="toolbar">
      <div class="seg" id="sc-tabs" role="tablist" aria-label="Screen">${ORDER.map((k) => `<button type="button" role="tab" data-s="${k}">${SCREENS[k].title}</button>`).join('')}</div>
    </div>
    <section class="card pad" aria-labelledby="sc-h">
      <div class="card-head"><h2 id="sc-h"></h2><span class="sub" id="sc-sub"></span></div>
      <p class="note sc-about" id="sc-about"></p>
      <div class="toolbar sc-tools">
        <div class="chipset" id="sc-filters" role="group" aria-label="Filter"></div>
        <span class="spacer"></span>
        <label class="fld"><span>Sector</span><select id="sc-sector" aria-label="Sector"><option value="">All sectors</option></select></label>
        <input id="sc-search" class="srch" type="search" placeholder="Find a stock" autocomplete="off" spellcheck="false" aria-label="Find a stock">
      </div>
      <p class="note warn" id="sc-warn" hidden></p>
      <div class="tbl-scroll"><table class="dtbl" id="sc-table"></table></div>
      <p class="note">Readings from price, volume and open interest, not advice. Click a row for the stock page.</p>
    </section>`;

  const $ = (s) => root.querySelector(s);

  $('#sc-tabs').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-s]');
    if (b) ZS.go('screens', b.dataset.s);
  });
  $('#sc-filters').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-f]');
    if (!b) return;
    const i = +b.dataset.f;
    ui.filter = ui.filter === i ? -1 : i;
    render();
  });
  $('#sc-sector').addEventListener('change', (e) => { ui.sector = e.target.value; render(); });
  $('#sc-search').addEventListener('input', render);

  function baseRows(d) {
    const scr = SCREENS[ui.name];
    const q = $('#sc-search').value.trim().toUpperCase();
    return d.rows.filter((r) => (!ui.sector || r.sector === ui.sector) && (!q || r.sym.includes(q)) &&
      (ui.name !== 'quiet' || r.quiet) && (ui.name !== 'basis' || r.basis != null));
  }

  function render() {
    const scr = SCREENS[ui.name];
    root.querySelectorAll('#sc-tabs button').forEach((b) => { const on = b.dataset.s === ui.name; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
    $('#sc-h').textContent = scr.title;
    $('#sc-about').textContent = scr.about;
    const d = cache[ui.name];
    if (!d) { $('#sc-table').innerHTML = '<tbody><tr><td class="faint pad-y">Loading…</td></tr></tbody>'; return; }
    $('#sc-sim').hidden = !d.simulated;
    $('#sc-asof').textContent = d.asof ? `as of ${W.hhmm(d.asof)} IST` : '';
    const sel = $('#sc-sector');
    const names = [...new Set(d.rows.map((r) => r.sector))].sort();
    if (Array.from(sel.options).map((o) => o.value).join('|') !== ['', ...names].join('|')) {
      sel.innerHTML = '<option value="">All sectors</option>' + names.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
    }
    sel.value = ui.sector;
    const base = baseRows(d);
    $('#sc-filters').innerHTML = scr.filters.map(([label, test], i) =>
      `<button type="button" class="fchip${ui.filter === i ? ' on' : ''}" data-f="${i}" aria-pressed="${ui.filter === i}">${label} <b>${base.filter(test).length}</b></button>`).join('');
    let list = ui.filter >= 0 && scr.filters[ui.filter] ? base.filter(scr.filters[ui.filter][1]) : base.slice();
    const cols = [
      ['Stock', (r) => `<b>${esc(r.sym)}</b>`, (r) => r.sym, ''],
      ['Sector', (r) => `<span class="faint">${esc(r.sector)}</span>`, (r) => r.sector, ''],
      ['Price', (r) => `${fmt.price(r.ltp)} <small class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</small>`, (r) => r.chg, 'r'],
      ...scr.cols,
    ];
    const sortFn = ui.sort != null && cols[ui.sort] ? cols[ui.sort][2] : scr.sort[0];
    const dir = ui.sort != null ? ui.dir : scr.sort[1];
    list.sort((a, b) => {
      const va = sortFn(a), vb = sortFn(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      return typeof va === 'string' ? dir * va.localeCompare(vb) : dir * (va - vb);
    });
    const shown = list.slice(0, 250);
    $('#sc-table').innerHTML = `<thead><tr>${cols.map(([l, , , cl], i) => `<th class="${cl}${ui.sort === i ? ' sorted' : ''}" data-i="${i}"><button type="button">${l}${ui.sort === i ? (ui.dir > 0 ? ' ▲' : ' ▼') : ''}</button></th>`).join('')}</tr></thead><tbody>` +
      (shown.map((r) => `<tr data-sym="${esc(r.sym)}">${cols.map(([, cell, , cl]) => `<td class="${cl}">${cell(r)}</td>`).join('')}</tr>`).join('') ||
        `<tr><td colspan="${cols.length}" class="faint pad-y">No stocks match right now.</td></tr>`) + '</tbody>';
    $('#sc-sub').textContent = `${list.length} of ${base.length} stocks${list.length > shown.length ? `, first ${shown.length} shown` : ''}`;
    const warn = $('#sc-warn');
    if (ui.name === 'rsi' && !d.has_mtf) {
      warn.hidden = false;
      warn.textContent = d.mode === 'kite' ? 'With Kite data, 15-minute and hourly RSI only count today\'s bars, so they fill in through the session.'
        : 'Earlier sessions\' candles are still loading, so short-timeframe RSI may be blank for a minute or two.';
    } else warn.hidden = true;
  }
  $('#sc-table').addEventListener('click', (e) => {
    const th = e.target.closest('th[data-i]');
    if (th) {
      const i = +th.dataset.i;
      if (ui.sort === i) ui.dir = -ui.dir; else { ui.sort = i; ui.dir = i <= 1 ? 1 : -1; }
      render();
      return;
    }
    const tr = e.target.closest('tr[data-sym]');
    if (tr) ZS.go('stock', tr.dataset.sym);
  });

  async function load() {
    const name = ui.name;
    const d = await ZS.get('/api/screens/' + name);
    cache[name] = d;
    if (name === ui.name) render();
  }
  const poller = ZS.poll('screens', load, () => {
    const d = cache[ui.name];
    return d && d.status && d.status.live ? 20000 : 90000;
  });

  ZS.views.define({
    id: 'screens',
    show(param) {
      const name = SCREENS[param] ? param : (SCREENS[ui.name] ? ui.name : 'rsi');
      if (!SCREENS[param]) { history.replaceState(null, '', '#screens/' + name); }
      if (name !== ui.name) { ui.name = name; ui.filter = -1; ui.sort = null; }
      render();
      poller.now();
    },
    hide() { poller.stop(); },
  });
})();
