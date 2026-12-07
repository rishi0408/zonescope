/* ZoneScope pages: the left menu, #page/param links, and scripts loaded the first time a page opens. */
(function () {
  'use strict';

  const ZS = window.ZS = window.ZS || {};
  const DEFAULT = 'overview';
  const views = new Map();          // id -> { id, src, show(param), hide(), loading }
  let current = null;
  let param = '';

  // Every page the menu links to is known up front, even before its script loads.
  document.querySelectorAll('.rail a[data-view]').forEach((a) => {
    views.set(a.dataset.view, { id: a.dataset.view, src: a.dataset.src || null });
  });

  function parse() {
    const raw = decodeURIComponent(location.hash.replace(/^#/, ''));
    const i = raw.indexOf('/');
    const id = (i < 0 ? raw : raw.slice(0, i)).toLowerCase();
    return { id: views.has(id) ? id : DEFAULT, param: i < 0 ? '' : raw.slice(i + 1) };
  }

  function load(v) {
    if (!v.src || v.loading) return;
    v.loading = true;
    const s = document.createElement('script');
    s.src = v.src;
    s.onerror = () => { v.loading = false; console.error('Could not load', v.src); };
    document.body.appendChild(s);
  }

  function route() {
    const next = parse();
    const prev = current;
    if (prev && prev !== next.id) {
      const pv = views.get(prev);
      if (pv && pv.hide) { try { pv.hide(); } catch (e) { console.error(e); } }
    }
    current = next.id;
    param = next.param;
    document.body.dataset.view = current;
    document.querySelectorAll('.view').forEach((el) => el.classList.toggle('on', el.dataset.view === current));
    document.querySelectorAll('.rail a[data-view]').forEach((a) => {
      const on = a.dataset.view === current;
      a.classList.toggle('on', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    const title = document.querySelector(`.rail a[data-view="${current}"] .lbl`);
    document.title = title && current !== DEFAULT ? `${title.textContent} · ZoneScope` : 'ZoneScope';
    closeDrawer();
    const v = views.get(current);
    if (v.show) { try { v.show(param, prev !== current); } catch (e) { console.error(e); } } else load(v);
    document.dispatchEvent(new CustomEvent('zs:view', { detail: current }));
  }

  ZS.view = () => current;
  ZS.param = () => param;
  ZS.go = (id, p) => { location.hash = '#' + id + (p ? '/' + encodeURIComponent(p) : ''); };
  ZS.views = {
    /** A page registers itself: { id, show(param, entering), hide() }. */
    define(def) {
      const v = Object.assign(views.get(def.id) || {}, def);
      views.set(def.id, v);
      if (current === def.id && v.show) { try { v.show(param, true); } catch (e) { console.error(e); } }
    },
  };

  /**
   * Run fn every `ms` while page `id` is open and the browser tab is visible.
   * Never overlaps itself; returns { now(), stop() }.
   */
  ZS.poll = function (id, fn, ms) {
    let timer = null;
    let busy = false;
    const due = () => current === id && !document.hidden;
    async function tick() {
      clearTimeout(timer);
      timer = null;
      if (!due()) return;
      if (!busy) {
        busy = true;
        try { await fn(); } catch (e) { console.error(e); } finally { busy = false; }
      }
      if (due()) timer = setTimeout(tick, typeof ms === 'function' ? ms() : ms);
    }
    document.addEventListener('visibilitychange', () => { if (due() && !timer) tick(); });
    return { now: tick, stop() { clearTimeout(timer); timer = null; } };
  };

  /** GET JSON; throws on an HTTP error with the server's message. */
  ZS.get = async function (url) {
    const r = await fetch(url, { headers: { Accept: 'application/json' } });
    if (!r.ok) {
      let msg = r.statusText;
      try { msg = (await r.json()).detail || msg; } catch (e) { /* not JSON */ }
      throw new Error(msg);
    }
    return r.json();
  };

  // ---------------------------------------------------------------- menu: rail and phone drawer
  const body = document.body;
  try { if (localStorage.getItem('zs-rail') === 'mini') body.classList.add('rail-mini'); } catch (e) { /* private mode */ }
  function closeDrawer() { body.classList.remove('drawer-open'); }
  const menuBtn = document.getElementById('menu-btn');
  if (menuBtn) menuBtn.addEventListener('click', () => body.classList.toggle('drawer-open'));
  const scrim = document.getElementById('scrim');
  if (scrim) scrim.addEventListener('click', closeDrawer);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });
  const mini = document.getElementById('rail-mini');
  if (mini) {
    mini.addEventListener('click', () => {
      const on = body.classList.toggle('rail-mini');
      mini.setAttribute('aria-pressed', String(on));
      try { localStorage.setItem('zs-rail', on ? 'mini' : 'full'); } catch (e) { /* private mode */ }
      window.dispatchEvent(new Event('resize'));      // charts redraw at the new width
    });
  }

  window.addEventListener('hashchange', route);
  // app.js and funnel.js register their pages first; route once everything has loaded.
  document.addEventListener('DOMContentLoaded', route);
})();
