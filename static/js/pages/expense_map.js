
const EXPENSES = window.TBM_PAGE.expenses;

// ── Category helpers ──────────────────────────────────────────────────────────
const CAT_ICON = {
  'Accommodation': '🏨', 'Transport': '🚗', 'Food & Dining': '🍽️',
  'Drinks': '🍻', 'Shopping & Souvenirs': '🛍️', 'Emergency / Medical': '🏥',
  'Activities & Entertainment': '🎭', 'Tips & Service Charges': '🙏', 'Other': '💰'
};

function catIcon(cat) { return CAT_ICON[cat] || '💰'; }

// ── Map init ─────────────────────────────────────────────────────────────────
const map = L.map('map');

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© <a href="https://openstreetmap.org">OpenStreetMap</a> contributors',
  maxZoom: 19
}).addTo(map);

// ── Build markers ────────────────────────────────────────────────────────────
const markers = {};
const layerGroup = L.layerGroup().addTo(map);
const bounds = [];

EXPENSES.forEach(exp => {
  const icon = L.divIcon({
    className: '',
    html: `<div style="
      background:#6366f1;color:#fff;border-radius:50%;width:36px;height:36px;
      display:flex;align-items:center;justify-content:center;font-size:1.1rem;
      box-shadow:0 2px 8px rgba(0,0,0,.25);border:2px solid #fff;cursor:pointer;
    ">${catIcon(exp.category)}</div>`,
    iconSize: [36, 36],
    iconAnchor: [18, 36],
    popupAnchor: [0, -38],
  });

  const marker = L.marker([exp.lat, exp.lng], { icon })
    .bindPopup(`
      <div class="popup-inner">
        <div class="popup-title">${exp.title}</div>
        <div class="popup-amount">₹${exp.amount.toLocaleString('en-IN')}</div>
        <div class="popup-meta">
          ${catIcon(exp.category)} ${exp.category}<br>
          👤 ${exp.paid_by}<br>
          ${exp.location_name ? '📍 ' + exp.location_name : ''}
        </div>
      </div>
    `);

  marker.addTo(layerGroup);
  markers[exp.id] = marker;
  bounds.push([exp.lat, exp.lng]);
});

if (bounds.length > 0) {
  map.fitBounds(bounds, { padding: [40, 40] });
} else {
  map.setView([20.5937, 78.9629], 5); // India center fallback
}

// ── Sidebar list ─────────────────────────────────────────────────────────────
const listEl = document.getElementById('expense-list');
if (listEl) {
  EXPENSES.forEach(exp => {
    const div = document.createElement('div');
    div.className = 'exp-item';
    div.dataset.id = exp.id;
    div.innerHTML = `
      <div class="exp-item-top">
        <div class="cat-icon">${catIcon(exp.category)}</div>
        <div style="flex:1">
          <div class="exp-name">${exp.title}</div>
          <div class="exp-meta">${exp.category} · ${exp.paid_by}</div>
          ${exp.location_name ? `<div class="loc-badge">📍 ${exp.location_name}</div>` : ''}
        </div>
        <div class="exp-amount">₹${exp.amount.toLocaleString('en-IN')}</div>
      </div>
    `;
    div.addEventListener('click', () => {
      document.querySelectorAll('.exp-item').forEach(el => el.classList.remove('active'));
      div.classList.add('active');
      const m = markers[exp.id];
      map.setView([exp.lat, exp.lng], 15, { animate: true });
      m.openPopup();
    });
    listEl.appendChild(div);
  });
}

// ── Theme toggle ──────────────────────────────────────────────────────────────
function toggleTheme() {
  const t = document.documentElement.getAttribute('data-theme') === 'dark' ? '' : 'dark';
  document.documentElement.setAttribute('data-theme', t);
  localStorage.setItem('tbm-theme', t);
}
(function() {
  const saved = localStorage.getItem('tbm-theme') || '';
  if (saved) document.documentElement.setAttribute('data-theme', saved);
})();
