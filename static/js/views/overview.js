/* Overview page: index tiles, Risk Dial, breadth, implied ranges, Money Map, leaders and what's coming up. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="overview"]');
  const TILES = [['NIFTY', 'NIFTY 50'], ['BANKNIFTY', 'NIFTY BANK'], ['FINNIFTY', 'FIN NIFTY'], ['MIDCPNIFTY', 'MIDCAP SELECT'], ['VIX', 'INDIA VIX']];
  const BUILDUPS = [['Long build-up', 'bull', 'price up, OI up'], ['Short covering', 'bull soft', 'price up, OI down'],
    ['Short build-up', 'bear', 'price down, OI up'], ['Long unwinding', 'bear soft', 'price down, OI down']];
  const ui = { size: 'turnover', colour: 'chg' };
  try { Object.assign(ui, JSON.parse(localStorage.getItem('zs-map') || '{}')); } catch (e) { /* ignore */ }
  let data = null;
  let cal = null;
  let calAt = 0;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Market overview</h1>
      <span class="pill sim" id="ov-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="ov-asof"></span>
    </div>
    <div class="ov-tiles" id="ov-tiles"></div>
    <p class="note cap">Bar under each index: today's low to high, <i class="k-pc"></i> previous close, <i class="k-band"></i> the range option prices imply for today (NIFTY and BANK NIFTY).</p>
    <div class="ov-row">
      <section class="card pad ov-risk" aria-labelledby="ov-risk-h">
        <div class="card-head"><h2 id="ov-risk-h">Risk Dial</h2><span class="sub">how hard traders are leaning into risk today</span></div>
        <div id="ov-dial"></div>
      </section>
      <section class="card pad ov-breadth" aria-labelledby="ov-br-h">
        <div class="card-head"><h2 id="ov-br-h">Breadth</h2><span class="sub" id="ov-br-sub"></span></div>
        <div id="ov-breadth"></div>
      </section>
      <section class="card pad ov-implied" aria-labelledby="ov-im-h">
        <div class="card-head"><h2 id="ov-im-h">Implied range</h2><span class="sub">what option prices expect, ±1 standard deviation</span></div>
        <div id="ov-implied"></div>
      </section>
    </div>
    <section class="card pad ov-map" aria-labelledby="ov-map-h">
      <div class="card-head">
        <h2 id="ov-map-h">Money Map</h2>
        <span class="sub" id="ov-map-sub"></span>
        <span class="spacer"></span>
        <div class="seg" role="group" aria-label="Box size" id="ov-size">
          <button type="button" data-v="turnover">Turnover</button><button type="button" data-v="equal">Equal</button>
        </div>
        <div class="seg" role="group" aria-label="Colour" id="ov-colour">
          <button type="button" data-v="chg">% change</button><button type="button" data-v="oi">OI change</button>
        </div>
      </div>
      <div class="tm" id="ov-tm" role="img" aria-label="Sectors and stocks sized by turnover"></div>
      <div class="tm-legend" id="ov-legend"></div>
    </section>
    <div class="ov-row three">
      <section class="card pad" aria-labelledby="ov-up-h"><div class="card-head"><h2 id="ov-up-h"><span class="up">▲</span> Top gainers</h2></div><ol class="mini-list" id="ov-up"></ol></section>
      <section class="card pad" aria-labelledby="ov-dn-h"><div class="card-head"><h2 id="ov-dn-h"><span class="dn">▼</span> Top losers</h2></div><ol class="mini-list" id="ov-dn"></ol></section>
      <section class="card pad" aria-labelledby="ov-act-h"><div class="card-head"><h2 id="ov-act-h">Most traded</h2><span class="sub">by turnover</span></div><ol class="mini-list" id="ov-act"></ol></section>
    </div>
    <section class="card pad ov-next" aria-labelledby="ov-next-h">
      <div class="card-head"><h2 id="ov-next-h">Coming up</h2><span class="spacer"></span><a class="link" href="#calendar">Full calendar →</a></div>
      <div class="next-strip" id="ov-next"></div>
    </section>
    <div class="tm-tip" id="ov-tip" hidden></div>`;

  const $ = (s) => root.querySelector(s);

  // ---------------------------------------------------------------- tiles
  function renderTiles(m) {
    const imp = m.implied || {};
    $('#ov-tiles').innerHTML = TILES.map(([id, label]) => {
      const ix = m.indices[id];
      if (!ix || ix.ltp == null) return `<div class="card tile empty"><span class="k">${label}</span><b>–</b></div>`;
      const band = imp[id] && imp[id].range_today;
      const vix = id === 'VIX';
      const spark = ix.bars && ix.bars.length > 1 ? W.sparkline(ix.bars, ix.prev_close, m.t0)
        : '<div class="spark none">5-minute bars appear once Upstox has them</div>';
      return `<div class="card tile${vix ? ' vix' : ''}">
        <div class="t-top"><span class="k">${label}</span><span class="t-chg ${vix ? (ix.chg > 0 ? 'dn' : ix.chg < 0 ? 'up' : '') : fmt.cls(ix.chg)}">${fmt.pct(ix.chg)}</span></div>
        <b class="t-px">${fmt.price(ix.ltp)}</b>
        ${spark}
        ${W.rangeBar(ix, band)}
        <div class="t-foot"><span>L ${fmt.price(ix.low)}</span><span>H ${fmt.price(ix.high)}</span></div>
      </div>`;
    }).join('');
  }

  // ---------------------------------------------------------------- risk dial
  function renderDial(r) {
    if (!r || r.score == null) { $('#ov-dial').innerHTML = '<p class="muted">Waiting for enough stocks to report.</p>'; return; }
    const parts = r.parts.map((p) => `<tr class="${p.value == null ? 'off' : ''}">
        <td>${esc(p.label)}</td>
        <td class="pbar"><i style="width:${p.value == null ? 0 : p.value}%" class="${p.value >= 55 ? 'up' : p.value <= 45 ? 'dn' : 'mid'}"></i></td>
        <td class="r">${p.value == null ? 'n/a' : Math.round(p.value)}</td>
        <td class="r faint">${Math.round(p.weight * 100)}%</td></tr>`).join('');
    $('#ov-dial').innerHTML = `
      <div class="dial">
        <div class="dial-top"><b class="dial-score">${Math.round(r.score)}</b><span class="dial-label">${esc(r.label)}</span></div>
        <div class="dial-track" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(r.score)}" aria-label="Risk Dial">
          <i class="dial-mark" style="left:${r.score}%"></i>
        </div>
        <div class="dial-scale"><span>0 · risk-off</span><span>50</span><span>risk-on · 100</span></div>
      </div>
      <table class="parts"><thead><tr><th>Part</th><th></th><th class="r">Score</th><th class="r">Weight</th></tr></thead><tbody>${parts}</tbody></table>
      ${r.coverage < 1 ? `<p class="note">Parts marked n/a have no data yet; the rest are re-weighted.</p>` : ''}`;
  }

  // ---------------------------------------------------------------- breadth
  function split(a, b, la, lb, clsA, clsB) {
    const t = Math.max(1, a + b);
    return `<div class="split"><div class="bbar"><i class="${clsA}" style="width:${100 * a / t}%"></i><i class="${clsB}" style="width:${100 * b / t}%"></i></div>
      <div class="blabel"><span>${la} <b>${a}</b></span><span><b>${b}</b> ${lb}</span></div></div>`;
  }
  function renderBreadth(m) {
    const b = m.breadth;
    $('#ov-br-sub').textContent = `${m.count} F&O stocks`;
    const flow = BUILDUPS.map(([k]) => b.buildups[k] || 0);
    const most = Math.max(1, ...flow);
    $('#ov-breadth').innerHTML = `
      <h3>Advancing vs declining</h3>${split(b.adv, b.dec, 'Up', 'down', 'adv', 'dec')}
      <h3>Price vs VWAP</h3>${split(b.above_vwap, b.below_vwap, 'Above', 'below', 'adv', 'dec')}
      <h3>Futures build-up</h3>
      <table class="flow">${BUILDUPS.map(([k, cls, hint], i) => `<tr title="${hint}">
        <td>${k}</td><td class="pbar"><i class="${cls}" style="width:${100 * flow[i] / most}%"></i></td><td class="r">${flow[i]}</td></tr>`).join('')}</table>`;
  }

  // ---------------------------------------------------------------- implied range
  function renderImplied(m) {
    const rows = ['NIFTY', 'BANKNIFTY'].map((id) => {
      const s = (m.implied || {})[id];
      const ix = m.indices[id] || {};
      const name = id === 'NIFTY' ? 'NIFTY 50' : 'NIFTY BANK';
      if (!s || !s.range_today) return `<div class="imp"><div class="imp-head"><b>${name}</b></div><p class="muted">Option chain not available yet.</p></div>`;
      const pct = (r) => '±' + ((r[1] - r[0]) / 2 / (s.spot || ix.ltp) * 100).toFixed(2) + '%';
      const days = s.t_days < 1 ? `${Math.max(1, Math.round(s.t_days * 24))} h left` : `${s.t_days.toFixed(1)} days left`;
      return `<div class="imp">
        <div class="imp-head"><b>${name}</b><span class="sub">expiry ${W.day(s.expiry)} · ${days}${s.stale ? ' · <span class="dn">stale</span>' : ''}</span></div>
        <div class="imp-grid">
          <span class="k">Today</span><span>${fmt.price(s.range_today[0])} – ${fmt.price(s.range_today[1])}</span><span class="r faint">${pct(s.range_today)}</span>
          <span class="k">To expiry</span><span>${fmt.price(s.range_expiry[0])} – ${fmt.price(s.range_expiry[1])}</span><span class="r faint">${pct(s.range_expiry)}</span>
        </div>
        <div class="imp-facts">
          <span>ATM IV <b>${s.atm_iv != null ? s.atm_iv.toFixed(1) + '%' : '–'}</b></span>
          <span>Straddle <b>${fmt.price(s.straddle)}</b></span>
          <span>PCR <b>${s.pcr != null ? s.pcr.toFixed(2) : '–'}</b></span>
          <span>Max pain <b>${fmt.price(s.max_pain).replace('.00', '')}</b></span>
          <span>Call wall <b class="dn">${fmt.price(s.call_wall).replace('.00', '')}</b></span>
          <span>Put wall <b class="up">${fmt.price(s.put_wall).replace('.00', '')}</b></span>
        </div></div>`;
    });
    $('#ov-implied').innerHTML = rows.join('');
  }

  // ---------------------------------------------------------------- money map
  function mapValue(r) { return ui.size === 'equal' ? 1 : Math.max(r.turnover, 1); }
  function mapColour(r) { return ui.colour === 'oi' ? W.heat(r.oi_chg, 8) : W.heat(r.chg, 3); }
  function renderMap() {
    const box = $('#ov-tm');
    if (!data) return;
    const w = box.clientWidth, h = box.clientHeight;
    const sectors = data.money_map.map((s) => ({ s, value: s.stocks.reduce((t, r) => t + mapValue(r), 0) }));
    const outer = W.treemap(sectors, 0, 0, w, h);
    let html = '';
    outer.forEach(({ item, x, y, w: sw, h: sh }) => {
      const s = item.s;
      const head = sh > 44 && sw > 60 ? 18 : 0;
      html += `<div class="tm-sec" style="left:${x}px;top:${y}px;width:${sw}px;height:${sh}px">` +
        (head ? `<span class="tm-sl">${esc(s.sector)} <span class="${fmt.cls(s.chg)}">${fmt.pct(s.chg)}</span></span>` : '');
      const cells = W.treemap(s.stocks.map((r) => ({ r, value: mapValue(r) })), 1, head + 1, sw - 2, sh - head - 2);
      cells.forEach(({ item: c, x: cx, y: cy, w: cw, h: ch }) => {
        const r = c.r;
        const big = cw > 46 && ch > 28;
        const val = ui.colour === 'oi' ? (r.oi_chg == null ? '' : fmt.pct(r.oi_chg)) : fmt.pct(r.chg);
        html += `<button type="button" class="tm-cell" data-sym="${esc(r.sym)}" style="left:${cx}px;top:${cy}px;width:${Math.max(0, cw - 1)}px;height:${Math.max(0, ch - 1)}px;background:${mapColour(r)}">` +
          (big ? `<b>${esc(r.sym)}</b><span>${val}</span>` : cw > 30 && ch > 14 ? `<b class="sm">${esc(r.sym)}</b>` : '') + '</button>';
      });
      html += '</div>';
    });
    box.innerHTML = html;
    $('#ov-map-sub').textContent = `box size = ${ui.size === 'equal' ? 'one per stock' : 'today\'s turnover'} · colour = ${ui.colour === 'oi' ? 'futures OI change' : 'price change'}`;
    $('#ov-legend').innerHTML = ui.colour === 'oi'
      ? '<span>OI −8%</span><i class="lg-grad"></i><span>+8%</span>'
      : '<span>−3%</span><i class="lg-grad"></i><span>+3%</span>';
    root.querySelectorAll('#ov-size button').forEach((b) => b.classList.toggle('on', b.dataset.v === ui.size));
    root.querySelectorAll('#ov-colour button').forEach((b) => b.classList.toggle('on', b.dataset.v === ui.colour));
  }
  function setUi(k, v) {
    ui[k] = v;
    try { localStorage.setItem('zs-map', JSON.stringify(ui)); } catch (e) { /* private mode */ }
    renderMap();
  }
  $('#ov-size').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setUi('size', b.dataset.v); });
  $('#ov-colour').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setUi('colour', b.dataset.v); });

  const tip = $('#ov-tip');
  const rowsBySym = () => {
    const out = {};
    (data ? data.money_map : []).forEach((s) => s.stocks.forEach((r) => { out[r.sym] = r; }));
    return out;
  };
  let index = {};
  $('#ov-tm').addEventListener('mousemove', (e) => {
    const cell = e.target.closest('.tm-cell');
    if (!cell) { tip.hidden = true; return; }
    const r = index[cell.dataset.sym];
    if (!r) return;
    tip.innerHTML = `<b>${esc(r.sym)}</b> <span class="faint">${esc(r.sector)}</span><br>
      ${fmt.price(r.ltp)} <span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span><br>
      Turnover ${W.crore(r.turnover)}<br>
      Futures OI ${r.oi_chg == null ? '–' : `<span class="${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</span>`}${r.buildup ? ' · ' + esc(r.buildup) : ''}`;
    tip.hidden = false;
    const pad = 14;
    const tw = tip.offsetWidth, th = tip.offsetHeight;
    let x = e.clientX + pad, y = e.clientY + pad;
    if (x + tw > window.innerWidth - 8) x = e.clientX - tw - pad;
    if (y + th > window.innerHeight - 8) y = e.clientY - th - pad;
    tip.style.left = x + 'px';
    tip.style.top = y + 'px';
  });
  $('#ov-tm').addEventListener('mouseleave', () => { tip.hidden = true; });
  root.addEventListener('click', (e) => {
    const el = e.target.closest('[data-sym]');
    if (el) { tip.hidden = true; ZS.open(el.dataset.sym); }
  });
  if (window.ResizeObserver) new ResizeObserver(() => { if (ZS.view() === 'overview') renderMap(); }).observe($('#ov-tm'));

  // ---------------------------------------------------------------- lists
  function list(rows, value) {
    return rows.map((r) => `<li><button type="button" data-sym="${esc(r.sym)}">
      <b>${esc(r.sym)}</b><span class="faint">${esc(r.sector)}</span><span class="r">${value(r)}</span></button></li>`).join('');
  }
  function renderLists(m) {
    const chg = (r) => `<span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span>`;
    $('#ov-up').innerHTML = list(m.leaders.filter((r) => r.chg > 0), chg) || '<li class="muted">No gainers yet</li>';
    $('#ov-dn').innerHTML = list(m.laggards.filter((r) => r.chg < 0), chg) || '<li class="muted">No losers yet</li>';
    $('#ov-act').innerHTML = list(m.active, (r) => `${W.crore(r.turnover)} ${chg(r)}`) || '<li class="muted">No turnover yet</li>';
  }

  // ---------------------------------------------------------------- coming up
  function renderNext() {
    if (!cal) return;
    const items = [];
    const ex = cal.expiries || {};
    const label = { NIFTY: 'NIFTY', BANKNIFTY: 'BANK NIFTY', FINNIFTY: 'FIN NIFTY', MIDCPNIFTY: 'MIDCAP SELECT', STOCKS: 'Stock F&O' };
    Object.keys(label).forEach((k) => {
      const e = (ex[k] || [])[0];
      if (e) items.push({ date: e.date, what: `${label[k]} expiry`, tag: e.monthly ? 'monthly' : 'weekly', cls: 'exp' });
    });
    const hol = (cal.holidays || []).find((h) => !h.past);
    if (hol) items.push({ date: hol.date, what: hol.name, tag: 'NSE holiday', cls: 'hol' });
    items.sort((a, b) => a.date.localeCompare(b.date));
    const seen = new Set();
    $('#ov-next').innerHTML = items.filter((i) => { const k = i.date + i.what; if (seen.has(k)) return false; seen.add(k); return true; })
      .map((i) => {
        const d = W.daysUntil(i.date, cal.today);
        return `<div class="nx ${i.cls}"><span class="nx-when">${d === 0 ? 'Today' : d === 1 ? 'Tomorrow' : W.day(i.date)}</span>
          <b>${esc(i.what)}</b><span class="faint">${i.tag}${d > 1 ? ` · in ${d} days` : ''}</span></div>`;
      }).join('') || `<p class="muted">${esc(cal.reason || 'Nothing scheduled.')}</p>`;
  }
  async function loadCalendar() {
    if (Date.now() - calAt < 10 * 60 * 1000 && cal) return;
    try { cal = await ZS.get('/api/calendar'); calAt = Date.now(); renderNext(); } catch (e) { /* keep the last one */ }
  }

  // ---------------------------------------------------------------- data
  async function load() {
    const m = await ZS.get('/api/market');
    data = m;
    index = rowsBySym();
    $('#ov-sim').hidden = !m.simulated;
    $('#ov-asof').textContent = m.asof_label ? `as of ${m.asof_label.slice(0, 5)} IST` : '';
    renderTiles(m);
    renderDial(m.risk);
    renderBreadth(m);
    renderImplied(m);
    renderMap();
    renderLists(m);
    loadCalendar();
  }
  const poller = ZS.poll('overview', load, () => (data && data.status && data.status.live ? 15000 : 60000));

  ZS.views.define({
    id: 'overview',
    show() { poller.now(); },
    hide() { poller.stop(); tip.hidden = true; },
  });
})();
