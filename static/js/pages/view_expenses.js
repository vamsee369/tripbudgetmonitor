
  let cards = Array.from(document.querySelectorAll('.expense-item'));
  // offline-sync.js injects 'Pending Sync' cards; re-read the list + re-apply filters/totals
  window.addEventListener('tbm:pending-rendered', () => {
    cards = Array.from(document.querySelectorAll('.expense-item'));
    applyFilters();
  });
  const activePills = new Set();
  let drawerOpen = false;

  function onSearch() {
    const val = document.getElementById('search-inp').value;
    document.getElementById('search-clear').classList.toggle('show', val.length > 0);
    applyFilters();
  }
  function clearSearch() {
    document.getElementById('search-inp').value = '';
    document.getElementById('search-clear').classList.remove('show');
    applyFilters();
  }
  function toggleDrawer() {
    drawerOpen = !drawerOpen;
    document.getElementById('filter-drawer').classList.toggle('open', drawerOpen);
    document.getElementById('filter-btn').classList.toggle('active', drawerOpen);
  }
  function togglePill(btn) {
    const key = btn.dataset.key;
    if (activePills.has(key)) { activePills.delete(key); btn.classList.remove('on'); }
    else { activePills.add(key); btn.classList.add('on'); }
    applyFilters();
  }
  function applyFilters() {
    const q       = document.getElementById('search-inp').value.trim().toLowerCase();
    const member  = document.getElementById('f-member').value.toLowerCase();
    const cat     = document.getElementById('f-cat').value.toLowerCase();
    const rtype   = document.getElementById('f-rtype').value.toLowerCase();
    const minA    = parseFloat(document.getElementById('f-min').value) || 0;
    const maxA    = parseFloat(document.getElementById('f-max').value) || Infinity;
    const dateFrom= document.getElementById('f-from').value;
    const dateTo  = document.getElementById('f-to').value;
    let visible = 0, total = 0;
    cards.forEach(c => {
      const title    = c.dataset.title || '';
      const desc     = c.dataset.description || '';
      const merchant = c.dataset.merchant || '';
      const paidby   = c.dataset.paidby || '';
      const amount   = parseFloat(c.dataset.amount) || 0;
      const date     = c.dataset.date || '';
      const payment  = c.dataset.payment || '';
      const receiptType = c.dataset.receiptType || '';
      const recurring   = c.dataset.recurring;
      const favorite    = c.dataset.favorite;
      const show = (
        (!q || title.includes(q) || desc.includes(q) || merchant.includes(q) || paidby.includes(q)) &&
        (!member || paidby === member) &&
        (!cat    || c.dataset.category === cat) &&
        (!rtype  || receiptType === rtype) &&
        (amount >= minA && amount <= maxA) &&
        (!dateFrom || date >= dateFrom) &&
        (!dateTo   || date <= dateTo) &&
        (!activePills.has('starred')   || favorite  === 'yes') &&
        (!activePills.has('recurring') || recurring === 'yes') &&
        (!activePills.has('upi')       || payment   === 'upi') &&
        (!activePills.has('cash')      || payment   === 'cash') &&
        (!activePills.has('card')      || payment   === 'card')
      );
      c.classList.toggle('hidden', !show);
      if (show) {
        visible++; total += amount;
        const titleEl = c.querySelector('.title-text');
        if (titleEl) {
          const raw = titleEl.textContent;
          titleEl.innerHTML = q ? raw.replace(new RegExp(`(${escRe(q)})`, 'gi'), '<mark>$1</mark>') : raw;
        }
      }
    });
    document.getElementById('result-count').textContent = visible;
    document.getElementById('result-total').textContent = '₹' + total.toLocaleString('en-IN', {minimumFractionDigits:0, maximumFractionDigits:0});
    document.getElementById('no-results').style.display = visible === 0 && cards.length > 0 ? 'block' : 'none';
    updateChips(); updateFilterDot();
  }
  function escRe(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); }
  function toggleSuggestions(btn) {
    const grid = document.getElementById('sug-grid');
    const collapsed = grid.classList.toggle('collapsed');
    btn.textContent = collapsed ? 'Show ▼' : 'Hide ▲';
  }
  function updateChips() {
    const row = document.getElementById('chips-row');
    row.innerHTML = '';
    const q      = document.getElementById('search-inp').value.trim();
    const member = document.getElementById('f-member').value;
    const cat    = document.getElementById('f-cat').value;
    const rtype  = document.getElementById('f-rtype').value;
    const min    = document.getElementById('f-min').value;
    const max    = document.getElementById('f-max').value;
    const from   = document.getElementById('f-from').value;
    const to     = document.getElementById('f-to').value;
    const addChip = (label, clear) => {
      const el = document.createElement('span');
      el.className = 'chip';
      el.innerHTML = `${label} <i class="ti ti-x"></i>`;
      el.onclick = clear; row.appendChild(el);
    };
    if (q)      addChip(`"${q}"`,            () => clearSearch());
    if (member) addChip(`👤 ${member}`,      () => { document.getElementById('f-member').value=''; applyFilters(); });
    if (cat)    addChip(`🏷 ${cat}`,         () => { document.getElementById('f-cat').value=''; applyFilters(); });
    if (rtype)  addChip(`🧾 ${rtype}`,       () => { document.getElementById('f-rtype').value=''; applyFilters(); });
    if (min)    addChip(`₹ ≥ ${min}`,        () => { document.getElementById('f-min').value=''; applyFilters(); });
    if (max)    addChip(`₹ ≤ ${max}`,        () => { document.getElementById('f-max').value=''; applyFilters(); });
    const dmy = iso => iso.slice(8, 10) + '/' + iso.slice(5, 7) + '/' + iso.slice(0, 4);   // yyyy-mm-dd -> dd/mm/yyyy
    if (from)   addChip(`From ${dmy(from)}`,  () => { clearDateField('f-from'); applyFilters(); });
    if (to)     addChip(`To ${dmy(to)}`,      () => { clearDateField('f-to'); applyFilters(); });
    activePills.forEach(key => {
      addChip(key.charAt(0).toUpperCase()+key.slice(1), () => {
        activePills.delete(key);
        document.querySelector(`.qpill[data-key="${key}"]`).classList.remove('on');
        applyFilters();
      });
    });
    if (row.children.length > 0) {
      const cl = document.createElement('span');
      cl.className = 'chip-reset';
      cl.innerHTML = `<i class="ti ti-x"></i> Clear all`;
      cl.onclick = resetAll; row.appendChild(cl);
    }
  }
  function updateFilterDot() {
    const anyActive =
      document.getElementById('search-inp').value.trim() ||
      document.getElementById('f-member').value || document.getElementById('f-cat').value ||
      document.getElementById('f-rtype').value  || document.getElementById('f-min').value  ||
      document.getElementById('f-max').value    || document.getElementById('f-from').value ||
      document.getElementById('f-to').value     || activePills.size > 0;
    document.getElementById('filter-btn').classList.toggle('has-active', !!anyActive);
  }
  // The date boxes are dd/mm/yyyy pickers (see js/dates.js): clear through the picker so the visible box empties too.
  function clearDateField(id) {
    const el = document.getElementById(id);
    if (el._flatpickr) el._flatpickr.clear(); else el.value = '';
  }
  function resetAll() {
    document.getElementById('search-inp').value = '';
    document.getElementById('search-clear').classList.remove('show');
    ['f-member','f-cat','f-rtype'].forEach(id => document.getElementById(id).value='');
    ['f-min','f-max'].forEach(id => document.getElementById(id).value='');
    ['f-from','f-to'].forEach(clearDateField);
    activePills.clear();
    document.querySelectorAll('.qpill').forEach(p => p.classList.remove('on'));
    applyFilters();
  }
  const CSRF = window.TBM_PAGE.csrf;
  function toggleFavorite(id, btn) {
    fetch(`/expense/${id}/toggle-favorite/`, {
      method: 'POST', headers: {'X-CSRFToken': CSRF}
    }).then(r => r.json()).then(data => {
      const card = document.getElementById('expense-'+id);
      if (data.is_favorite) {
        btn.textContent='★'; btn.title='Remove from favourites';
        btn.classList.add('on'); card.classList.add('favorited'); card.dataset.favorite='yes';
      } else {
        btn.textContent='☆'; btn.title='Add to favourites';
        btn.classList.remove('on'); card.classList.remove('favorited'); card.dataset.favorite='no';
      }
      applyFilters();
    });
  }
  function openLightbox(url) {
    document.getElementById('lightbox-img').src = url;
    document.getElementById('lightbox').classList.add('show');
  }
  function closeLightbox() { document.getElementById('lightbox').classList.remove('show'); }
