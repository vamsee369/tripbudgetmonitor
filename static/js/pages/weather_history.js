
const WEATHER = window.TBM_PAGE.weather;

function dayClass(code) {
  if (!code && code !== 0) return '';
  if (code === 0 || code === 1) return 'sunny';
  if (code >= 51 && code <= 67) return 'rainy';
  if (code >= 71 && code <= 77) return 'snowy';
  if (code >= 80 && code <= 82) return 'rainy';
  if (code >= 95) return 'stormy';
  return '';
}

function fmtDate(s) {
  const d = new Date(s + 'T00:00:00');
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

function fmtDateShort(s) {
  const d = new Date(s + 'T00:00:00');
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

if (WEATHER && WEATHER.length > 0) {
  // ── Summary pills ─────────────────────────────────────────────────────────
  const pillsEl = document.getElementById('summary-pills');
  const codes = WEATHER.map(d => d.code || 0);
  const rainyDays  = codes.filter(c => (c >= 51 && c <= 67) || (c >= 80 && c <= 82)).length;
  const sunnyDays  = codes.filter(c => c === 0 || c === 1).length;
  const snowDays   = codes.filter(c => c >= 71 && c <= 77).length;
  const stormDays  = codes.filter(c => c >= 95).length;
  const avgMax     = (WEATHER.reduce((s,d) => s + (d.temp_max || 0), 0) / WEATHER.length).toFixed(1);
  const avgMin     = (WEATHER.reduce((s,d) => s + (d.temp_min || 0), 0) / WEATHER.length).toFixed(1);
  const totalPrecip= WEATHER.reduce((s,d) => s + (d.precip || 0), 0).toFixed(1);

  const pills = [
    { icon:'☀️', label:`${sunnyDays} Sunny day${sunnyDays !== 1 ? 's' : ''}` },
    { icon:'🌧️', label:`${rainyDays} Rainy day${rainyDays !== 1 ? 's' : ''}` },
    { icon:'❄️', label:`${snowDays} Snow day${snowDays !== 1 ? 's' : ''}` },
    { icon:'⛈️', label:`${stormDays} Storm day${stormDays !== 1 ? 's' : ''}` },
    { icon:'🌡️', label:`Avg max ${avgMax}°C` },
    { icon:'💧', label:`${totalPrecip} mm total rain` },
  ].filter(p => {
    // hide zero-counts for cleaner display
    if (p.label.startsWith('0 Snow') || p.label.startsWith('0 Storm')) return false;
    return true;
  });

  pills.forEach(p => {
    const div = document.createElement('div');
    div.className = 'summary-pill';
    div.innerHTML = `<span class="icon">${p.icon}</span> ${p.label}`;
    pillsEl.appendChild(div);
  });

  // ── Temperature Chart ─────────────────────────────────────────────────────
  const labels = WEATHER.map(d => fmtDateShort(d.date));
  const maxTemps = WEATHER.map(d => d.temp_max);
  const minTemps = WEATHER.map(d => d.temp_min);

  const isDark = () => document.documentElement.getAttribute('data-theme') === 'dark';

  new Chart(document.getElementById('temp-chart'), {
    type: 'line',
    data: {
      labels,
      datasets: [
        { label: 'Max °C', data: maxTemps, borderColor: '#ef4444', backgroundColor: 'rgba(239,68,68,.1)', tension: .4, fill: false, pointRadius: 3 },
        { label: 'Min °C', data: minTemps, borderColor: '#0ea5e9', backgroundColor: 'rgba(14,165,233,.1)', tension: .4, fill: false, pointRadius: 3 },
      ]
    },
    options: {
      responsive: true,
      plugins: { legend: { position: 'top' } },
      scales: {
        y: { title: { display: true, text: '°C' } }
      }
    }
  });

  // ── Precipitation Chart ───────────────────────────────────────────────────
  const precips = WEATHER.map(d => d.precip || 0);
  new Chart(document.getElementById('precip-chart'), {
    type: 'bar',
    data: {
      labels,
      datasets: [
        { label: 'Precipitation (mm)', data: precips,
          backgroundColor: precips.map(v => v > 10 ? 'rgba(14,165,233,.8)' : 'rgba(14,165,233,.4)'),
          borderColor: '#0ea5e9', borderWidth: 1, borderRadius: 4 }
      ]
    },
    options: {
      responsive: true,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, title: { display: true, text: 'mm' } } }
    }
  });

  // ── Daily cards ───────────────────────────────────────────────────────────
  const grid = document.getElementById('daily-grid');
  WEATHER.forEach(d => {
    const cls = dayClass(d.code);
    const div = document.createElement('div');
    div.className = `day-card ${cls}`;
    div.innerHTML = `
      <div class="day-date">${fmtDate(d.date)}</div>
      <div class="day-icon">${d.icon || '🌡️'}</div>
      <div class="day-label">${d.label || ''}</div>
      <div class="temp-row">
        <span class="temp-max">▲ ${d.temp_max != null ? d.temp_max + '°' : '—'}</span>
        <span class="temp-min">▼ ${d.temp_min != null ? d.temp_min + '°' : '—'}</span>
      </div>
      ${d.precip ? `<div class="day-precip">💧 ${d.precip} mm</div>` : ''}
      ${d.wind ? `<div class="day-precip">💨 ${d.wind} km/h</div>` : ''}
    `;
    grid.appendChild(div);
  });
}

// ── Fetch button loading state ────────────────────────────────────────────────
const fetchForm = document.getElementById('fetch-form');
if (fetchForm) {
  fetchForm.addEventListener('submit', () => {
    const btn = document.getElementById('fetch-btn');
    btn.disabled = true;
    btn.innerHTML = '<i class="ti ti-loader"></i> Fetching…';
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
