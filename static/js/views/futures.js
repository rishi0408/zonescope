/* Futures positioning page: price change against futures OI change for every F&O stock, by sector. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { fmt, esc } = ZS;
  const root = document.querySelector('.view[data-view="futures"]');
  const KINDS = [
    ['Long build-up', 'lb', 'price ↑ OI ↑', 'new buyers'],
    ['Short covering', 'sc', 'price ↑ OI ↓', 'sellers closing'],
    ['Short build-up', 'sb', 'price ↓ OI ↑', 'new sellers'],
    ['Long unwinding', 'lu', 'price ↓ OI ↓', 'buyers closing'],
  ];
  const KCLS = Object.fromEntries(KINDS.map(([k, c]) => [k, c]));
  const ui = { sector: '', kind: '', sort: 'oi_chg', dir: -1, picked: '' };
  let data = null;
  let series = null;
  let seriesAt = 0;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Futures positioning</h1>
      <span class="pill sim" id="fu-sim" hidden title="Demo data: a made-up market, not real prices">Simulated</span>
      <span class="sub" id="fu-asof"></span>
    </div>
    <div class="toolbar">
      <label class="fld"><span>Sector</span><select id="fu-sector" aria-label="Sector"><option value="">All sectors</option></select></label>
      <input id="fu-search" type="search" placeholder="Find a stock" autocomplete="off" spellcheck="false" aria-label="Find a stock">
      <span class="spacer"></span>
      <span class="sub">Near-month futures. OI change is against yesterday's close.</span>
    </div>
    <div class="kinds" id="fu-kinds" role="group" aria-label="Filter by build-up"></div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="fu-q-h">
        <div class="card-head"><h2 id="fu-q-h">Price vs open interest</h2><span class="sub" id="fu-q-sub"></span></div>
        <div class="quad" id="fu-quad"></div>
      </section>
      <section class="card pad" aria-labelledby="fu-st-h">
        <div class="card-head"><h2 id="fu-st-h">Stock</h2><span class="sub" id="fu-st-sub"></span><span class="spacer"></span><button type="button" class="link btn-link" id="fu-open">Open chart →</button></div>
        <div class="lc-box" id="fu-stock"></div>
        <div class="lg-row"><span><i class="sw px"></i>Price (left)</span><span><i class="sw oi dash"></i>Futures OI (right)</span></div>
        <p class="note" id="fu-st-note"></p>
      </section>
    </div>
    <section class="card pad" aria-labelledby="fu-sec-h">
      <div class="card-head"><h2 id="fu-sec-h">Sectors</h2><span class="sub">tilt = (bullish − bearish build-ups) ÷ all, in %</span></div>
      <div class="tbl-scroll"><table class="dtbl" id="fu-sectors"></table></div>
    </section>
    <div class="ov-row four" id="fu-tops"></div>
    <section class="card pad" aria-labelledby="fu-all-h">
      <div class="card-head"><h2 id="fu-all-h">All stocks</h2><span class="sub" id="fu-all-sub"></span></div>
      <div class="tbl-scroll"><table class="dtbl sortable" id="fu-table"></table></div>
    </section>
    <div class="tm-tip" id="fu-tip" hidden></div>`;

  const $ = (s) => root.querySelector(s);
  const tip = $('#fu-tip');

  // ---------------------------------------------------------------- filters
  function rows() {
    if (!data) return [];
    const q = $('#fu-search').value.trim().toUpperCase();
    return data.rows.filter((r) => (!ui.sector || r.sector === ui.sector) && (!ui.kind || r.buildup === ui.kind) &&
      (!q || r.sym.includes(q)));
  }
  $('#fu-sector').addEventListener('change', (e) => { ZS.go('futures', e.target.value); });
  $('#fu-search').addEventListener('input', () => { renderQuad(); renderTable(); });
  $('#fu-kinds').addEventListener('click', (e) => {
    const b = e.target.closest('button[data-k]');
    if (!b) return;
    ui.kind = ui.kind === b.dataset.k ? '' : b.dataset.k;
    renderKinds(); renderQuad(); renderTable();
  });

  function renderKinds() {
    const scope = data.rows.filter((r) => !ui.sector || r.sector === ui.sector);
    $('#fu-kinds').innerHTML = KINDS.map(([k, c, rule, who]) => {
      const n = scope.filter((r) => r.buildup === k).length;
      return `<button type="button" class="kind ${c}${ui.kind === k ? ' on' : ''}" data-k="${k}" aria-pressed="${ui.kind === k}">
        <span class="kn">${n}</span><span class="kl"><b>${k}</b><small>${rule} · ${who}</small></span></button>`;
    }).join('');
  }

  // ---------------------------------------------------------------- quadrant scatter
  function renderQuad() {
    const el = $('#fu-quad');
    const list = rows().filter((r) => r.oi_chg != null);
    const w = Math.max(280, el.clientWidth || 600), h = Math.min(420, Math.max(280, w * 0.62));
    const pad = { l: 40, r: 12, t: 12, b: 28 };
    const cap = (arr, q) => { const s = arr.map(Math.abs).sort((a, b) => a - b); return s.length ? s[Math.floor((s.length - 1) * q)] : 1; };
    const xm = Math.max(0.5, cap(list.map((r) => r.chg), 0.97) * 1.1);
    const ym = Math.max(1, cap(list.map((r) => r.oi_chg), 0.97) * 1.1);
    const iw = w - pad.l - pad.r, ih = h - pad.t - pad.b;
    const x = (v) => pad.l + (Math.max(-xm, Math.min(xm, v)) + xm) / (2 * xm) * iw;
    const y = (v) => pad.t + (1 - (Math.max(-ym, Math.min(ym, v)) + ym) / (2 * ym)) * ih;
    let g = '';
    W.ticks(-xm, xm, 4).forEach((v) => { const xx = x(v).toFixed(1); g += `<line class="gv" x1="${xx}" x2="${xx}" y1="${pad.t}" y2="${pad.t + ih}"/><text class="ax" x="${xx}" y="${h - 8}" text-anchor="middle">${v > 0 ? '+' : ''}${+v.toFixed(2)}%</text>`; });
    W.ticks(-ym, ym, 4).forEach((v) => { const yy = y(v).toFixed(1); g += `<line class="gl" x1="${pad.l}" x2="${w - pad.r}" y1="${yy}" y2="${yy}"/><text class="ax" x="${pad.l - 5}" y="${yy}" dy="3.5" text-anchor="end">${v > 0 ? '+' : ''}${+v.toFixed(1)}%</text>`; });
    g += `<line class="axis0" x1="${x(0)}" x2="${x(0)}" y1="${pad.t}" y2="${pad.t + ih}"/><line class="axis0" x1="${pad.l}" x2="${w - pad.r}" y1="${y(0)}" y2="${y(0)}"/>`;
    const corner = (txt, cls, xx, yy, anchor) => `<text class="qlab ${cls}" x="${xx}" y="${yy}" text-anchor="${anchor}">${txt}</text>`;
    g += corner('Long build-up', 'lb', w - pad.r - 6, pad.t + 14, 'end') + corner('Short build-up', 'sb', pad.l + 6, pad.t + 14, 'start') +
      corner('Short covering', 'sc', w - pad.r - 6, pad.t + ih - 8, 'end') + corner('Long unwinding', 'lu', pad.l + 6, pad.t + ih - 8, 'start');
    list.forEach((r) => {
      const big = r.sym === ui.picked;
      g += `<circle class="dot ${KCLS[r.buildup] || ''}${big ? ' on' : ''}" cx="${x(r.chg).toFixed(1)}" cy="${y(r.oi_chg).toFixed(1)}" r="${big ? 6 : 3.6}" data-sym="${esc(r.sym)}"/>`;
    });
    const p = list.find((r) => r.sym === ui.picked);
    if (p) g += `<text class="dot-l" x="${(x(p.chg) + 8).toFixed(1)}" y="${(y(p.oi_chg) - 8).toFixed(1)}">${esc(p.sym)}</text>`;
    g += `<text class="ax axt" x="${w - pad.r}" y="${y(0) - 5}" text-anchor="end">price %</text><text class="ax axt" x="${x(0) + 5}" y="${pad.t + 10}">OI %</text>`;
    el.innerHTML = `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Each stock's price change against its futures OI change">${g}</svg>`;
    $('#fu-q-sub').textContent = `${list.length} stocks · dots past the edge are pinned to it`;
  }
  const byS = () => new Map((data ? data.rows : []).map((r) => [r.sym, r]));
  $('#fu-quad').addEventListener('mousemove', (e) => {
    const d = e.target.closest('[data-sym]');
    if (!d) { tip.hidden = true; return; }
    const r = byS().get(d.dataset.sym);
    if (!r) return;
    tip.innerHTML = rowTip(r);
    place(e);
  });
  $('#fu-quad').addEventListener('mouseleave', () => { tip.hidden = true; });
  function rowTip(r) {
    return `<b>${esc(r.sym)}</b> <span class="faint">${esc(r.sector)}</span><br>
      ${fmt.price(r.ltp)} <span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span><br>
      Futures OI <span class="${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</span>${r.oi_add_value != null ? ` · ${r.oi_add_value >= 0 ? '+' : '−'}${W.crore(Math.abs(r.oi_add_value))}` : ''}<br>
      ${r.buildup ? esc(r.buildup) : '<span class="faint">no build-up yet</span>'}`;
  }
  function place(e) {
    tip.hidden = false;
    let x = e.clientX + 14, y = e.clientY + 14;
    if (x + tip.offsetWidth > window.innerWidth - 8) x = e.clientX - tip.offsetWidth - 14;
    if (y + tip.offsetHeight > window.innerHeight - 8) y = e.clientY - tip.offsetHeight - 14;
    tip.style.left = x + 'px'; tip.style.top = y + 'px';
  }

  // ---------------------------------------------------------------- one stock
  function pick(sym) {
    if (!sym) return;
    ui.picked = sym;
    series = null;
    renderQuad();
    renderTable();
    loadStock();
  }
  root.addEventListener('click', (e) => {
    const el = e.target.closest('[data-sym]');
    if (el) { tip.hidden = true; pick(el.dataset.sym); }
  });
  $('#fu-open').addEventListener('click', () => { if (ui.picked) ZS.open(ui.picked); });

  async function loadStock() {
    const sym = ui.picked;
    if (!sym) return;
    try {
      const d = await ZS.get('/api/futures/positioning?symbol=' + encodeURIComponent(sym));
      if (sym !== ui.picked) return;
      series = d.stock;
      seriesAt = Date.now();
      renderStock();
    } catch (e) { $('#fu-stock').innerHTML = `<div class="lc-empty">${esc(e.message)}</div>`; }
  }
  function renderStock() {
    const r = byS().get(ui.picked);
    $('#fu-st-h').textContent = ui.picked || 'Stock';
    $('#fu-st-sub').innerHTML = r ? `${esc(r.sector)} · ${fmt.price(r.ltp)} <span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span> · OI <span class="${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</span>` : '';
    if (!series) return;
    W.lineChart($('#fu-stock'), {
      t0: series.t0,
      series: [
        { name: 'Price', cls: 'px', pts: series.price, fmt: fmt.price },
        { name: 'Futures OI', cls: 'oi', dash: true, axis: 'r', pts: series.oi },
      ],
      marks: series.prev_oi ? [{ v: series.prev_oi, axis: 'r', cls: 'prev', label: "yesterday's OI" }] : [],
      fmtL: (v) => W.compact(v),
      empty: 'No bars yet',
    });
    const b = r && r.basis;
    $('#fu-st-note').innerHTML = r && r.fut ? `Future ${fmt.price(r.fut)} · basis ${b >= 0 ? '+' : ''}${b.toFixed(2)}% over the stock` +
      (series.oi.length < 3 ? ' · the OI line fills in as ZoneScope samples it every 5 minutes' : '') : '';
  }

  // ---------------------------------------------------------------- sectors
  function renderSectors() {
    const sel = $('#fu-sector');
    const have = Array.from(sel.options).map((o) => o.value).join('|');
    const want = ['', ...data.sectors.map((s) => s.sector).sort()].join('|');
    if (have !== want) {
      sel.innerHTML = '<option value="">All sectors</option>' + data.sectors.map((s) => s.sector).sort().map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
    }
    sel.value = ui.sector;
    $('#fu-sectors').innerHTML = `<thead><tr><th>Sector</th><th class="r">Stocks</th><th>Build-ups</th><th class="r">Avg price</th><th class="r">OI change</th><th class="r">Money added</th><th class="r">Tilt</th></tr></thead><tbody>` +
      data.sectors.map((s) => {
        const tot = Math.max(1, s.count);
        const bar = KINDS.map(([k, c]) => `<i class="${c}" style="width:${100 * (s.kinds[k] || 0) / tot}%" title="${k}: ${s.kinds[k] || 0}"></i>`).join('');
        return `<tr class="${s.sector === ui.sector ? 'on' : ''}" data-sector="${esc(s.sector)}"><td><button type="button" class="lnk">${esc(s.sector)}</button></td><td class="r">${s.count}</td>
          <td><div class="kbar">${bar}</div></td><td class="r ${fmt.cls(s.chg)}">${fmt.pct(s.chg)}</td>
          <td class="r ${fmt.cls(s.oi_chg)}">${fmt.pct(s.oi_chg)}</td><td class="r">${s.value_add >= 0 ? '+' : '−'}${W.crore(Math.abs(s.value_add))}</td>
          <td class="r ${fmt.cls(s.tilt)}"><b>${s.tilt > 0 ? '+' : ''}${s.tilt}</b></td></tr>`;
      }).join('') + '</tbody>';
  }
  $('#fu-sectors').addEventListener('click', (e) => {
    const tr = e.target.closest('tr[data-sector]');
    if (tr) ZS.go('futures', ui.sector === tr.dataset.sector ? '' : tr.dataset.sector);
  });

  // ---------------------------------------------------------------- top lists
  function renderTops() {
    const scope = data.rows.filter((r) => !ui.sector || r.sector === ui.sector);
    $('#fu-tops').innerHTML = KINDS.map(([k, c]) => {
      const list = scope.filter((r) => r.buildup === k && r.oi_chg != null)
        .sort((a, b) => Math.abs(b.oi_chg) - Math.abs(a.oi_chg)).slice(0, 8);
      return `<section class="card pad"><div class="card-head"><h2><i class="sw ${c}"></i>${k}</h2></div><ol class="mini-list">` +
        (list.map((r) => `<li><button type="button" data-sym="${esc(r.sym)}"><b>${esc(r.sym)}</b>
          <span class="${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span><span class="r">OI <span class="${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</span></span></button></li>`).join('') ||
          '<li class="muted">None right now</li>') + '</ol></section>';
    }).join('');
  }

  // ---------------------------------------------------------------- full table
  const COLS = [['sym', 'Stock', 's'], ['sector', 'Sector', 's'], ['ltp', 'Price', 'n'], ['chg', 'Change', 'n'], ['fut', 'Future', 'n'],
    ['basis', 'Basis', 'n'], ['oi', 'OI', 'n'], ['oi_chg', 'OI change', 'n'], ['oi_add_value', 'Money added', 'n'], ['buildup', 'Build-up', 's']];
  function renderTable() {
    const list = rows().slice();
    const k = ui.sort, dir = ui.dir;
    list.sort((a, b) => {
      const va = a[k], vb = b[k];
      if (va == null && vb == null) return 0;
      if (va == null) return 1;
      if (vb == null) return -1;
      if (k === 'oi_chg' || k === 'oi_add_value') return dir * (Math.abs(va) - Math.abs(vb)) || dir * (va - vb);
      return typeof va === 'string' ? dir * va.localeCompare(vb) : dir * (va - vb);
    });
    const shown = list.slice(0, 300);
    $('#fu-table').innerHTML = `<thead><tr>${COLS.map(([c, l, t]) => `<th class="${t === 'n' ? 'r' : ''}${c === k ? ' sorted' : ''}" data-c="${c}" aria-sort="${c === k ? (dir > 0 ? 'ascending' : 'descending') : 'none'}"><button type="button">${l}${c === k ? (dir > 0 ? ' ▲' : ' ▼') : ''}</button></th>`).join('')}</tr></thead><tbody>` +
      shown.map((r) => `<tr class="${r.sym === ui.picked ? 'on' : ''}" data-sym="${esc(r.sym)}">
        <td><b>${esc(r.sym)}</b></td><td class="faint">${esc(r.sector)}</td><td class="r">${fmt.price(r.ltp)}</td>
        <td class="r ${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</td><td class="r">${r.fut == null ? '–' : fmt.price(r.fut)}</td>
        <td class="r">${r.basis == null ? '–' : (r.basis >= 0 ? '+' : '') + r.basis.toFixed(2) + '%'}</td>
        <td class="r">${W.compact(r.oi)}</td><td class="r ${fmt.cls(r.oi_chg)}">${fmt.pct(r.oi_chg)}</td>
        <td class="r">${r.oi_add_value == null ? '–' : (r.oi_add_value >= 0 ? '+' : '−') + W.crore(Math.abs(r.oi_add_value))}</td>
        <td>${r.buildup ? `<span class="kt ${KCLS[r.buildup]}">${esc(r.buildup)}</span>` : '<span class="faint">–</span>'}</td></tr>`).join('') + '</tbody>';
    $('#fu-all-sub').textContent = `${list.length} stocks${list.length > shown.length ? `, first ${shown.length} shown` : ''}${data.with_oi < data.count ? ` · ${data.count - data.with_oi} without futures OI yet` : ''}`;
  }
  $('#fu-table').addEventListener('click', (e) => {
    const th = e.target.closest('th[data-c]');
    if (!th) return;
    e.stopPropagation();
    const c = th.dataset.c;
    if (ui.sort === c) ui.dir = -ui.dir; else { ui.sort = c; ui.dir = (c === 'sym' || c === 'sector' || c === 'buildup') ? 1 : -1; }
    renderTable();
  }, true);

  // ---------------------------------------------------------------- data
  async function load() {
    const d = await ZS.get('/api/futures/positioning');
    data = d;
    $('#fu-sim').hidden = !d.simulated;
    $('#fu-asof').textContent = d.asof ? `as of ${W.hhmm(d.asof)} IST · ${d.with_oi} of ${d.count} stocks have futures OI` : '';
    if (ui.picked && !d.rows.some((r) => r.sym === ui.picked)) ui.picked = '';
    if (!ui.picked) {
      const first = d.rows.find((r) => (!ui.sector || r.sector === ui.sector) && r.oi_chg != null);
      if (first) ui.picked = first.sym;
    }
    renderKinds();
    renderSectors();
    renderQuad();
    renderTops();
    renderTable();
    renderStock();
    if (ui.picked && (!series || series.sym !== ui.picked || Date.now() - seriesAt > 60000)) loadStock();
  }
  const poller = ZS.poll('futures', load, () => (data && data.status && data.status.live ? 15000 : 60000));

  let raf = 0;
  if (window.ResizeObserver) {
    new ResizeObserver(() => {
      if (ZS.view() !== 'futures' || !data) return;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => { renderQuad(); renderStock(); });
    }).observe($('#fu-quad'));
  }

  ZS.views.define({
    id: 'futures',
    show(param) {
      const sector = param || '';
      if (sector !== ui.sector) {
        ui.sector = sector;
        ui.picked = '';
        series = null;
        if (data) { renderKinds(); renderSectors(); renderQuad(); renderTops(); renderTable(); }
      }
      poller.now();
    },
    hide() { poller.stop(); tip.hidden = true; },
  });
})();
