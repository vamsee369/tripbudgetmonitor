
  // ── Heatmap ────────────────────────────────────────────────
  (function () {
    const raw  = JSON.parse(document.getElementById('heatmap-data').textContent);
    const grid = document.getElementById('heatmapGrid');
    const max  = Math.max(...raw.map(d => d.amount), 1);

    const palette = ['#f0f4f8','#fecaca','#f87171','#ef4444','#b91c1c'];

    raw.forEach(day => {
      const cell = document.createElement('div');
      cell.className = 'hmap-cell';

      if (day.amount === 0) {
        cell.style.background = palette[0];
        cell.style.border = '1px solid #e5e7eb';
      } else {
        const idx = Math.min(Math.ceil((day.amount / max) * 4), 4);
        cell.style.background = palette[idx];
      }

      const d = day.date.slice(8, 10) + '/' + day.date.slice(5, 7);   // DD/MM
      cell.innerHTML = `<span class="tip">${d}<br>₹${day.amount.toFixed(0)}</span>`;
      grid.appendChild(cell);
    });
  })();

  // ── Category bar widths ────────────────────────────────────
  document.querySelectorAll('.cat-fill').forEach(bar => {
    const pct = parseFloat(bar.dataset.total) > 0
      ? (parseFloat(bar.dataset.amt) / parseFloat(bar.dataset.total)) * 100
      : 0;
    requestAnimationFrame(() => bar.style.width = pct + '%');
  });

  // ── Member bar widths ──────────────────────────────────────
  document.querySelectorAll('.member-bar').forEach(bar => {
    const pct = parseFloat(bar.dataset.total) > 0
      ? (parseFloat(bar.dataset.amt) / parseFloat(bar.dataset.total)) * 100
      : 0;
    requestAnimationFrame(() => bar.style.width = pct + '%');
  });

  // ── Smart Suggestions toggle ───────────────────────────────
  function toggleSuggestions(btn) {
    const grid = document.getElementById('sug-grid');
    const collapsed = grid.classList.toggle('collapsed');
    btn.textContent = collapsed ? 'Show ▼' : 'Hide ▲';
  }
