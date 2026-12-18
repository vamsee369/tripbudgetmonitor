(function () {
  var wrap = document.getElementById('tbm-progress');
  var bar  = document.getElementById('tbm-progress-bar');
  if (!wrap || !bar) return;

  var timers = [], active = false, busyForms = [];
  function later(fn, ms) { timers.push(setTimeout(fn, ms)); }

  function start() {
    if (active) return;
    active = true;
    wrap.style.opacity = '1';
    bar.style.transition = 'none';
    bar.style.width = '0';
    void bar.offsetWidth;                                   // restart the transition
    bar.style.transition = 'width .35s ease-out';
    bar.style.width = '30%';
    later(function () { bar.style.width = '55%'; }, 250);
    later(function () { bar.style.transition = 'width 2.5s ease-out'; bar.style.width = '80%'; }, 700);
    later(function () { bar.style.transition = 'width 10s ease-out'; bar.style.width = '92%'; }, 3300);
    later(reset, 20000);                                    // never leave it stuck (cancelled load, download…)
  }
  function reset() {
    for (var i = 0; i < timers.length; i++) clearTimeout(timers[i]);
    timers = []; active = false;
    wrap.style.opacity = '0';
    bar.style.transition = 'none';
    bar.style.width = '0';
  }

  // Same-site link clicks (skips #anchors, new tabs, downloads, mailto:/tel:/upi:// … and file exports).
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest('a[href]') : null;
    if (!a || a.hasAttribute('download') || a.hasAttribute('data-no-progress')) return;
    if (a.target && a.target !== '_self') return;
    var u;
    try { u = new URL(a.href, location.href); } catch (err) { return; }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return;
    if (u.origin !== location.origin) return;
    if (u.hash && u.pathname === location.pathname && u.search === location.search) return;   // in-page anchor
    if (/\/export-pdf\/?$/.test(u.pathname)) return;                                           // file download
    start();
  });

  // Form posts: show progress AND stop a second submit while the first is still in flight
  // (the old full-screen overlay used to do that job by covering the buttons).
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || f.tagName !== 'FORM') return;
    if ((f.getAttribute('method') || 'get').toLowerCase() === 'get') return;
    if ((f.target && f.target !== '_self') || f.hasAttribute('data-no-progress')) return;
    if (busyForms.indexOf(f) !== -1) { e.preventDefault(); return; }
    setTimeout(function () {                                // let the page's own handlers run first
      if (e.defaultPrevented) return;                       // they took over (validation, fetch, confirm…)
      busyForms.push(f);
      setTimeout(function () { var i = busyForms.indexOf(f); if (i !== -1) busyForms.splice(i, 1); }, 15000);
      start();
    }, 0);
  });

  // Back/forward cache restores the page as it was: clear any in-flight state.
  window.addEventListener('pageshow', function (e) { if (e.persisted) { busyForms = []; reset(); } });
})();
