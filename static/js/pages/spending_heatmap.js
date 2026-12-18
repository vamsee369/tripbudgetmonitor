
// ═══════════════════════════════════════════════
// INIT
// ═══════════════════════════════════════════════
const PD  = JSON.parse(document.getElementById('page-data').textContent);
const AED = JSON.parse(document.getElementById('all-exp-data').textContent);

let curYear  = PD.year, curMonth = PD.month;
let curDays  = PD.calDays, expByDay = PD.expByDay;
let pieLabels = PD.pieLabels, pieAmounts = PD.pieAmounts;
let curMonthName = PD.monthName;
const TODAY  = PD.today;
const TRIP_START = PD.tripStart;
const TRIP_END   = PD.tripEnd;
const PARTICIPANTS = PD.participants || [];

const TRIP_START_DATE = new Date(TRIP_START + 'T00:00:00');
const TRIP_END_DATE   = new Date(TRIP_END   + 'T00:00:00');

// ═══════════════════════════════════════════════
// TRIP MONTH BADGE — shown at top of calendar card
// ═══════════════════════════════════════════════
(function() {
  const badge = document.getElementById('trip-month-badge');
  if (!badge) return;
  const startStr = TRIP_START_DATE.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });
  const endStr   = TRIP_END_DATE.toLocaleDateString('en-IN',   { month: 'long', year: 'numeric' });
  if (startStr === endStr) {
    badge.textContent = '🗓️ Trip Month: ' + startStr;
  } else {
    badge.textContent = '🗓️ Trip: ' + startStr + ' → ' + endStr;
  }
})();

// ═══════════════════════════════════════════════
// CALENDAR EVENTS  (birthdays, payment reminders, expense reminders)
// ═══════════════════════════════════════════════
const MEMBER_AVATARS_COLORS = ['#6366f1','#10b981','#f59e0b','#ef4444','#a855f7','#06b6d4','#f97316','#ec4899'];
const MEMBER_BIRTHDAYS = PD.memberBirthdays || {};

// Build events map: date-string → array of event objects
const EVENTS = {};

function addEvent(dateStr, event) {
  if (!EVENTS[dateStr]) EVENTS[dateStr] = [];
  EVENTS[dateStr].push(event);
}

// Trip start & end
addEvent(TRIP_START, { type:'trip-start', icon:'🛫', label:'Trip starts: ' + PD.tripName, color:'var(--green)', badgeClass:'start-tag' });
addEvent(TRIP_END,   { type:'trip-end',   icon:'🏁', label:'Trip ends: ' + PD.tripName,   color:'var(--red)',   badgeClass:'end-tag' });

// Payment reminder — last day of each month in the trip date range
(function() {
  const s = new Date(TRIP_START + 'T00:00:00');
  const e = new Date(TRIP_END   + 'T00:00:00');
  let d = new Date(s.getFullYear(), s.getMonth() + 1, 0);
  while (d <= e) {
    const ds = d.toISOString().slice(0,10);
    addEvent(ds, { type:'payment', icon:'💳', label:'Monthly payment reminder', color:'var(--orange)', badgeClass:'pay-tag' });
    d = new Date(d.getFullYear(), d.getMonth() + 2, 0);
  }
})();

// Expense reminder — midpoint of trip
(function() {
  const s = new Date(TRIP_START + 'T00:00:00');
  const e = new Date(TRIP_END   + 'T00:00:00');
  const mid = new Date((s.getTime() + e.getTime()) / 2);
  mid.setDate(1);
  const midStr = mid.toISOString().slice(0,10);
  addEvent(midStr, { type:'reminder', icon:'📋', label:'Mid-trip budget check', color:'var(--yellow)', badgeClass:'event-tag' });
})();

