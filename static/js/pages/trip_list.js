
(function () {
  /* ── Filter + sort (client-side, on the server-rendered cards) ── */
  var grid = document.getElementById('grid');
  if (grid) {
    var q = document.getElementById('q'), year = document.getElementById('year'),
        sort = document.getElementById('sort'), shown = document.getElementById('shown'),
        none = document.getElementById('none');
    var cards = Array.prototype.slice.call(grid.querySelectorAll('.card'));
    var num = function (el, k) { return parseFloat(el.dataset[k]) || 0; };
    var sorters = {
      newest: function (a, b) { return num(b, 'end') - num(a, 'end') || num(b, 'id') - num(a, 'id'); },
      oldest: function (a, b) { return num(a, 'end') - num(b, 'end') || num(a, 'id') - num(b, 'id'); },
      high:   function (a, b) { return num(b, 'spent') - num(a, 'spent'); },
      low:    function (a, b) { return num(a, 'spent') - num(b, 'spent'); },
      long:   function (a, b) { return num(b, 'days') - num(a, 'days') || num(b, 'end') - num(a, 'end'); }
    };
    function apply() {
      var term = q.value.trim().toLowerCase(), y = year.value, n = 0;
      cards.sort(sorters[sort.value]).forEach(function (c) {
        var ok = (!term || c.dataset.dest.indexOf(term) > -1 || c.dataset.name.indexOf(term) > -1) &&
                 (!y || c.dataset.year === y);
        c.classList.toggle('hidden', !ok);
        if (ok) n++;
        grid.appendChild(c);
      });
      shown.textContent = n;
      none.style.display = n ? 'none' : 'block';
    }
    q.addEventListener('input', apply);
    year.addEventListener('change', apply);
    sort.addEventListener('change', apply);
  }

  /* ── Cover photo: open the shared manager, then repaint card + ring ── */
  function toast(t) { var el = document.getElementById('toast'); el.textContent = t; el.classList.add('show'); setTimeout(function () { el.classList.remove('show'); }, 2400); }

  function frame(img, res) { img.style.cssText = res.cover_style || ''; }

  function paintCard(card, res) {
    var cover = card.querySelector('.cover'), z = cover.querySelector('.cv-zoom'), mark = cover.querySelector('.mark');
    if (z) z.remove();
    if (res.has_cover) {
      cover.classList.remove('fallback'); if (mark) mark.remove();
      var wrap = document.createElement('div'); wrap.className = 'cv-zoom';
      var im = document.createElement('img'); im.src = res.cover_url; im.alt = card.dataset.title; frame(im, res);
      wrap.appendChild(im); cover.insertBefore(wrap, cover.firstChild);
    } else {
      cover.classList.add('fallback');
      if (!mark) { mark = document.createElement('i'); mark.className = 'ti ti-map-pin mark'; cover.insertBefore(mark, cover.firstChild); }
    }
    card.dataset.coverSrc = res.has_cover ? res.cover_url : '';
    card.dataset.px = res.pos_x; card.dataset.py = res.pos_y; card.dataset.zoom = res.zoom;
    var btn = card.querySelector('.cover-btn'); if (btn) btn.title = res.has_cover ? 'Change cover photo' : 'Add cover photo';

    // keep the 3D ring postcard in sync
    var face = document.querySelector('.face[data-trip="' + card.dataset.id + '"] .face-in');
    if (face) {
      var old = face.querySelector('img'); if (old) old.remove();
      if (res.has_cover) { var fi = document.createElement('img'); fi.src = res.cover_url; fi.alt = ''; fi.draggable = false; frame(fi, res); face.insertBefore(fi, face.firstChild); }
    }
  }

  window.openCover = function (tripId) {
    var card = document.getElementById('tc-' + tripId);
    if (!card || !window.TripCover) return;
    TripCover.open({
      postUrl: card.dataset.coverPost, title: card.dataset.title,
      src: card.dataset.coverSrc, px: card.dataset.px, py: card.dataset.py, zoom: card.dataset.zoom,
      onSaved: function (res, okMsg) { paintCard(card, res); toast(okMsg || 'Cover updated'); }
    });
  };

  /* ── 3D memory ring ── */
  var stage = document.getElementById('stage'), ring = document.getElementById('ring');
  if (stage && ring) {
    var faces = Array.prototype.slice.call(ring.querySelectorAll('.face')), n = faces.length;
    var reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var angle = 0, vel = reduce ? 0 : -0.14, tiltX = -9, tiltTarget = -9, dragging = false, moved = 0, lastX = 0, lastT = 0, visible = true, hover = false;

    function radius() {
      var w = faces[0].offsetWidth || 150;
      return Math.round((w / 2) / Math.tan(Math.PI / n) + 18);
    }
    function layout() { ring.style.setProperty('--r', radius() + 'px'); }
    function render() {
      ring.style.transform = 'rotateX(' + tiltX.toFixed(2) + 'deg) rotateY(' + angle.toFixed(2) + 'deg)';
      for (var i = 0; i < n; i++) {
        var a = (i * 360 / n + angle) * Math.PI / 180, facing = Math.cos(a);   // 1 = facing you
        faces[i].firstElementChild.style.setProperty('--b', (0.45 + 0.55 * Math.max(0, facing)).toFixed(3));
        faces[i].style.pointerEvents = facing > 0.25 ? 'auto' : 'none';
      }
    }
    var prev = performance.now();
    function tick(now) {
      var dt = Math.min(50, now - prev) / 16.67; prev = now;
      if (!dragging) {
        var target = reduce ? 0 : (hover ? -0.05 : -0.14);
        vel += (target - vel) * 0.04 * dt;                      // glide back to the idle spin
        angle += vel * dt;
      }
      tiltX += (tiltTarget - tiltX) * 0.08 * dt;
      render();
      if (visible && !document.hidden) requestAnimationFrame(tick); else running = false;
    }
    var running = false;
    function start() { if (!running) { running = true; prev = performance.now(); requestAnimationFrame(tick); } }

    layout(); render(); window.addEventListener('resize', function () { layout(); render(); });
    if (!reduce) {
      start();
      if ('IntersectionObserver' in window) new IntersectionObserver(function (e) { visible = e[0].isIntersecting; if (visible) start(); }).observe(stage);
      document.addEventListener('visibilitychange', function () { if (!document.hidden) start(); });
    }

    stage.addEventListener('pointerdown', function (e) {
      dragging = true; moved = 0; lastX = e.clientX; lastT = performance.now(); stage.classList.add('grabbing'); stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener('pointermove', function (e) {
      var r = stage.getBoundingClientRect(); tiltTarget = -9 + ((e.clientY - r.top) / r.height - 0.5) * -10;
      hover = true;
      if (!dragging) return;
      var dx = e.clientX - lastX, now = performance.now(); moved += Math.abs(dx);
      angle += dx * 0.45; vel = dx * 0.45 / Math.max(1, (now - lastT) / 16.67);
      lastX = e.clientX; lastT = now; if (reduce) render();
    });
    function up() { dragging = false; stage.classList.remove('grabbing'); if (reduce) vel = 0; else start(); }
    stage.addEventListener('pointerup', up); stage.addEventListener('pointercancel', up);
    stage.addEventListener('pointerleave', function () { hover = false; tiltTarget = -9; });
    stage.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') { angle += 360 / n; e.preventDefault(); render(); }
      if (e.key === 'ArrowRight') { angle -= 360 / n; e.preventDefault(); render(); }
    });
    // a drag is not a click: don't jump to a trip after spinning the ring
    ring.addEventListener('click', function (e) {
      var a = e.target.closest('a.face'); if (!a) return;
      if (moved > 6) { e.preventDefault(); return; }
      var card = document.querySelector(a.getAttribute('href'));
      if (card && !card.classList.contains('hidden')) {
        e.preventDefault();
        card.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'center' });
        card.classList.remove('flash'); void card.offsetWidth; card.classList.add('flash');
      }
    });
  }

  /* ── Tilting stat tiles ── */
  if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches && window.matchMedia('(hover:hover)').matches) {
    Array.prototype.forEach.call(document.querySelectorAll('.tile'), function (t) {
      t.addEventListener('pointermove', function (e) {
        var r = t.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
        t.style.setProperty('--ry', ((x - 0.5) * 16).toFixed(2) + 'deg'); t.style.setProperty('--rx', ((0.5 - y) * 14).toFixed(2) + 'deg');
        t.style.setProperty('--mx', (x * 100).toFixed(1) + '%'); t.style.setProperty('--my', (y * 100).toFixed(1) + '%');
        t.classList.add('live');
      });
      t.addEventListener('pointerleave', function () { t.classList.remove('live'); t.style.setProperty('--rx', '0deg'); t.style.setProperty('--ry', '0deg'); });
    });
  }
})();
