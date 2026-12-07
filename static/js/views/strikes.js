/* Strike OI page: the ATM straddle and implied volatility through the day, and how OI built up at each strike. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="strikes"]');
  const NAMES = { NIFTY: 'NIFTY 50', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'FIN NIFTY', MIDCPNIFTY: 'MIDCAP SELECT', NIFTYNXT50: 'NIFTY NEXT 50' };
  let sym = 'NIFTY';
  let expiry = '';
  let data = null;
  let lists = null;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Strike OI &amp; straddle</h1>
      <span class="pill sim" id="so-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="so-asof"></span>
    </div>
    <div class="toolbar">
      <label class="fld"><span>Underlying</span><select id="so-sym" aria-label="Underlying"></select></label>
      <label class="fld"><span>Expiry</span><select id="so-exp" aria-label="Expiry"></select></label>
      <span class="spacer"></span>
      <a class="link" id="so-chain" href="#chain">Full option chain →</a>
    </div>
    <p class="note warn" id="so-msg" hidden></p>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="so-str-h">
        <div class="card-head"><h2 id="so-str-h">ATM straddle and IV</h2><span class="sub">call + put at the strike nearest the price, bar by bar</span></div>
        <div class="lc-box" id="so-straddle"></div>
        <div class="lg-row"><span><i class="sw prem"></i>Straddle premium (left)</span><span><i class="sw iv dash"></i>Implied volatility % (right)</span></div>
      </section>
      <section class="card pad" aria-labelledby="so-und-h">
        <div class="card-head"><h2 id="so-und-h">Underlying</h2><span class="sub" id="so-und-sub"></span></div>
        <div class="lc-box" id="so-under"></div>
      </section>
    </div>
    <section class="card pad" aria-labelledby="so-tot-h">
      <div class="card-head"><h2 id="so-tot-h">Calls vs puts</h2><span class="sub" id="so-tot-sub"></span></div>
      <div class="lc-box" id="so-totals"></div>
      <div class="lg-row"><span><i class="sw ce"></i>Call OI</span><span><i class="sw pe"></i>Put OI</span></div>
    </section>
    <section class="card pad" aria-labelledby="so-grid-h">
      <div class="card-head"><h2 id="so-grid-h">Each strike</h2><span class="sub">% change in call and put open interest since the first bar; the dotted line is no change</span></div>
      <div class="so-grid" id="so-grid"></div>
    </section>`;

  const $ = (s) => root.querySelector(s);

  $('#so-sym').addEventListener('change', (e) => ZS.go('strikes', e.target.value));
  $('#so-exp').addEventListener('change', (e) => { expiry = e.target.value; data = null; clear('Loading…'); poller.now(); });

  async function loadLists() {
    if (lists) return;
    try {
      const u = await ZS.get('/api/options/underlyings');
      if (!u.available) return;
      lists = u;
      const opt = (s) => `<option value="${esc(s)}">${esc(NAMES[s] || s)}</option>`;
      $('#so-sym').innerHTML = `<optgroup label="Indices">${u.indices.map(opt).join('')}</optgroup>` +
        `<optgroup label="Stocks">${u.stocks.map(opt).join('')}</optgroup>`;
      $('#so-sym').value = sym;
    } catch (e) { /* the main call reports the problem */ }
  }

  const strikeLabel = (k) => (k % 1 ? String(k) : k.toFixed(0));

  function clear(msg) {
    ['#so-straddle', '#so-under', '#so-totals'].forEach((id) => { const el = $(id); el.innerHTML = `<div class="lc-empty">${esc(msg)}</div>`; el._lc = null; });
    $('#so-grid').innerHTML = '';
    $('#so-tot-sub').textContent = '';
    $('#so-und-sub').textContent = '';
  }

  function renderCharts() {
    const d = data;
    const atmAt = new Map((d.straddle || []).map((r) => [r[0], r[1]]));
    W.lineChart($('#so-straddle'), {
      t0: d.t0,
      series: [
        { name: 'Straddle', cls: 'prem', pts: d.straddle.map((r) => [r[0], r[2]]), fmt: fmt.price },
        { name: 'IV', cls: 'iv', dash: true, axis: 'r', pts: d.straddle.map((r) => [r[0], r[3]]), fmt: (v) => v.toFixed(1) + '%' },
      ],
      fmtL: (v) => String(+v.toFixed(1)), fmtR: (v) => v.toFixed(1) + '%',
      readout: (t) => (atmAt.has(t) ? `<span class="faint">strike ${strikeLabel(atmAt.get(t))}</span>` : ''),
      empty: 'No straddle yet',
    });
    W.lineChart($('#so-under'), {
      t0: d.t0,
      series: [{ name: d.symbol, cls: 'px', pts: d.underlying, fmt: fmt.price }],
      fmtL: (v) => Math.round(v).toLocaleString('en-IN'),
      empty: 'No price bars yet',
    });
    const u = d.underlying || [];
    if (u.length > 1) {
      const a = u[0][1], b = u[u.length - 1][1];
      $('#so-und-sub').innerHTML = `${fmt.price(b)} <span class="${fmt.cls(b - a)}">${fmt.pct((b / a - 1) * 100)}</span> since the first bar` +
        (d.underlying_from === 'parity' ? ' · <span class="faint" title="Upstox hasn\'t published the index candles yet, so this is strike + call − put from the options">read off the option prices</span>' : '');
    }
    const tot = d.totals || [];
    W.lineChart($('#so-totals'), {
      t0: d.t0,
      series: [
        { name: 'Calls', cls: 'ce', pts: tot.map((r) => [r[0], r[1]]) },
        { name: 'Puts', cls: 'pe', pts: tot.map((r) => [r[0], r[2]]) },
      ],
      readout: (t) => {
        const r = tot.find((x) => x[0] === t);
        return r && r[1] ? `<span>PCR <b>${(r[2] / r[1]).toFixed(2)}</b></span>` : '';
      },
      empty: 'No OI yet',
    });
    if (tot.length) {
      const last = tot[tot.length - 1];
      $('#so-tot-sub').textContent = `${d.strikes.length} strikes around ${strikeLabel(d.strikes[Math.floor(d.strikes.length / 2)].strike)} · PCR now ${last[1] ? (last[2] / last[1]).toFixed(2) : '–'}`;
    }
  }

  function chgText(pts) {
    const v = pts.filter((p) => p[1] != null);
    if (v.length < 2 || !v[0][1]) return '–';
    const pct = (v[v.length - 1][1] / v[0][1] - 1) * 100;
    return `<span class="${fmt.cls(pct)}">${fmt.pct(pct)}</span>`;
  }
  function renderGrid() {
    const d = data;
    const spot = d.spot;
    let atm = null;
    if (spot != null) atm = d.strikes.reduce((best, s) => (best == null || Math.abs(s.strike - spot) < Math.abs(best - spot) ? s.strike : best), null);
    $('#so-grid').innerHTML = d.strikes.map((s, i) => `
      <div class="so-cell${s.strike === atm ? ' atm' : ''}">
        <div class="so-head"><b>${strikeLabel(s.strike)}</b>${s.strike === atm ? '<span class="tag">ATM</span>' : ''}
          <span class="spacer"></span><span class="so-chg"><i class="sw ce"></i>${chgText(s.ce.map((p) => [p[0], p[3]]))}</span>
          <span class="so-chg"><i class="sw pe"></i>${chgText(s.pe.map((p) => [p[0], p[3]]))}</span></div>
        <div class="lc-box mini" data-i="${i}"></div>
      </div>`).join('');
    root.querySelectorAll('#so-grid .lc-box').forEach((el) => {
      const s = d.strikes[+el.dataset.i];
      // % change since the first bar, calls and puts on one scale, so the lines show who is adding.
      const rel = (pts) => {
        const first = pts.find((p) => p[3]);
        return first ? pts.map((p) => [p[0], p[3] ? (p[3] / first[3] - 1) * 100 : null]) : [];
      };
      W.lineChart(el, {
        t0: d.t0, mini: true, h: 70,
        series: [
          { name: 'Call OI', cls: 'ce', pts: rel(s.ce) },
          { name: 'Put OI', cls: 'pe', pts: rel(s.pe) },
        ],
        marks: [{ v: 0, cls: 'zero' }],
        empty: 'No candles',
      });
    });
  }

  function renderHeader() {
    $('#so-sim').hidden = !(data && data.simulated);
    $('#so-chain').href = '#chain/' + encodeURIComponent(sym);
    const exps = (data && data.expiries) || [];
    $('#so-exp').innerHTML = exps.map((e) => `<option value="${e}">${W.day(e)}</option>`).join('');
    if (data && data.expiry) $('#so-exp').value = data.expiry;
    if (lists && $('#so-sym').value !== sym) $('#so-sym').value = sym;
    const bits = [];
    const lastBar = data && (data.totals || []).slice(-1)[0];
    if (data && data.t0) bits.push(W.dayOfEpoch(data.t0));
    if (lastBar) bits.push(`last bar ${W.hhmm(lastBar[0])} IST`);
    if (data && data.interval > 5) bits.push(`${data.interval}-minute candles: Upstox publishes 5-minute ones for a closed session later`);
    if (data && data.refreshing) bits.push('refreshing…');
    $('#so-asof').textContent = bits.join(' · ');
    const msg = $('#so-msg');
    const why = data && data.state === 'ready' && data.reason;
    msg.hidden = !why;
    if (why) msg.textContent = 'Some data is missing: ' + data.reason;
  }

  async function load() {
    await loadLists();
    try {
      const d = await ZS.get(`/api/options/strike-oi?symbol=${encodeURIComponent(sym)}${expiry ? '&expiry=' + expiry : ''}`);
      data = d;
      renderHeader();
      if (d.state === 'loading') { if (!root.querySelector('#so-straddle svg')) clear('Fetching 5-minute candles for the strikes around the price…'); return; }
      if (d.state !== 'ready') { clear(d.reason || 'Not available right now.'); return; }
      renderCharts();
      renderGrid();
    } catch (e) {
      if (/expiry/i.test(e.message) && expiry) { expiry = ''; return load(); }
      clear(e.message);
    }
  }
  const poller = ZS.poll('strikes', load, () => {
    if (data && data.state === 'loading') return 3000;
    return data && data.live ? 30000 : 300000;
  });

  let raf = 0;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (ZS.view() !== 'strikes' || !data || data.state !== 'ready') return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { renderCharts(); renderGrid(); });
    }).observe($('#so-totals'));
  }

  ZS.views.define({
    id: 'strikes',
    show(param) {
      const next = (param || 'NIFTY').toUpperCase();
      if (next !== sym || !data) { sym = next; expiry = ''; data = null; clear('Loading…'); }
      poller.now();
    },
    hide() { poller.stop(); },
  });
})();
