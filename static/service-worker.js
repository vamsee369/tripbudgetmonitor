// ─────────────────────────────────────────────────────────────────────────────
// TripBudgetMonitor Service Worker  v11  (Offline-first expenses)
// Strategy:
//   • Pages (incl. Add Expense) → Network-first, cache fallback (served offline)
//   • Auth / admin / export     → Network-only (show offline page if down)
//   • Static assets + CDN       → Cache-first, network fallback
//   • API/AJAX                  → Network-first, cached JSON fallback
//   • /offline-sync/*           → never touched (live connectivity probe + sync API)
//   • Background Sync           → syncs the IndexedDB queue itself (offline-sync.js
//                                 is imported below) and wakes any open page
// ─────────────────────────────────────────────────────────────────────────────

// v16: pages now share base.html + external CSS/icon files (see PRECACHE_ASSETS).
const CACHE_NAME = "tripbudget-v17";

// The offline queue/sync engine is shared with the page. If it can't be loaded
// (e.g. very first install while offline) the SW still works, it just can't
// sync on its own - open pages then do it.
try { importScripts("/static/offline-sync.js"); } catch (e) { /* optional */ }

// Static files pre-cached at install time
// The ?v= values MUST match the ones in templates/base.html (they are the exact URLs the
// pages request). Bump them together whenever css/tailwind.css or the icon subset change.
const PRECACHE_ASSETS = [
  "/static/css/tailwind.css?v=1",
  "/static/css/night.css?v=1",
  "/static/vendor/tabler/tabler-icons.subset.css?v=3.58.0",
  "/static/vendor/tabler/fonts/tabler-icons.subset.woff2?v=3.58.0",
  "/static/vendor/tabler/fonts/tabler-icons-filled.subset.woff2?v=3.58.0",
  "/static/manifest.json",
  "/static/trip/images/icon-192x192-v2.png",
  "/static/trip/images/icon-512x512-v2.png",
];

// ── URL Classification ────────────────────────────────────────────────────────

const WRITE_PAGE_PATTERNS = [
  /^\/make-trip\/?$/,
  /^\/login\/?$/,
  /^\/signup\/?$/,
  /^\/logout\/?$/,
  /^\/trip\/\d+\/edit\/?$/,
  /^\/trip\/\d+\/access\/?$/,
  /^\/trip\/\d+\/export-pdf\/?$/,
  /^\/trip\/\d+\/ocr-receipt\/?$/,
  /^\/trip\/\d+\/settlement\/mark-paid\/?$/,
  /^\/trip\/\d+\/settlement\/unmark-paid\/\d+\/?$/,
  /^\/notifications\/settings\/?$/,
  /^\/admin\//,
];

const READ_PAGE_PATTERNS = [
  /^\/$/,
  /^\/trip-history\/?$/,
  /^\/trip-list\/?$/,
  /^\/offline\/?$/,
  /^\/loading\/?$/,
  /^\/trip\/\d+\/add-expense\/?$/,     // must open offline - expenses are queued locally
  /^\/trip\/\d+\/view-expenses\/?$/,
  /^\/trip\/\d+\/dashboard\/?$/,
  /^\/trip\/\d+\/analytics\/?$/,
  /^\/trip\/\d+\/split-bill\/?$/,
  /^\/trip\/\d+\/settlement\/?$/,
  /^\/trip\/\d+\/photos\/?$/,
];

function isWritePage(pathname) {
  return WRITE_PAGE_PATTERNS.some((p) => p.test(pathname));
}

function isReadPage(pathname) {
  return READ_PAGE_PATTERNS.some((p) => p.test(pathname));
}

// ── Install ───────────────────────────────────────────────────────────────────

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async (cache) => {
      await Promise.all(
        PRECACHE_ASSETS.map(async (url) => {
          try {
            const res = await fetch(url, { cache: "no-cache" });
            if (res.ok) await cache.put(url, res);
            else console.warn("[SW] precache skipped:", url, res.status);
          } catch (e) {
            console.warn("[SW] precache failed:", url, e);
          }
        })
      );

      try {
        const offlineRes = await fetch("/offline/");
        if (offlineRes.ok) await cache.put("/offline/", offlineRes);
      } catch (e) {
        console.warn("[SW] could not cache offline page:", e);
      }

      try {
        const homeRes = await fetch("/");
        if (homeRes.ok) await cache.put("/", homeRes);
      } catch (e) {
        console.warn("[SW] could not cache home:", e);
      }
    })
  );
  self.skipWaiting();
});

// ── Activate ──────────────────────────────────────────────────────────────────

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.map((key) => {
          if (key !== CACHE_NAME) {
            console.log("[SW] deleting old cache:", key);
            return caches.delete(key);
          }
        })
      )
    )
  );
  self.clients.claim();
});

