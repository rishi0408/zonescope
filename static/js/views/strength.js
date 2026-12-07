/* Strength page: every F&O stock's return over NIFTY across six periods, a strength score and sectors. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="strength"]');
  const PERIODS = [['1d', '1D'], ['1w', '1W'], ['1m', '1M'], ['3m', '3M'], ['6m', '6M'], ['1y', '1Y']];
  const QUADS = [
    ['Strong', 'qs', 'ahead over 3 months and the last month'],
    ['Recovering', 'qr', 'behind over 3 months, ahead in the last month'],
    ['Fading', 'qf', 'ahead over 3 months, behind in the last month'],
    ['Weak', 'qw', 'behind over 3 months and the last month'],
  ];
  const QCLS = Object.fromEntries(QUADS.map(([q, c]) => [q, c]));
  const CAP = { '1d': 3, '1w': 6, '1m': 12, '3m': 20, '6m': 30, '1y': 45 };   // colour scale per period, ±%
  const ui = { period: '1m', sector: '', quad: '', sort: 'score', dir: -1, own: false, picked: '' };
  let data = null;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Strength vs NIFTY</h1>
      <span class="pill sim" id="st-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="st-asof"></span>
    </div>
    <div class="toolbar">
      <div class="seg" id="st-period" role="group" aria-label="Period">${PERIODS.map(([k, l]) => `<button type="button" data-p="${k}">${l}</button>`).join('')}</div>
      <label class="fld"><span>Sector</span><select id="st-sector" aria-label="Sector"><option value="">All sectors</option></select></label>
      <input id="st-search" class="srch" type="search" placeholder="Find a stock" autocomplete="off" spellcheck="false" aria-label="Find a stock">
      <span class="spacer"></span>
      <div class="seg" id="st-mode" role="group" aria-label="Show returns"><button type="button" data-m="ex">Vs NIFTY</button><button type="button" data-m="own">Own return</button></div>
    </div>
    <div class="kinds" id="st-quads" role="group" aria-label="Filter by group"></div>
    <div class="ov-row half">
      <section class="card pad" aria-labelledby="st-map-h">
        <div class="card-head"><h2 id="st-map-h">Strength map</h2><span class="sub">across: 3 months vs NIFTY · up: last month vs NIFTY</span></div>
        <div class="quad" id="st-map"></div>
      </section>
      <section class="card pad" aria-labelledby="st-bm-h">
        <div class="card-head"><h2 id="st-bm-h">Benchmarks</h2><span class="sub">return, and the gap to NIFTY below it</span></div>
        <div class="tbl-scroll"><table class="dtbl plain" id="st-bench"></table></div>
        <h3>Sectors</h3>
        <div class="tbl-scroll"><table class="dtbl" id="st-sectors"></table></div>
      </section>
    </div>
    <section class="card pad" aria-labelledby="st-all-h">
      <div class="card-head"><h2 id="st-all-h">All stocks</h2><span class="sub" id="st-all-sub"></span></div>
      <div class="tbl-scroll"><table class="dtbl" id="st-table"></table></div>
      <p class="note">Score 1–99: where a stock's weighted return over NIFTY (1W 15%, 1M 25%, 3M 30%, 6M 20%, 1Y 10%) ranks among all F&amp;O stocks.
        "Vs NIFTY" is the gap between the two growth rates: a stock up 10% while NIFTY is up 5% is 4.8% ahead. Readings, not advice.</p>
    </section>
    <div class="tm-tip" id="st-tip" hidden></div>`;

  const $ = (s) => root.querySelector(s);
  const tip = $('#st-tip');
  const signed = (v, d = 1) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(d) + '%';

  // ---------------------------------------------------------------- controls
  $('#st-period').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-p]');
    if (!b) return;
    ui.period = b.dataset.p;
    if (ui.sort.startsWith('p:')) ui.sort = 'p:' + ui.period;
    renderAll();
  });
  $('#st-mode').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-m]');
    if (!b) return;
    ui.own = b.dataset.m === 'own';
    renderAll();
  });
  $('#st-sector').addEventListener('change', (e) => { ZS.go('strength', e.target.value); });
  $('#st-search').addEventListener('input', () => { renderMap(); renderTable(); });
  $('#st-quads').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-q]');
    if (!b) return;
    ui.quad = ui.quad === b.dataset.q ? '' : b.dataset.q;
    renderQuads(); renderMap(); renderTable();
  });

  function rows() {
    if (!data) return [];
    const q = $('#st-search').value.trim().toUpperCase();
    return data.rows.filter((r) => (!ui.sector || r.sector === ui.sector) && (!ui.quad || r.quad === ui.quad) &&
      (!q || r.sym.includes(q)));
  }
  const val = (r, p) => (ui.own ? r.ret : r.ex)[p];

  function renderControls() {
    root.querySelectorAll('#st-period button').forEach((b) => b.classList.toggle('on', b.dataset.p === ui.period));
    root.querySelectorAll('#st-mode button').forEach((b) => b.classList.toggle('on', (b.dataset.m === 'own') === ui.own));
    const sel = $('#st-sector');
    const names = data.sectors.map((s) => s.sector).sort();
    if (Array.from(sel.options).map((o) => o.value).join('|') !== ['', ...names].join('|')) {
      sel.innerHTML = '<option value="">All sectors</option>' + names.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
    }
    sel.value = ui.sector;
  }

  function renderQuads() {
    const scope = data.rows.filter((r) => !ui.sector || r.sector === ui.sector);
    $('#st-quads').innerHTML = QUADS.map(([q, c, rule]) => {
      const n = scope.filter((r) => r.quad === q).length;
      return `<button type="button" class="kind ${c}${ui.quad === q ? ' on' : ''}" data-q="${q}" aria-pressed="${ui.quad === q}">
        <span class="kn">${n}</span><span class="kl"><b>${q}</b><small>${rule}</small></span></button>`;
    }).join('');
  }

  // ---------------------------------------------------------------- map: 3M gap across, 1M gap up
  function renderMap() {
    const el = $('#st-map');
    const list = rows().filter((r) => r.ex['3m'] != null && r.ex['1m'] != null);
    const w = Math.max(280, el.clientWidth || 600), h = Math.min(420, Math.max(280, w * 0.62));
    const pad = { l: 44, r: 12, t: 12, b: 28 };
    const cap = (arr, q) => { const s = arr.map(Math.abs).sort((a, b) => a - b); return s.length ? s[Math.floor((s.length - 1) * q)] : 1; };
    const xm = Math.max(2, cap(list.map((r) => r.ex['3m']), 0.96) * 1.1);
    const ym = Math.max(1, cap(list.map((r) => r.ex['1m']), 0.96) * 1.1);
    const iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;
    const x = (v) => pad.l + (Math.max(-xm, Math.min(xm, v)) + xm) / (2 * xm) * iw;
    const y = (v) => pad.t + (1 - (Math.max(-ym, Math.min(ym, v)) + ym) / (2 * ym)) * ih;
    let g = '';
    W.ticks(-xm, xm, 4).forEach((v) => { const xx = x(v).toFixed(1); g += `<line class="gv" x1="${xx}" x2="${xx}" y1="${pad.t}" y2="${pad.t + ih}"/><text class="ax" x="${xx}" y="${h - 8}" text-anchor="middle">${v > 0 ? '+' : ''}${+v.toFixed(1)}%</text>`; });
    W.ticks(-ym, ym, 4).forEach((v) => { const yy = y(v).toFixed(1); g += `<line class="gl" x1="${pad.l}" x2="${w - pad.r}" y1="${yy}" y2="${yy}"/><text class="ax" x="${pad.l - 5}" y="${yy}" dy="3.5" text-anchor="end">${v > 0 ? '+' : ''}${+v.toFixed(1)}%</text>`; });
    g += `<line class="axis0" x1="${x(0)}" x2="${x(0)}" y1="${pad.t}" y2="${pad.t + ih}"/><line class="axis0" x1="${pad.l}" x2="${w - pad.r}" y1="${y(0)}" y2="${y(0)}"/>`;
    const corner = (txt, cls, xx, yy, anchor) => `<text class="qlab ${cls}" x="${xx}" y="${yy}" text-anchor="${anchor}">${txt}</text>`;
    g += corner('Strong', 'qs', w - pad.r - 6, pad.t + 14, 'end') + corner('Recovering', 'qr', pad.l + 6, pad.t + 14, 'start') +
      corner('Fading', 'qf', w - pad.r - 6, pad.t + ih - 8, 'end') + corner('Weak', 'qw', pad.l + 6, pad.t + ih - 8, 'start');
    list.forEach((r) => {
      const big = r.sym === ui.picked;
      g += `<circle class="dot ${QCLS[r.quad] || ''}${big ? ' on' : ''}" cx="${x(r.ex['3m']).toFixed(1)}" cy="${y(r.ex['1m']).toFixed(1)}" r="${big ? 6 : 3.6}" data-sym="${esc(r.sym)}"/>`;
    });
    const p = list.find((r) => r.sym === ui.picked);
    if (p) g += `<text class="dot-l" x="${(x(p.ex['3m']) + 8).toFixed(1)}" y="${(y(p.ex['1m']) - 8).toFixed(1)}">${esc(p.sym)}</text>`;
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Each stock's 3-month and 1-month return over NIFTY">${g}</svg>`;
  }
  const bySym = () => new Map((data ? data.rows : []).map((r) => [r.sym, r]));
  $('#st-map').addEventListener('mousemove', (e) => {
    const d = e.target.closest('[data-sym]');
    if (!d) { tip.hidden = true; return; }
    const r = bySym().get(d.dataset.sym);
    if (!r) return;
    tip.innerHTML = `<b>${esc(r.sym)}</b> <span class="faint">${esc(r.sector)}</span><br>
      ${fmt.price(r.ltp)} <span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span> · score <b>${r.score ?? '–'}</b><br>
      Vs NIFTY: 1M <span class="${fmt.cls(r.ex['1m'])}">${signed(r.ex['1m'])}</span> · 3M <span class="${fmt.cls(r.ex['3m'])}">${signed(r.ex['3m'])}</span><br>
      <span class="faint">Click to open the stock</span>`;
    tip.hidden = false;
    let tx = e.clientX + 14, ty = e.clientY + 14;
    if (tx + tip.offsetWidth > window.innerWidth - 8) tx = e.clientX - tip.offsetWidth - 14;
    if (ty + tip.offsetHeight > window.innerHeight - 8) ty = e.clientY - tip.offsetHeight - 14;
    tip.style.left = tx + 'px'; tip.style.top = ty + 'px';
  });
  $('#st-map').addEventListener('mouseleave', () => { tip.hidden = true; });

  // ---------------------------------------------------------------- benchmarks and sectors
  function renderBench() {
    const head = `<thead><tr><th></th>${PERIODS.map(([k, l]) => `<th class="r${k === ui.period ? ' sorted' : ''}">${l}</th>`).join('')}</tr></thead>`;
    const line = (name, ret, ex) => `<tr><td><b>${esc(name)}</b></td>${PERIODS.map(([k]) =>
      `<td class="r"><span class="${fmt.cls(ret[k])}">${signed(ret[k], 2)}</span>${ex ? `<br><small class="${fmt.cls(ex[k])}">${signed(ex[k])}</small>` : ''}</td>`).join('')}</tr>`;
    $('#st-bench').innerHTML = head + '<tbody>' + line('NIFTY 50', data.nifty, null) +
      data.indices.map((ix) => line(ix.name, ix.ret, ix.ex)).join('') + '</tbody>';
  }

  function renderSectors() {
    const p = ui.period;
    const list = data.sectors.slice().sort((a, b) => (b.ex[p] ?? -1e9) - (a.ex[p] ?? -1e9));
    $('#st-sectors').innerHTML = `<thead><tr><th>Sector</th><th class="r">Stocks</th><th class="r">Avg score</th><th class="r">${p.toUpperCase()} vs NIFTY</th><th>Leader</th><th>Laggard</th></tr></thead><tbody>` +
      list.map((s) => `<tr class="${s.sector === ui.sector ? 'on' : ''}" data-sector="${esc(s.sector)}">
        <td><button type="button" class="lnk">${esc(s.sector)}</button></td><td class="r">${s.count}</td>
        <td class="r"><span class="scorebar"><i style="width:${s.score || 0}%"></i></span> ${s.score ?? '–'}</td>
        <td class="r heat" style="background:${W.heat(s.ex[p], CAP[p] * 0.6)}">${signed(s.ex[p])}</td>
        <td class="faint">${esc(s.best || '–')}</td><td class="faint">${esc(s.worst || '–')}</td></tr>`).join('') + '</tbody>';
  }
  $('#st-sectors').addEventListener('click', (e) => {
    const tr = e.target.closest('tr[data-sector]');
    if (tr) ZS.go('strength', ui.sector === tr.dataset.sector ? '' : tr.dataset.sector);
  });

  // ---------------------------------------------------------------- table
  function renderTable() {
    const list = rows().slice();
    const k = ui.sort, dir = ui.dir;
    const get = (r) => k.startsWith('p:') ? val(r, k.slice(2)) : r[k];
    list.sort((a, b) => {
      const va = get(a), vb = get(b);
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      return typeof va === 'string' ? dir * va.localeCompare(vb) : dir * (va - vb);
    });
    const shown = list.slice(0, 300);
    const cols = [['sym', 'Stock', ''], ['sector', 'Sector', ''], ['ltp', 'Price', 'r'], ['score', 'Score', 'r'],
      ...PERIODS.map(([p, l]) => ['p:' + p, l, 'r']), ['quad', 'Group', '']];
    $('#st-table').innerHTML = `<thead><tr>${cols.map(([c, l, cl]) => `<th class="${cl}${c === k ? ' sorted' : ''}${c === 'p:' + ui.period ? ' cur' : ''}" data-c="${c}" aria-sort="${c === k ? (dir > 0 ? 'ascending' : 'descending') : 'none'}"><button type="button">${l}${c === k ? (dir > 0 ? ' ▲' : ' ▼') : ''}</button></th>`).join('')}</tr></thead><tbody>` +
      shown.map((r) => `<tr data-sym="${esc(r.sym)}">
        <td><b>${esc(r.sym)}</b></td><td class="faint">${esc(r.sector)}</td>
        <td class="r">${fmt.price(r.ltp)} <small class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</small></td>
        <td class="r"><span class="scorebar"><i style="width:${r.score || 0}%"></i></span> <b>${r.score ?? '–'}</b></td>
        ${PERIODS.map(([p]) => { const v = val(r, p); return `<td class="r heat${p === ui.period ? ' cur' : ''}" style="background:${W.heat(v, CAP[p])}">${signed(v)}</td>`; }).join('')}
        <td>${r.quad ? `<span class="qt ${QCLS[r.quad]}">${r.quad}</span>` : '<span class="faint">–</span>'}</td></tr>`).join('') + '</tbody>';
    $('#st-all-sub').textContent = `${list.length} stocks${list.length > shown.length ? `, first ${shown.length} shown` : ''} · ${ui.own ? 'own returns' : 'return over NIFTY'} · click a row for the stock page`;
  }
  $('#st-table').addEventListener('click', (e) => {
    const th = e.target.closest('th[data-c]');
    if (th) {
      const c = th.dataset.c;
      if (ui.sort === c) ui.dir = -ui.dir; else { ui.sort = c; ui.dir = (c === 'sym' || c === 'sector' || c === 'quad') ? 1 : -1; }
      renderTable();
      return;
    }
    const tr = e.target.closest('tr[data-sym]');
    if (tr) ZS.go('stock', tr.dataset.sym);
  });
  $('#st-map').addEventListener('click', (e) => {
    const d = e.target.closest('[data-sym]');
    if (d) { tip.hidden = true; ZS.go('stock', d.dataset.sym); }
  });

  function renderAll() {
    if (!data) return;
    renderControls(); renderQuads(); renderMap(); renderBench(); renderSectors(); renderTable();
  }

  // ---------------------------------------------------------------- data
  async function load() {
    data = await ZS.get('/api/stocks/strength');
    $('#st-sim').hidden = !data.simulated;
    $('#st-asof').textContent = data.asof ? `as of ${W.hhmm(data.asof)} IST · ${data.rows.length} stocks` : '';
    renderAll();
  }
  const poller = ZS.poll('strength', load, () => (data && data.status && data.status.live ? 30000 : 120000));

  let raf = 0;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (ZS.view() !== 'strength' || !data) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(renderMap);
    }).observe($('#st-map'));
  }

  ZS.views.define({
    id: 'strength',
    show(param) {
      const sector = param || '';
      if (sector !== ui.sector) { ui.sector = sector; renderAll(); }
      poller.now();
    },
    hide() { poller.stop(); tip.hidden = true; },
  });
})();