// Member birthdays
PARTICIPANTS.forEach(name => {
  if (!name) return;
  const mmdd = MEMBER_BIRTHDAYS[name];
  if (!mmdd) return;
  const [mm, dd] = mmdd.split('-').map(Number);
  if (!mm || !dd) return;
  window.TBM_PAGE.years.forEach(function (y) {
  (function() {
    const ds = `${y}-${String(mm).padStart(2,'0')}-${String(dd).padStart(2,'0')}`;
    addEvent(ds, { type:'birthday', icon:'🎂', label:`${name}'s Birthday`, color:'var(--pink)', badgeClass:'bday-tag' });
  })();
  });
});

// ═══════════════════════════════════════════════
// HELPERS
// ═══════════════════════════════════════════════
function lvl(amount) {
  if (!amount || amount === 0) return 0;
  if (amount <= 500)  return 1;
  if (amount <= 1500) return 2;
  if (amount <= 3000) return 3;
  return 4;
}

function dateInRange(ds, start, end) {
  return ds >= start && ds <= end;
}

function daysFrom(dateStr) {
  const d = new Date(dateStr + 'T00:00:00');
  const t = new Date(TODAY   + 'T00:00:00');
  return Math.round((d - t) / 86400000);
}

function fmtDate(ds) {
  const d = new Date(ds + 'T00:00:00');
  return d.toLocaleDateString('en-IN', {day:'numeric', month:'short', year:'numeric'});
}

// ═══════════════════════════════════════════════
// BUILD GRID
// ═══════════════════════════════════════════════
function buildGrid(days) {
  const grid = document.getElementById('hm-grid');
  grid.innerHTML = '';
  days.forEach(day => {
    const cell = document.createElement('div');
    const l = lvl(day.total);
    let cls = 'hm-cell hm-' + l;
    if (!day.in_month)      cls += ' out-month';
    if (day.date === TODAY) cls += ' today-cell';
    if (day.date === TRIP_START) cls += ' trip-start';
    if (day.date === TRIP_END)   cls += ' trip-end';
    if (day.in_month && EVENTS[day.date]) cls += ' has-event';

    cell.className = cls;
    const dn = document.createElement('span');
    dn.className = 'day-num';
    dn.textContent = day.day_num;
    cell.appendChild(dn);

    if (day.in_month) {
      cell.addEventListener('mouseenter', e => showTip(e, day));
      cell.addEventListener('mousemove',  e => moveTip(e));
      cell.addEventListener('mouseleave', hideTip);
      cell.addEventListener('click',      () => openModal(day));
    }
    grid.appendChild(cell);
  });

  renderEventPills(days);
}

function renderEventPills(days) {
  const row = document.getElementById('cal-event-row');
  row.innerHTML = '';
  const seen = new Set();
  days.filter(d => d.in_month).forEach(d => {
    const evts = EVENTS[d.date] || [];
    evts.forEach(ev => {
      const key = ev.label + d.date;
      if (seen.has(key)) return;
      seen.add(key);
      const pill = document.createElement('span');
      pill.className = 'cal-event-pill';
      pill.style.background = ev.color + '22';
      pill.style.border = '1.5px solid ' + ev.color + '55';
      pill.style.color = ev.color;
      pill.innerHTML = `${ev.icon} <span>${ev.label} (${fmtDate(d.date)})</span>`;
      pill.onclick = () => openEventModal(d);
      row.appendChild(pill);
    });
  });
  if (!row.children.length) {
    row.innerHTML = '<span style="font-size:.72rem;color:var(--muted-lt);">No events this month.</span>';
  }
}

// ═══════════════════════════════════════════════
// TOOLTIP
// ═══════════════════════════════════════════════
const tipBox = document.getElementById('tip-box');

