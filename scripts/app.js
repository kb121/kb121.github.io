/* =========================================================================
   app.js: shared behaviour for every page of hzhuang.org (vanilla JS)
   Entrance, language, appearance (light / dark / system), site menu,
   section highlighting, reading progress, note table of contents.

   The inline script in <head> has already set <html lang>, data-theme and the
   class "js" before the first paint. This file keeps them up to date.
   It fires "langchange" and "themechange" on document for other scripts.
   ========================================================================= */

(function () {
  'use strict';

  const root = document.documentElement;
  root.classList.add('js');

  const media = (q) => (window.matchMedia ? window.matchMedia(q) : { matches: false });
  const supportsReducedMotion = media('(prefers-reduced-motion: reduce)').matches;
  const rAF = window.requestAnimationFrame || ((cb) => setTimeout(cb, 16));

  // Storage can throw (blocked cookies, private modes): never let that stop the page.
  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (_) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch (_) {} },
  };

  // ----- 1. Entrance (first, so content never waits for anything below) -----
  const revealEls = document.querySelectorAll('.reveal, .reveal-stagger');
  if ('IntersectionObserver' in window) {
    const reveal = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          entry.target.classList.add('is-in');
          reveal.unobserve(entry.target);
        });
      },
      { rootMargin: '0px 0px -8% 0px', threshold: 0 }
    );
    revealEls.forEach((el) => reveal.observe(el));
  } else {
    revealEls.forEach((el) => el.classList.add('is-in'));
  }

  // ----- 2. Language (zh / en) -----
  const lang = () => (root.lang === 'en' ? 'en' : 'zh');

  // aria-labels that follow the page language
  const labels = [];
  function bilingualLabel(el, zh, en) {
    const entry = labels.find((l) => l.el === el) || labels[labels.push({ el }) - 1];
    entry.zh = zh;
    entry.en = en;
    el.setAttribute('aria-label', entry[lang()]);
  }
  const both = (zh, en) =>
    '<span lang="zh-CN" class="i18n-zh">' + zh + '</span><span lang="en" class="i18n-en">' + en + '</span>';

  // Strings that live in attributes (title, meta tags, placeholders): data-zh / data-en
  function syncAttrI18n() {
    const l = lang();
    document.querySelectorAll('[data-zh][data-en]').forEach((el) => {
      const value = el.getAttribute('data-' + l);
      if (el.tagName === 'META') el.setAttribute('content', value);
      else if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') el.setAttribute('placeholder', value);
      else el.textContent = value;
    });
    labels.forEach((entry) => entry.el.setAttribute('aria-label', entry[l]));
  }

  function setLang(next) {
    root.lang = next === 'en' ? 'en' : 'zh-CN';
    syncAttrI18n();
    document.dispatchEvent(new CustomEvent('langchange', { detail: lang() }));
  }

  syncAttrI18n();

  const langBtn = document.querySelector('[data-lang-toggle]');
  if (langBtn) {
    bilingualLabel(langBtn, '语言:中文,切换到 English', 'Language: English, switch to 中文');
    langBtn.addEventListener('click', () => {
      const next = lang() === 'en' ? 'zh' : 'en';
      setLang(next);
      store.set('lang', next);
      try {
        const u = new URL(location.href);
        if (next === 'en') u.searchParams.set('lang', 'en');
        else u.searchParams.delete('lang');
        history.replaceState(history.state, '', u);
      } catch (_) {}
    });
  }

  // ----- 3. Appearance: light (default) / dark / system -----
  const THEMES = {
    light: { icon: 'fa-sun', zh: '浅色', en: 'Light' },
    dark: { icon: 'fa-moon', zh: '深色', en: 'Dark' },
    system: { icon: 'fa-adjust', zh: '跟随系统', en: 'System' },
  };
  const systemDark = media('(prefers-color-scheme: dark)');
  const themeBtn = document.querySelector('[data-theme-toggle]');
  const themeItems = [];
  let theme = 'light';

  function readTheme() {
    const saved = store.get('theme');
    return THEMES[saved] ? saved : 'light';
  }

  function applyTheme(next) {
    theme = next;
    const value = theme === 'dark' || (theme === 'system' && systemDark.matches) ? 'dark' : 'light';
    const changed = root.getAttribute('data-theme') !== value;
    root.setAttribute('data-theme', value);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', value === 'dark' ? '#070817' : '#f6f7fb');
    const t = THEMES[theme];
    if (themeBtn) {
      themeBtn.innerHTML = '<i class="fas ' + t.icon + '" aria-hidden="true"></i>';
      bilingualLabel(themeBtn, '外观:' + t.zh, 'Appearance: ' + t.en);
    }
    themeItems.forEach((b) => b.setAttribute('aria-checked', String(b.dataset.themeValue === theme)));
    if (changed) document.dispatchEvent(new CustomEvent('themechange', { detail: value }));
  }

  // ----- 4. Popovers: one open at a time; Escape, outside press and Tab-out close -----
  const topnav = document.querySelector('.topnav');
  let openPop = null;

  function closePop(returnFocus) {
    if (!openPop) return;
    const p = openPop;
    openPop = null;
    p.panel.classList.remove('open');
    p.btn.setAttribute('aria-expanded', 'false');
    if (returnFocus) p.btn.focus();
  }

  function makePop(btn, className, role) {
    const panel = document.createElement('div');
    const list = document.createElement('div');
    panel.className = 'pop ' + className;
    panel.id = className;
    list.className = 'pop-in';
    if (role) list.setAttribute('role', role);
    panel.appendChild(list);
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-controls', panel.id);
    const pop = { btn, panel, list };
    const items = () => [...list.querySelectorAll('a, button')];

    pop.open = (focus) => {
      closePop(false);
      openPop = pop;
      // Line the panel up with its button, but keep it inside the bar.
      const bar = topnav.getBoundingClientRect();
      const b = btn.getBoundingClientRect();
      const right = Math.max(0, Math.min(bar.right - b.right - 6, bar.width - panel.offsetWidth));
      panel.style.right = right + 'px';
      panel.style.setProperty('--ox', panel.offsetWidth - (bar.right - right - (b.left + b.width / 2)) + 'px');
      panel.classList.add('open');
      btn.setAttribute('aria-expanded', 'true');
      if (focus) {
        const all = items();
        (list.querySelector('[aria-checked="true"]') || all[focus === 'last' ? all.length - 1 : 0]).focus();
      }
    };

    btn.addEventListener('click', (e) => {
      if (openPop === pop) closePop(false);
      else pop.open(e.detail === 0 ? 'first' : null); // detail 0 = pressed with the keyboard
    });
    btn.addEventListener('keydown', (e) => {
      if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
      e.preventDefault();
      pop.open(e.key === 'ArrowUp' ? 'last' : 'first');
    });
    panel.addEventListener('keydown', (e) => {
      // Tab leaves a menu from its button, so the next control in the bar is next.
      if (e.key === 'Tab' && role === 'menu') { closePop(true); return; }
      const all = items();
      const at = all.indexOf(document.activeElement);
      const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: all.length - 1 }[e.key];
      if (to === undefined) return;
      e.preventDefault();
      all[(to + all.length) % all.length].focus();
    });
    topnav.appendChild(panel);
    return pop;
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && openPop) closePop(true);
  });
  document.addEventListener('pointerdown', (e) => {
    if (openPop && !openPop.panel.contains(e.target) && !openPop.btn.contains(e.target)) closePop(false);
  });
  document.addEventListener('focusin', (e) => {
    if (openPop && !openPop.panel.contains(e.target) && !openPop.btn.contains(e.target)) closePop(false);
  });

  // Appearance menu
  if (themeBtn && topnav) {
    themeBtn.type = 'button';
    themeBtn.setAttribute('aria-haspopup', 'menu');
    const pop = makePop(themeBtn, 'theme-menu', 'menu');
    bilingualLabel(pop.list, '外观', 'Appearance');
    Object.keys(THEMES).forEach((key) => {
      const t = THEMES[key];
      const b = document.createElement('button');
      b.type = 'button';
      b.tabIndex = -1;
      b.dataset.themeValue = key;
      b.setAttribute('role', 'menuitemradio');
      b.innerHTML =
        '<i class="fas ' + t.icon + '" aria-hidden="true"></i>' + both(t.zh, t.en) +
        '<i class="fas fa-check" aria-hidden="true"></i>';
      b.addEventListener('click', () => {
        store.set('theme', key);
        applyTheme(key);
        closePop(true);
      });
      themeItems.push(b);
      pop.list.appendChild(b);
    });
  }
  applyTheme(readTheme());

  const onSystem = () => { if (theme === 'system') applyTheme('system'); };
  if (systemDark.addEventListener) systemDark.addEventListener('change', onSystem);
  else if (systemDark.addListener) systemDark.addListener(onSystem);

  // Another tab changed a choice, or this page came back from the back/forward cache.
  function resync() {
    if (readTheme() !== theme) applyTheme(readTheme());
    const saved = store.get('lang');
    if ((saved === 'en' || saved === 'zh') && saved !== lang()) setLang(saved);
  }
  window.addEventListener('storage', (e) => {
    if (e.key === 'theme') applyTheme(readTheme());
  });
  window.addEventListener('pageshow', (e) => { if (e.persisted) resync(); });

  // ----- 5. Site menu, built from the links already in the header -----
  // Shown by CSS once the links no longer fit. Always lists Home, Notes, Apps
  // and Contact, also on pages whose bar carries fewer links.
  const navList = topnav && topnav.querySelector('nav ul');
  if (navList) {
    const brand = topnav.querySelector('.brand');
    const cta = topnav.querySelector('.nav-cta');
    const brandHref = (brand && brand.getAttribute('href')) || 'index.html';
    const onHome = brandHref.charAt(0) === '#';
    const base = brandHref.replace(/(index\.html)?(#.*)?$/, ''); // '', '../' or '/'
    const link = (href, html, from) => {
      const a = document.createElement('a');
      a.href = href;
      a.innerHTML = html;
      if (from) {
        if (from.dataset.section) a.dataset.section = from.dataset.section;
        if (from.classList.contains('active')) a.classList.add('active');
      }
      return a;
    };
    const page = (href) => new URL(href, location.href).pathname.replace(/index\.html$/, '');

    const first = [];
    const second = [];
    const seen = {};
    navList.querySelectorAll('a').forEach((a) => {
      const href = a.getAttribute('href');
      const p = page(href);
      const top = href.indexOf('#') < 0;
      if (top) seen[p] = true;
      (top && p !== page(base || './') ? second : first).push(link(href, a.innerHTML, a));
    });
    const home = page(base || './');
    if (!onHome && !seen[home]) first.unshift(link(base + 'index.html', both('首页', 'Home')));
    [['notes.html', '笔记', 'Notes'], ['apps.html', 'App', 'Apps']].forEach(([file, zh, en]) => {
      if (!seen[page(base + file)]) second.push(link(base + file, both(zh, en)));
    });
    second.push(link(cta ? cta.getAttribute('href') : base + 'index.html#contact', both('联系', 'Contact')));
    if (onHome) second[second.length - 1].dataset.section = 'contact';

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'menu-toggle';
    btn.innerHTML = '<i aria-hidden="true"></i><i aria-hidden="true"></i>';
    bilingualLabel(btn, '菜单', 'Menu');
    (topnav.querySelector('.right') || topnav).appendChild(btn);

    const pop = makePop(btn, 'nav-menu', 'navigation');
    bilingualLabel(pop.list, '网站菜单', 'Site menu');
    first.forEach((a) => pop.list.appendChild(a));
    pop.list.appendChild(document.createElement('hr'));
    second.forEach((a) => pop.list.appendChild(a));
    pop.list.addEventListener('click', (e) => { if (e.target.closest('a')) closePop(false); });
    window.addEventListener('resize', () => { if (openPop && !openPop.btn.offsetWidth) closePop(false); });
  }
  // "page" for the page itself, "true" for the section a subpage belongs to
  document.querySelectorAll('.topnav a.active:not([data-section])').forEach((a) => {
    a.setAttribute('aria-current', a.pathname === location.pathname ? 'page' : 'true');
  });

  // ----- 6. Section highlighting (bar, menu and dots on the home page) -----
  const spyLinks = [...document.querySelectorAll('.topnav a[data-section], .sidenav a[data-section]')];
  const sections = spyLinks.length ? [...document.querySelectorAll('main > section[id]')] : [];
  let activeId = null;
  function updateSpy() {
    if (!sections.length) return;
    // Capped, so that on tall screens a section a link has just opened stays the
    // current one, not the next section further down.
    const line = Math.min(window.innerHeight * 0.4, 300);
    let id = sections[0].id;
    sections.forEach((s) => { if (s.getBoundingClientRect().top <= line) id = s.id; });
    // The last section can be too short to reach the line: the page end counts for it.
    if (window.scrollY > 0 && window.innerHeight + window.scrollY >= root.scrollHeight - 4) id = sections[sections.length - 1].id;
    if (id === activeId) return;
    activeId = id;
    spyLinks.forEach((a) => {
      const on = a.dataset.section === id;
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'location');
      else a.removeAttribute('aria-current');
    });
  }

  // ----- 7. Reading progress -----
  const progressEl = document.querySelector('.scroll-progress');
  function updateProgress() {
    if (!progressEl) return;
    const max = root.scrollHeight - root.clientHeight;
    progressEl.style.transform = 'scaleX(' + (max > 0 ? Math.min(1, window.scrollY / max) : 0) + ')';
  }

  // ----- 8. Small things -----
  const yearEl = document.getElementById('footer-year');
  if (yearEl) yearEl.textContent = new Date().getFullYear();

  // Double the list of tools so that it loops without a gap.
  if (!supportsReducedMotion) {
    document.querySelectorAll('.marquee-track').forEach((track) => { track.innerHTML += track.innerHTML; });
  }

  // ----- 9. Note TOC (右侧总览 / right-side overview) -----
  // On a note reading page, auto-build a table-of-contents from the section
  // headings (.prose > h2 / h3), pin it to the right, and highlight the
  // heading nearest the top of the viewport as you scroll. Works for every
  // current and future note without editing the note HTML.
  let updateTOC = function () {};
  if (document.body.classList.contains('note-page')) {
    const prose = document.querySelector('.note-article .prose');
    if (prose) {
      const headings = [...prose.children].filter(
        (el) => el.tagName === 'H2' || el.tagName === 'H3'
      );

      if (headings.length >= 2) {
        const slugify = (text) =>
          (text || '')
            .trim()
            .toLowerCase()
            .replace(/[^\w\u4e00-\u9fa5 -]/g, '')
            .replace(/\s+/g, '-')
            .replace(/-+/g, '-')
            .replace(/^-+|-+$/g, '');

        const usedIds = Object.create(null);
        const items = headings.map((el, i) => {
          if (!el.id) {
            let base = slugify(el.textContent) || 'section-' + i;
            let id = base;
            let n = 1;
            while (usedIds[id] || document.getElementById(id)) id = base + '-' + n++;
            el.id = id;
          }
          usedIds[el.id] = true;
          return { el, id: el.id, level: el.tagName === 'H3' ? 3 : 2 };
        });

        const nav = document.createElement('nav');
        nav.className = 'note-toc';
        bilingualLabel(nav, '总览', 'Overview');

        const title = document.createElement('div');
        title.className = 'note-toc-title';
        title.innerHTML =
          '<span lang="zh-CN" class="i18n-zh">总览</span><span lang="en" class="i18n-en">Overview</span>';
        nav.appendChild(title);

        const list = document.createElement('ul');
        const links = [];
        items.forEach((it) => {
          const li = document.createElement('li');
          li.className = 'lvl-' + it.level;
          const a = document.createElement('a');
          a.href = '#' + it.id;
          // Clone the heading's inner HTML so bilingual <span> wrappers survive
          // and follow the site-wide language toggle automatically.
          a.innerHTML = it.el.innerHTML;
          a.querySelectorAll('i, [aria-hidden="true"]').forEach((n) => n.remove());
          a.removeAttribute('id');
          a.querySelectorAll('[id]').forEach((n) => n.removeAttribute('id'));
          a.addEventListener('click', (e) => {
            e.preventDefault();
            it.el.scrollIntoView({
              behavior: supportsReducedMotion ? 'auto' : 'smooth',
              block: 'start',
            });
            try {
              history.replaceState(null, '', '#' + it.id);
            } catch (_) {}
          });
          li.appendChild(a);
          list.appendChild(li);
          links.push(a);
        });
        nav.appendChild(list);
        document.body.appendChild(nav);

        let activeIdx = -1;
        updateTOC = function () {
          const offset = 130;
          let idx = 0;
          for (let i = 0; i < items.length; i++) {
            if (items[i].el.getBoundingClientRect().top - offset <= 0) idx = i;
            else break;
          }
          // Snap to the last heading once we've scrolled near the bottom.
          const h = document.documentElement;
          if (h.scrollTop + h.clientHeight >= h.scrollHeight - 4) idx = items.length - 1;
          if (idx === activeIdx) return;
          activeIdx = idx;
          links.forEach((a, i) => {
            a.classList.toggle('active', i === idx);
            if (i === idx) a.setAttribute('aria-current', 'location');
            else a.removeAttribute('aria-current');
          });
          // Keep the active entry visible within the (scrollable) TOC panel.
          const active = links[idx];
          if (active && nav.scrollHeight > nav.clientHeight) {
            const aTop = active.offsetTop;
            const aBot = aTop + active.offsetHeight;
            if (aTop < nav.scrollTop) nav.scrollTop = aTop - 8;
            else if (aBot > nav.scrollTop + nav.clientHeight)
              nav.scrollTop = aBot - nav.clientHeight + 8;
          }
        };
        updateTOC();
      }
    }
  }

  // ----- 10. Scroll and resize -----
  function update() {
    updateSpy();
    updateProgress();
    updateTOC();
  }
  let ticking = false;
  function schedule() {
    if (ticking) return;
    ticking = true;
    rAF(() => { ticking = false; update(); });
  }
  window.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule, { passive: true });
  window.addEventListener('load', schedule);
  document.addEventListener('langchange', schedule);
  update();
})();
