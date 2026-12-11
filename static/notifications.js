/* Trip Budget Monitor - notification bell, toasts and web-push registration.
 *
 * Loaded on every signed-in page by notifications.middleware (one <script> tag).
 * It is self-contained: no libraries, its own CSS, text is always inserted with
 * textContent (notification text contains user-typed names and titles).
 */
(function () {
  "use strict";
  if (window.__tbmNotif) return;
  window.__tbmNotif = true;

  var script = document.currentScript || document.querySelector('script[src*="notifications.js"]');
  var state = { csrf: "", uid: 0, push: { configured: false, public_key: "" } };
  var unread = parseInt((script && script.dataset.unread) || "0", 10) || 0;
  var lastId = 0;
  var items = [];
  var panelOpen = false;
  var bell, badge, panel, list, toastBox;
  var onNotifPage = document.body && document.body.hasAttribute("data-notif-page");

  // ── tiny helpers ──────────────────────────────────────────────────────────
  function h(tag, attrs, kids) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "class") el.className = attrs[k];
      else if (k === "text") el.textContent = attrs[k];
      else if (k.slice(0, 2) === "on") el.addEventListener(k.slice(2), attrs[k]);
      else el.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { if (c) el.appendChild(c); });
    return el;
  }

  function timeAgo(iso) {
    var s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + " min ago";
    if (s < 86400) return Math.floor(s / 3600) + " h ago";
    if (s < 604800) return Math.floor(s / 86400) + " d ago";
    return new Date(iso).toLocaleDateString();
  }

  function cookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  }

  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", credentials: "same-origin", headers: {} };
    if (init.method !== "GET") {
      init.headers["Content-Type"] = "application/json";
      init.headers["X-CSRFToken"] = state.csrf || cookie("csrftoken");
      init.body = JSON.stringify(opts.body || {});
    }
    return fetch(path, init).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  // ── styles (scoped by the tbm- prefix) ────────────────────────────────────
  var css = [
    ".tbm-bell{position:relative;display:inline-flex;align-items:center;justify-content:center;width:38px;height:38px;border-radius:12px;border:1.5px solid var(--border,#e5e7eb);background:var(--white,#fff);color:var(--text-md,#374151);cursor:pointer;padding:0;flex:none;-webkit-tap-highlight-color:transparent}",
    ".tbm-bell:hover{background:var(--accent-lt,#eef2ff);color:var(--accent,#6366f1)}",
    ".tbm-bell svg{width:19px;height:19px}",
    ".tbm-bell.tbm-float{position:fixed;top:12px;right:12px;z-index:9000;box-shadow:0 4px 16px rgba(0,0,0,.14)}",
    ".tbm-badge{position:absolute;top:-6px;right:-6px;min-width:18px;height:18px;padding:0 5px;border-radius:9px;background:#ef4444;color:#fff;font:700 .68rem/18px system-ui,sans-serif;text-align:center;box-shadow:0 0 0 2px var(--white,#fff)}",
    ".tbm-badge[hidden]{display:none}",
    ".tbm-ring{animation:tbm-ring .8s ease 1}",
    "@keyframes tbm-ring{0%,100%{transform:rotate(0)}15%{transform:rotate(14deg)}30%{transform:rotate(-12deg)}45%{transform:rotate(8deg)}60%{transform:rotate(-6deg)}}",
    ".tbm-panel{position:fixed;z-index:9500;width:min(380px,calc(100vw - 16px));max-height:min(540px,calc(100vh - 80px));display:none;flex-direction:column;border-radius:18px;background:#fff;color:#1f2937;border:1px solid #e5e7eb;box-shadow:0 18px 50px rgba(15,23,42,.22);overflow:hidden;font-family:'Segoe UI',system-ui,-apple-system,sans-serif}",
    ".tbm-panel.tbm-open{display:flex}",
    ".tbm-ph{display:flex;align-items:center;gap:8px;padding:14px 16px 10px}",
    ".tbm-ph b{font-size:1rem;flex:1}",
    ".tbm-link{background:none;border:none;color:#6366f1;font:600 .78rem system-ui,sans-serif;cursor:pointer;padding:4px 6px;border-radius:8px;text-decoration:none}",
    ".tbm-link:hover{background:#eef2ff}",
    ".tbm-list{overflow-y:auto;flex:1;overscroll-behavior:contain}",
    ".tbm-item{display:flex;gap:11px;padding:11px 16px;text-decoration:none;color:inherit;border-top:1px solid #f1f2f6;position:relative}",
    ".tbm-item:hover{background:#f8f9ff}",
    ".tbm-item.tbm-unread{background:#f5f6ff}",
    ".tbm-item.tbm-unread::before{content:'';position:absolute;left:6px;top:50%;width:6px;height:6px;margin-top:-3px;border-radius:50%;background:#6366f1}",
    ".tbm-chip{flex:none;width:36px;height:36px;border-radius:11px;display:flex;align-items:center;justify-content:center;font-size:1.05rem;background:#eef2ff}",
    ".tbm-chip.tbm-success{background:#d1fae5}.tbm-chip.tbm-warning{background:#fef3c7}.tbm-chip.tbm-danger{background:#fee2e2}",
    ".tbm-txt{min-width:0;flex:1}",
    ".tbm-t{font-weight:650;font-size:.86rem;line-height:1.3}",
    ".tbm-b{font-size:.8rem;color:#6b7280;line-height:1.35;margin-top:2px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}",
    ".tbm-w{font-size:.7rem;color:#9ca3af;margin-top:3px}",
    ".tbm-empty{padding:34px 20px;text-align:center;color:#6b7280;font-size:.88rem}",
    ".tbm-empty span{display:block;font-size:2rem;margin-bottom:6px}",
    ".tbm-pf{display:flex;gap:8px;justify-content:space-between;padding:8px 12px;border-top:1px solid #e5e7eb;background:#fafbff}",
    ".tbm-cta{margin:0 12px 10px;padding:11px 12px;border-radius:14px;background:#eef2ff;display:flex;gap:10px;align-items:center;font-size:.8rem;color:#374151}",
    ".tbm-cta p{flex:1;line-height:1.35}",
    ".tbm-btn{border:none;border-radius:10px;background:#6366f1;color:#fff;font:600 .78rem system-ui,sans-serif;padding:8px 12px;cursor:pointer;white-space:nowrap}",
    ".tbm-toasts{position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:9800;display:flex;flex-direction:column;gap:8px;width:min(420px,calc(100vw - 16px));pointer-events:none}",
    ".tbm-toast{pointer-events:auto;display:flex;gap:10px;align-items:flex-start;padding:11px 13px;border-radius:16px;background:#1f2140;color:#fff;box-shadow:0 12px 34px rgba(0,0,0,.3);text-decoration:none;font-family:'Segoe UI',system-ui,sans-serif;animation:tbm-in .28s ease}",
    ".tbm-toast .tbm-t{font-size:.84rem}.tbm-toast .tbm-b{color:#c7cbe8;-webkit-line-clamp:2}",
    ".tbm-toast .tbm-chip{width:32px;height:32px;background:rgba(255,255,255,.12)}",
    "@keyframes tbm-in{from{opacity:0;transform:translateY(-10px)}to{opacity:1;transform:none}}",
    "html[data-theme='dark'] .tbm-bell{background:#1e2132;border-color:#343852;color:#d6d9f2}",
    "html[data-theme='dark'] .tbm-badge{box-shadow:0 0 0 2px #1e2132}",
    "html[data-theme='dark'] .tbm-panel{background:#191b2b;color:#e8eaf8;border-color:#2c3049}",
    "html[data-theme='dark'] .tbm-item{border-top-color:#262a40}",
    "html[data-theme='dark'] .tbm-item:hover{background:#20233a}",
    "html[data-theme='dark'] .tbm-item.tbm-unread{background:#1f2340}",
    "html[data-theme='dark'] .tbm-chip{background:#2a2e52}",
    "html[data-theme='dark'] .tbm-b,html[data-theme='dark'] .tbm-empty{color:#a3a8c9}",
    "html[data-theme='dark'] .tbm-pf{background:#16182a;border-top-color:#2c3049}",
    "html[data-theme='dark'] .tbm-cta{background:#242850;color:#d6d9f2}",
    "html[data-theme='dark'] .tbm-link{color:#a5b4fc}html[data-theme='dark'] .tbm-link:hover{background:#262a4d}",
    "@media (max-width:520px){.tbm-panel{left:8px!important;right:8px!important;width:auto}}",
    "@media (prefers-reduced-motion:reduce){.tbm-ring,.tbm-toast{animation:none}}"
  ].join("\n");

  // ── bell + panel ──────────────────────────────────────────────────────────
  var BELL_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>';

  function build() {
    document.head.appendChild(h("style", { text: css }));

    toastBox = h("div", { class: "tbm-toasts", "aria-live": "polite" });
    document.body.appendChild(toastBox);

    if (onNotifPage) return;                      // those pages have their own header

    bell = h("button", { class: "tbm-bell", type: "button", "aria-label": "Notifications", "aria-haspopup": "dialog", "aria-expanded": "false", onclick: togglePanel });
    bell.innerHTML = BELL_SVG;                     // static markup, no user text
    badge = h("span", { class: "tbm-badge", hidden: "" });
    bell.appendChild(badge);

    var host = document.querySelector(".topbar-right") || document.querySelector(".topbar") || document.querySelector("[data-notif-slot]");
    if (host) {
      if (host.classList.contains("topbar-right") || host.hasAttribute("data-notif-slot")) host.insertBefore(bell, host.firstChild);
      else { bell.style.marginLeft = "auto"; host.appendChild(bell); }
    } else {
      bell.classList.add("tbm-float");
      document.body.appendChild(bell);
    }

    panel = h("div", { class: "tbm-panel", role: "dialog", "aria-label": "Notifications" });
    list = h("div", { class: "tbm-list" });
    var head = h("div", { class: "tbm-ph" }, [
      h("b", { text: "Notifications" }),
      h("button", { class: "tbm-link", type: "button", text: "Mark all read", onclick: markAllRead }),
    ]);
    var foot = h("div", { class: "tbm-pf" }, [
      h("a", { class: "tbm-link", href: "/notifications/", text: "See all" }),
      h("a", { class: "tbm-link", href: "/notifications/settings/", text: "Settings" }),
    ]);
    panel.appendChild(head);
    panel.appendChild(h("div", { id: "tbm-cta-slot" }));
    panel.appendChild(list);
    panel.appendChild(foot);
    document.body.appendChild(panel);

    document.addEventListener("click", function (e) {
      if (panelOpen && !panel.contains(e.target) && !bell.contains(e.target)) closePanel();
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && panelOpen) { closePanel(); bell.focus(); } });
    window.addEventListener("resize", function () { if (panelOpen) place(); });
    setBadge(unread);
  }

  function place() {
    var r = bell.getBoundingClientRect();
    panel.style.top = Math.min(r.bottom + 8, window.innerHeight - 160) + "px";
    panel.style.right = Math.max(8, window.innerWidth - r.right) + "px";
    panel.style.left = "auto";
  }

  function togglePanel() { panelOpen ? closePanel() : openPanel(); }
  function openPanel() {
    panelOpen = true; place();
    panel.classList.add("tbm-open"); bell.setAttribute("aria-expanded", "true");
    renderCta(); renderList(); refresh(true);
  }
  function closePanel() { panelOpen = false; panel.classList.remove("tbm-open"); bell.setAttribute("aria-expanded", "false"); }

  function setBadge(n) {
    unread = n;
    if (!badge) return;
    if (n > 0) { badge.textContent = n > 99 ? "99+" : String(n); badge.hidden = false; }
    else badge.hidden = true;
    if (document.title) document.title = document.title.replace(/^\(\d+\+?\)\s/, "");
    if (n > 0) document.title = "(" + (n > 99 ? "99+" : n) + ") " + document.title;
  }

  function itemEl(n) {
    return h("a", { class: "tbm-item" + (n.read ? "" : " tbm-unread"), href: n.url }, [
      h("div", { class: "tbm-chip tbm-" + n.level, text: n.icon, "aria-hidden": "true" }),
      h("div", { class: "tbm-txt" }, [
        h("div", { class: "tbm-t", text: n.title }),
        n.body ? h("div", { class: "tbm-b", text: n.body }) : null,
        h("div", { class: "tbm-w", text: timeAgo(n.created) }),
      ]),
    ]);
  }

  function renderList() {
    if (!list) return;
    list.textContent = "";
    if (!items.length) {
      list.appendChild(h("div", { class: "tbm-empty" }, [h("span", { text: "🔔" }), document.createTextNode("You're all caught up.")]));
      return;
    }
    items.forEach(function (n) { list.appendChild(itemEl(n)); });
  }

  // ── data ──────────────────────────────────────────────────────────────────
  function refresh(force) {
    return api("/notifications/api/list/?limit=10").then(function (d) {
      var fresh = d.items.filter(function (n) { return n.id > lastId; });
      if (lastId && !force) fresh.slice().reverse().forEach(toast);
      if (fresh.length && lastId && !force) ringBell();
      if (d.items.length) lastId = Math.max(lastId, d.items[0].id);
      items = d.items;
      setBadge(d.unread);
      if (panelOpen) renderList();
    }).catch(function () { /* offline: try again next tick */ });
  }

  function markAllRead() {
    api("/notifications/api/read/", { method: "POST", body: { all: true } }).then(function (d) {
      items.forEach(function (n) { n.read = true; });
      setBadge(d.unread); renderList();
    });
  }

  function ringBell() {
    if (!bell) return;
    bell.classList.remove("tbm-ring"); void bell.offsetWidth; bell.classList.add("tbm-ring");
  }

  function toast(n) {
    var el = h("a", { class: "tbm-toast", href: n.url }, [
      h("div", { class: "tbm-chip", text: n.icon, "aria-hidden": "true" }),
      h("div", { class: "tbm-txt" }, [h("div", { class: "tbm-t", text: n.title }), n.body ? h("div", { class: "tbm-b", text: n.body }) : null]),
    ]);
    toastBox.appendChild(el);
    while (toastBox.children.length > 3) toastBox.removeChild(toastBox.firstChild);
    setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 6500);
  }

  // ── web push ──────────────────────────────────────────────────────────────
  function pushSupported() { return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window; }
  function isIos() { return /iphone|ipad|ipod/i.test(navigator.userAgent); }
  function isStandalone() { return window.matchMedia("(display-mode: standalone)").matches || window.navigator.standalone === true; }

  function keyBytes(b64) {
    var pad = "=".repeat((4 - (b64.length % 4)) % 4);
    var raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, function (c) { return c.charCodeAt(0); });
  }

  function swReady() {
    return navigator.serviceWorker.getRegistration("/").then(function (reg) {
      return reg ? navigator.serviceWorker.ready : navigator.serviceWorker.register("/service-worker.js").then(function () { return navigator.serviceWorker.ready; });
    });
  }

  function subscribeNow() {
    return swReady().then(function (reg) {
      return reg.pushManager.getSubscription().then(function (sub) {
        if (sub) return sub;
        return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(state.push.public_key) });
      }).catch(function () {                      // keys changed since the old subscription: start over
        return reg.pushManager.getSubscription().then(function (old) { return old ? old.unsubscribe() : null; }).then(function () {
          return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(state.push.public_key) });
        });
      });
    }).then(function (sub) {
      return api("/notifications/api/subscribe/", { method: "POST", body: sub.toJSON() }).then(function (r) {
        try { localStorage.setItem("tbm-push-sync:" + state.uid, String(Date.now())); } catch (e) {}
        return r;
      });
    });
  }

  // On every visit: if the person already allowed notifications, make sure this device is registered.
  function quietSync() {
    if (!pushSupported() || !state.push.configured || !state.push.enabled) return;
    if (Notification.permission !== "granted") return;
    var last = 0;
    try { last = parseInt(localStorage.getItem("tbm-push-sync:" + state.uid) || "0", 10); } catch (e) {}
    if (Date.now() - last < 12 * 3600 * 1000) return;
    subscribeNow().catch(function () {});
  }

  function pushStatus() {
    if (!pushSupported()) return Promise.resolve(isIos() && !isStandalone() ? "ios-install" : "unsupported");
    if (!state.push.configured) return Promise.resolve("not-configured");
    if (Notification.permission === "denied") return Promise.resolve("blocked");
    if (Notification.permission !== "granted") return Promise.resolve("off");
    return swReady().then(function (reg) { return reg.pushManager.getSubscription(); })
      .then(function (s) { return s ? "on" : "off"; }).catch(function () { return "off"; });
  }

  function enablePush() {
    if (!pushSupported()) return Promise.resolve("unsupported");
    return Notification.requestPermission().then(function (perm) {
      if (perm !== "granted") return perm === "denied" ? "blocked" : "off";
      return subscribeNow().then(function () { return "on"; });
    });
  }

  function disablePush() {
    return swReady().then(function (reg) { return reg.pushManager.getSubscription(); }).then(function (sub) {
      if (!sub) return "off";
      var endpoint = sub.endpoint;
      return sub.unsubscribe().then(function () {
        return api("/notifications/api/unsubscribe/", { method: "POST", body: { endpoint: endpoint } });
      }).then(function () { return "off"; });
    });
  }

  function renderCta() {
    var slot = document.getElementById("tbm-cta-slot");
    if (!slot) return;
    slot.textContent = "";
    pushStatus().then(function (st) {
      var text = null, action = null;
      if (st === "off") { text = "Get these alerts on your phone, even when the app is closed."; action = function () { enablePush().then(renderCta); }; }
      else if (st === "ios-install") { text = "On iPhone: tap Share → Add to Home Screen, then open the app to turn on push."; }
      if (!text) return;
      slot.appendChild(h("div", { class: "tbm-cta" }, [h("p", { text: text }), action ? h("button", { class: "tbm-btn", type: "button", text: "Turn on", onclick: action }) : null]));
    });
  }

  // ── start ─────────────────────────────────────────────────────────────────
  function poll() { if (document.visibilityState === "visible") refresh(false); }

  function start() {
    build();
    api("/notifications/api/state/").then(function (s) {
      state = s;
      setBadge(s.unread);
      return refresh(true);
    }).then(function () {
      quietSync();
      setInterval(poll, 45000);
      document.addEventListener("visibilitychange", poll);
      window.addEventListener("online", poll);
      if ("serviceWorker" in navigator) {
        navigator.serviceWorker.addEventListener("message", function (e) {
          if (e.data && e.data.type === "PUSH_RECEIVED") refresh(false);
        });
      }
    }).catch(function () { /* signed out or offline: the bell stays quiet */ });
  }

  window.TBMNotif = { enablePush: enablePush, disablePush: disablePush, pushStatus: pushStatus, refresh: function () { return refresh(false); }, api: api };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