function showTip(e, day) {
  const label = fmtDate(day.date);
  let cHtml = '';
  const cats = day.categories || {};
  if (Object.keys(cats).length) {
    cHtml = '<div class="tip-cats">';
    for (const [cat, amt] of Object.entries(cats)) {
      cHtml += `<div class="tip-cat"><span class="tip-cn">${cat}</span><span>₹${parseFloat(amt).toFixed(0)}</span></div>`;
    }
    cHtml += '</div>';
  }
  const evts = EVENTS[day.date] || [];
  let evHtml = '';
  if (evts.length) {
    evHtml = '<div class="tip-event-list">';
    evts.forEach(ev => { evHtml += `<div class="tip-ev">${ev.icon} ${ev.label}</div>`; });
    evHtml += '</div>';
  }
  tipBox.innerHTML = `
    <div class="tip-date">${label}</div>
    <div class="tip-row"><span class="tip-key">Total Spent</span><span class="tip-val">₹${parseFloat(day.total||0).toFixed(0)}</span></div>
    <div class="tip-row"><span class="tip-key">Expenses</span><span class="tip-val">${day.count||0}</span></div>
    ${cHtml}${evHtml}`;
  tipBox.style.display = 'block';
  moveTip(e);
}
function moveTip(e) {
  let x = e.clientX + 16, y = e.clientY - 10;
  if (x + 200 > window.innerWidth) x = e.clientX - 210;
  if (y + 180 > window.innerHeight) y = e.clientY - 190;
  tipBox.style.left = x + 'px';
  tipBox.style.top  = y + 'px';
}
function hideTip() { tipBox.style.display = 'none'; }

// ═══════════════════════════════════════════════
// MODAL — Day expenses + events
// ═══════════════════════════════════════════════
const ICONS = {
  'Accommodation':'🏨','Transport':'🚗','Food & Dining':'🍽️','Drinks':'🍻',
  'Shopping & Souvenirs':'🛍️','Emergency / Medical':'🏥',
  'Activities & Entertainment':'🎭','Tips & Service Charges':'💝','Other':'💰'
};
const overlay  = document.getElementById('modal-overlay');
const modalTtl = document.getElementById('modal-ttl');
const modalBdy = document.getElementById('modal-body');

document.getElementById('modal-close').onclick = () => overlay.classList.remove('show');
overlay.addEventListener('click', e => { if (e.target === overlay) overlay.classList.remove('show'); });

function openModal(day) {
  const label = new Date(day.date + 'T00:00:00').toLocaleDateString('en-IN', {weekday:'long', day:'numeric', month:'long', year:'numeric'});
  modalTtl.textContent = label;

  let html = '';

  const evts = EVENTS[day.date] || [];
  if (evts.length) {
    html += '<div style="margin-bottom:12px;">';
    html += '<div style="font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.6px;color:var(--muted);margin-bottom:8px;">Events on this day</div>';
    evts.forEach(ev => {
      html += `<div class="modal-event-item">
        <div class="modal-ev-icon" style="background:${ev.color}22;">${ev.icon}</div>
        <div class="modal-ev-text">
          <div class="modal-ev-title">${ev.label}</div>
          <div class="modal-ev-sub">${fmtDate(day.date)}</div>
        </div>
        <span class="modal-ev-badge cal-tag ${ev.badgeClass}">${ev.type}</span>
      </div>`;
    });
    html += '</div>';
  }

  const exps = expByDay[day.date] || [];
  if (exps.length) {
    const total = exps.reduce((s, e) => s + e.amount, 0);
    html += `<div style="font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.6px;color:var(--muted);margin-bottom:8px;">Expenses</div>`;
    html += `<div class="modal-total"><span class="mt-label">Day Total</span><span class="mt-value">₹${total.toFixed(0)}</span></div>`;
    exps.forEach(exp => {
      html += `<div class="modal-row">
        <div class="mcat-icon">${ICONS[exp.category]||'💰'}</div>
        <div class="minfo">
          <div class="mexp-title">${exp.title}</div>
          <div class="mexp-meta">${exp.category} · ${exp.payment_mode} · ${exp.paid_by} · ${exp.time}</div>
          ${exp.description ? `<div class="mexp-meta">${exp.description}</div>` : ''}
        </div>
        <div class="mexp-amt">₹${parseFloat(exp.amount).toFixed(0)}</div>
      </div>`;
    });
  } else if (!evts.length) {
    html = '<div class="modal-empty">😴 No expenses or events on this day.</div>';
  } else if (!exps.length) {
    html += '<div class="modal-empty" style="padding:12px 0;">😴 No expenses on this day.</div>';
  }

  modalBdy.innerHTML = html;
  overlay.classList.add('show');
}

