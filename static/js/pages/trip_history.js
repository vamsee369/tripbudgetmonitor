
  let activeFilter = 'all';

  // Count ongoing/completed on load
  (function() {
    const cards = document.querySelectorAll('.trip-card');
    let on = 0, done = 0;
    cards.forEach(c => {
      if (c.dataset.status === 'ongoing') on++;
      else done++;
    });
    const oe = document.getElementById('count-ongoing');
    const ce = document.getElementById('count-completed');
    if (oe) oe.textContent = on;
    if (ce) ce.textContent = done;
  })();

  function setPill(btn, filter) {
    activeFilter = filter;
    document.querySelectorAll('.fpill').forEach(p => {
      p.className = 'fpill';
      if (p.dataset.filter === filter) {
        p.classList.add(filter === 'ongoing' ? 'on-yellow' : filter === 'completed' ? 'on-green' : 'on');
      }
    });
    applyFilters();
  }

  function applyFilters() {
    const q = document.getElementById('search-inp').value.trim().toLowerCase();
    const cards = Array.from(document.querySelectorAll('.trip-card'));
    let visible = 0;

    cards.forEach(c => {
      const matchQ      = !q || c.dataset.name.includes(q) || c.dataset.dest.includes(q) || (c.dataset.participants||'').includes(q);
      const matchFilter = activeFilter === 'all' || c.dataset.status === activeFilter;
      const show = matchQ && matchFilter;
      c.classList.toggle('hidden', !show);
      if (show) visible++;
    });

    document.getElementById('result-count').textContent = visible;
    document.getElementById('no-results').style.display = visible === 0 ? 'block' : 'none';

    // Sort visible cards
    const sort = document.getElementById('sort-sel').value;
    const list = document.getElementById('trip-list');
    const visible_cards = cards.filter(c => !c.classList.contains('hidden'));
    visible_cards.sort((a, b) => {
      if (sort === 'oldest') return a.dataset.date.localeCompare(b.dataset.date);
      if (sort === 'name')   return a.dataset.name.localeCompare(b.dataset.name);
      return b.dataset.date.localeCompare(a.dataset.date); // newest
    });
    visible_cards.forEach(c => list.appendChild(c));
  }
