/* =========================================================================
   notes-list.js: the knowledge-notes index, rendered from window.NOTES
   (notes/notes.js). Cards by topic, search, tag filter, latest notes and the
   topic links (a glass rail beside the page, a plain row on small screens).
   Both languages are in the markup; app.js and CSS switch between them.
   ========================================================================= */

(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const root = $('notes-groups');
  if (!root) return;

  // Section order is deliberate: the evergreen technical topics come first so
  // the rolling industry snapshots don't bury them at the top of the page.
  const GROUPS = [
    { key: 'inference', zh: '推理引擎', en: 'Inference Engines', descZh: 'vLLM 内部机制、KV cache 与显存', descEn: 'vLLM internals, KV cache, and GPU memory' },
    { key: 'parallel', zh: '分布式与并行', en: 'Distributed & Parallelism', descZh: '切分方式、通信量与卡间编排', descEn: 'Sharding schemes, communication cost, and inter-GPU choreography' },
    { key: 'model', zh: '模型与算子', en: 'Models & Kernels', descZh: '模型结构剖析与 kernel 编写', descEn: 'Model anatomy and kernel authoring' },
    { key: 'industry', zh: '行业分析', en: 'Industry Analysis', descZh: '榜单、硬件参数与趋势,带时间戳的快照', descEn: 'Leaderboards, hardware specs and trends — timestamped snapshots' },
  ];
  // Anything with a missing or unrecognised category still gets rendered here,
  // so a typo in the manifest can never make a note silently disappear.
  const OTHER = { key: 'other', zh: '其他', en: 'Other', descZh: '未归类', descEn: 'Uncategorised' };
  const groupOf = (note) => GROUPS.find((g) => g.key === note.category) || OTHER;

  const MIN_TAG_USES = 2; // rarer tags have no button; search finds them
  const LATEST = 3;

  const toolbar = document.querySelector('.notes-toolbar');
  const searchInput = $('notes-search');
  const clearBtn = $('notes-search-clear');
  const tagBar = $('tag-filters');
  const countEl = $('notes-count');
  const latestEl = $('notes-latest');
  const rail = $('notes-rail');
  const empty = $('notes-empty');

  const notes = (Array.isArray(window.NOTES) ? window.NOTES.slice() : [])
    .sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));

  /* ---------- Markup helpers ---------- */

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // A field may be { zh, en } or a plain string.
  function field(value, lang) {
    if (value == null) return '';
    if (typeof value === 'string') return value;
    return value[lang] != null ? value[lang] : value.en || value.zh || '';
  }

  const both = (zh, en) =>
    zh === en
      ? escapeHtml(zh)
      : `<span lang="zh-CN" class="i18n-zh">${escapeHtml(zh)}</span><span lang="en" class="i18n-en">${escapeHtml(en)}</span>`;
  const bilingual = (value) => both(field(value, 'zh'), field(value, 'en'));
  const href = (note) => `notes/${encodeURIComponent(note.slug)}.html`;
  // Keep the calendar date as authored; Date() would shift it by time zone.
  const time = (note, cls) => {
    const d = escapeHtml(String(note.date || '').slice(0, 10));
    return `<time class="${cls}" datetime="${d}">${d}</time>`;
  };

  /* ---------- Search ----------
     Every word of the query has to occur, in any order. Spelling is folded:
     full-width letters, case, and spaces or hyphens inside a term, so
     "kvcache" and "kv-cache" find "KV Cache". */

  const fold = (s) => String(s).normalize('NFKC').toLowerCase();
  const JOINERS = /[\s\-\u2010-\u2015_/]+/;
  const index = new Map(notes.map((note) => {
    const g = groupOf(note);
    const text = fold([
      field(note.title, 'zh'), field(note.title, 'en'),
      field(note.summary, 'zh'), field(note.summary, 'en'),
      (note.tags || []).join(' '), g.zh, g.en, note.date || '',
    ].join(' '));
    const words = text.split(JOINERS);
    // Neighbouring words glued together, always starting at a word start.
    const glued = words.map((_, i) => words.slice(i, i + 4).join(''));
    return [note, { text, glued }];
  }));

  let activeTag = null;
  let query = '';

  function matches(note) {
    if (activeTag && !(note.tags || []).includes(activeTag)) return false;
    const { text, glued } = index.get(note);
    return fold(query).split(/\s+/).filter(Boolean).every((term) => {
      if (text.includes(term)) return true;
      const joined = term.split(JOINERS).join('');
      return joined.length > 1 && glued.some((g) => g.startsWith(joined));
    });
  }

  /* ---------- Tag filter: built once, then only its state changes ---------- */

  const uses = {};
  notes.forEach((n) => (n.tags || []).forEach((t) => { uses[t] = (uses[t] || 0) + 1; }));
  const tags = Object.keys(uses)
    .filter((t) => uses[t] >= MIN_TAG_USES)
    .sort((a, b) => uses[b] - uses[a] || a.localeCompare(b));

  function syncTags() {
    tagBar.querySelectorAll('button').forEach((b) => {
      b.setAttribute('aria-pressed', String((b.dataset.tag || null) === activeTag));
    });
  }

  // Which ends of the row have more to show (fade and arrow buttons)
  function syncEdges() {
    const max = tagBar.scrollWidth - tagBar.clientWidth;
    tagBar.parentElement.classList.toggle('more-before', tagBar.scrollLeft > 4);
    tagBar.parentElement.classList.toggle('more-after', tagBar.scrollLeft < max - 4);
  }

  function buildTags() {
    tagBar.innerHTML =
      `<button type="button" class="tag-filter" data-tag="">${both('全部', 'All')}</button>` +
      tags.map((t) => `<button type="button" class="tag-filter" data-tag="${escapeHtml(t)}">${escapeHtml(t)}</button>`).join('');

    // Arrows for people with a mouse. The keyboard scrolls the row by itself.
    [['before', -1, 'left'], ['after', 1, 'right']].forEach(([side, dir, icon]) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'tag-step ' + side;
      b.tabIndex = -1;
      b.setAttribute('aria-hidden', 'true');
      b.innerHTML = `<i class="fas fa-chevron-${icon}"></i>`;
      b.addEventListener('mousedown', (e) => e.preventDefault()); // leave the focus where it is
      b.addEventListener('click', () => tagBar.scrollBy({ left: dir * tagBar.clientWidth * 0.7, behavior: 'smooth' }));
      tagBar.parentElement.appendChild(b);
    });

    tagBar.addEventListener('click', (e) => {
      const btn = e.target.closest('.tag-filter');
      if (!btn) return;
      const tag = btn.dataset.tag || null;
      activeTag = tag === activeTag ? null : tag; // a second click switches it off
      const row = tagBar.getBoundingClientRect();
      const b = btn.getBoundingClientRect();
      const edge = 76; // clear of the fade and the arrow button
      const by = b.left < row.left + edge ? b.left - row.left - edge : b.right > row.right - edge ? b.right - row.right + edge : 0;
      if (by) tagBar.scrollBy({ left: by, behavior: 'smooth' });
      update();
    });
    tagBar.addEventListener('scroll', syncEdges, { passive: true });
    window.addEventListener('resize', syncEdges, { passive: true });
    document.addEventListener('langchange', syncEdges);
  }

  /* ---------- Cards ---------- */

  const card = (note) =>
    `<article class="note-card">` +
    `<div class="note-top">${time(note, 'note-date')}<span class="arrow" aria-hidden="true">→</span></div>` +
    `<h3 class="note-title"><a href="${href(note)}">${bilingual(note.title)}</a></h3>` +
    `<p class="note-summary clamp">${bilingual(note.summary)}</p>` +
    `<ul class="note-tags">${(note.tags || []).map((t) => `<li>${escapeHtml(t)}</li>`).join('')}</ul>` +
    `</article>`;

  const section = ({ group, items }) =>
    `<section class="notes-group" id="topic-${group.key}">` +
    `<div class="notes-group-head">` +
    `<h2 class="notes-group-title" tabindex="-1">${both(group.zh, group.en)}</h2>` +
    `<span class="notes-group-count" aria-hidden="true">${items.length}</span>` +
    `<span class="notes-group-note">${both(group.descZh, group.descEn)}</span>` +
    `</div>` +
    `<div class="notes-grid">${items.map(card).join('')}</div>` +
    `</section>`;

  function buildLatest() {
    if (!latestEl || notes.length <= LATEST) return;
    latestEl.innerHTML =
      `<h2 class="notes-latest-title">${both('最近更新', 'Latest')}</h2><ul>` +
      notes.slice(0, LATEST)
        .map((n) => `<li><a href="${href(n)}">${time(n, 'note-date')}<span class="t">${bilingual(n.title)}</span></a></li>`)
        .join('') +
      `</ul>`;
  }

  /* ---------- Topic links ----------
     Rebuilt with the list, so a filter that drops a section never leaves a
     dead link behind. */

  const rAF = window.requestAnimationFrame || ((cb) => setTimeout(cb, 16));
  let railLinks = [];
  let railTargets = [];
  let railActive = null;

  function renderRail(shown) {
    railLinks = [];
    railTargets = [];
    railActive = null;
    rail.hidden = shown.length < 2; // one lone section is not worth a rail
    if (rail.hidden) return;
    rail.innerHTML =
      `<span class="sr-only" id="notes-rail-label">${both('主题', 'Topics')}</span><ul>` +
      shown.map(({ group, items }) =>
        `<li><a href="#topic-${group.key}"><span class="rail-lbl">${both(group.zh, group.en)}</span>` +
        `<span class="rail-n" aria-hidden="true">${items.length}</span><span class="rail-dot" aria-hidden="true"></span></a></li>`
      ).join('') + `</ul>`;
    railLinks = [...rail.querySelectorAll('a')];
    railTargets = shown.map(({ group }) => $('topic-' + group.key));
    syncRail();
  }

  rail.addEventListener('click', (e) => {
    const a = e.target.closest('a');
    const target = a && $(a.hash.slice(1));
    if (!target || e.metaKey || e.ctrlKey || e.shiftKey) return;
    // Keep the history clean: a jump within the page is not a step that the
    // back button should have to unwind. Focus moves along for the keyboard.
    e.preventDefault();
    target.scrollIntoView({ block: 'start' });
    target.querySelector('h2').focus({ preventScroll: true });
    try { history.replaceState(history.state, '', a.hash); } catch (_) {}
  });

  function syncRail() {
    if (!railTargets.length) return;
    // -1 while the first section is still below: nothing is lit up until you
    // have actually arrived somewhere.
    const line = parseFloat(getComputedStyle(railTargets[0]).scrollMarginTop) + 24;
    let idx = -1;
    railTargets.forEach((el, i) => { if (el.getBoundingClientRect().top <= line) idx = i; });
    const h = document.documentElement;
    if (window.scrollY > 0 && h.scrollTop + h.clientHeight >= h.scrollHeight - 4) idx = railTargets.length - 1;
    if (idx === railActive) return;
    railActive = idx;
    railLinks.forEach((a, i) => {
      a.classList.toggle('active', i === idx);
      if (i === idx) a.setAttribute('aria-current', 'location');
      else a.removeAttribute('aria-current');
    });
  }

  let ticking = false;
  function onScroll() {
    if (ticking) return;
    ticking = true;
    rAF(() => { ticking = false; syncRail(); });
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll, { passive: true });

  /* ---------- Render ---------- */

  function render() {
    const visible = notes.filter(matches);
    const all = visible.length === notes.length;
    const n = all ? notes.length : `${visible.length} / ${notes.length}`;
    const text = both(`${n} 篇`, `${n} notes`);
    if (countEl.innerHTML !== text) countEl.innerHTML = text;

    // Only sections that still have matches, so no heading is left stranded.
    const shown = GROUPS.concat(OTHER)
      .map((group) => ({ group, items: visible.filter((note) => groupOf(note) === group) }))
      .filter((s) => s.items.length);

    root.innerHTML = shown.map(section).join('');
    if (empty) empty.hidden = visible.length > 0;
    if (latestEl) latestEl.hidden = !latestEl.firstChild || Boolean(activeTag || query.trim());
    if (clearBtn) clearBtn.hidden = !query;
    renderRail(shown);
  }

  // After a change of the filter: if the list starts above the visible part
  // (the toolbar is sticky on large screens), bring its start back into view.
  function update() {
    syncTags();
    render();
    if (root.getBoundingClientRect().top < parseFloat(getComputedStyle(root).scrollMarginTop) - 1) {
      root.scrollIntoView({ block: 'start', behavior: 'instant' });
    }
  }

  function reset() {
    activeTag = null;
    query = searchInput.value = '';
    tagBar.scrollLeft = 0;
    update();
  }

  searchInput.addEventListener('input', () => {
    query = searchInput.value;
    update();
  });
  clearBtn.addEventListener('click', () => {
    query = searchInput.value = '';
    update();
    searchInput.focus();
  });
  $('notes-reset').addEventListener('click', () => {
    reset();
    searchInput.focus({ preventScroll: true });
    toolbar.scrollIntoView({ block: 'nearest', behavior: 'instant' });
  });

  buildTags();
  buildLatest();
  syncTags();
  render();
  syncEdges();

  /* ---------- Links to a topic: notes.html#topic-… ----------
     The browser jumps once, early. Web fonts then change the heights above the
     target, so land again until the visitor takes over. */

  let taken = false;
  ['wheel', 'touchstart', 'pointerdown', 'keydown'].forEach((type) =>
    window.addEventListener(type, () => { taken = true; }, { passive: true, once: true }));

  function land() {
    if (taken || !/^#topic-/.test(location.hash)) return;
    const target = $(location.hash.slice(1));
    if (target) target.scrollIntoView({ block: 'start', behavior: 'instant' });
  }
  land();
  window.addEventListener('load', () => { land(); syncEdges(); });
  if (document.fonts && document.fonts.addEventListener) {
    document.fonts.addEventListener('loadingdone', () => { land(); syncEdges(); onScroll(); });
  }

  // The address was changed to a section that the filter hides: show it all.
  window.addEventListener('hashchange', () => {
    if (!/^#topic-/.test(location.hash) || $(location.hash.slice(1))) return;
    reset();
    const target = $(location.hash.slice(1));
    if (target) target.scrollIntoView({ block: 'start', behavior: 'instant' });
  });

  // Some browsers put the old search text back when a page is reloaded.
  window.addEventListener('pageshow', () => {
    if (searchInput.value === query) return;
    query = searchInput.value;
    render();
  });
})();