function openEventModal(day) { openModal(day); }

// ═══════════════════════════════════════════════
// CHARTS
// ═══════════════════════════════════════════════
const PIE_COLORS = ['#6366f1','#10b981','#f59e0b','#ef4444','#a855f7','#06b6d4','#f97316','#ec4899','#84cc16','#14b8a6'];
let lineChart = null, pieChart = null, payChart = null, memberChart = null;
let activeChartTab = 'daily';

function buildLineChart(days) {
  const inMonth = days.filter(d => d.in_month);
  const labels  = inMonth.map(d => d.day_num);
  const values  = inMonth.map(d => parseFloat(d.total || 0));

  if (lineChart) {
    lineChart.data.labels = labels;
    lineChart.data.datasets[0].data = values;
    lineChart.update('active');
    return;
  }
  const ctx = document.getElementById('lineChart').getContext('2d');
  lineChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels,
      datasets: [{
        label: 'Daily Spend (₹)',
        data: values,
        borderColor: '#6366f1',
        backgroundColor: 'rgba(99,102,241,.12)',
        borderWidth: 2.5,
        pointRadius: 4,
        pointBackgroundColor: '#6366f1',
        pointBorderColor: '#fff',
        pointBorderWidth: 1.5,
        fill: true,
        tension: 0.4,
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => ' ₹' + ctx.parsed.y.toFixed(0) } }
      },
      scales: {
        x: { grid: { display: false }, ticks: { font: { size: 10 } } },
        y: { beginAtZero: true, ticks: { callback: v => '₹' + v, font: { size: 10 } }, grid: { color: '#f3f4f6' } }
      }
    }
  });
}

function buildPieChart(labels, amounts) {
  const canvas = document.getElementById('pieChart');
  if (!labels || !labels.length) {
    canvas.parentElement.innerHTML = '<div class="no-data"><i class="ti ti-chart-pie-off"></i>No category data this month.</div>';
    return;
  }

  const legend = document.getElementById('pie-legend-items');
  legend.innerHTML = '';
  labels.forEach((lbl, i) => {
    const col = PIE_COLORS[i % PIE_COLORS.length];
    legend.innerHTML += `<span class="pie-legend-item"><span class="pie-dot" style="background:${col};"></span>${lbl}</span>`;
  });

  if (pieChart) {
    pieChart.data.labels = labels;
    pieChart.data.datasets[0].data = amounts;
    pieChart.data.datasets[0].backgroundColor = PIE_COLORS.slice(0, labels.length);
    pieChart.update('active');
    return;
  }
  const ctx = canvas.getContext('2d');
  pieChart = new Chart(ctx, {
    type: 'doughnut',
    data: {
      labels,
      datasets: [{
        data: amounts,
        backgroundColor: PIE_COLORS.slice(0, labels.length),
        borderWidth: 2, borderColor: '#fff', hoverOffset: 8,
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: ctx => {
              const total = ctx.dataset.data.reduce((a,b)=>a+b,0);
              const pct = total > 0 ? ((ctx.parsed / total)*100).toFixed(1) : 0;
              return ` ₹${ctx.parsed.toFixed(0)} (${pct}%)`;
            }
          }
        }
      }
    }
  });
}

