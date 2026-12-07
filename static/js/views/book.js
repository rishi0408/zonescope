/* Order Book page (#book/SYM): the top 5 bid/ask levels, pending totals, and today's volume at each price. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="book"]');
  const HISTORY = 120;                  // bid-share readings kept while the page is open
  let sym = '';
  let data = null;
  let trail = [];                       // [epoch, bid share of the top 5] sampled by this page

  root.innerHTML = `
    <div class="toolbar">
      <input id="bk-search" class="srch" type="search" placeholder="Find a stock" autocomplete="off" spellcheck="false" aria-label="Find a stock">
      <span class="spacer"></span>
      <button type="button" class="link btn-link" id="bk-stock">Stock page →</button>
      <button type="button" class="link btn-link" id="bk-board">Board chart →</button>
    </div>
    <div class="pg-head sk-head">
      <h1 id="bk-sym">Order book</h1>
      <span class="sub" id="bk-sector"></span>
      <span class="sk-px" id="bk-px"></span>
      <span class="pill sim" id="bk-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="bk-asof"></span>
    </div>
    <div class="facts" id="bk-facts"></div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="bk-l-h">
        <div class="card-head"><h2 id="bk-l-h">Top 5 levels</h2><span class="sub" id="bk-l-sub"></span></div>
        <div class="tbl-scroll"><table class="ladder" id="bk-ladder"></table></div>
        <div class="imb" id="bk-imb"></div>
        <h3>Bid share while this page is open</h3>
        <div class="lc-box mini" id="bk-trail"></div>
        <p class="note">The free broker feed shows only the best 5 prices on each side. Orders further away, and hidden (iceberg) quantity, don't show here,
          and the book can change many times between refreshes.</p>
      </section>
      <section class="card pad" aria-labelledby="bk-p-h">
        <div class="card-head"><h2 id="bk-p-h">Volume at price, today</h2><span class="sub" id="bk-p-sub"></span></div>
        <div class="vap" id="bk-vap"></div>
        <div class="lg-row"><span><i class="sw lb"></i>bought (est.)</span><span><i class="sw sb"></i>sold (est.)</span><span><i class="sw spot"></i>price now</span></div>
        <p class="note">From today's 5-minute bars: each bar's volume is spread over the prices it covered. The bought/sold split is estimated from
          where each bar closed in its range, not from real trade-by-trade data. The value area holds about 70% of the volume.</p>
      </section>
    </div>`;

  const $ = (s) => root.querySelector(s);
  W.symbolBox($('#bk-search'), (s) => ZS.go('book', s));
  $('#bk-stock').addEventListener('click', () => { if (sym) ZS.go('stock', sym); });
  $('#bk-board').addEventListener('click', () => { if (sym) ZS.open(sym); });
  const fact = (k, v, small) => `<div class="fact"><span class="k">${k}</span><b>${v}</b>${small ? `<small>${small}</small>` : ''}</div>`;
  const qty = (v) => v == null ? '–' : W.compact(v);

  function renderHead(d) {
    $('#bk-sym').textContent = d.sym;
    $('#bk-sector').textContent = d.sector || '';
    $('#bk-px').innerHTML = d.ltp != null ? `<b>${fmt.price(d.ltp)}</b> <span class="${fmt.cls(d.chg)}">${fmt.pct(d.chg)}</span>` : '';
    $('#bk-sim').hidden = !d.simulated;
    $('#bk-asof').textContent = d.asof ? `as of ${W.hhmm(d.asof)} IST${d.status && !d.status.live ? ' · market closed, last book seen' : ''}` : '';
  }

  function renderFacts(d) {
    const b = d.book || {};
    $('#bk-facts').innerHTML = [
      fact('Best bid', d.bids.length ? fmt.price(d.bids[0][0]) : '–', d.bids.length ? `${qty(d.bids[0][1])} shares` : ''),
      fact('Best ask', d.asks.length ? fmt.price(d.asks[0][0]) : '–', d.asks.length ? `${qty(d.asks[0][1])} shares` : ''),
      fact('Spread', d.spread != null ? fmt.price(d.spread) : '–', d.spread_pct != null ? `${d.spread_pct.toFixed(3)}% of price` : ''),
      fact('Top 5 bids', qty(d.bid_qty), 'shares waiting to buy'),
      fact('Top 5 asks', qty(d.ask_qty), 'shares waiting to sell'),
      fact('Top 5 bid share', d.imbalance != null ? d.imbalance.toFixed(0) + '%' : '–', d.imbalance != null ? (d.imbalance >= 60 ? 'buyers heavier' : d.imbalance <= 40 ? 'sellers heavier' : 'balanced') : ''),
      fact('All pending', b.share != null ? b.share.toFixed(0) + '% buy' : '–', b.buy ? `${qty(b.buy)} buy · ${qty(b.sell)} sell` : 'whole book, all prices'),
      fact('VWAP', fmt.price(d.vwap), d.vwap && d.ltp ? `price ${d.ltp >= d.vwap ? 'above' : 'below'}` : ''),
      fact('Price band', d.circuit ? `${W.px(d.circuit[0])} – ${W.px(d.circuit[1])}` : '–',
        d.to_upper != null ? `${d.to_upper.toFixed(1)}% to the top · ${Math.abs(d.to_lower).toFixed(1)}% to the bottom` : ''),
    ].join('');
  }

  function renderLadder(d) {
    const rows = Math.max(d.bids.length, d.asks.length);
    if (!rows) {
      $('#bk-ladder').innerHTML = '<tbody><tr><td class="faint pad-y">The book is empty (outside market hours there are no live orders).</td></tr></tbody>';
      $('#bk-l-sub').textContent = '';
      $('#bk-imb').innerHTML = '';
      return;
    }
    const max = Math.max(1, ...d.bids.map((x) => x[1]), ...d.asks.map((x) => x[1]));
    let body = '';
    for (let i = 0; i < rows; i++) {
      const b = d.bids[i], a = d.asks[i];
      body += `<tr>
        <td class="o">${b ? b[2] : ''}</td>
        <td class="q bid">${b ? `<i style="width:${(b[1] / max * 100).toFixed(1)}%"></i><span>${b[1].toLocaleString('en-IN')}</span>` : ''}</td>
        <td class="p bid">${b ? fmt.price(b[0]) : ''}</td>
        <td class="p ask">${a ? fmt.price(a[0]) : ''}</td>
        <td class="q ask">${a ? `<i style="width:${(a[1] / max * 100).toFixed(1)}%"></i><span>${a[1].toLocaleString('en-IN')}</span>` : ''}</td>
        <td class="o">${a ? a[2] : ''}</td></tr>`;
    }
    $('#bk-ladder').innerHTML = `<thead><tr><th>Orders</th><th class="r">Bid qty</th><th class="r">Bid</th><th>Ask</th><th>Ask qty</th><th class="r">Orders</th></tr></thead><tbody>${body}</tbody>
      <tfoot><tr><td></td><td class="r"><b>${d.bid_qty.toLocaleString('en-IN')}</b></td><td></td><td></td><td><b>${d.ask_qty.toLocaleString('en-IN')}</b></td><td></td></tr></tfoot>`;
    $('#bk-l-sub').textContent = d.mid != null ? `mid ${fmt.price(d.mid)}` : '';
    const share = d.imbalance;
    $('#bk-imb').innerHTML = share == null ? '' : `<div class="imb-bar"><i class="b" style="width:${share}%"></i><i class="a" style="width:${100 - share}%"></i></div>
      <div class="imb-lab"><span class="up">bids ${share.toFixed(0)}%</span><span class="dn">asks ${(100 - share).toFixed(0)}%</span></div>`;
  }

  function renderTrail() {
    W.lineChart($('#bk-trail'), {
      mini: true, h: 70, dates: trail.map((p) => p[0]),
      series: [{ name: 'Bid share', cls: 'px', pts: trail }],
      marks: trail.length ? [{ v: 50, cls: 'zero' }] : [],
      empty: 'Fills in while you watch',
    });
  }

  function renderProfile(d) {
    const el = $('#bk-vap');
    const p = d.profile;
    if (!p || !p.rows.length) { el.innerHTML = '<div class="lc-empty">No 5-minute bars for this session yet</div>'; $('#bk-p-sub').textContent = ''; return; }
    const rows = p.rows.slice().reverse();                     // highest price first
    const w = Math.max(260, el.clientWidth || 480);
    const rh = Math.max(12, Math.min(18, Math.floor(420 / rows.length)));
    const h = rows.length * rh + 8;
    const padL = 72, padR = 10, iw = w - padL - padR;
    const max = Math.max(1, ...rows.map((r) => r[2]));
    const lo = p.rows[0][0], hi = p.rows[p.rows.length - 1][1];
    const y = (price) => 4 + (hi - price) / (hi - lo) * (rows.length * rh);
    let g = '';
    rows.forEach((r, i) => {
      const yy = 4 + i * rh;
      const inVa = r[1] > p.val && r[0] < p.vah;
      const bw = r[2] / max * iw, buy = r[2] ? Math.min(bw, Math.max(0, r[3] / r[2] * bw)) : 0;
      g += `<rect class="va${inVa ? ' in' : ''}" x="${padL}" y="${yy}" width="${iw}" height="${rh - 1}"/>` +
        `<rect class="vb" x="${padL}" y="${yy + 1}" width="${buy.toFixed(1)}" height="${rh - 3}"/>` +
        `<rect class="vs" x="${(padL + buy).toFixed(1)}" y="${yy + 1}" width="${Math.max(0, bw - buy).toFixed(1)}" height="${rh - 3}"/>`;
      if (i % Math.ceil(rows.length / 12) === 0) g += `<text class="ax" x="${padL - 6}" y="${yy + rh / 2}" dy="3.5" text-anchor="end">${fmt.price((r[0] + r[1]) / 2)}</text>`;
    });
    // labels: "now" on the left, the others on the right, nudged apart when they'd overlap
    const line = (v, cls, label, left, dy) => {
      if (v == null || v < lo || v > hi) return '';
      const yy = y(v).toFixed(1);
      return `<line class="${cls}" x1="${padL}" x2="${w - padR}" y1="${yy}" y2="${yy}"/><text class="ax ${cls}-l" x="${left ? padL + 4 : w - padR}" y="${yy}" dy="${dy}" text-anchor="${left ? 'start' : 'end'}">${label}</text>`;
    };
    const close = d.vwap != null && Math.abs(y(p.poc) - y(d.vwap)) < 12;
    g += line(p.poc, 'poc', 'most traded ' + fmt.price(p.poc), false, close && y(p.poc) > y(d.vwap) ? 11 : -3) +
      line(d.vwap, 'vw', 'VWAP', false, close && y(d.vwap) >= y(p.poc) ? 11 : -3) + line(d.ltp, 'now', 'now ' + fmt.price(d.ltp), true, -3);
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Volume traded at each price today">${g}</svg>`;
    $('#bk-p-sub').textContent = `value area ${fmt.price(p.val)} – ${fmt.price(p.vah)} · ${p.buy_share != null ? p.buy_share.toFixed(0) + '% bought (est.)' : ''}`;
  }

  function render() {
    if (!data) return;
    renderHead(data);
    renderFacts(data);
    renderLadder(data);
    renderTrail();
    renderProfile(data);
  }

  async function load() {
    if (!sym) return;
    const want = sym;
    try {
      const d = await ZS.get(`/api/stock/${encodeURIComponent(want)}/depth`);
      if (want !== sym) return;
      data = d;
      if (d.imbalance != null && (!trail.length || trail[trail.length - 1][0] !== d.asof)) {
        trail.push([d.asof, d.imbalance]);
        if (trail.length > HISTORY) trail = trail.slice(-HISTORY);
      }
      render();
    } catch (e) {
      if (want !== sym) return;
      data = null;
      $('#bk-facts').innerHTML = `<p class="note">${esc(e.message)}</p>`;
    }
  }
  const poller = ZS.poll('book', load, () => (data && data.status && data.status.live ? 3000 : 60000));

  let raf = 0;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (ZS.view() !== 'book' || !data) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { renderProfile(data); renderTrail(); });
    }).observe($('#bk-vap'));
  }

  ZS.views.define({
    id: 'book',
    show(param) {
      let next = (param || '').toUpperCase();
      if (!next) {
        try { next = localStorage.getItem('zs-stock') || ''; } catch (e) { /* private mode */ }
        next = next || 'RELIANCE';
        history.replaceState(null, '', '#book/' + encodeURIComponent(next));
      }
      if (next !== sym) {
        sym = next; data = null; trail = [];
        $('#bk-sym').textContent = sym;
        $('#bk-facts').innerHTML = '<p class="note">Loading…</p>';
        ['#bk-ladder', '#bk-imb', '#bk-vap', '#bk-trail'].forEach((s) => { $(s).innerHTML = ''; });
      }
      poller.now();
    },
    hide() { poller.stop(); },
  });
})();
