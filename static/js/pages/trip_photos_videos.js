
(function () {
  function toast(t) { var el = document.getElementById('toast'); el.textContent = t; el.classList.add('show'); setTimeout(function () { el.classList.remove('show'); }, 2400); }
  if (window.TBM_PAGE.saved) toast('Album links saved');

  /* ── Cover photo ── */
  var cb = document.getElementById('cover-btn');
  if (cb && window.TripCover) {
    var hero = document.querySelector('.hero');
    var state = { src: window.TBM_PAGE.coverSrc, px: window.TBM_PAGE.coverPx, py: window.TBM_PAGE.coverPy, zoom: window.TBM_PAGE.coverZoom };
    cb.onclick = function () {
      TripCover.open({
        postUrl: window.TBM_PAGE.coverPostUrl, title: window.TBM_PAGE.coverTitle,
        src: state.src, px: state.px, py: state.py, zoom: state.zoom,
        onSaved: function (res, msg) {
          var im = document.getElementById('hero-img');
          if (res.has_cover) {
            if (!im) { im = document.createElement('img'); im.id = 'hero-img'; im.className = 'bg'; im.alt = ''; hero.insertBefore(im, hero.firstChild); }
            im.src = res.cover_url; im.style.cssText = res.cover_style;
          } else if (im) im.remove();
          state = { src: res.has_cover ? res.cover_url : '', px: res.pos_x, py: res.pos_y, zoom: res.zoom };
          cb.innerHTML = '<i class="ti ti-camera"></i> ' + (res.has_cover ? 'Change cover' : 'Add cover photo');
          toast(msg || 'Cover updated');
        }
      });
    };
  }

  /* ── Manage links sheet ── */
  var sheet = document.getElementById('sheet');
  if (sheet) {
    var rows = document.getElementById('rows'), tpl = document.getElementById('row-tpl'), MAX = window.TBM_PAGE.maxLinks;
    function openSheet() { if (!rows.children.length) addRow(); sheet.classList.add('open'); document.body.style.overflow = 'hidden'; var f = rows.querySelector('.url'); if (f) f.focus(); }
    function closeSheet() { sheet.classList.remove('open'); document.body.style.overflow = ''; }
    function addRow() { if (rows.children.length >= MAX) { toast('You can add up to ' + MAX + ' links.'); return; } rows.appendChild(tpl.content.cloneNode(true)); var l = rows.querySelectorAll('.url'); l[l.length - 1].focus(); }
    ['manage-btn', 'manage-btn-2'].forEach(function (id) { var b = document.getElementById(id); if (b) b.onclick = openSheet; });
    document.getElementById('add-row').onclick = addRow;
    document.getElementById('sheet-cancel').onclick = closeSheet;
    sheet.addEventListener('mousedown', function (e) { if (e.target === sheet) closeSheet(); });
    rows.addEventListener('click', function (e) { var d = e.target.closest('.del'); if (d) d.closest('.row').remove(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeSheet(); });
  }

  /* ── Photos: show all + lightbox ── */
  var more = document.getElementById('more-btn'), grid = document.getElementById('moments');
  if (more) more.onclick = function () { grid.classList.add('show-all'); more.remove(); };
  var lb = document.getElementById('lb');
  if (grid && lb) {
    var idx = 0, items = function () { return Array.prototype.filter.call(grid.querySelectorAll('.moment'), function (m) { return grid.classList.contains('show-all') || !m.classList.contains('extra'); }); };
    function show(i) {
      var list = items(); if (!list.length) return; idx = (i + list.length) % list.length; var m = list[idx];
      document.getElementById('lb-img').src = m.dataset.full; document.getElementById('lb-img').alt = m.dataset.title;
      document.getElementById('lb-cap').innerHTML = ''; var c = document.getElementById('lb-cap');
      c.appendChild(document.createTextNode(m.dataset.title)); var s = document.createElement('small'); s.textContent = m.dataset.sub; c.appendChild(s);
      lb.classList.add('open'); document.body.style.overflow = 'hidden';
    }
    function hide() { lb.classList.remove('open'); document.body.style.overflow = ''; }
    grid.addEventListener('click', function (e) { var m = e.target.closest('.moment'); if (m) show(items().indexOf(m)); });
    document.getElementById('lb-x').onclick = hide; document.getElementById('lb-p').onclick = function () { show(idx - 1); }; document.getElementById('lb-n').onclick = function () { show(idx + 1); };
    lb.addEventListener('click', function (e) { if (e.target === lb) hide(); });
    document.addEventListener('keydown', function (e) { if (!lb.classList.contains('open')) return; if (e.key === 'Escape') hide(); if (e.key === 'ArrowLeft') show(idx - 1); if (e.key === 'ArrowRight') show(idx + 1); });
  }
})();
