/* Calendar page: this month and next with expiries and NSE holidays, plus the full lists. */
(function () {
  'use strict';

  const ZS = window.ZS;
  const W = ZS.widgets;
  const { esc } = ZS;
  const root = document.querySelector('.view[data-view="calendar"]');
  const NAMES = { NIFTY: 'NIFTY', BANKNIFTY: 'BANK NIFTY', FINNIFTY: 'FIN NIFTY', MIDCPNIFTY: 'MIDCAP SELECT', STOCKS: 'Stock F&O' };
  const monthFmt = new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' });
  let cal = null;

  root.innerHTML = `
    <div class="pg-head">
      <h1>Market calendar</h1>
      <span class="pill sim" id="cal-sim" hidden title="Demo expiries follow a simple rule, not the exchange's list">Simulated</span>
      <span class="sub" id="cal-status"></span>
    </div>
    <div class="cal-months" id="cal-months"></div>
    <div class="ov-row two">
      <section class="card pad" aria-labelledby="cal-ex-h">
        <div class="card-head"><h2 id="cal-ex-h">Upcoming expiries</h2><span class="sub">from the exchange's contract list</span></div>
        <div id="cal-ex"></div>
      </section>
      <section class="card pad" aria-labelledby="cal-hol-h">
        <div class="card-head"><h2 id="cal-hol-h">NSE trading holidays</h2><span class="sub">weekday closures</span></div>
        <p class="note warn" id="cal-hol-miss" hidden></p>
        <ol class="hol-list" id="cal-hol"></ol>
      </section>
    </div>
    <p class="note">Expiry dates come from the instruments Upstox lists each morning, so a date the exchange moves shows up here the next day.
      Holidays are NSE's published list; check NSE's circulars for late changes.</p>`;

  const $ = (s) => root.querySelector(s);

  function eventsByDate() {
    const by = {};
    const add = (d, e) => { (by[d] = by[d] || []).push(e); };
    Object.entries(cal.expiries || {}).forEach(([k, list]) => list.forEach((e) => add(e.date, { cls: 'exp', text: `${NAMES[k] || k}${e.monthly ? ' (monthly)' : ''}` })));
    (cal.holidays || []).forEach((h) => add(h.date, { cls: 'hol', text: h.name }));
    return by;
  }

  function month(year, mon, by) {
    // mon: 0-11. Weeks start on Monday.
    const first = new Date(Date.UTC(year, mon, 1));
    const days = new Date(Date.UTC(year, mon + 1, 0)).getUTCDate();
    const lead = (first.getUTCDay() + 6) % 7;
    let cells = '';
    for (let i = 0; i < lead; i++) cells += '<div class="cd blank"></div>';
    for (let d = 1; d <= days; d++) {
      const iso = `${year}-${String(mon + 1).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
      const dow = (lead + d - 1) % 7;
      const ev = by[iso] || [];
      const cls = ['cd'];
      if (dow >= 5) cls.push('wkend');
      if (iso === cal.today) cls.push('today');
      if (iso < cal.today) cls.push('past');
      if (ev.some((e) => e.cls === 'hol')) cls.push('hol');
      if (ev.some((e) => e.cls === 'exp')) cls.push('exp');
      const title = ev.map((e) => e.text).join(' · ');
      cells += `<div class="${cls.join(' ')}"${title ? ` title="${esc(title)}"` : ''}><span class="dn-num">${d}</span>` +
        ev.slice(0, 2).map((e) => `<span class="ev ${e.cls}">${esc(e.text)}</span>`).join('') +
        (ev.length > 2 ? `<span class="ev more">+${ev.length - 2}</span>` : '') + '</div>';
    }
    return `<section class="card pad cal-month"><h2>${monthFmt.format(first)}</h2>
      <div class="cal-grid"><span>Mon</span><span>Tue</span><span>Wed</span><span>Thu</span><span>Fri</span><span>Sat</span><span>Sun</span>${cells}</div></section>`;
  }

  function render() {
    const [y, m] = cal.today.split('-').map(Number);
    const by = eventsByDate();
    const next = m === 12 ? [y + 1, 0] : [y, m];
    $('#cal-months').innerHTML = month(y, m - 1, by) + month(next[0], next[1], by);
    $('#cal-sim').hidden = !cal.simulated;
    const st = cal.status || {};
    const session = cal.next_session === cal.today ? 'trading today' : `next trading day ${W.day(cal.next_session)}`;
    $('#cal-status').textContent = `${st.label || ''} · ${session}`;
    const missing = [y, next[0]].filter((yr, i, a) => a.indexOf(yr) === i && !(cal.holiday_years || []).includes(yr));
    $('#cal-hol-miss').hidden = !missing.length;
    $('#cal-hol-miss').textContent = missing.length
      ? `NSE's ${missing.join(' and ')} holiday list isn't in ZoneScope yet, so those holidays aren't marked. Expiry dates still come from the exchange.` : '';
    const ex = cal.expiries || {};
    $('#cal-ex').innerHTML = Object.keys(ex).length
      ? `<table class="ex-table"><tbody>${Object.entries(ex).map(([k, list]) => `<tr><th>${esc(NAMES[k] || k)}</th><td>${
        list.map((e) => {
          const d = W.daysUntil(e.date, cal.today);
          return `<span class="exd${e.monthly ? ' mon' : ''}" title="${e.monthly ? 'Monthly contract' : 'Weekly contract'}">${W.day(e.date)}<small>${d === 0 ? 'today' : d === 1 ? 'tomorrow' : 'in ' + d + 'd'}</small></span>`;
        }).join('')}</td></tr>`).join('')}</tbody></table>`
      : `<p class="muted">${esc(cal.reason || 'Expiries load with the instrument list.')}</p>`;
    $('#cal-hol').innerHTML = (cal.holidays || []).map((h) =>
      `<li class="${h.past ? 'past' : ''}"><span>${W.day(h.date)}</span><b>${esc(h.name)}</b></li>`).join('');
  }

  async function load() {
    cal = await ZS.get('/api/calendar');
    render();
  }
  const poller = ZS.poll('calendar', load, 10 * 60 * 1000);
  ZS.views.define({ id: 'calendar', show() { poller.now(); }, hide() { poller.stop(); } });
})();