// ── Background Sync ───────────────────────────────────────────────────────────

self.addEventListener("sync", (event) => {
  if (event.tag === "sync-offline-expenses") {
    event.waitUntil(runBackgroundSync());
  }
});

async function runBackgroundSync() {
  // wake any open page so its UI updates...
  await notifyClientsToSync();
  // ...and sync ourselves, so it also works when the app is closed.
  if (self.TBMOfflineSync) {
    const result = await self.TBMOfflineSync.syncNow({ manual: true });
    // reject => the browser re-fires this sync event later (it has its own back-off)
    if (result && result.retry && !result.authRequired) throw new Error("sync incomplete, retry later");
  }
}

async function notifyClientsToSync() {
  const clients = await self.clients.matchAll({
    type: "window",
    includeUncontrolled: true,
  });
  for (const client of clients) {
    client.postMessage({ type: "SYNC_OFFLINE_EXPENSES" });
  }
}

// ── Message from page ─────────────────────────────────────────────────────────

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "CACHE_PAGES" && Array.isArray(event.data.urls)) {
    event.waitUntil(cachePages(event.data.urls));
    return;
  }
  if (event.data && event.data.type === "REGISTER_SYNC") {
    self.registration.sync
      .register("sync-offline-expenses")
      .catch(() => {
        // Background Sync not supported — page handles it via online event
      });
  }
});

// Warm the cache with pages the user will need without a connection
// (Add Expense, expense list, dashboard of the trip they are looking at).
async function cachePages(urls) {
  const cache = await caches.open(CACHE_NAME);
  await Promise.all(
    urls
      .filter((u) => typeof u === "string" && u.startsWith("/") && !u.startsWith("//"))
      .map(async (u) => {
        try {
          const res = await fetch(u, { credentials: "same-origin" });
          // a redirect here means "logged out" - never cache the login page under a trip URL
          if (res.ok && !res.redirected) await cache.put(u, res);
        } catch (e) { /* offline - keep whatever we already have */ }
      })
  );
}

// ── Web Push ──────────────────────────────────────────────────────────────────
// The server sends {title, body, url, nid, tag, icon, badge}. Chrome requires
// every push to show a notification, so we always do.

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = { title: "Trip Budget Monitor", body: event.data ? event.data.text() : "" };
  }
  const title = data.title || "Trip Budget Monitor";
  const options = {
    body: data.body || "",
    icon: data.icon || "/static/trip/images/icon-192x192-v2.png",
    badge: data.badge || "/static/trip/images/icon-192x192-v2.png",
    tag: data.tag || undefined,
    renotify: !!data.tag,
    timestamp: data.ts || Date.now(),
    data: { url: data.url || "/notifications/", nid: data.nid || null },
  };
  event.waitUntil(
    Promise.all([
      self.registration.showNotification(title, options),
      tellOpenPages({ type: "PUSH_RECEIVED" }),
    ])
  );
});

async function tellOpenPages(message) {
  const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
  wins.forEach((w) => w.postMessage(message));
}

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const d = event.notification.data || {};
  // /notifications/go/<id>/ marks it read and redirects to the right page.
  const target = d.nid ? "/notifications/go/" + d.nid + "/" : d.url || "/notifications/";
  event.waitUntil(
    (async () => {
      const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
      for (const w of wins) {
        if ("focus" in w) {
          await w.focus();
          if ("navigate" in w) {
            try { await w.navigate(target); } catch (e) { /* cross-scope: fall through */ }
          }
          return;
        }
      }
      await self.clients.openWindow(target);
    })()
  );
});

// The browser rotated the push subscription: register the new one with the server.
self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil(
    (async () => {
      try {
        const state = await (await fetch("/notifications/api/state/", { credentials: "include" })).json();
        if (!state.push || !state.push.public_key) return;
        const pad = "=".repeat((4 - (state.push.public_key.length % 4)) % 4);
        const raw = atob((state.push.public_key + pad).replace(/-/g, "+").replace(/_/g, "/"));
        const key = Uint8Array.from(raw, (c) => c.charCodeAt(0));
        const sub = await self.registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: key,
        });
        await fetch("/notifications/api/subscribe/", {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json", "X-CSRFToken": state.csrf },
          body: JSON.stringify(sub.toJSON()),
        });
      } catch (e) {
        /* the page will re-register on the next visit */
      }
    })()
  );
});