function buildPaymentChart() {
  const modes  = Object.keys(AED.paymentModes);
  const amts   = modes.map(m => parseFloat(AED.paymentModes[m] || 0));
  const total  = amts.reduce((a,b)=>a+b,0);

  const PAY_ICONS  = { 'UPI':'📲', 'Cash':'💵', 'Card':'💳' };
  const PAY_COLORS = { 'UPI':'var(--accent)', 'Cash':'var(--green)', 'Card':'var(--yellow)' };

  const boxWrap = document.getElementById('pay-mode-boxes');
  boxWrap.innerHTML = '';
  modes.forEach((m, i) => {
    const pct = total > 0 ? ((amts[i]/total)*100).toFixed(1) : 0;
    boxWrap.innerHTML += `
      <div class="pay-box">
        <div class="pay-icon">${PAY_ICONS[m] || '💰'}</div>
        <div class="pay-label">${m}</div>
        <div class="pay-amt">₹${amts[i].toFixed(0)}</div>
        <div class="pay-pct">${pct}%</div>
      </div>`;
  });

  if (payChart) {
    payChart.data.labels = modes;
    payChart.data.datasets[0].data = amts;
    payChart.update('active');
    return;
  }
  const ctx = document.getElementById('payChart').getContext('2d');
  payChart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: modes,
      datasets: [{
        label: 'Amount (₹)',
        data: amts,
        backgroundColor: modes.map(m => PAY_COLORS[m] || 'var(--accent)'),
        borderRadius: 8,
        borderWidth: 0,
      }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => ' ₹' + ctx.parsed.y.toFixed(0) } }
      },
      scales: {
        x: { grid: { display: false }, ticks: { font: { size: 12, weight: '600' } } },
        y: { beginAtZero: true, ticks: { callback: v => '₹' + v, font: { size: 10 } }, grid: { color: '#f3f4f6' } }
      }
    }
  });
}

function buildMemberChart() {
  const members = Object.keys(AED.memberTotals);
  const amts    = members.map(m => parseFloat(AED.memberTotals[m] || 0));
  const total   = amts.reduce((a,b)=>a+b, 0);

  const barsWrap = document.getElementById('member-bars-wrap');
  barsWrap.innerHTML = '';
  members.forEach((name, i) => {
    const pct = total > 0 ? ((amts[i]/total)*100).toFixed(1) : 0;
    const col = MEMBER_AVATARS_COLORS[i % MEMBER_AVATARS_COLORS.length];
    barsWrap.innerHTML += `
      <div class="member-row">
        <div class="member-avatar" style="background:${col};">${name[0]?.toUpperCase()||'?'}</div>
        <div class="member-info">
          <div class="member-name">${name}</div>
          <div class="member-bar-bg">
            <div class="member-bar-fill" style="width:${pct}%;background:${col};"></div>
          </div>
        </div>
        <span class="member-pct">${pct}%</span>
        <span class="member-amt" style="color:${col};">₹${amts[i].toFixed(0)}</span>
      </div>`;
  });

  if (!members.length) {
    barsWrap.innerHTML = '<div class="no-data"><i class="ti ti-users-off"></i>No member data.</div>';
    return;
  }

  if (memberChart) {
    memberChart.data.labels = members;
    memberChart.data.datasets[0].data = amts;
    memberChart.update('active');
    return;
  }
  const ctx = document.getElementById('memberChart').getContext('2d');
  memberChart = new Chart(ctx, {
    type: 'bar',
    data: {
      labels: members,
      datasets: [{
        label: 'Amount (₹)',
        data: amts,
        backgroundColor: members.map((_, i) => MEMBER_AVATARS_COLORS[i % MEMBER_AVATARS_COLORS.length]),
        borderRadius: 8, borderWidth: 0,
      }]
    },
    options: {
      indexAxis: 'y',
      responsive: true, maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: { callbacks: { label: ctx => ' ₹' + ctx.parsed.x.toFixed(0) } }
      },
      scales: {
        x: { beginAtZero: true, ticks: { callback: v => '₹' + v, font: { size: 10 } }, grid: { color: '#f3f4f6' } },
        y: { grid: { display: false }, ticks: { font: { size: 11, weight: '600' } } }
      }
    }
  });
}

