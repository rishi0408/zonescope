/* Option Chain page: one underlying and expiry, every strike's OI, change in OI, IV, prices and greeks. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="chain"]');
  const NAMES = { NIFTY: 'NIFTY 50', BANKNIFTY: 'NIFTY BANK', FINNIFTY: 'FIN NIFTY', MIDCPNIFTY: 'MIDCAP SELECT', NIFTYNXT50: 'NIFTY NEXT 50' };
  const ui = { window: 10, mode: 'prices', bars: 'oi' };
  try { Object.assign(ui, JSON.parse(localStorage.getItem('zs-chain') || '{}')); } catch (e) { /* ignore */ }
  const save = () => { try { localStorage.setItem('zs-chain', JSON.stringify(ui)); } catch (e) { /* private mode */ } };
  let sym = 'NIFTY';
  let expiry = '';
  let data = null;
  let lists = null;
  let err = null;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Option chain</h1>
      <span class="pill sim" id="oc-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="pill stale" id="oc-stale" hidden></span>
      <span class="sub" id="oc-asof"></span>
    </div>
    <div class="toolbar">
      <label class="fld"><span>Underlying</span><select id="oc-sym" aria-label="Underlying"></select></label>
      <label class="fld"><span>Expiry</span><select id="oc-exp" aria-label="Expiry"></select></label>
      <div class="seg" role="group" aria-label="Strikes shown" id="oc-win">
        <button type="button" data-v="5">±5</button><button type="button" data-v="10">±10</button><button type="button" data-v="20">±20</button><button type="button" data-v="0">All</button>
      </div>
      <div class="seg" role="group" aria-label="Columns" id="oc-mode">
        <button type="button" data-v="prices">Prices &amp; OI</button><button type="button" data-v="greeks">Greeks</button>
      </div>
      <span class="spacer"></span>
      <a class="link" id="oc-strikes" href="#strikes">Strike OI through the day →</a>
    </div>
    <div class="facts" id="oc-facts"></div>
    <section class="card pad" aria-labelledby="oc-bars-h">
      <div class="card-head">
        <h2 id="oc-bars-h">Open interest by strike</h2>
        <span class="sub" id="oc-bars-sub"></span>
        <span class="spacer"></span>
        <div class="seg" role="group" aria-label="Bars" id="oc-bars-mode">
          <button type="button" data-v="oi">Open interest</button><button type="button" data-v="chg">Change today</button>
        </div>
      </div>
      <div class="oi-bars" id="oc-bars"></div>
      <div class="lg-row"><span><i class="sw ce"></i>Calls</span><span><i class="sw pe"></i>Puts</span><span><i class="sw spot"></i>Spot</span></div>
    </section>
    <section class="card chain-card" aria-labelledby="oc-tbl-h">
      <div class="card-head pad-x"><h2 id="oc-tbl-h">Chain</h2><span class="sub" id="oc-tbl-sub"></span></div>
      <div class="chain-scroll"><table class="chain" id="oc-table"></table></div>
      <p class="note pad-x">Shaded cells are in the money. IV and greeks are worked out by ZoneScope with Black-76 from the option's own price when Upstox doesn't send them.</p>
    </section>
    <div class="tm-tip" id="oc-tip" hidden></div>`;

  const $ = (s) => root.querySelector(s);
  const tip = $('#oc-tip');

  // ---------------------------------------------------------------- controls
  function markSeg(id, v) {
    root.querySelectorAll(`#${id} button`).forEach((b) => b.classList.toggle('on', b.dataset.v === String(v)));
  }
  function setControls() {
    markSeg('oc-win', ui.window);
    markSeg('oc-mode', ui.mode);
    markSeg('oc-bars-mode', ui.bars);
  }
  $('#oc-win').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; ui.window = +b.dataset.v; save(); setControls(); render(); });
  $('#oc-mode').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; ui.mode = b.dataset.v; save(); setControls(); renderTable(); });
  $('#oc-bars-mode').addEventListener('click', (e) => { const b = e.target.closest('button'); if (!b) return; ui.bars = b.dataset.v; save(); setControls(); renderBars(); });
  $('#oc-sym').addEventListener('change', (e) => { ZS.go('chain', e.target.value); });
  $('#oc-exp').addEventListener('change', (e) => { expiry = e.target.value; data = null; poller.now(); });

  async function loadLists() {
    if (lists) return;
    try {
      const u = await ZS.get('/api/options/underlyings');
      if (!u.available) return;
      lists = u;
      const opt = (s) => `<option value="${esc(s)}">${esc(NAMES[s] || s)}</option>`;
      $('#oc-sym').innerHTML = `<optgroup label="Indices">${u.indices.map(opt).join('')}</optgroup>` +
        `<optgroup label="Stocks">${u.stocks.map(opt).join('')}</optgroup>`;
      $('#oc-sym').value = sym;
    } catch (e) { /* the chain call reports the problem */ }
  }

  // ---------------------------------------------------------------- summary facts
  function fact(k, v, sub, cls) {
    return `<div class="fact"><span class="k">${k}</span><b class="${cls || ''}">${v}</b>${sub ? `<small>${sub}</small>` : ''}</div>`;
  }
  function renderFacts() {
    const s = data && data.summary;
    if (!s) { $('#oc-facts').innerHTML = ''; return; }
    const pcrCls = s.pcr == null ? '' : s.pcr >= 1.2 ? 'up' : s.pcr <= 0.8 ? 'dn' : '';
    const rx = s.range_expiry;
    $('#oc-facts').innerHTML = [
      fact('Spot', fmt.price(s.spot)),
      fact('ATM IV', s.atm_iv == null ? '–' : s.atm_iv.toFixed(1) + '%', s.atm ? `strike ${fmt.price(s.atm).replace(/\.00$/, '')}` : ''),
      fact('PCR (OI)', s.pcr == null ? '–' : s.pcr.toFixed(2), 'puts ÷ calls', pcrCls),
      fact('Max pain', s.max_pain == null ? '–' : fmt.price(s.max_pain).replace(/\.00$/, ''), 'where option buyers lose most'),
      fact('Call wall', s.call_wall == null ? '–' : fmt.price(s.call_wall).replace(/\.00$/, ''), 'most call OI', 'dn'),
      fact('Put wall', s.put_wall == null ? '–' : fmt.price(s.put_wall).replace(/\.00$/, ''), 'most put OI', 'up'),
      fact('ATM straddle', s.straddle == null ? '–' : fmt.price(s.straddle), 'call + put'),
      fact('Expected move', rx ? `±${fmt.price((rx[1] - rx[0]) / 2)}` : '–',
        rx ? `${fmt.price(rx[0])} – ${fmt.price(rx[1])} by expiry` : ''),
      fact('Days left', s.t_days == null ? '–' : s.t_days < 1 ? 'Expiry day' : s.t_days.toFixed(1), data.monthly ? 'monthly expiry' : 'weekly expiry'),
    ].join('');
  }

  // ---------------------------------------------------------------- rows in view
  function visibleRows() {
    const rows = (data && data.strikes) || [];
    const s = data && data.summary;
    if (!rows.length || !ui.window || !s || s.spot == null) return rows;
    let i = rows.findIndex((r) => r.strike >= s.spot);
    if (i < 0) i = rows.length;
    return rows.slice(Math.max(0, i - ui.window), i + ui.window);
  }

  // ---------------------------------------------------------------- OI bars
  function renderBars() {
    const el = $('#oc-bars');
    const rows = visibleRows();
    if (!rows.length) { el.innerHTML = '<p class="muted pad-y">No strikes yet.</p>'; return; }
    const val = (side) => ui.bars === 'oi' ? (side ? side.oi : null) :
      (side && side.oi != null && side.prev_oi != null ? side.oi - side.prev_oi : null);
    let hi = 0, lo = 0;
    rows.forEach((r) => [val(r.ce), val(r.pe)].forEach((v) => { if (v != null) { hi = Math.max(hi, v); lo = Math.min(lo, v); } }));
    const span = Math.max(hi - lo, 1);
    const w = Math.max(320, el.clientWidth || 800), h = 220, padB = 34, padT = 8, padL = 50;
    const ih = h - padT - padB, iw = w - padL - 6;
    const band = iw / rows.length;
    const bw = Math.max(1.5, Math.min(14, band * 0.36));
    const y = (v) => padT + (hi - v) / span * ih;
    const zero = y(0);
    let g = '';
    W.ticks(lo, hi, 4).forEach((v) => {
      const yy = y(v).toFixed(1);
      g += `<line class="gl" x1="${padL}" x2="${w - 6}" y1="${yy}" y2="${yy}"/><text class="ax" x="${padL - 6}" y="${yy}" dy="3.5" text-anchor="end">${W.compact(v)}</text>`;
    });
    const s = data.summary || {};
    const every = Math.ceil(rows.length / Math.max(4, Math.floor(iw / 58)));
    rows.forEach((r, i) => {
      const cx = padL + band * (i + 0.5);
      [['ce', -1], ['pe', 1]].forEach(([k, d]) => {
        const v = val(r[k]);
        if (v == null) return;
        const top = Math.min(y(v), zero), hh = Math.max(1, Math.abs(y(v) - zero));
        g += `<rect class="b ${k}${v < 0 ? ' neg' : ''}" x="${(cx + d * (bw / 2 + 0.5) - bw / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}" data-i="${i}"/>`;
      });
      if (i % every === 0) {
        g += `<text class="ax" x="${cx.toFixed(1)}" y="${h - padB + 14}" text-anchor="middle">${r.strike % 1 ? r.strike : r.strike.toFixed(0)}</text>`;
      }
      g += `<rect class="hit" x="${(cx - band / 2).toFixed(1)}" y="${padT}" width="${band.toFixed(1)}" height="${ih}" data-i="${i}"/>`;
    });
    if (lo < 0) g += `<line class="zero" x1="${padL}" x2="${w - 6}" y1="${zero.toFixed(1)}" y2="${zero.toFixed(1)}"/>`;
    if (s.spot != null) {
      const first = rows[0].strike, last = rows[rows.length - 1].strike;
      if (s.spot >= first && s.spot <= last) {
        let j = rows.findIndex((r) => r.strike >= s.spot);
        const a = rows[Math.max(0, j - 1)], b = rows[j];
        const frac = b.strike === a.strike ? 0 : (s.spot - a.strike) / (b.strike - a.strike);
        const sx = padL + band * (Math.max(0, j - 1) + 0.5 + (j > 0 ? frac : 0));
        g += `<line class="spot" x1="${sx.toFixed(1)}" x2="${sx.toFixed(1)}" y1="${padT}" y2="${padT + ih}"/>` +
          `<text class="ax spot-l" x="${sx.toFixed(1)}" y="${h - 4}" text-anchor="middle">spot ${fmt.price(s.spot)}</text>`;
      }
    }
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Call and put open interest by strike">${g}</svg>`;
    el._rows = rows;
    $('#oc-bars-sub').textContent = ui.bars === 'oi' ? 'contracts open now' : 'contracts added (+) or closed (−) since yesterday';
  }
  $('#oc-bars').addEventListener('mousemove', (e) => {
    const t = e.target.closest('[data-i]');
    const rows = $('#oc-bars')._rows;
    if (!t || !rows) { tip.hidden = true; return; }
    const r = rows[+t.dataset.i];
    const side = (x, name) => x ? `${name} OI <b>${W.compact(x.oi)}</b> <span class="${fmt.cls(x.oi - x.prev_oi)}">(${x.prev_oi != null ? (x.oi - x.prev_oi >= 0 ? '+' : '') + W.compact(x.oi - x.prev_oi) : '–'})</span>` : `${name} –`;
    tip.innerHTML = `<b>${fmt.price(r.strike)}</b><br>${side(r.ce, 'Call')}<br>${side(r.pe, 'Put')}`;
    tip.hidden = false;
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + tip.offsetWidth > window.innerWidth - 8) x = e.clientX - tip.offsetWidth - 14;
    if (y + tip.offsetHeight > window.innerHeight - 8) y = e.clientY - tip.offsetHeight - 14;
    tip.style.left = x + 'px'; tip.style.top = y + 'px';
  });
  $('#oc-bars').addEventListener('mouseleave', () => { tip.hidden = true; });

  // ---------------------------------------------------------------- table
  const COLS = {
    prices: [['oi', 'OI'], ['chg', 'Chg OI'], ['volume', 'Volume'], ['iv', 'IV'], ['ltp', 'LTP']],
    greeks: [['delta', 'Delta'], ['gamma', 'Gamma'], ['theta', 'Theta'], ['vega', 'Vega'], ['iv', 'IV'], ['ltp', 'LTP']],
  };
  function cell(x, key, maxOi) {
    if (!x) return '<td class="faint">–</td>';
    switch (key) {
      case 'oi': {
        const pct = maxOi ? Math.round(100 * (x.oi || 0) / maxOi) : 0;
        return `<td class="oi-cell"><i style="width:${pct}%"></i><span>${W.compact(x.oi)}</span></td>`;
      }
      case 'chg': {
        if (x.oi == null || x.prev_oi == null) return '<td class="faint">–</td>';
        const d = x.oi - x.prev_oi;
        return `<td class="${fmt.cls(d)}">${d > 0 ? '+' : ''}${W.compact(d)}</td>`;
      }
      case 'volume': return `<td>${W.compact(x.volume)}</td>`;
      case 'iv': return `<td>${x.iv == null ? '–' : x.iv.toFixed(1)}</td>`;
      case 'ltp': return `<td class="px">${x.ltp == null ? '–' : fmt.price(x.ltp)}</td>`;
      case 'delta': return `<td>${x.delta == null ? '–' : x.delta.toFixed(2)}</td>`;
      case 'gamma': return `<td>${x.gamma == null ? '–' : x.gamma.toFixed(4)}</td>`;
      case 'theta': return `<td>${x.theta == null ? '–' : x.theta.toFixed(1)}</td>`;
      case 'vega': return `<td>${x.vega == null ? '–' : x.vega.toFixed(2)}</td>`;
      default: return '<td></td>';
    }
  }
  function renderTable() {
    const rows = visibleRows();
    const s = (data && data.summary) || {};
    const cols = COLS[ui.mode] || COLS.prices;
    if (!rows.length) { $('#oc-table').innerHTML = ''; return; }
    const maxOi = Math.max(1, ...rows.map((r) => Math.max((r.ce && r.ce.oi) || 0, (r.pe && r.pe.oi) || 0)));
    const head = `<thead><tr class="sides"><th colspan="${cols.length}" class="ce-h">Calls</th><th class="k-h"></th><th colspan="${cols.length}" class="pe-h">Puts</th></tr>
      <tr>${cols.map(([, l]) => `<th>${l}</th>`).join('')}<th class="k-h">Strike</th>${cols.slice().reverse().map(([, l]) => `<th>${l}</th>`).join('')}</tr></thead>`;
    let spotDone = s.spot == null;
    const body = rows.map((r) => {
      let pre = '';
      if (!spotDone && r.strike >= s.spot) {
        spotDone = true;
        pre = `<tr class="spot-row"><td colspan="${cols.length * 2 + 1}"><span>Spot ${fmt.price(s.spot)}</span></td></tr>`;
      }
      const itmC = s.spot != null && r.strike < s.spot, itmP = s.spot != null && r.strike > s.spot;
      const atm = s.atm != null && r.strike === s.atm;
      const walls = (r.strike === s.call_wall ? ' <em class="wall dn" title="Call wall: most call OI">C</em>' : '') +
        (r.strike === s.put_wall ? ' <em class="wall up" title="Put wall: most put OI">P</em>' : '') +
        (r.strike === s.max_pain ? ' <em class="wall mp" title="Max pain">MP</em>' : '');
      return pre + `<tr class="${atm ? 'atm' : ''}">` +
        cols.map(([k]) => cell(r.ce, k, maxOi).replace('<td', `<td data-side="ce"${itmC ? ' data-itm' : ''}`)).join('') +
        `<td class="k">${r.strike % 1 ? r.strike : r.strike.toFixed(0)}${walls}</td>` +
        cols.slice().reverse().map(([k]) => cell(r.pe, k, maxOi).replace('<td', `<td data-side="pe"${itmP ? ' data-itm' : ''}`)).join('') +
        '</tr>';
    }).join('') + (!spotDone ? `<tr class="spot-row"><td colspan="${cols.length * 2 + 1}"><span>Spot ${fmt.price(s.spot)}</span></td></tr>` : '');
    $('#oc-table').innerHTML = head + `<tbody>${body}</tbody>`;
    const all = (data && data.strikes) || [];
    $('#oc-tbl-sub').textContent = `${rows.length} of ${all.length} strikes · lot ${data.lot || '–'}`;
  }

  // ---------------------------------------------------------------- page
  function render() {
    renderFacts();
    renderBars();
    renderTable();
  }
  function renderHeader() {
    $('#oc-sim').hidden = !(data && data.simulated);
    const st = $('#oc-stale');
    if (data && data.stale) { st.hidden = false; st.textContent = 'Stale'; st.title = data.reason || 'Showing the last good chain'; } else st.hidden = true;
    const when = data && data.asof ? `as of ${W.hhmm(data.asof)} IST` : '';
    $('#oc-asof').textContent = err ? err : [when, data && data.stale && data.reason ? data.reason : ''].filter(Boolean).join(' · ');
    $('#oc-asof').classList.toggle('warn-t', !!err);
    $('#oc-strikes').href = '#strikes/' + encodeURIComponent(sym);
    const exps = (data && data.expiries) || [];
    $('#oc-exp').innerHTML = exps.map((e) => `<option value="${e}">${W.day(e)}</option>`).join('');
    if (data && data.expiry) $('#oc-exp').value = data.expiry;
    if ($('#oc-sym').value !== sym && lists) $('#oc-sym').value = sym;
  }
  function showEmpty(msg) {
    $('#oc-facts').innerHTML = '';
    $('#oc-bars').innerHTML = `<p class="muted pad-y">${esc(msg)}</p>`;
    $('#oc-table').innerHTML = '';
    $('#oc-tbl-sub').textContent = '';
  }

  async function load() {
    await loadLists();
    const q = `/api/options/chain?symbol=${encodeURIComponent(sym)}${expiry ? '&expiry=' + expiry : ''}`;
    try {
      const d = await ZS.get(q);
      err = null;
      if (d.available === false && !d.strikes) {
        data = { expiries: d.expiries || [], simulated: d.simulated };
        renderHeader();
        showEmpty(d.reason || 'No option chain right now.');
        return;
      }
      data = d;
      if (!expiry) expiry = '';
      renderHeader();
      if (!d.strikes || !d.strikes.length) { showEmpty(d.reason || 'No strikes yet.'); return; }
      render();
    } catch (e) {
      err = e.message;
      if (/expiry/i.test(err) && expiry) { expiry = ''; return load(); }
      renderHeader();
      if (!data || !data.strikes) showEmpty(err);
    }
  }
  const poller = ZS.poll('chain', load, () => (data && data.live ? 20000 : 120000));

  if (window.ResizeObserver) new ResizeObserver(() => { if (ZS.view() === 'chain' && data && data.strikes) renderBars(); }).observe($('#oc-bars'));

  ZS.views.define({
    id: 'chain',
    show(param) {
      const next = (param || 'NIFTY').toUpperCase();
      if (next !== sym) { sym = next; expiry = ''; data = null; showEmpty('Loading…'); }
      setControls();
      poller.now();
    },
    hide() { poller.stop(); tip.hidden = true; },
  });
})();
