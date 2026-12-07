/* ZoneScope page: live board over Server-Sent Events, plus the stock focus panel. */
(function () {
  'use strict';

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const timeFmt = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', hour12: false });
  const dateFmt = new Intl.DateTimeFormat('en-IN', { timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short' });
  const fmt = {
    price: (v) => v == null ? '–' : v.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    pct: (v) => v == null ? '–' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v).toFixed(2) + '%',
    num: (v, d = 2) => v == null ? '–' : (v < 0 ? '−' : '') + Math.abs(v).toFixed(d),
    cls: (v) => v > 0 ? 'up' : v < 0 ? 'dn' : '',
    hhmm: (t) => timeFmt.format(new Date(t * 1000)),
  };

  const ZS = window.ZS;
  const state = { snap: null, selected: null, detail: null, inflight: false, pending: false };
  const chart = new window.ZoneChart($('#chart'), $('#tip'));

  // ------------------------------------------------------------------ theme
  $('#theme').addEventListener('click', () => {
    const next = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem('zs-theme', next); } catch (e) { /* private mode */ }
    chart.draw();
    if (state.snap) renderStrip(state.snap);
  });

  // ------------------------------------------------------------------ data
  function connect() {
    fetch('/api/snapshot').then((r) => r.json()).then(onSnapshot).catch(() => {});
    const es = new EventSource('/api/stream');
    es.onmessage = (e) => { try { onSnapshot(JSON.parse(e.data)); } catch (err) { console.error(err); } };
    es.onerror = () => setStatus({ state: 'down', label: 'Reconnecting…' });
  }

  function onSnapshot(s) {
    state.snap = s;
    renderHeader(s);
    renderPicture(s);
    renderBoard('bull', s.bullish, s.counts.bullish);
    renderBoard('bear', s.bearish, s.counts.bearish);
    renderSectors(s);
    renderSymbols(s);
    if (!state.selected) {
      const first = s.picks.bullish[0] || s.picks.bearish[0] || (s.bullish[0] && s.bullish[0].symbol) || (s.bearish[0] && s.bearish[0].symbol);
      if (first) select(first, false);
    } else if (ZS.view() === 'board') {
      loadDetail();
    }
    document.dispatchEvent(new CustomEvent('zs:snapshot', { detail: s }));
  }

  function loadDetail() {
    const sym = state.selected;
    if (!sym) return;
    if (state.inflight) { state.pending = true; return; }
    state.inflight = true;
    fetch('/api/stock/' + encodeURIComponent(sym))
      .then((r) => r.ok ? r.json() : null)
      .then((d) => {
        if (d && d.symbol === state.selected) {
          state.detail = d;
          chart.setData(d);
          renderFocus(d);
        }
      })
      .catch(() => {})
      .finally(() => {
        state.inflight = false;
        if (state.pending) { state.pending = false; loadDetail(); }
      });
  }

  function select(sym, scroll = true) {
    if (!sym) return;
    state.selected = sym;
    document.querySelectorAll('.rows li').forEach((li) => li.classList.toggle('sel', li.dataset.sym === sym));
    document.querySelectorAll('.cells i').forEach((c) => c.classList.toggle('sel', c.dataset.sym === sym));
    if (state.snap) renderStrip(state.snap);
    loadDetail();
    if (scroll && window.matchMedia('(max-width: 1180px)').matches) {
      $('#focus').scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  }

  // ------------------------------------------------------------------ header
  function setStatus(st) {
    const el = $('#status');
    el.className = 'status ' + (st.state === 'open' ? 'live' : st.state === 'demo' ? (st.live ? 'demo' : 'closed') : st.state === 'down' ? 'down' : 'closed');
    $('#status-label').textContent = st.label;
  }

  function renderHeader(s) {
    const st = Object.assign({}, s.status || {});
    if (st.state && st.state !== 'open' && st.state !== 'demo' && s.session_date) {
      const d = new Date(s.session_date + 'T12:00:00+05:30');
      st.label = `${st.label} · showing ${dateFmt.format(d)}`;
    }
    setStatus(st);
    $('#clock').textContent = s.asof_label ? s.asof_label.slice(0, 5) + ' IST' : '--:--';
    const byId = {};
    (s.indices || []).forEach((ix) => { byId[ix.id] = ix; });
    if (!byId.NIFTY && s.index) byId.NIFTY = Object.assign({ id: 'NIFTY' }, s.index);
    $('#index').innerHTML = [['NIFTY', 'NIFTY'], ['BANKNIFTY', 'BANK'], ['VIX', 'VIX']]
      .filter(([id]) => byId[id] && byId[id].ltp)
      .map(([id, label]) => {
        const ix = byId[id];
        return `<a class="chip" href="#overview" title="${esc(ix.name)}"><span class="k">${label}</span><b>${fmt.price(ix.ltp)}</b> <span class="${fmt.cls(ix.chg)}">${fmt.pct(ix.chg)}</span></a>`;
      }).join('') || '<span class="chip"><span class="k">NIFTY</span><b>–</b></span>';
    const ld = s.loading || {};
    const loadingEl = $('#loading');
    loadingEl.hidden = !(ld.total && ld.done < ld.total);
    loadingEl.querySelector('b').textContent = `${ld.done}/${ld.total}`;
    const notes = s.notes || [];
    const box = $('#notes');
    box.hidden = !notes.length;
    const relogin = s.site === 'public' ? '<a href="/auth/upstox/login">Log in with Upstox</a>' : '<a href="/auth/kite/login">Log in to Kite</a>';
    box.innerHTML = notes.map((n) => `<span>${esc(n.text)}</span>${n.login ? relogin : ''}`).join('');
    $('#demo-note').hidden = s.mode !== 'demo';
    const live = s.mode === 'upstox';
    $('#conn').classList.toggle('on', live);
    $('#conn-label').textContent = live ? 'Upstox connected' : s.mode === 'kite' ? 'Kite'
      : s.site === 'public' ? 'Log in with Upstox' : 'Connect Upstox';
    $('#bull-sub').textContent = `top ${s.settings.board_size} of ${s.counts.bullish}`;
    $('#bear-sub').textContent = `top ${s.settings.board_size} of ${s.counts.bearish}`;
  }

  // ------------------------------------------------------------------ market picture
  function renderPicture(s) {
    $('#n-bull').textContent = `▲ ${s.counts.bullish} bullish`;
    $('#n-bear').textContent = `▼ ${s.counts.bearish} bearish`;
    const call = (r, label) => r ? `${label} <b>${esc(r.name)}</b> <span class="${fmt.cls(r.avg)}">${fmt.pct(r.avg)}</span>` : '';
    $('#lagging').innerHTML = call(s.lagging, 'Lagging');
    $('#leading').innerHTML = call(s.leading, 'Leading');
    const b = s.breadth;
    const tot = Math.max(1, b.advancing + b.declining);
    $('#b-adv').style.width = (100 * b.advancing / tot) + '%';
    $('#b-dec').style.width = (100 * b.declining / tot) + '%';
    $('#b-adv-l').textContent = `Advancing ${b.advancing}`;
    $('#b-dec-l').textContent = `Declining ${b.declining}${b.unchanged ? ' · unchanged ' + b.unchanged : ''}`;
    renderStrip(s);
  }

  function renderStrip(s) {
    const box = $('#strip');
    const W = box.clientWidth || 800, H = box.clientHeight || 150;
    const mid = H / 2;
    const pts = s.strip.slice().sort((a, b) => Math.abs(a.c) - Math.abs(b.c));
    // Scale to the 97th percentile so a couple of news-driven outliers don't squash
    // the rest; anything beyond sits pinned at the edge.
    const abs = pts.map((p) => Math.abs(p.c));
    const robust = abs.length ? abs[Math.min(abs.length - 1, Math.floor(abs.length * 0.97))] : 1;
    const M = Math.max(1, Math.ceil(robust * 1.15 * 2) / 2);
    const padX = 16;
    const x = (c) => padX + (Math.max(-M, Math.min(M, c)) + M) / (2 * M) * (W - 2 * padX);
    const binW = 8;
    const stacks = { bull: {}, bear: {} };
    const placed = pts.map((p) => {
      const side = p.side === 'bear' ? 'bear' : 'bull';
      const bin = Math.round(x(p.c) / binW);
      const k = stacks[side][bin] = (stacks[side][bin] || 0) + 1;
      return { p, side, bin, k };
    });
    const maxStack = Math.max(1, ...Object.values(stacks.bull), ...Object.values(stacks.bear));
    const gap = Math.min(7.5, (mid - 14) / maxStack);
    const ticks = [-M, -M / 2, 0, M / 2, M];
    let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Every F&amp;O stock by its move today">`;
    svg += `<line class="axis" x1="${padX}" x2="${W - padX}" y1="${mid}" y2="${mid}"/>`;
    for (const t of ticks) {
      const tx = x(t);
      svg += `<line class="axis" x1="${tx}" x2="${tx}" y1="${mid - 3}" y2="${mid + 3}"/>`;
      const edge = Math.abs(t) === M ? (t < 0 ? '≤ ' : '≥ ') : '';
      svg += `<text class="tick" x="${tx}" y="${H - 2}" text-anchor="middle">${t === 0 ? '0%' : edge + fmt.pct(t).replace('.00', '')}</text>`;
    }
    for (const { p, side, bin, k } of placed) {
      const cx = bin * binW;
      const cy = side === 'bull' ? mid - 6 - (k - 1) * gap : mid + 6 + (k - 1) * gap;
      const cls = [side, p.b ? '' : 'dim', p.pk ? 'pk' : '', p.er ? 'er' : '', p.s === state.selected ? 'sel' : ''].join(' ');
      svg += `<circle class="${cls}" cx="${cx}" cy="${cy.toFixed(1)}" r="3.2" data-sym="${esc(p.s)}"><title>${esc(p.s)} ${fmt.pct(p.c)}</title></circle>`;
    }
    svg += '</svg>';
    box.innerHTML = svg;
  }
  $('#strip').addEventListener('click', (e) => { const sym = e.target.getAttribute && e.target.getAttribute('data-sym'); if (sym) select(sym); });
  window.addEventListener('resize', () => state.snap && renderStrip(state.snap));

  // ------------------------------------------------------------------ boards
  function renderBoard(side, rows, total) {
    const el = $(side === 'bull' ? '#bull-rows' : '#bear-rows');
    if (!rows.length) {
      el.innerHTML = `<li class="empty" style="display:block;cursor:default">${state.snap && state.snap.loading && state.snap.loading.total ? 'Loading…' : 'No stocks on this side yet.'}</li>`;
      return;
    }
    const maxS = Math.max(...rows.map((r) => Math.abs(r.strength)), 0.01);
    el.innerHTML = rows.map((r) => {
      let delta = '';
      if (r.entered) delta = '<span class="dl n">new</span>';
      else if (r.rank_change > 0) delta = `<span class="dl u">▲${r.rank_change}</span>`;
      else if (r.rank_change < 0) delta = `<span class="dl d">▼${-r.rank_change}</span>`;
      const tags = (r.pick ? '<span class="tag pk">PICK</span>' : '') + (r.event_risk ? '<span class="tag er">RISK</span>' : '');
      const cls = [r.pick ? 'pick' : '', r.entered ? 'fresh' : '', r.symbol === state.selected ? 'sel' : ''].join(' ');
      return `<li class="${cls}" data-sym="${esc(r.symbol)}" title="${esc(r.rule)}">
        <span class="rk">${r.rank}</span>${delta || '<span></span>'}
        <span class="nm"><b>${esc(r.symbol)}</b><small>${tags}${esc(r.sector)}</small></span>
        <span class="ch ${fmt.cls(r.chg)}">${fmt.pct(r.chg)}</span>
        <span class="sbar" title="Strength ${fmt.num(r.strength)}"><i style="width:${(100 * Math.abs(r.strength) / maxS).toFixed(1)}%"></i></span>
        <span class="cv">${r.conv}</span>
      </li>`;
    }).join('');
  }
  for (const id of ['#bull-rows', '#bear-rows']) {
    $(id).addEventListener('click', (e) => { const li = e.target.closest('li[data-sym]'); if (li) select(li.dataset.sym); });
  }

  function boardOrder() {
    const s = state.snap;
    return s ? s.bullish.map((r) => r.symbol).concat(s.bearish.map((r) => r.symbol)) : [];
  }
  function step(dir) {
    const list = boardOrder();
    if (!list.length) return;
    const i = list.indexOf(state.selected);
    const j = i < 0 ? 0 : (i + dir + list.length) % list.length;
    select(list[j], false);
  }
  $('#prev').addEventListener('click', () => step(-1));
  $('#next').addEventListener('click', () => step(1));
  document.addEventListener('keydown', (e) => {
    if (e.target.matches('input, textarea')) return;
    if (e.key === 'ArrowDown' || e.key === 'j') { step(1); e.preventDefault(); }
    if (e.key === 'ArrowUp' || e.key === 'k') { step(-1); e.preventDefault(); }
  });

  // ------------------------------------------------------------------ search
  let symbolsKey = '';
  function renderSymbols(s) {
    const syms = s.strip.map((p) => p.s).sort();
    const key = syms.join(',');
    if (key === symbolsKey) return;
    symbolsKey = key;
    $('#symbols').innerHTML = syms.map((x) => `<option value="${esc(x)}">`).join('');
  }
  const search = $('#search');
  function trySearch() {
    const v = search.value.trim().toUpperCase();
    if (state.snap && state.snap.strip.some((p) => p.s === v)) { select(v, false); search.value = ''; search.blur(); }
  }
  search.addEventListener('change', trySearch);
  search.addEventListener('keydown', (e) => { if (e.key === 'Enter') trySearch(); });

  // ------------------------------------------------------------------ sectors
  function renderSectors(s) {
    const maxAvg = Math.max(0.5, ...s.sectors.map((r) => Math.abs(r.avg)));
    const maxCell = Math.max(1, ...s.sectors.flatMap((r) => r.cells.map((c) => Math.abs(c[1]))));
    $('#sector-rows').innerHTML = s.sectors.map((r) => {
      const w = 50 * Math.abs(r.avg) / maxAvg;
      const bar = r.avg >= 0
        ? `left:50%;width:${w}%;background:var(--bull)` : `left:${50 - w}%;width:${w}%;background:var(--bear)`;
      const cells = r.cells.map(([sym, c]) => {
        const a = 0.4 + 0.6 * Math.min(1, Math.abs(c) / maxCell);
        const color = c >= 0 ? 'var(--bull)' : 'var(--bear)';
        return `<i data-sym="${esc(sym)}" class="${sym === state.selected ? 'sel' : ''}" style="background:${color};opacity:${a.toFixed(2)}" title="${esc(sym)} ${fmt.pct(c)}"></i>`;
      }).join('');
      return `<div class="sec-row"><span class="name">${esc(r.name)}</span><span class="avg ${fmt.cls(r.avg)}">${fmt.pct(r.avg)}</span>
        <span class="bar"><i style="${bar}"></i></span><span class="cells">${cells}</span><span class="part">${r.up}/${r.n} up</span></div>`;
    }).join('');
  }
  $('#sector-rows').addEventListener('click', (e) => { const sym = e.target.dataset && e.target.dataset.sym; if (sym) select(sym); });

  // ------------------------------------------------------------------ focus panel
  function stat(k, v, sub, wide) {
    return `<div class="stat${wide ? ' wide' : ''}"><div class="k">${k}</div><div class="v">${v}</div>${sub ? `<div class="s">${sub}</div>` : ''}</div>`;
  }

  function renderFocus(d) {
    const r = d.row, S = d.setup;
    $('#f-sym').textContent = d.symbol;
    $('#f-sector').textContent = d.sector;
    $('#f-ltp').textContent = fmt.price(r.ltp);
    const chg = $('#f-chg');
    chg.textContent = fmt.pct(r.chg);
    chg.className = 'chg ' + fmt.cls(r.chg);
    const rule = $('#f-rule');
    rule.textContent = r.rule || (r.side ? '' : 'FLAT');
    rule.className = 'rule' + (r.pick ? ' pick' : r.event_risk ? ' er' : '');
    rule.hidden = !rule.textContent;

    if (!r.ready) {
      $('#stats').innerHTML = '<div class="note-box stat wide">Waiting for this stock’s history and first prices.</div>';
      return;
    }
    const sideWord = r.side === 'bull' ? 'bullish' : r.side === 'bear' ? 'bearish' : '';
    let html = '';
    html += stat('Rank', r.rank ? `#${r.rank} <span class="hint">of ${r.side_n} ${sideWord}</span>` : '–',
      `p${r.p.toFixed(1)} of the whole board${r.side === 'bear' ? ' (strongest bearish sit near p0)' : ''}`);
    html += stat('Strength', `<span class="${fmt.cls(r.strength)}">${fmt.num(r.strength)}</span>`,
      `moved ${fmt.num(r.move_adr)} ADR from the open · efficiency ${fmt.num(r.eff)} · ADR ${fmt.num(r.adr)}%`);

    if (S) {
      const formed = fmt.hhmm(S.formed_t);
      const retest = S.retests === 0 ? 'untested' : S.retests === 1 ? '1 retest' : `${S.retests} retests`;
      html += stat('Zone · Z', fmt.price(S.z), `block ${fmt.price(S.block_bottom)}–${fmt.price(S.block_top)} · formed ${formed} after breaking the ${esc(S.broke)} · ${retest}`);
      html += stat('Stop', fmt.price(S.stop), `risk ${fmt.price(S.risk)} per share from Z`);
      html += stat('T1', fmt.price(S.t1) + (S.t1_proj ? '*' : ''), esc(S.t1_kind) + (S.t1_proj ? ' · no liquidity in range, projected from ADR' : ''));
      html += stat('T2', fmt.price(S.t2) + (S.t2_proj ? '*' : ''), esc(S.t2_kind));
      html += stat('R:R', S.rr != null ? `1 : ${S.rr.toFixed(1)}` : '–', 'room from Z to T2 against risk from Z to stop');
      let where;
      if (S.state === 'in zone') where = 'Price is inside the block';
      else if (S.state === 'above zone' || S.state === 'below zone') where = `${S.dist_atr.toFixed(1)} ATR ${S.state === 'above zone' ? 'above' : 'below'} the block (${fmt.pct(S.dist_pct)} from Z)`;
      else where = `Price is through the block by ${S.dist_atr.toFixed(1)} ATR; a 5-minute close past the stop ends it`;
      const hint = S.dist_atr > 1.5 && (S.state === 'above zone' || S.state === 'below zone') ? 'Far from the zone: chasing worsens R:R. Wait for a retest.' : '';
      html += stat('Price vs zone', where, hint);
    } else {
      const why = r.event_risk ? `Event risk: today's fall is unusually large for this stock, so no levels are drawn.`
        : r.side ? `No intact ${sideWord} order block yet. Blocks need a 5-minute close through a swing or the opening range, with a forceful move.`
        : 'Flat: no direction yet.';
      html += stat('Setup', 'None', why, true);
    }
    html += stat('VWAP', r.vwap ? fmt.price(r.vwap) : '–', r.vwap_side ? `price is ${r.vwap_side} VWAP` : '');
    html += stat('Futures OI', r.buildup ? esc(r.buildup) : '–', r.oi_chg != null ? `OI ${fmt.pct(r.oi_chg)} vs previous session` : 'no OI data');
    const a = r.alignment || {};
    const chk = (ok, label) => `<span class="${ok ? 'ok' : 'no'}">${ok ? '✓' : '✗'} ${label}</span>`;
    if (r.side) {
      html += stat('Alignment', `${r.align_n}/4 agree`, `<div class="checks">${chk(a.board, 'Top ' + state.snap.settings.board_size)}${chk(a.sector, 'Sector')}${chk(a.breadth, 'Breadth')}${chk(a.vwap, 'VWAP')}</div>`);
    }
    html += stat('Conviction', `${r.conv}`, 'rank, clean path, VWAP, OI, sector and breadth, 0–99');
    $('#stats').innerHTML = html;
  }

  // ------------------------------------------------------------------ connect a data source
  const dlg = $('#conn-dlg');
  const connMsg = (text, bad) => { const m = $('#conn-msg'); m.textContent = text; m.classList.toggle('bad', !!bad); };
  let account = { site: 'local' };
  $('#conn').addEventListener('click', () => {
    if (account.site === 'public') {     // the website: log in with Upstox, or manage the login
      if (account.logged_in) { $('#acct-msg').textContent = ''; $('#acct-dlg').showModal(); } else location.href = '/auth/upstox/login';
      return;
    }
    connMsg('');
    $('#conn-token').value = '';
    dlg.showModal();
    $('#conn-token').focus();
  });
  $('#conn-close').addEventListener('click', () => dlg.close());
  $('#conn-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const token = $('#conn-token').value.trim();
    if (!token) { connMsg('Paste the token first.', true); return; }
    const go = $('#conn-go');
    go.disabled = true;
    connMsg('Checking the token with Upstox…');
    try {
      const r = await fetch('/api/connect/upstox', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token }),
      });
      const d = await r.json().catch(() => ({}));
      if (r.ok && d.ok) {
        $('#conn-token').value = '';
        connMsg('Connected. Loading Upstox data: the board fills in over about 2 minutes.');
        setTimeout(() => dlg.close(), 1800);
      } else {
        connMsg(d.error || d.detail || 'Something went wrong. Try again.', true);
      }
    } catch (err) {
      connMsg('ZoneScope isn\'t reachable. Is it still running?', true);
    } finally {
      go.disabled = false;
    }
  });
  fetch('/api/connect').then((r) => r.json()).then((c) => {
    account = c;
    if (c.site === 'public') {
      $('#conn-label').textContent = c.logged_in ? 'Upstox connected' : 'Log in with Upstox';
      $('#acct-who').textContent = c.name ? `You're logged in with Upstox as ${c.name}.` : 'You\'re logged in with Upstox.';
    } else if (!c.local) {
      $('#conn').hidden = true;   // only the computer running ZoneScope can change the data source
    } else if (new URLSearchParams(location.search).has('connect')) {   // a link that opens the token box directly
      dlg.showModal();
      $('#conn-token').focus();
    }
  }).catch(() => {});
  $('#acct-close').addEventListener('click', () => $('#acct-dlg').close());
  $('#acct-out').addEventListener('click', async () => {
    $('#acct-out').disabled = true;
    try {
      await fetch('/auth/logout', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      location.href = '/';
    } catch (err) {
      $('#acct-msg').textContent = 'Couldn\'t reach ZoneScope. Try again.';
      $('#acct-out').disabled = false;
    }
  });
  $('#conn-demo').addEventListener('click', async () => {
    await fetch('/api/connect/demo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
    dlg.close();
  });

  // ------------------------------------------------------------------ the Board page
  ZS.views.define({
    id: 'board',
    show(param) {
      if (param && param.toUpperCase() !== state.selected) select(param.toUpperCase(), false);
      chart.draw();
      if (state.snap) renderStrip(state.snap);
      loadDetail();
    },
  });

  // shared with funnel.js and the other pages
  Object.assign(window.ZS, {
    fmt, esc,
    snap: () => state.snap,
    open(sym) {
      if (ZS.view() !== 'board') location.hash = '#board';
      select(sym, false);
      window.scrollTo({ top: 0 });
    },
  });

  connect();
})();