// ── Chart tab switching ──
document.querySelectorAll('.ctab').forEach(btn => {
  btn.addEventListener('click', function() {
    document.querySelectorAll('.ctab').forEach(b => b.classList.remove('active'));
    this.classList.add('active');
    activeChartTab = this.dataset.chart;

    document.getElementById('pane-daily').style.display    = 'none';
    document.getElementById('pane-category').style.display = 'none';
    document.getElementById('pane-payment').style.display  = 'none';
    document.getElementById('pane-member').style.display   = 'none';
    document.getElementById('month-nav-wrap').style.display = activeChartTab === 'daily' ? 'block' : 'none';

    document.getElementById('pane-' + activeChartTab).style.display = 'block';

    if (activeChartTab === 'category') {
      document.getElementById('chart-main-title').textContent = `Category Breakdown — ${curMonthName} ${curYear}`;
      buildPieChart(pieLabels, pieAmounts);
    } else if (activeChartTab === 'payment') {
      document.getElementById('chart-main-title').textContent = 'Payment Mode Distribution';
      buildPaymentChart();
    } else if (activeChartTab === 'member') {
      document.getElementById('chart-main-title').textContent = 'Member Contribution';
      buildMemberChart();
    } else {
      document.getElementById('chart-main-title').textContent = `Daily Spending — ${curMonthName} ${curYear}`;
    }
  });
});

// ═══════════════════════════════════════════════
// UPCOMING EVENTS PANEL
// ═══════════════════════════════════════════════
function buildUpcomingPanel() {
  const list = document.getElementById('upcoming-list');
  const today = new Date(TODAY + 'T00:00:00');

  const upcoming = [];

  Object.keys(EVENTS).forEach(ds => {
    const d = new Date(ds + 'T00:00:00');
    const diff = Math.round((d - today) / 86400000);
    EVENTS[ds].forEach(ev => {
      upcoming.push({ date: ds, diff, ev });
    });
  });

  upcoming.sort((a, b) => a.diff - b.diff);

  if (!upcoming.length) {
    list.innerHTML = '<div class="no-data"><i class="ti ti-calendar-off"></i>No events found.</div>';
    return;
  }

  list.innerHTML = '';
  upcoming.forEach(({ date: ds, diff, ev }) => {
    let inLabel, inClass;
    if (diff === 0)      { inLabel = 'Today';          inClass = 'in-today'; }
    else if (diff < 0)   { inLabel = `${Math.abs(diff)}d ago`; inClass = 'in-future'; }
    else if (diff <= 7)  { inLabel = `In ${diff}d`;    inClass = 'in-soon'; }
    else                 { inLabel = `In ${diff}d`;    inClass = 'in-future'; }

    list.innerHTML += `
      <div class="upcoming-item">
        <div class="upcoming-icon" style="background:${ev.color}22;">${ev.icon}</div>
        <div class="upcoming-info">
          <div class="upcoming-title">${ev.label}</div>
          <div class="upcoming-date">${fmtDate(ds)}</div>
        </div>
        <span class="upcoming-in ${inClass}">${inLabel}</span>
      </div>`;
  });
}

// ═══════════════════════════════════════════════
// AJAX — load new month
// ═══════════════════════════════════════════════
async function loadMonth(year, month) {
  const spinner = document.getElementById('spinner');
  const calWrap = document.getElementById('cal-wrap');
  spinner.style.display = 'block';
  calWrap.style.opacity = '.3';
  hideTip();

  try {
    const res  = await fetch(`${PD.ajaxUrl}?year=${year}&month=${month}`);
    const data = await res.json();

    curYear = data.year; curMonth = data.month;
    curDays = data.cal_days; expByDay = data.exp_by_day || {};
    pieLabels = data.pie_labels || []; pieAmounts = data.pie_amounts || [];
    curMonthName = data.month_name;

    document.getElementById('month-label').textContent = `${data.month_name} ${data.year}`;
    document.getElementById('chart-month-label').textContent = `${data.month_name} ${data.year}`;
    document.getElementById('year-sel').value = year;
    document.getElementById('chart-year-sel').value = year;
    document.getElementById('top-badge').textContent = `${data.month_name} ${data.year}`;
    document.getElementById('chart-main-title').textContent = `Daily Spending — ${data.month_name} ${data.year}`;

    buildGrid(curDays);
    if (activeChartTab === 'daily') buildLineChart(curDays);
    if (activeChartTab === 'category') buildPieChart(pieLabels, pieAmounts);
  } catch(err) { console.error('AJAX error:', err); }

  spinner.style.display = 'none';
  calWrap.style.opacity = '1';
}

