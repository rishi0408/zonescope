/* Stock page (#stock/SYM): quote, 52-week range, returns against NIFTY, indicators and a signal check. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="stock"]');
  const PERIODS = [['1d', '1 day'], ['1w', '1 week'], ['1m', '1 month'], ['3m', '3 months'], ['6m', '6 months'], ['1y', '1 year']];
  const TF = [['5m', '5 min'], ['15m', '15 min'], ['60m', '1 hour'], ['1d', 'Daily']];
  const signed = (v, d = 2) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(d) + '%';
  const gapTo = (a, b) => (a && b ? (a / b - 1) * 100 : null);
  let sym = '';
  let data = null;

  root.innerHTML = `
    <div class="toolbar">
      <input id="sk-search" class="srch" type="search" placeholder="Find a stock" autocomplete="off" spellcheck="false" aria-label="Find a stock">
      <span class="spacer"></span>
      <button type="button" class="link btn-link" id="sk-board">Board chart →</button>
      <button type="button" class="link btn-link" id="sk-book">Order book →</button>
      <button type="button" class="link btn-link" id="sk-chain">Option chain →</button>
    </div>
    <div class="pg-head sk-head">
      <h1 id="sk-sym">Stock</h1>
      <span class="sub" id="sk-sector"></span>
      <span class="sk-px" id="sk-px"></span>
      <span class="pill sim" id="sk-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="sk-asof"></span>
    </div>
    <div class="facts" id="sk-facts"></div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="sk-d-h">
        <div class="card-head"><h2 id="sk-d-h">Daily</h2><span class="sub" id="sk-d-sub"></span></div>
        <div class="lc-box" id="sk-daily"></div>
        <div class="lg-row"><span><i class="sw px"></i>Close</span><span><i class="sw ema"></i>20-day EMA</span><span><i class="sw sma dash"></i>50-day average</span></div>
      </section>
      <section class="card pad" aria-labelledby="sk-t-h">
        <div class="card-head"><h2 id="sk-t-h">Today</h2><span class="sub" id="sk-t-sub"></span></div>
        <div class="lc-box" id="sk-today"></div>
        <div class="lg-row"><span><i class="sw px"></i>Price</span><span><i class="sw oi dash"></i>VWAP</span></div>
      </section>
    </div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="sk-s-h">
        <div class="card-head"><h2 id="sk-s-h">Signal check</h2><span class="sub" id="sk-tally"></span></div>
        <ul class="sig-list" id="sk-signals"></ul>
        <p class="note">Each line is one reading of price, volume, futures or the order book. They often disagree; that is normal. Readings, not advice.</p>
      </section>
      <section class="card pad" aria-labelledby="sk-r-h">
        <div class="card-head"><h2 id="sk-r-h">52 weeks and returns</h2><span class="sub" id="sk-score"></span></div>
        <div id="sk-range"></div>
        <div class="tbl-scroll"><table class="dtbl plain" id="sk-returns"></table></div>
      </section>
    </div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="sk-i-h">
        <div class="card-head"><h2 id="sk-i-h">Indicators</h2></div>
        <h3>RSI (14 bars)</h3>
        <div class="rsi-meters" id="sk-rsi"></div>
        <h3>Averages and volatility</h3>
        <div class="kv" id="sk-ind"></div>
        <p class="note warn" id="sk-mtf" hidden></p>
      </section>
      <section class="card pad" aria-labelledby="sk-rs-h">
        <div class="card-head"><h2 id="sk-rs-h">Against NIFTY</h2><span class="sub">stock ÷ NIFTY, 100 at the start</span></div>
        <div class="lc-box" id="sk-rs"></div>
        <h3>Range</h3>
        <div class="kv" id="sk-brk"></div>
      </section>
    </div>`;

  const $ = (s) => root.querySelector(s);
  W.symbolBox($('#sk-search'), (s) => ZS.go('stock', s));
  $('#sk-board').addEventListener('click', () => { if (sym) ZS.open(sym); });
  $('#sk-book').addEventListener('click', () => { if (sym) ZS.go('book', sym); });
  $('#sk-chain').addEventListener('click', () => { if (sym) ZS.go('chain', sym); });

  const fact = (k, v, small) => `<div class="fact"><span class="k">${k}</span><b>${v}</b>${small ? `<small>${small}</small>` : ''}</div>`;

  function renderHead(d) {
    const q = d.quote;
    $('#sk-sym').textContent = d.sym;
    $('#sk-sector').textContent = d.sector || '';
    $('#sk-px').innerHTML = q ? `<b>${fmt.price(q.ltp)}</b> <span class="${fmt.cls(q.chg)}">${q.chg_abs != null ? (q.chg_abs >= 0 ? '+' : '−') + Math.abs(q.chg_abs).toFixed(2) : ''} (${fmt.pct(q.chg)})</span>` : '';
    $('#sk-sim').hidden = !d.simulated;
    $('#sk-asof').textContent = d.asof ? `as of ${W.hhmm(d.asof)} IST` : '';
  }

  function renderFacts(d) {
    const q = d.quote;
    const vol = q.volume != null ? W.compact(q.volume) : '–';
    const circuit = q.circuit ? `${W.px(q.circuit[0])} – ${W.px(q.circuit[1])}` : '–';
    $('#sk-facts').innerHTML = [
      fact('Open', fmt.price(q.open), `prev close ${fmt.price(q.prev_close)}`),
      fact('High', fmt.price(q.high), q.high && q.ltp ? `${signed(gapTo(q.ltp, q.high), 2)} from it` : ''),
      fact('Low', fmt.price(q.low), q.low && q.ltp ? `${signed(gapTo(q.ltp, q.low), 2)} from it` : ''),
      fact('VWAP', fmt.price(q.vwap), q.vwap && q.ltp ? `price ${q.ltp >= q.vwap ? 'above' : 'below'}` : ''),
      fact('Volume', vol, q.vol_ratio != null ? `${q.vol_ratio.toFixed(2)}× a 20-day average day` : ''),
      fact('Traded', q.turnover ? W.crore(q.turnover) : '–', 'today'),
      fact('Price band', circuit, q.circuit ? 'today\'s circuit limits' : ''),
      fact('Future', q.fut ? fmt.price(q.fut) : '–', q.basis != null ? `basis ${signed(q.basis, 2)}${q.expiry ? ' · ' + W.day(q.expiry) : ''}` : ''),
      fact('Futures OI', q.oi ? W.compact(q.oi) : '–', q.oi_chg != null ? `${signed(q.oi_chg, 1)}${q.buildup ? ' · ' + esc(q.buildup) : ''}` : ''),
    ].join('');
  }

  function renderCharts(d) {
    const dl = d.daily;
    W.lineChart($('#sk-daily'), {
      dates: dl.price.map((p) => p[0]),
      series: [
        { name: 'Close', cls: 'px', pts: dl.price, fmt: fmt.price },
        { name: '20-day EMA', cls: 'ema', pts: dl.ema20, fmt: fmt.price },
        { name: '50-day avg', cls: 'sma', dash: true, pts: dl.sma50, fmt: fmt.price },
      ],
      fmtL: W.axisPx,
      empty: 'No daily history yet',
    });
    $('#sk-d-sub').textContent = dl.price.length ? `last ${dl.price.length - (dl.today ? 1 : 0)} sessions${dl.today ? ' and today' : ''}` : '';
    const t = d.intraday;
    W.lineChart($('#sk-today'), {
      t0: t.t0,
      series: [
        { name: 'Price', cls: 'px', pts: t.price, fmt: fmt.price },
        { name: 'VWAP', cls: 'oi', dash: true, pts: t.vwap, fmt: fmt.price },
      ],
      marks: t.prev_close ? [{ v: t.prev_close, cls: 'prev', label: 'previous close' }] : [],
      fmtL: W.axisPx,
      empty: 'No 5-minute bars for this session yet',
    });
    $('#sk-t-sub').textContent = '5-minute closes';
    W.lineChart($('#sk-rs'), {
      dates: d.rs.map((p) => p[0]),
      series: [{ name: 'Vs NIFTY', cls: 'px', pts: d.rs, fmt: (v) => v.toFixed(1) }],
      marks: d.rs.length ? [{ v: 100, cls: 'zero' }] : [],
      fmtL: (v) => v.toFixed(0),
      h: 180,
      empty: 'Needs NIFTY\'s daily history',
    });
  }

  function renderSignals(d) {
    const t = d.tally;
    $('#sk-tally').innerHTML = `<span class="up">${t.bull} up</span> · <span class="dn">${t.bear} down</span> · <span class="faint">${t.neutral} neutral</span> of ${d.signals.length}`;
    $('#sk-signals').innerHTML = d.signals.map((s) => `<li class="${s.lean || 'flat'}">
      <span class="sig-ic" aria-hidden="true">${s.lean === 'bull' ? '▲' : s.lean === 'bear' ? '▼' : '●'}</span>
      <span class="sig-n">${esc(s.name)}</span><span class="sig-t">${esc(s.text)}</span>
      <span class="sr-only">${s.lean === 'bull' ? 'leans up' : s.lean === 'bear' ? 'leans down' : 'neutral'}</span></li>`).join('') ||
      '<li class="flat"><span class="sig-t faint">Not enough data yet.</span></li>';
  }

  function renderRange(d) {
    const r = d.range52, q = d.quote;
    $('#sk-score').innerHTML = d.score != null ? `strength score <b>${d.score}</b>${d.quad ? ' · ' + esc(d.quad) : ''}` : '';
    if (!r) { $('#sk-range').innerHTML = '<p class="note">No yearly history yet.</p>'; }
    else {
      const pos = Math.max(0, Math.min(100, (q.ltp - r.low) / (r.high - r.low) * 100));
      $('#sk-range').innerHTML = `<div class="r52">
        <div class="r52-bar"><i style="left:${pos.toFixed(1)}%"></i></div>
        <div class="r52-lab"><span><b>${fmt.price(r.low)}</b><small>low${r.low_t ? ' · ' + W.dm(r.low_t) : ''}</small></span>
          <span class="mid">${r.new ? `<b class="${r.new === 'high' ? 'up' : 'dn'}">new 52-week ${r.new} today</b>` : `${signed(r.from_high, 1)} from the high · ${signed(r.from_low, 1)} from the low`}</span>
          <span class="end"><b>${fmt.price(r.high)}</b><small>high${r.high_t ? ' · ' + W.dm(r.high_t) : ''}</small></span></div>
        ${r.sessions && r.sessions < 240 ? `<p class="note">Only ${r.sessions} sessions of history, so this is shorter than a year.</p>` : ''}</div>`;
    }
    const ret = d.returns;
    $('#sk-returns').innerHTML = `<thead><tr><th></th>${PERIODS.map(([, l]) => `<th class="r">${l}</th>`).join('')}</tr></thead><tbody>
      <tr><td><b>${esc(d.sym)}</b></td>${PERIODS.map(([k]) => `<td class="r ${fmt.cls(ret.stock[k])}">${signed(ret.stock[k], 1)}</td>`).join('')}</tr>
      <tr><td>NIFTY 50</td>${PERIODS.map(([k]) => `<td class="r ${fmt.cls(ret.nifty[k])}">${signed(ret.nifty[k], 1)}</td>`).join('')}</tr>
      <tr class="sum"><td>Ahead of NIFTY</td>${PERIODS.map(([k]) => `<td class="r heat" style="background:${W.heat(ret.ex[k], 12)}">${signed(ret.ex[k], 1)}</td>`).join('')}</tr></tbody>`;
  }

  function renderIndicators(d) {
    const ind = d.indicators, q = d.quote;
    $('#sk-rsi').innerHTML = TF.map(([k, l]) => {
      const v = ind.rsi[k];
      const cls = v == null ? '' : v >= 70 ? 'hot' : v <= 30 ? 'cold' : v >= 60 ? 'warm' : v <= 40 ? 'cool' : '';
      return `<div class="rsi-m"><span class="k">${l}</span><span class="rsi-track"><i class="z30"></i><i class="z70"></i>${v == null ? '' : `<b class="${cls}" style="left:${v.toFixed(1)}%"></b>`}</span><span class="v">${v == null ? '–' : v.toFixed(0)}</span></div>`;
    }).join('');
    const row = (k, v, extra) => `<div><span class="k">${k}</span><b>${v}</b>${extra ? `<small>${extra}</small>` : ''}</div>`;
    const vs = (avg) => avg && q.ltp ? `<span class="${fmt.cls(q.ltp - avg)}">${signed(gapTo(q.ltp, avg), 1)}</span>` : '';
    const m = ind.macd;
    $('#sk-ind').innerHTML = [
      row('20-day EMA', fmt.price(ind.ema20), vs(ind.ema20)),
      row('50-day EMA', fmt.price(ind.ema50), vs(ind.ema50)),
      row('50-day average', fmt.price(ind.sma50), vs(ind.sma50) + ' <span class="faint">to yesterday</span>'),
      row('200-day average', fmt.price(ind.sma200), vs(ind.sma200) + ' <span class="faint">to yesterday</span>'),
      row('MACD (12, 26, 9)', m ? fmt.num(m.macd, 2) : '–', m ? `signal ${fmt.num(m.signal, 2)} · <span class="${fmt.cls(m.hist)}">${m.hist > 0 ? 'above' : 'below'}</span>${m.cross ? ` · crossed ${m.cross} today` : ''}` : ''),
      row('50 / 200 cross', ind.ma_cross ? (ind.ma_cross.kind === 'golden' ? '50 above 200' : '50 below 200') : 'none lately',
        ind.ma_cross ? (ind.ma_cross.ago === 0 ? 'in the last session' : `${ind.ma_cross.ago + 1} sessions ago`) : 'in the last 20 sessions'),
      row('ATR (14 days)', ind.atr14 != null ? fmt.price(ind.atr14) : '–', ind.atr_pct != null ? `${ind.atr_pct.toFixed(2)}% of price` : ''),
      row('Realised volatility', ind.hv20 != null ? ind.hv20.toFixed(1) + '%' : '–', '20 days, a year'),
      row('Usual daily range', ind.adr != null ? ind.adr.toFixed(2) + '%' : '–', 'ZoneScope\'s ADR'),
    ].join('');
    const warn = $('#sk-mtf');
    warn.hidden = d.has_mtf;
    warn.textContent = d.mode === 'kite' ? '15-minute and hourly RSI count only today\'s bars with Kite data.'
      : 'Earlier sessions\' candles are still loading; short-timeframe RSI fills in shortly.';
  }

  function renderBreakout(d) {
    const b = d.breakout, qz = d.quiet, q = d.quote;
    const row = (k, v, extra) => `<div><span class="k">${k}</span><b>${v}</b>${extra ? `<small>${extra}</small>` : ''}</div>`;
    $('#sk-brk').innerHTML = [
      row('20-day range', b.hi20 ? `${fmt.price(b.lo20)} – ${fmt.price(b.hi20)}` : '–',
        b.state ? `<span class="${b.state === '20-day high' ? 'up' : 'dn'}">${b.state === '20-day high' ? 'above the high' : 'below the low'}</span>` : 'inside'),
      row('Opening range', b.or_high ? `${fmt.price(b.or_low)} – ${fmt.price(b.or_high)}` : '–', b.or ? `price ${b.or}` : 'first 15 minutes'),
      row('Quiet score', qz ? `${qz.score} / 100` : '–', qz ? `10-day box ${fmt.price(qz.box_lo)} – ${fmt.price(qz.box_hi)} (${qz.box_pct.toFixed(1)}%)${qz.nr7 ? ' · NR7' : ''}` : 'needs 80 sessions'),
    ].join('');
  }

  function render() {
    if (!data) return;
    renderHead(data);
    if (!data.ready) {
      $('#sk-facts').innerHTML = '<p class="note">No price for this stock yet. It fills in once the feed has a quote.</p>';
      return;
    }
    renderFacts(data);
    renderCharts(data);
    renderSignals(data);
    renderRange(data);
    renderIndicators(data);
    renderBreakout(data);
  }

  function clear(msg) {
    $('#sk-sym').textContent = sym || 'Stock';
    ['#sk-sector', '#sk-px', '#sk-asof', '#sk-d-sub', '#sk-t-sub', '#sk-tally', '#sk-score'].forEach((s) => { $(s).textContent = ''; });
    $('#sk-facts').innerHTML = `<p class="note">${esc(msg)}</p>`;
    ['#sk-daily', '#sk-today', '#sk-rs'].forEach((s) => { $(s).innerHTML = ''; });
    ['#sk-signals', '#sk-range', '#sk-returns', '#sk-rsi', '#sk-ind', '#sk-brk'].forEach((s) => { $(s).innerHTML = ''; });
  }

  async function load() {
    if (!sym) return;
    const want = sym;
    try {
      const d = await ZS.get(`/api/stock/${encodeURIComponent(want)}/sheet`);
      if (want !== sym) return;
      data = d;
      try { localStorage.setItem('zs-stock', want); } catch (e) { /* private mode */ }
      render();
    } catch (e) {
      if (want === sym) { data = null; clear(e.message); }
    }
  }
  const poller = ZS.poll('stock', load, () => (data && data.status && data.status.live ? 15000 : 90000));

  let raf = 0;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (ZS.view() !== 'stock' || !data || !data.ready) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => renderCharts(data));
    }).observe($('#sk-daily'));
  }

  ZS.views.define({
    id: 'stock',
    show(param) {
      let next = (param || '').toUpperCase();
      if (!next) {
        try { next = localStorage.getItem('zs-stock') || ''; } catch (e) { /* private mode */ }
        next = next || 'RELIANCE';
        history.replaceState(null, '', '#stock/' + encodeURIComponent(next));
      }
      if (next !== sym) { sym = next; data = null; clear('Loading…'); }
      poller.now();
    },
    hide() { poller.stop(); },
  });
})();
