// ─────────────────────────────────────────────────────────────────────────────
// TripBudgetMonitor — Offline-first expense queue  (v2)
//
// Runs in BOTH places:
//   • the page      → queue + sync + status pill + "pending" cards on the lists
//   • the service worker (importScripts) → Background Sync when the app is closed
//
// Record shape in IndexedDB  (db "tbm-offline-sync", store "expenses"):
//   id (client UUID, also sent to Django for duplicate prevention), trip_id,
//   title, amount, paid_by, category, custom_category, payment_mode, description,
//   expense_date, merchant_name, gst_amount, is_recurring, recurrence_type,
//   latitude, longitude, location_name, created_at,
//   status      : 'pending' | 'syncing' | 'synced' | 'failed'
//   attempts, last_error, next_retry_at, retryable, synced_at, server_id
//
// A record is only marked 'synced' after Django confirms that exact UUID.
// ─────────────────────────────────────────────────────────────────────────────
(function (root) {
  'use strict';
  if (root.TBMOfflineSync) return;

  var IS_WINDOW = typeof window !== 'undefined' && typeof document !== 'undefined';

  var DB_NAME = 'tbm-offline-sync';
  var DB_VERSION = 2;                       // v1 = old "pending_expenses" store (migrated below)
  var STORE = 'expenses';
  var OLD_STORE = 'pending_expenses';
  var PING_URL = '/offline-sync/ping/';
  var SYNC_URL = '/offline-sync/expenses/';
  var LOCK_NAME = 'tbm-offline-sync';
  var BG_TAG = 'sync-offline-expenses';

  var BATCH_SIZE = 25;
  var BASE_DELAY = 15 * 1000;               // first retry after ~15 s
  var MAX_DELAY = 15 * 60 * 1000;           // never wait longer than 15 min
  var REQUEST_TIMEOUT = 20 * 1000;
  var KEEP_SYNCED_MS = 7 * 24 * 3600 * 1000;

  // ── tiny utils ──────────────────────────────────────────────────────────────

  function uuid() {
    if (root.crypto && root.crypto.randomUUID) return root.crypto.randomUUID();
    var b = new Uint8Array(16);
    if (root.crypto && root.crypto.getRandomValues) root.crypto.getRandomValues(b);
    else for (var i = 0; i < 16; i++) b[i] = Math.floor(Math.random() * 256);
    b[6] = (b[6] & 0x0f) | 0x40;
    b[8] = (b[8] & 0x3f) | 0x80;
    var h = Array.prototype.map.call(b, function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
    return h.slice(0, 8) + '-' + h.slice(8, 12) + '-' + h.slice(12, 16) + '-' + h.slice(16, 20) + '-' + h.slice(20);
  }

  function delayFor(attempts) {
    var d = Math.min(MAX_DELAY, BASE_DELAY * Math.pow(2, Math.min(Math.max(attempts - 1, 0), 6)));
    return Math.round(d * (0.8 + Math.random() * 0.4));       // ±20 % jitter
  }

  function isRetryable(r) {
    return (r.status === 'pending' || r.status === 'failed') && r.retryable !== false;
  }
  function byCreated(a, b) { return (a.created_at || '') < (b.created_at || '') ? -1 : 1; }

  // ── change notifications (same tab + other tabs) ────────────────────────────

  var listeners = [];
  var channel = null;
  try {
    channel = new BroadcastChannel('tbm-offline');
    channel.onmessage = function () { notify(false); };
  } catch (e) { channel = null; }

  function notify(broadcast) {
    listeners.slice().forEach(function (fn) { try { fn(); } catch (e) { /* ignore */ } });
    if (broadcast !== false && channel) { try { channel.postMessage({ t: 'changed' }); } catch (e) { /* ignore */ } }
  }
  function onChange(fn) { listeners.push(fn); }

  var state = { busy: false, authRequired: false };
  function setBusy(v) { state.busy = v; notify(false); }
  function setAuthRequired(v) { if (state.authRequired !== v) { state.authRequired = v; notify(false); } }

  // ── IndexedDB ───────────────────────────────────────────────────────────────

  var dbPromise = null;

  function openDB() {
    if (dbPromise) return dbPromise;
    dbPromise = new Promise(function (resolve, reject) {
      var req = indexedDB.open(DB_NAME, DB_VERSION);
      req.onupgradeneeded = function (e) {
        var db = req.result, tx = req.transaction;
        if (!db.objectStoreNames.contains(STORE)) {
          var st = db.createObjectStore(STORE, { keyPath: 'id' });
          st.createIndex('trip_id', 'trip_id', { unique: false });
          st.createIndex('status', 'status', { unique: false });
        }
        // Carry over anything the old (v1) version left unsynced, so nothing is lost on upgrade.
        if (e.oldVersion >= 1 && db.objectStoreNames.contains(OLD_STORE)) {
          var neu = tx.objectStore(STORE);
          var cur = tx.objectStore(OLD_STORE).openCursor();
          cur.onsuccess = function () {
            var c = cur.result;
            if (c) {
              var o = c.value;
              if (!o.synced) {
                neu.put({
                  id: uuid(), trip_id: Number(o.trip_id),
                  title: o.title || '', amount: o.amount || '', paid_by: o.paid_by || '',
                  category: o.category || '', custom_category: o.custom_category || '',
                  payment_mode: o.payment_mode || '', description: o.description || '',
                  expense_date: o.expense_date || '', merchant_name: o.merchant_name || '',
                  gst_amount: o.gst_amount || '', is_recurring: o.is_recurring === 'on',
                  recurrence_type: o.recurrence_type || '',
                  latitude: '', longitude: '', location_name: '',
                  created_at: o.created_at || new Date().toISOString(),
                  status: 'pending', attempts: 0, last_error: '', next_retry_at: 0, retryable: true
                });
              }
              c.continue();
            } else {
              db.deleteObjectStore(OLD_STORE);
            }
          };
        }
      };
      req.onsuccess = function () {
        var db = req.result;
        db.onversionchange = function () { db.close(); dbPromise = null; };
        resolve(db);
      };
      req.onerror = function () { dbPromise = null; reject(req.error); };
      req.onblocked = function () { /* another tab still has the old version open; it will close */ };
    });
    return dbPromise;
  }

  function idbAll() {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var r = db.transaction(STORE, 'readonly').objectStore(STORE).getAll();
        r.onsuccess = function () { resolve(r.result || []); };
        r.onerror = function () { reject(r.error); };
      });
    });
  }

  function idbAdd(rec) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, 'readwrite');
        var r = tx.objectStore(STORE).add(rec);
        r.onerror = function (ev) {
          // same UUID already queued (double tap) → that is fine, keep the first
          if (r.error && r.error.name === 'ConstraintError') { ev.preventDefault(); ev.stopPropagation(); resolve(false); }
        };
        tx.oncomplete = function () { resolve(true); };
        tx.onerror = function () { reject(tx.error); };
        tx.onabort = function () { reject(tx.error); };
      });
    });
  }

  function idbDelete(id) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).delete(id);
        tx.oncomplete = function () { resolve(); };
        tx.onerror = function () { reject(tx.error); };
      });
    });
  }

  // atomic read-modify-write of one record
  function updateRecord(id, mutate) {
    return openDB().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE, 'readwrite');
        var st = tx.objectStore(STORE);
        var out = null;
        var g = st.get(id);
        g.onsuccess = function () {
          var rec = g.result;
          if (!rec) return;
          mutate(rec);
          st.put(rec);
          out = rec;
        };
        tx.oncomplete = function () { resolve(out); };
        tx.onerror = function () { reject(tx.error); };
        tx.onabort = function () { reject(tx.error); };
      });
    });
  }

  // ── queue API ───────────────────────────────────────────────────────────────

  function recordFromForm(tripId, fd) {
    function g(k) { var v = fd.get(k); return v == null ? '' : String(v).trim(); }
    return {
      id: (g('client_uuid') || uuid()).toLowerCase(),
      trip_id: Number(tripId),
      title: g('title'), amount: g('amount'), paid_by: g('paid_by'),
      category: g('category'), custom_category: g('custom_category'),
      payment_mode: g('payment_mode'),
      description: fd.get('description') == null ? '' : String(fd.get('description')),
      expense_date: g('expense_date'),
      merchant_name: g('merchant_name'), gst_amount: g('gst_amount'),
      is_recurring: fd.get('is_recurring') === 'on',
      recurrence_type: g('recurrence_type'),
      latitude: g('latitude'), longitude: g('longitude'), location_name: g('location_name'),
      created_at: new Date().toISOString(),
      status: 'pending', attempts: 0, last_error: '', next_retry_at: 0, retryable: true
    };
  }

  function toPayload(r) {
    return {
      client_uuid: r.id, trip_id: r.trip_id, title: r.title, amount: r.amount,
      paid_by: r.paid_by, category: r.category, custom_category: r.custom_category,
      payment_mode: r.payment_mode, description: r.description, expense_date: r.expense_date,
      merchant_name: r.merchant_name, gst_amount: r.gst_amount,
      is_recurring: !!r.is_recurring, recurrence_type: r.recurrence_type,
      latitude: r.latitude, longitude: r.longitude, location_name: r.location_name,
      created_at: r.created_at
    };
  }

  /** Save a form's expense on this device. Resolves with the stored record. */
  function queueExpense(tripId, formData) {
    var rec = recordFromForm(tripId, formData);
    return idbAdd(rec).then(function () {
      notify();
      registerBackgroundSync();
      if (IS_WINDOW && navigator.onLine) setTimeout(function () { syncNow().catch(function () {}); }, 1500);
      return rec;
    });
  }

  /** Everything not yet confirmed by the server (pending / syncing / failed), oldest first. */
  function getQueue(tripId) {
    return idbAll().then(function (rows) {
      rows = rows.filter(function (r) { return r.status !== 'synced'; });
      if (tripId != null) rows = rows.filter(function (r) { return Number(r.trip_id) === Number(tripId); });
      return rows.sort(byCreated);
    });
  }

  function retryRecord(id) {
    return updateRecord(id, function (r) {
      r.status = 'pending'; r.retryable = true; r.next_retry_at = 0; r.last_error = '';
    }).then(function () { notify(); return syncNow({ manual: true }); });
  }

  function discardRecord(id) {
    return idbDelete(id).then(function () { notify(); scheduleNext(); });
  }

  // ── Background Sync registration ────────────────────────────────────────────

  function registerBackgroundSync() {
    try {
      if (IS_WINDOW && 'serviceWorker' in navigator) {
        navigator.serviceWorker.ready.then(function (reg) {
          if (reg && reg.sync && reg.sync.register) return reg.sync.register(BG_TAG);
        }).catch(function () { /* unsupported (Safari/Firefox) → foreground fallback handles it */ });
      }
    } catch (e) { /* ignore */ }
  }

  // ── Sync engine ─────────────────────────────────────────────────────────────

  var running = false;
  var timer = null;

  function fetchJSON(url, opts, timeout) {
    var ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    var t = ctl ? setTimeout(function () { ctl.abort(); }, timeout || REQUEST_TIMEOUT) : null;
    var init = { credentials: 'same-origin', cache: 'no-store' };
    for (var k in opts) init[k] = opts[k];
    if (ctl) init.signal = ctl.signal;
    return fetch(url, init).then(function (res) {
      if (t) clearTimeout(t);
      var ct = res.headers.get('content-type') || '';
      if (ct.indexOf('application/json') === -1) return { res: res, data: null };
      return res.json().then(function (data) { return { res: res, data: data }; },
                             function () { return { res: res, data: null }; });
    }, function (err) { if (t) clearTimeout(t); throw err; });
  }

  async function backoff(recs, message, markFailed) {
    for (var i = 0; i < recs.length; i++) {
      await updateRecord(recs[i].id, function (x) {
        x.attempts = (x.attempts || 0) + 1;
        x.last_error = message;
        x.next_retry_at = Date.now() + delayFor(x.attempts);
        x.status = markFailed ? 'failed' : 'pending';
        x.retryable = true;
      });
    }
    notify();
    scheduleNext();
  }

  async function holdForLogin(recs) {                // session expired: keep everything, check again later
    for (var i = 0; i < recs.length; i++) {
      await updateRecord(recs[i].id, function (x) {
        x.status = 'pending'; x.next_retry_at = Date.now() + 60 * 1000;
        x.last_error = 'Session expired — log in again to sync.';
      });
    }
    notify();
    scheduleNext();
  }

  async function doSync(opts) {
    var summary = { synced: 0, failed: 0, remaining: 0, retry: false, authRequired: false };

    // We hold the cross-tab lock, so anything still "syncing" is a leftover from a closed tab.
    var all0 = await idbAll();
    for (var i = 0; i < all0.length; i++) {
      if (all0[i].status === 'syncing') await updateRecord(all0[i].id, function (x) { x.status = 'pending'; });
    }

    var now = Date.now();
    var due = (await idbAll()).filter(function (r) {
      return isRetryable(r) && (opts.manual || !r.next_retry_at || r.next_retry_at <= now);
    }).sort(byCreated);
    if (!due.length) { scheduleNext(); return summary; }

    setBusy(true);
    try {
      // 1) Is the server really reachable, is the session valid? (+ fresh CSRF token)
      var csrf;
      try {
        var ping = await fetchJSON(PING_URL, { method: 'GET' }, 8000);
        if (!ping.res.ok || !ping.data) throw new Error('ping ' + ping.res.status);
        if (!ping.data.authenticated) {
          setAuthRequired(true);
          summary.authRequired = true;
          await holdForLogin(due);
          return summary;
        }
        setAuthRequired(false);
        csrf = ping.data.csrf;
      } catch (e) {
        await backoff(due, 'Waiting for a connection…', false);
        summary.retry = true;
        return summary;
      }

      // 2) Send in batches; mark only what the server confirms.
      for (var b = 0; b < due.length; b += BATCH_SIZE) {
        var batch = due.slice(b, b + BATCH_SIZE);
        for (var j = 0; j < batch.length; j++) await updateRecord(batch[j].id, function (x) { x.status = 'syncing'; });
        notify();

        var out;
        try {
          out = await fetchJSON(SYNC_URL, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf, 'X-Requested-With': 'XMLHttpRequest' },
            body: JSON.stringify({ expenses: batch.map(toPayload) })
          });
        } catch (e) {                                   // dropped connection / timeout
          await backoff(batch, 'Connection lost — will retry.', true);
          summary.retry = true; summary.failed += batch.length;
          break;
        }

        if (out.res.status === 401) {
          setAuthRequired(true); summary.authRequired = true;
          await holdForLogin(batch);
          break;
        }
        if (!out.res.ok || !out.data || !Array.isArray(out.data.results)) {
          var why = out.res.status === 403 ? 'Security token expired — will retry.'
                                           : 'Server error (' + out.res.status + ') — will retry.';
          await backoff(batch, why, true);
          summary.retry = true; summary.failed += batch.length;
          break;
        }

        var byId = {};
        out.data.results.forEach(function (x) { byId[String(x.client_uuid).toLowerCase()] = x; });
        for (var k = 0; k < batch.length; k++) {
          var rec = batch[k], x = byId[rec.id.toLowerCase()];
          if (x && (x.status === 'synced' || x.status === 'duplicate')) {
            await updateRecord(rec.id, function (y) {
              y.status = 'synced'; y.synced_at = Date.now(); y.server_id = x.expense_id || null; y.last_error = '';
            });
            summary.synced++;
          } else if (x && x.status === 'rejected') {   // server says it can never accept it: keep it visible, stop retrying
            await updateRecord(rec.id, function (y) {
              y.status = 'failed'; y.retryable = false; y.last_error = x.error || 'Rejected by the server.';
            });
            summary.failed++;
          } else {                                     // transient per-item error or no answer
            await backoff([rec], (x && x.error) || 'No answer for this item — will retry.', true);
            summary.retry = true; summary.failed++;
          }
        }
        notify();
      }
    } finally {
      setBusy(false);
    }

    // housekeeping: forget long-confirmed records
    var rows = await idbAll();
    var cutoff = Date.now() - KEEP_SYNCED_MS;
    for (var m = 0; m < rows.length; m++) {
      if (rows[m].status === 'synced' && (rows[m].synced_at || 0) < cutoff) await idbDelete(rows[m].id);
    }
    summary.remaining = rows.filter(function (r) { return r.status !== 'synced'; }).length;

    if (summary.synced > 0) { notify(); afterSync(summary); }
    scheduleNext();
    return summary;
  }

  /** Sync everything that is due. Safe to call any time, from any tab. */
  function syncNow(opts) {
    opts = opts || {};
    if (running) return Promise.resolve({ skipped: true });
    if (!opts.manual && typeof navigator !== 'undefined' && navigator.onLine === false) {
      return Promise.resolve({ offline: true });
    }
    running = true;
    function job() {
      return doSync(opts).then(function (r) { running = false; return r; },
                               function (e) { running = false; throw e; });
    }
    if (typeof navigator !== 'undefined' && navigator.locks && navigator.locks.request) {
      return navigator.locks.request(LOCK_NAME, { ifAvailable: true }, function (lock) {
        if (!lock) { running = false; return { skipped: true }; }
        return job();
      });
    }
    return job();
  }

  function scheduleNext() {
    if (!IS_WINDOW) return Promise.resolve();
    clearTimeout(timer); timer = null;
    return idbAll().then(function (rows) {
      var recs = rows.filter(isRetryable);
      if (!recs.length) return;
      var next = Math.min.apply(null, recs.map(function (r) { return r.next_retry_at || 0; }));
      var wait = Math.min(Math.max(2000, next - Date.now()), 2147000000);
      timer = setTimeout(function () {
        if (navigator.onLine) syncNow().catch(function () {}); else scheduleNext();
      }, wait);
    }).catch(function () {});
  }

  // ═════════════════════════════════════════════════════════════════════════════
  //  Everything below needs a page (DOM). Skipped inside the service worker.
  // ═════════════════════════════════════════════════════════════════════════════

  var afterSync = function () {};
  var api = {
    uuid: uuid, queueExpense: queueExpense, getQueue: getQueue, syncNow: syncNow,
    retryRecord: retryRecord, discardRecord: discardRecord, onChange: onChange,
    registerBackgroundSync: registerBackgroundSync, state: state
  };
  root.TBMOfflineSync = api;
  if (!IS_WINDOW) return;

  // ── helpers ─────────────────────────────────────────────────────────────────

  function el(tag, attrs) {
    var n = document.createElement(tag);
    if (attrs) for (var k in attrs) {
      if (k === 'text') n.textContent = attrs[k];
      else if (k === 'class') n.className = attrs[k];
      else if (k.indexOf('on') === 0) n.addEventListener(k.slice(2), attrs[k]);
      else n.setAttribute(k, attrs[k]);
    }
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c != null) n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    }
    return n;
  }
  function money(n) { return '₹' + (Math.round(n * 100) / 100).toFixed(2); }
  function fmtDate(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    if (!m) return '';
    var mon = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][+m[2] - 1];
    return m[3] + ' ' + mon + ' ' + m[1];
  }
  function pageTripId() {
    var m = /\/trip\/(\d+)\//.exec(location.pathname);
    return m ? Number(m[1]) : null;
  }
  function onPage(re) { return re.test(location.pathname); }

  // ── toast ───────────────────────────────────────────────────────────────────

  function showToast(msg, kind) {
    var old = document.getElementById('tbm-sync-toast');
    if (old) old.remove();
    var t = el('div', { id: 'tbm-sync-toast', role: 'status', text: msg });
    var bg = kind === 'warn' ? '#f59e0b' : kind === 'error' ? '#ef4444' : '#10b981';
    t.style.cssText = 'position:fixed;bottom:80px;left:50%;transform:translateX(-50%);background:' + bg +
      ';color:' + (kind === 'warn' ? '#1f2937' : '#fff') + ';padding:12px 22px;border-radius:50px;font-weight:600;' +
      'font-size:.9rem;z-index:10001;box-shadow:0 4px 20px rgba(0,0,0,.2);transition:opacity .4s ease;' +
      'max-width:92vw;text-align:center;';
    document.body.appendChild(t);
    setTimeout(function () { t.style.opacity = '0'; }, 3800);
    setTimeout(function () { t.remove(); }, 4300);
  }
  api.showToast = showToast;

  afterSync = function (s) {
    if (s.remaining === 0 && !s.failed) showToast('All offline expenses have been synchronized successfully!');
    else showToast(s.synced + ' synced · ' + s.remaining + ' still waiting', 'warn');
    // lists/dashboards show server numbers, so reload them once the data is really stored
    if (onPage(/\/(dashboard|view-expenses)\/?$/)) setTimeout(function () { location.reload(); }, 1600);
  };

  // ── status pill + details panel ─────────────────────────────────────────────

  var CSS =
    '#tbm-sync-pill{position:fixed;left:14px;bottom:14px;z-index:9998;border:0;border-radius:999px;padding:9px 15px;' +
    'font:600 .82rem/1 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;cursor:pointer;color:#fff;' +
    'box-shadow:0 4px 18px rgba(0,0,0,.22);display:none}' +
    '#tbm-sync-pill.warn{background:#f59e0b;color:#1f2937}#tbm-sync-pill.info{background:#6366f1}' +
    '#tbm-sync-pill.bad{background:#ef4444}#tbm-sync-pill.ok{background:#10b981}' +
    '#tbm-sync-panel{position:fixed;left:14px;bottom:60px;z-index:9999;width:min(360px,calc(100vw - 28px));max-height:60vh;' +
    'overflow:auto;background:#fff;color:#1f2937;border:1px solid #e5e7eb;border-radius:16px;padding:14px;' +
    'box-shadow:0 12px 40px rgba(0,0,0,.25);display:none;font:.85rem/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}' +
    '[data-theme="dark"] #tbm-sync-panel{background:#1e293b;color:#e5e7eb;border-color:#334155}' +
    '#tbm-sync-panel h4{margin:0 0 8px;font-size:.95rem}' +
    '.tbm-q-item{border-top:1px solid rgba(128,128,128,.25);padding:9px 0}' +
    '.tbm-q-top{display:flex;justify-content:space-between;gap:8px;font-weight:600}' +
    '.tbm-q-sub{opacity:.75;font-size:.78rem;margin-top:2px}' +
    '.tbm-q-actions{display:flex;gap:8px;margin-top:6px}' +
    '.tbm-q-actions button,.tbm-q-foot button,.tbm-q-foot a{border:0;border-radius:8px;padding:6px 12px;font-weight:600;' +
    'font-size:.78rem;cursor:pointer;background:#6366f1;color:#fff;text-decoration:none;display:inline-block}' +
    '.tbm-q-actions button.ghost,.tbm-q-foot button.ghost{background:rgba(128,128,128,.2);color:inherit}' +
    '.tbm-q-foot{margin-top:10px;display:flex;gap:8px;flex-wrap:wrap}' +
    '.expense-item.tbm-pending{border:1.5px dashed #f59e0b !important}' +
    '.tbm-badge{display:inline-block;margin-left:6px;padding:2px 8px;border-radius:999px;font-size:.68rem;font-weight:700;' +
    'background:#fef3c7;color:#92400e;vertical-align:middle}' +
    '.tbm-badge.failed{background:#fee2e2;color:#991b1b}.tbm-badge.syncing{background:#e0e7ff;color:#3730a3}' +
    '#tbm-pending-note{margin:0 0 14px;padding:10px 14px;border-radius:12px;background:#fef3c7;color:#92400e;' +
    'font-size:.85rem;font-weight:600;border:1px solid #fde68a}';

  var pill, panel;

  function statusLabel(r) {
    if (r.status === 'syncing') return 'Syncing…';
    if (r.status === 'failed') return r.retryable === false ? 'Needs attention' : 'Failed — will retry';
    return 'Pending Sync';
  }

  function renderPanel(queue) {
    panel.textContent = '';
    panel.appendChild(el('h4', { text: 'Saved on this device' }));
    if (!queue.length) panel.appendChild(el('div', { class: 'tbm-q-sub', text: 'Nothing waiting — all expenses are synced.' }));
    queue.forEach(function (r) {
      var sub = statusLabel(r) + ' · ' + fmtDate(r.expense_date || r.created_at);
      if (r.last_error) sub += ' · ' + r.last_error;
      if (r.status === 'failed' && r.retryable !== false && r.next_retry_at > Date.now()) {
        sub += ' (retry in ' + Math.max(1, Math.round((r.next_retry_at - Date.now()) / 1000)) + 's)';
      }
      var actions = el('div', { class: 'tbm-q-actions' });
      if (r.status !== 'syncing') {
        if (r.status === 'failed') actions.appendChild(el('button', { text: 'Retry', onclick: function () { retryRecord(r.id); } }));
        actions.appendChild(el('button', { class: 'ghost', text: 'Discard', onclick: function () {
          if (confirm('Discard this expense? It has not been saved to your trip yet.')) discardRecord(r.id);
        } }));
      }
      panel.appendChild(el('div', { class: 'tbm-q-item' },
        el('div', { class: 'tbm-q-top' }, el('span', { text: r.title || '(no title)' }), el('span', { text: money(parseFloat(r.amount) || 0) })),
        el('div', { class: 'tbm-q-sub', text: sub }),
        actions));
    });
    var foot = el('div', { class: 'tbm-q-foot' });
    if (state.authRequired) {
      foot.appendChild(el('a', { href: '/accounts/login/?next=' + encodeURIComponent(location.pathname + location.search), text: 'Log in to sync' }));
    }
    if (queue.length) foot.appendChild(el('button', { text: 'Sync now', onclick: function () { syncNow({ manual: true }).catch(function () {}); } }));
    foot.appendChild(el('button', { class: 'ghost', text: 'Close', onclick: function () { panel.style.display = 'none'; } }));
    panel.appendChild(foot);
  }

  function refreshPill() {
    getQueue().then(function (queue) {
      var offline = !navigator.onLine;
      var needsAttention = queue.some(function (r) { return r.status === 'failed' && r.retryable === false; });
      var n = queue.length;
      var text, cls;
      if (state.busy) { text = '🔄 Syncing…'; cls = 'info'; }
      else if (state.authRequired && n) { text = '🔒 Log in to sync ' + n; cls = 'bad'; }
      else if (needsAttention) { text = '⚠️ Expense needs attention'; cls = 'bad'; }
      else if (offline) { text = '📶 Offline' + (n ? ' · ' + n + ' saved' : ''); cls = 'warn'; }
      else if (n) { text = '⏳ ' + n + ' pending sync'; cls = 'warn'; }
      else { pill.style.display = 'none'; if (panel.style.display === 'block') renderPanel(queue); return; }
      pill.textContent = text;
      pill.className = cls;
      pill.style.display = 'block';
      if (panel.style.display === 'block') renderPanel(queue);
    }).catch(function () { /* IndexedDB unavailable (private mode?) → no pill */ });
  }

  // ── pending expenses inside the page's own lists / totals ───────────────────

  var CAT_ICON = { 'Accommodation': '🏨', 'Transport': '🚗', 'Food & Dining': '🍽️', 'Drinks': '🍻',
                   'Shopping & Souvenirs': '🛍️', 'Emergency / Medical': '🏥' };

  function renderPendingCards(queue) {
    var list = document.getElementById('expense-list');
    if (!list || !onPage(/\/view-expenses\/?$/)) return;
    Array.prototype.slice.call(list.querySelectorAll('.tbm-pending')).forEach(function (n) { n.remove(); });
    var empty = list.querySelector('.empty-state');
    if (empty) empty.style.display = queue.length ? 'none' : '';

    queue.forEach(function (r) {                      // queue is oldest-first; prepending leaves newest on top
      var card = el('div', { class: 'expense-item tbm-pending', id: 'pending-' + r.id });
      var ds = card.dataset;
      ds.title = (r.title || '').toLowerCase(); ds.description = (r.description || '').toLowerCase();
      ds.merchant = (r.merchant_name || '').toLowerCase(); ds.paidby = (r.paid_by || '').toLowerCase();
      ds.category = (r.category || '').toLowerCase(); ds.payment = (r.payment_mode || '').toLowerCase();
      ds.receiptType = ''; ds.recurring = r.is_recurring ? 'yes' : 'no'; ds.favorite = 'no';
      ds.amount = String(parseFloat(r.amount) || 0); ds.date = (r.expense_date || (r.created_at || '').slice(0, 10));

      var badge = el('span', { class: 'tbm-badge ' + r.status, text: statusLabel(r) });
      var meta = el('div', { class: 'expense-meta' },
        el('span', { class: 'meta-pill', text: r.category }),
        el('span', { class: 'meta-pill', text: r.payment_mode }),
        el('span', { class: 'meta-pill', text: 'Paid by ' + r.paid_by }));
      if (r.description) meta.appendChild(el('span', { class: 'meta-pill', text: r.description }));
      var info = el('div', { class: 'expense-info' },
        el('div', { class: 'expense-title' }, el('span', { class: 'title-text', text: r.title }), badge),
        meta,
        el('div', { class: 'expense-amount', text: money(parseFloat(r.amount) || 0) }),
        el('div', { class: 'expense-timestamp', text: fmtDate(ds.date) + ' · saved on this device' }));
      card.appendChild(el('div', { class: 'icon-box cat-other', text: CAT_ICON[r.category] || '💰' }));
      card.appendChild(info);
      list.insertBefore(card, list.firstChild);
    });
    window.dispatchEvent(new CustomEvent('tbm:pending-rendered'));
  }

  function adjustDashboard(queue) {
    var spentEl = document.querySelector('[data-tbm-spent]');
    var remEl = document.querySelector('[data-tbm-remaining]');
    if (!spentEl && !remEl) return;
    var total = queue.reduce(function (s, r) { return s + (parseFloat(r.amount) || 0); }, 0);
    if (spentEl) {
      var base = parseFloat(spentEl.getAttribute('data-tbm-spent'));
      if (!isNaN(base)) spentEl.textContent = money(base + total);
    }
    if (remEl) {
      var rb = parseFloat(remEl.getAttribute('data-tbm-remaining'));
      if (!isNaN(rb)) {
        var left = rb - total;
        remEl.textContent = money(left);
        remEl.classList.toggle('red', left < 0);
        remEl.classList.toggle('green', left >= 0);
      }
    }
    var note = document.getElementById('tbm-pending-note');
    if (!queue.length) { if (note) note.remove(); return; }
    var text = '⏳ ' + queue.length + ' expense' + (queue.length > 1 ? 's' : '') + ' (' + money(total) +
      ') saved on this device are included in Spent and Remaining and will sync automatically. ' +
      'Charts and category totals update after sync.';
    if (!note) {
      var grid = document.querySelector('.kpi-grid');
      if (!grid) return;
      note = el('div', { id: 'tbm-pending-note' });
      grid.parentNode.insertBefore(note, grid);
    }
    note.textContent = text;
  }

  function refreshPageData() {
    var trip = pageTripId();
    if (trip == null) return;
    getQueue(trip).then(function (queue) {
      renderPendingCards(queue);
      adjustDashboard(queue);
    }).catch(function () {});
  }

  // ── make key pages available offline ────────────────────────────────────────

  function prefetchPages() {
    if (!navigator.onLine || !('serviceWorker' in navigator)) return;
    var urls = [], trip = pageTripId();
    function add(u) { if (urls.indexOf(u) === -1) urls.push(u); }
    if (trip != null) { add('/trip/' + trip + '/add-expense/'); add('/trip/' + trip + '/view-expenses/'); add('/trip/' + trip + '/dashboard/'); }
    // on list pages also warm "Add Expense" for the first few trips linked there
    var seen = 0;
    Array.prototype.forEach.call(document.querySelectorAll('a[href*="/trip/"]'), function (a) {
      var m = /\/trip\/(\d+)\//.exec(a.getAttribute('href') || '');
      if (m && seen < 6) { seen++; add('/trip/' + m[1] + '/add-expense/'); }
    });
    if (!urls.length) return;
    navigator.serviceWorker.ready.then(function (reg) {
      if (reg.active) reg.active.postMessage({ type: 'CACHE_PAGES', urls: urls });
    }).catch(function () {});
  }

  // ── boot ────────────────────────────────────────────────────────────────────

  function init() {
    var style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);

    pill = el('button', { id: 'tbm-sync-pill', type: 'button', 'aria-live': 'polite' });
    panel = el('div', { id: 'tbm-sync-panel', role: 'dialog', 'aria-label': 'Offline expenses' });
    pill.addEventListener('click', function () {
      if (panel.style.display === 'block') { panel.style.display = 'none'; return; }
      getQueue().then(function (q) { renderPanel(q); panel.style.display = 'block'; });
    });
    document.body.appendChild(pill);
    document.body.appendChild(panel);

    onChange(function () { refreshPill(); refreshPageData(); });
    refreshPill();
    refreshPageData();

    if (navigator.onLine) syncNow().catch(function () {});
    scheduleNext();
    prefetchPages();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  window.addEventListener('online', function () { refreshPill(); syncNow().catch(function () {}); prefetchPages(); });
  window.addEventListener('offline', function () { refreshPill(); });
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible' && navigator.onLine) syncNow().catch(function () {});
  });
  window.addEventListener('pageshow', function (e) { if (e.persisted) { refreshPill(); refreshPageData(); } });

  // service worker: register everywhere (not only on the home page) + listen for Background Sync wake-ups
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/service-worker.js').catch(function () {});
    });
    navigator.serviceWorker.addEventListener('message', function (event) {
      if (event.data && event.data.type === 'SYNC_OFFLINE_EXPENSES') syncNow().catch(function () {});
    });
  }
})(typeof self !== 'undefined' ? self : this);
