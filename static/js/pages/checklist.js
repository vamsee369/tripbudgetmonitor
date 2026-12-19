/* Shared trip checklist.
 * The trip creator writes the list; everyone on the trip confirms items for
 * themselves. All text coming from users is inserted with textContent. */
(function () {
  'use strict';

  var app = document.getElementById('cl-app');
  if (!app) return;

  var STATE_URL = app.dataset.stateUrl;
  var ADD_URL = app.dataset.addUrl;
  var ITEMS_BASE = ADD_URL.replace(/add\/$/, '');          // …/checklist/items/
  var state = JSON.parse(document.getElementById('cl-initial').textContent);

  var CAT_ICON = { docs: 'ti-file-text', booking: 'ti-calendar-check', packing: 'ti-luggage', money: 'ti-cash', other: 'ti-list' };
  var COLORS = ['#6366f1', '#10b981', '#f59e0b', '#ec4899', '#0ea5e9', '#8b5cf6', '#ef4444', '#14b8a6'];
  var CIRC = 188.5;

  var ui = { filter: 'all', cat: 'other', draftTitle: '', draftNote: '', showIdeas: true, busy: false };

  // ── helpers ────────────────────────────────────────────────────────────
  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? '' : v);
    });
    (kids || []).forEach(function (c) { if (c) el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return el;
  }
  function icon(name) { return h('i', { class: 'ti ' + name, 'aria-hidden': 'true' }); }
  function cookie(name) {
    var m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
    return m ? decodeURIComponent(m[1]) : '';
  }
  function csrf() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return cookie('csrftoken') || (meta ? meta.content : '');
  }
  function colorFor(id) { return COLORS[id % COLORS.length]; }
  function personById(id) { return state.people.filter(function (p) { return p.id === id; })[0]; }

  var toastTimer;
  function toast(msg, isError) {
    var t = document.getElementById('cl-toast');
    t.textContent = msg;
    t.className = 'cl-toast show' + (isError ? ' error' : '');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.className = 'cl-toast'; }, 2800);
  }

  function post(url, body) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify(body || {})
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok) throw new Error(d.error || 'Something went wrong. Please try again.');
        return d;
      });
    });
  }

  function setState(s) {
    state = s;
    window.__tbmChecklistPending = s.me ? Math.max(0, countPendingItems()) : 0;
    window.dispatchEvent(new CustomEvent('tbm-checklist', { detail: { trip: s.trip.id, pending: window.__tbmChecklistPending } }));
    render();
  }
  function countPendingItems() {
    return state.items.filter(function (i) { return !i.mine; }).length;
  }

  // ── rendering ──────────────────────────────────────────────────────────
  function avatar(p, extraClass) {
    return h('span', { class: 'avatar ' + (extraClass || ''), style: 'background:' + colorFor(p.id), title: p.name, text: p.initials });
  }

  function progressCard() {
    var me = state.me, team = state.team;
    var msg;
    if (!state.items.length) msg = state.can_manage ? 'Add the first item to get everyone ready.' : 'Waiting for the trip creator to add items.';
    else if (me.percent === 100) msg = "🎉 You're all set for the trip!";
    else if (me.percent >= 70) msg = 'Almost there, a few things left.';
    else if (me.percent >= 40) msg = 'Good progress, keep going!';
    else msg = "Let's get you ready for the trip.";

    var ring = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    ring.setAttribute('viewBox', '0 0 72 72'); ring.setAttribute('width', '76'); ring.setAttribute('height', '76');
    ring.innerHTML = '<circle class="ring-bg" cx="36" cy="36" r="30"/><circle class="ring-fg" cx="36" cy="36" r="30" stroke-dasharray="188.5" stroke-dashoffset="188.5"/>';
    var fg = ring.querySelector('.ring-fg');
    var pct = me.total ? me.done / me.total : 0;
    setTimeout(function () { fg.style.strokeDashoffset = String(CIRC - CIRC * pct); }, 60);

    var bar = h('i');
    setTimeout(function () { bar.style.width = team.percent + '%'; }, 60);

    return h('section', { class: 'progress-card', 'aria-label': 'Your progress' }, [
      h('div', { class: 'ring-wrap' }, [ring, h('div', { class: 'ring-label', text: me.done + '/' + me.total })]),
      h('div', { class: 'p-text' }, [
        h('div', { class: 'p-title', text: 'You: ' + me.done + ' of ' + me.total + ' ready' }),
        h('div', { class: 'p-sub', text: msg }),
        state.items.length ? h('div', { class: 'team-bar' }, [bar]) : null,
        state.items.length ? h('div', { class: 'team-cap', text: 'Whole group: ' + team.done + ' of ' + team.total + ' confirmations (' + team.percent + '%)' }) : null
      ])
    ]);
  }

  function teamStrip() {
    if (!state.people.length) return null;
    var strip = h('div', { class: 'team' }, state.people.map(function (p) {
      var full = p.total > 0 && p.done === p.total;
      return h('div', { class: 'person' + (p.is_me ? ' me' : '') }, [
        avatar(p),
        h('div', null, [
          h('div', { class: 'person-name', text: p.is_me ? p.name + ' (you)' : p.name }),
          h('div', { class: 'person-sub' + (full ? ' full' : ''), text: p.total ? (full ? 'All done ✓' : p.done + '/' + p.total + ' done') : 'No items yet' })
        ])
      ]);
    }));
    return h('div', null, [
      h('div', { class: 'section-label' }, ['Who’s ready', h('span', { class: 'count', text: String(state.people.length) })]),
      strip
    ]);
  }

  function addCard() {
    if (!state.can_manage) return null;
    var title = h('input', { type: 'text', maxlength: '120', placeholder: 'Add something to the checklist…', 'aria-label': 'New checklist item', autocomplete: 'off', enterkeyhint: 'done' });
    title.value = ui.draftTitle;
    title.addEventListener('input', function () { ui.draftTitle = title.value; });
    var note = h('input', { class: 'note-input', type: 'text', maxlength: '200', placeholder: 'Optional note (e.g. “Carry originals”)', 'aria-label': 'Note' });
    note.value = ui.draftNote;
    note.addEventListener('input', function () { ui.draftNote = note.value; });

    function submit() { addItem(ui.draftTitle, ui.draftNote, ui.cat); }
    title.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); submit(); } });
    note.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); submit(); } });

    var chips = h('div', { class: 'cat-chips', role: 'radiogroup', 'aria-label': 'Category' }, state.categories.map(function (c) {
      return h('button', {
        type: 'button', class: 'chip' + (ui.cat === c.key ? ' on' : ''), role: 'radio', 'aria-checked': ui.cat === c.key ? 'true' : 'false',
        onclick: function () { ui.cat = c.key; render(true); }
      }, [icon(CAT_ICON[c.key] || 'ti-list'), c.label]);
    }));

    var have = {};
    state.items.forEach(function (i) { have[i.title.toLowerCase()] = true; });
    var ideas = state.suggestions.filter(function (s) { return !have[s.title.toLowerCase()]; });
    var ideasBox = null;
    if (ideas.length) {
      ideasBox = h('div', { class: 'ideas' }, [
        h('div', { class: 'ideas-h', text: 'Quick ideas, tap to add' }),
        h('div', { class: 'cat-chips', style: 'margin-top:0' }, ideas.map(function (s) {
          return h('button', { type: 'button', class: 'chip idea', onclick: function () { addItem(s.title, '', s.category, true); } }, [icon('ti-plus'), s.title]);
        }))
      ]);
    }

    return h('section', { class: 'card', style: 'margin-top:1rem', 'aria-label': 'Add checklist item' }, [
      h('div', { class: 'add-row' }, [title, h('button', { class: 'btn', type: 'button', disabled: ui.busy, onclick: submit }, [icon('ti-plus'), 'Add'])]),
      note, chips, ideasBox
    ]);
  }

  function filters() {
    if (!state.items.length) return null;
    var pending = state.items.filter(function (i) { return !i.mine; }).length;
    var defs = [['all', 'All ' + state.items.length], ['todo', 'To do ' + pending], ['done', 'Done ' + (state.items.length - pending)]];
    return h('div', { class: 'filters', role: 'tablist' }, defs.map(function (d) {
      return h('button', { type: 'button', role: 'tab', 'aria-selected': ui.filter === d[0] ? 'true' : 'false', class: 'chip' + (ui.filter === d[0] ? ' on' : ''), text: d[1], onclick: function () { ui.filter = d[0]; render(true); } });
    }));
  }

  function itemRow(it) {
    var tick = h('button', {
      type: 'button', class: 'tick', disabled: !state.can_confirm,
      'aria-pressed': it.mine ? 'true' : 'false',
      'aria-label': (it.mine ? 'Undo confirmation: ' : 'Confirm: ') + it.title,
      onclick: function () { toggle(it); }
    }, [icon('ti-check')]);

    var confirmed = it.confirmed.map(personById).filter(Boolean);
    var shown = confirmed.slice(0, 3);
    var stack = h('span', { class: 'stack' }, shown.map(function (p) { return avatar(p); }));
    if (confirmed.length > 3) stack.appendChild(h('span', { class: 'avatar more', text: '+' + (confirmed.length - 3) }));
    var all = it.people_total > 0 && it.count === it.people_total;
    var who = h('button', { type: 'button', class: 'who' + (all ? ' all' : ''), 'aria-label': 'See who confirmed ' + it.title, onclick: function () { openWho(it); } }, [
      confirmed.length ? stack : null,
      h('span', { text: all ? 'Everyone confirmed' : it.count + ' of ' + it.people_total + ' confirmed' })
    ]);

    return h('div', { class: 'item' + (it.mine ? ' done' : ''), 'data-id': it.id }, [
      tick,
      h('div', { class: 'item-main' }, [
        h('div', { class: 'item-title', text: it.title }),
        it.note ? h('div', { class: 'item-note', text: it.note }) : null,
        h('div', { class: 'item-meta' }, [who])
      ]),
      state.can_manage ? h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'Edit ' + it.title, onclick: function () { openEdit(it); } }, [icon('ti-edit')]) : null
    ]);
  }

  function itemGroups() {
    var items = state.items.filter(function (i) {
      return ui.filter === 'all' || (ui.filter === 'todo' ? !i.mine : i.mine);
    });
    if (!state.items.length) {
      return h('div', { class: 'card empty', style: 'margin-top:1rem' }, [
        h('span', { class: 'big', text: '📋' }),
        h('b', { text: state.can_manage ? 'Start your trip checklist' : 'Nothing on the list yet' }),
        state.can_manage ? 'Add what everyone should arrange, then each person confirms their own. Try the quick ideas above.' : 'The trip creator hasn’t added anything yet. You’ll get a notification when they do.'
      ]);
    }
    if (!items.length) {
      return h('div', { class: 'card empty', style: 'margin-top:.6rem' }, [
        h('span', { class: 'big', text: ui.filter === 'todo' ? '🎉' : '🗒️' }),
        h('b', { text: ui.filter === 'todo' ? 'Nothing left to do' : 'Nothing confirmed yet' }),
        ui.filter === 'todo' ? 'You have confirmed every item.' : 'Items you confirm will show up here.'
      ]);
    }
    var wrap = h('div', { style: 'margin-top:.6rem' });
    state.categories.forEach(function (c) {
      var rows = items.filter(function (i) { return i.category === c.key; });
      if (!rows.length) return;
      var g = h('section', { class: 'group' }, [h('div', { class: 'group-h' }, [icon(CAT_ICON[c.key] || 'ti-list'), c.label])]);
      rows.forEach(function (r) { g.appendChild(itemRow(r)); });
      wrap.appendChild(g);
    });
    return wrap;
  }

  function autoCard() {
    var box = h('section', { class: 'group' });
    state.auto.forEach(function (a) {
      box.appendChild(h('div', { class: 'auto-row' + (a.done ? ' done' : '') }, [
        h('span', { class: 'auto-dot' }, [a.done ? icon('ti-check') : null]),
        h('span', { text: a.label }),
        h('span', { class: 'tag', text: 'Auto' })
      ]));
    });
    return h('div', null, [h('div', { class: 'section-label', text: 'Smart checks (filled in from the trip)' }), box]);
  }

  var focusKeep = null;
  function render(keepScroll) {
    var active = document.activeElement;
    focusKeep = active && active.closest && active.closest('#cl-app') && active.tagName === 'INPUT' ? { idx: Array.prototype.indexOf.call(app.querySelectorAll('input'), active), pos: active.selectionStart } : null;
    var y = window.scrollY;
    app.textContent = '';
    app.appendChild(progressCard());
    if (!state.can_confirm) app.appendChild(h('div', { class: 'view-only', text: 'You are viewing this checklist as an admin. Only people on the trip can confirm items.' }));
    app.appendChild(teamStrip());
    app.appendChild(addCard());
    app.appendChild(filters());
    app.appendChild(itemGroups());
    app.appendChild(autoCard());
    if (keepScroll) window.scrollTo(0, y);
    if (focusKeep && focusKeep.idx >= 0) {
      var inp = app.querySelectorAll('input')[focusKeep.idx];
      if (inp) { inp.focus(); try { inp.setSelectionRange(focusKeep.pos, focusKeep.pos); } catch (e) {} }
    }
  }

  // ── actions ────────────────────────────────────────────────────────────
  function toggle(it) {
    if (!state.can_confirm) return;
    var next = !it.mine;
    // optimistic
    it.mine = next;
    it.count += next ? 1 : -1;
    var me = state.people.filter(function (p) { return p.is_me; })[0];
    if (me) {
      if (next) { if (it.confirmed.indexOf(me.id) < 0) it.confirmed.push(me.id); me.done += 1; }
      else { it.confirmed = it.confirmed.filter(function (i) { return i !== me.id; }); me.done = Math.max(0, me.done - 1); }
    }
    state.me.done += next ? 1 : -1;
    state.me.percent = state.me.total ? Math.round(state.me.done * 100 / state.me.total) : 0;
    render(true);
    post(ITEMS_BASE + it.id + '/confirm/', { done: next }).then(setState).catch(function (e) {
      toast(e.message, true); refresh();
    });
  }

  function addItem(title, note, category, fromIdea) {
    title = (title || '').trim();
    if (!title) { toast('Type what needs to be done first.', true); return; }
    if (ui.busy) return;
    ui.busy = true;
    post(ADD_URL, { title: title, note: note || '', category: category }).then(function (s) {
      if (!fromIdea) { ui.draftTitle = ''; ui.draftNote = ''; }
      ui.busy = false; setState(s); toast('Added. The group has been notified.');
    }).catch(function (e) { ui.busy = false; toast(e.message, true); render(true); });
  }

  // ── sheets ─────────────────────────────────────────────────────────────
  var sheetEl = null;
  function closeSheet() { if (sheetEl) { sheetEl.remove(); sheetEl = null; document.removeEventListener('keydown', onEsc); } }
  function onEsc(e) { if (e.key === 'Escape') closeSheet(); }
  function openSheet(children) {
    closeSheet();
    var sheet = h('div', { class: 'sheet', role: 'dialog', 'aria-modal': 'true' }, [h('div', { class: 'sheet-grab' })].concat(children));
    sheetEl = h('div', { class: 'sheet-bg open', onclick: function (e) { if (e.target === sheetEl) closeSheet(); } }, [sheet]);
    document.body.appendChild(sheetEl);
    document.addEventListener('keydown', onEsc);
    return sheet;
  }

  function openWho(it) {
    var done = it.confirmed.map(personById).filter(Boolean);
    var wait = it.pending.map(personById).filter(Boolean);
    function list(arr, ok) {
      if (!arr.length) return h('p', { class: 'sub', text: ok ? 'Nobody yet.' : 'Everyone has confirmed 🎉' });
      return h('ul', { class: 'p-list' }, arr.map(function (p) {
        return h('li', null, [avatar(p), h('span', { text: p.is_me ? p.name + ' (you)' : p.name }), h('span', { class: 'st ' + (ok ? 'ok' : 'wait'), text: ok ? 'Confirmed' : 'Waiting' })]);
      }));
    }
    openSheet([
      h('h3', { text: it.title }),
      h('div', { class: 'sub', text: it.count + ' of ' + it.people_total + ' confirmed' }),
      h('div', { class: 'sheet-h2', text: 'Confirmed' }), list(done, true),
      h('div', { class: 'sheet-h2', text: 'Still to do' }), list(wait, false),
      h('div', { class: 'sheet-actions' }, [h('button', { class: 'btn ghost', type: 'button', text: 'Close', onclick: closeSheet })])
    ]);
  }

  function openEdit(it) {
    var title = h('input', { type: 'text', maxlength: '120', 'aria-label': 'Title' }); title.value = it.title;
    var note = h('input', { type: 'text', maxlength: '200', 'aria-label': 'Note', placeholder: 'Optional' }); note.value = it.note || '';
    var cat = h('select', { 'aria-label': 'Category' }, state.categories.map(function (c) { return h('option', { value: c.key, text: c.label }); }));
    cat.value = it.category;
    var saveBtn = h('button', { class: 'btn', type: 'button', text: 'Save' });
    var delBtn = h('button', { class: 'btn danger', type: 'button' }, [icon('ti-trash'), 'Delete']);
    var armed = false;

    saveBtn.addEventListener('click', function () {
      saveBtn.disabled = true;
      post(ITEMS_BASE + it.id + '/edit/', { title: title.value, note: note.value, category: cat.value })
        .then(function (s) { closeSheet(); setState(s); toast('Saved.'); })
        .catch(function (e) { saveBtn.disabled = false; toast(e.message, true); });
    });
    delBtn.addEventListener('click', function () {
      if (!armed) { armed = true; delBtn.lastChild.textContent = 'Tap again to delete'; setTimeout(function () { armed = false; delBtn.lastChild.textContent = 'Delete'; }, 3000); return; }
      delBtn.disabled = true;
      post(ITEMS_BASE + it.id + '/delete/', {})
        .then(function (s) { closeSheet(); setState(s); toast('Item deleted.'); })
        .catch(function (e) { delBtn.disabled = false; toast(e.message, true); });
    });

    openSheet([
      h('h3', { text: 'Edit item' }),
      h('div', { class: 'sub', text: it.count + ' of ' + it.people_total + ' have confirmed it. Changing the title keeps their confirmations.' }),
      h('label', { text: 'Title' }), title,
      h('label', { text: 'Note' }), note,
      h('label', { text: 'Category' }), cat,
      h('div', { class: 'sheet-actions' }, [delBtn, saveBtn])
    ]);
  }

  // ── live refresh: see what the others confirmed ────────────────────────
  function refresh() {
    if (sheetEl || ui.busy) return Promise.resolve();
    return fetch(STATE_URL, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (s) {
        var typing = document.activeElement && document.activeElement.tagName === 'INPUT';
        state = s;
        window.__tbmChecklistPending = countPendingItems();
        window.dispatchEvent(new CustomEvent('tbm-checklist', { detail: { trip: s.trip.id, pending: window.__tbmChecklistPending } }));
        if (!typing) render(true);
      })
      .catch(function () { /* offline: try again later */ });
  }
  setInterval(function () { if (document.visibilityState === 'visible') refresh(); }, 20000);
  document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'visible') refresh(); });
  window.addEventListener('online', refresh);

  window.__tbmChecklistPending = countPendingItems();
  render();
})();