// ═══════════════════════════════════════════════
// NAV EVENT LISTENERS (arrows + year dropdowns)
// ═══════════════════════════════════════════════
function navPrev() { let m=curMonth-1,y=curYear; if(m<1){m=12;y--;} loadMonth(y,m); }
function navNext() { let m=curMonth+1,y=curYear; if(m>12){m=1;y++;} loadMonth(y,m); }

document.getElementById('btn-prev').addEventListener('click', navPrev);
document.getElementById('btn-next').addEventListener('click', navNext);
document.getElementById('btn-prev-chart').addEventListener('click', navPrev);
document.getElementById('btn-next-chart').addEventListener('click', navNext);
document.getElementById('year-sel').addEventListener('change', function() { loadMonth(parseInt(this.value), curMonth); });
document.getElementById('chart-year-sel').addEventListener('change', function() { loadMonth(parseInt(this.value), curMonth); });

// ═══════════════════════════════════════════════
// MONTH PICKER
// ═══════════════════════════════════════════════
const MONTH_SHORT = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
let pickerYear = curYear;

function openPicker() {
  pickerYear = curYear;
  renderPickerGrid();
  document.getElementById('mpicker-overlay').classList.add('show');
}

function closePicker() {
  document.getElementById('mpicker-overlay').classList.remove('show');
}

function renderPickerGrid() {
  document.getElementById('mpicker-year-label').textContent = pickerYear;

  // Hint: show trip date range
  const ts = TRIP_START_DATE.toLocaleDateString('en-IN', { month:'short', year:'numeric' });
  const te = TRIP_END_DATE.toLocaleDateString('en-IN',   { month:'short', year:'numeric' });
  document.getElementById('mpicker-hint').innerHTML =
    `🟢 <strong>Green border</strong> = trip months &nbsp;|&nbsp; ✅ <strong>Filled</strong> = current view<br>Trip: ${ts} → ${te}`;

  const grid = document.getElementById('mpicker-grid');
  grid.innerHTML = '';

  MONTH_SHORT.forEach((name, i) => {
    const m = i + 1;
    const btn = document.createElement('button');
    btn.className = 'pm-btn';
    btn.textContent = name;

    // Mark currently viewed month
    if (pickerYear === curYear && m === curMonth) btn.classList.add('is-active');

    // Mark trip months — any month that overlaps with trip dates
    const monthStart = new Date(pickerYear, i, 1);
    const monthEnd   = new Date(pickerYear, i + 1, 0);
    if (monthEnd >= TRIP_START_DATE && monthStart <= TRIP_END_DATE) {
      btn.classList.add('is-trip');
    }

    btn.addEventListener('click', () => {
      closePicker();
      loadMonth(pickerYear, m);
    });
    grid.appendChild(btn);
  });
}

// Open picker buttons
document.getElementById('btn-picker').addEventListener('click', openPicker);
document.getElementById('btn-picker-chart').addEventListener('click', openPicker);

// Close picker
document.getElementById('mpicker-close').addEventListener('click', closePicker);
document.getElementById('mpicker-overlay').addEventListener('click', function(e) {
  if (e.target === this) closePicker();
});

// Year navigation inside picker
document.getElementById('mpicker-year-prev').addEventListener('click', () => { pickerYear--; renderPickerGrid(); });
document.getElementById('mpicker-year-next').addEventListener('click', () => { pickerYear++; renderPickerGrid(); });

// ═══════════════════════════════════════════════
// INITIAL RENDER
// ═══════════════════════════════════════════════
buildGrid(curDays);
buildLineChart(curDays);
buildUpcomingPanel();