// ── Fetch ─────────────────────────────────────────────────────────────────────

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const url = new URL(request.url);

  if (request.method !== "GET") return;

  // Icon font / web fonts / chart libs from CDNs: cache them so pages still look right offline.
  if (url.origin !== self.location.origin) {
    if (CDN_HOSTS.includes(url.hostname)) event.respondWith(cdnCacheFirst(request));
    return;
  }

  const { pathname } = url;

  // Connectivity probe + sync API must always hit the network.
  if (pathname.startsWith("/offline-sync/")) return;

  // Notification JSON / redirects must always be live: never cache them.
  if (
    pathname.startsWith("/notifications/api/") ||
    pathname.startsWith("/notifications/go/") ||
    pathname.startsWith("/notifications/cron/")
  ) {
    return;
  }

  if (
    pathname.startsWith("/api/") ||
    pathname.endsWith("/heatmap-ajax/")
  ) {
    event.respondWith(networkFirstJSON(request));
    return;
  }

  if (request.destination === "document") {
    if (isWritePage(pathname)) {
      event.respondWith(networkOnlyWithOfflineFallback(request));
    } else if (isReadPage(pathname)) {
      event.respondWith(networkFirstPage(request));
    } else {
      event.respondWith(networkFirstPage(request));
    }
    return;
  }

  event.respondWith(cacheFirstAsset(request));
});

// ── Strategy Helpers ──────────────────────────────────────────────────────────

const CDN_HOSTS = [
  "cdn.jsdelivr.net",
  "cdnjs.cloudflare.com",
  "unpkg.com",
  "fonts.googleapis.com",
  "fonts.gstatic.com",
];

async function cdnCacheFirst(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  if (cached) return cached;
  try {
    const res = await fetch(request);
    // opaque (no-cors stylesheet/script) responses are fine to keep
    if (res.ok || res.type === "opaque") cache.put(request, res.clone());
    return res;
  } catch {
    return new Response("", { status: 408 });
  }
}

// Give up on a hanging request so a cached copy can be shown (flaky mobile data).
function raceTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const t = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (v) => { clearTimeout(t); resolve(v); },
      (e) => { clearTimeout(t); reject(e); }
    );
  });
}

async function networkFirstPage(request) {
  const cache = await caches.open(CACHE_NAME);
  const exact = await cache.match(request);
  try {
    // With a cached copy, wait max 6 s for the network; without one, wait longer.
    const networkResponse = await raceTimeout(fetch(request), exact ? 6000 : 30000);
    // Never cache redirects (a logged-out user would get the login page stored under the trip URL).
    if (networkResponse.ok && !networkResponse.redirected) {
      cache.put(request, networkResponse.clone());
    }
    return networkResponse;
  } catch {
    const cached =
      exact ||
      (await cache.match("/")) ||
      (await cache.match("/offline/"));
    return (
      cached ||
      new Response(offlineFallbackHTML(), {
        headers: { "Content-Type": "text/html" },
      })
    );
  }
}

async function networkOnlyWithOfflineFallback(request) {
  try {
    return await fetch(request);
  } catch {
    const cache = await caches.open(CACHE_NAME);
    const offlinePage = await cache.match("/offline/");
    return (
      offlinePage ||
      new Response(offlineFallbackHTML(), {
        headers: { "Content-Type": "text/html" },
      })
    );
  }
}

async function cacheFirstAsset(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  if (cached) return cached;

  try {
    const networkResponse = await fetch(request);
    if (networkResponse.status === 200) {
      cache.put(request, networkResponse.clone());
    }
    return networkResponse;
  } catch {
    return new Response("", { status: 408 });
  }
}

async function networkFirstJSON(request) {
  const cache = await caches.open(CACHE_NAME);
  try {
    const networkResponse = await fetch(request);
    if (networkResponse.ok) {
      cache.put(request, networkResponse.clone());
    }
    return networkResponse;
  } catch {
    const cached = await cache.match(request);
    return (
      cached ||
      new Response(JSON.stringify({ offline: true, data: [] }), {
        headers: { "Content-Type": "application/json" },
      })
    );
  }
}

function offlineFallbackHTML() {
  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no"/>
  <title>Offline – TripBudget</title>
  <style>
    body{font-family:system-ui,sans-serif;background:#f0f4f8;display:flex;
         align-items:center;justify-content:center;min-height:100vh;margin:0}
    .card{background:#fff;border-radius:20px;padding:2.5rem 2rem;
          text-align:center;max-width:380px;box-shadow:0 8px 32px rgba(0,0,0,.08)}
    h1{color:#1f2937;margin:.75rem 0 .5rem}
    p{color:#6b7280;font-size:.9rem;line-height:1.6}
    button{margin-top:1.5rem;background:#6366f1;color:#fff;border:none;
           border-radius:10px;padding:.65rem 1.75rem;font-size:.95rem;
           font-weight:600;cursor:pointer}
  </style>
</head>
<body>
  <div class="card">
    <div style="font-size:3rem">📶</div>
    <h1>You're Offline</h1>
    <p>No internet connection. Reconnect to continue managing your trips.</p>
    <button onclick="location.reload()">Try Again</button>
  </div>
  <script>window.addEventListener('online',()=>location.reload())</script>
</body>
</html>`;
}
