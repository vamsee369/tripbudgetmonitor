
(function () {
  const form   = document.getElementById('expense-form');
  const tripId = window.TBM_PAGE.tripId;
  const notice = document.getElementById('offline-notice');
  const TBM    = window.TBMOfflineSync;

  // ── Offline indicator ─────────────────────────────────────────────────────
  function updateNotice() { notice.style.display = navigator.onLine ? 'none' : 'block'; }
  updateNotice();
  window.addEventListener('online',  updateNotice);
  window.addEventListener('offline', updateNotice);

  if (!form || !TBM) return;

  // A fresh UUID per page load. If a request reaches Django but its reply is lost,
  // the retry carries the same UUID and the server recognises it (no duplicates).
  document.getElementById('client-uuid').value = TBM.uuid();

  const submitBtn = form.querySelector('button[type="submit"]');
  let busy = false;

  function setBusy(on) {
    busy = on;
    if (submitBtn) {
      submitBtn.disabled = on;
      submitBtn.style.opacity = on ? '.7' : '';
    }
  }

  // Try the normal server save. Resolves with {kind: 'ok'|'invalid'|'queue', url?}
  async function trySaveOnline(fd) {
    const hasReceipt = !!(document.getElementById('receipt-file')?.files?.length);
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), hasReceipt ? 60000 : 20000);
    try {
      const res = await fetch(form.getAttribute('action') || location.href, {
        method: 'POST', body: fd, credentials: 'same-origin',
        headers: { 'X-Requested-With': 'XMLHttpRequest' }, signal: ctl.signal,
      });
      clearTimeout(timer);
      if (res.redirected) {
        // redirected to the login page = session expired → keep the expense on the device
        if (/\/login\/?(\?|$)/.test(new URL(res.url).pathname + new URL(res.url).search)) return { kind: 'queue' };
        return { kind: 'ok', url: res.url };            // normal success → dashboard
      }
      if (res.ok) return { kind: 'invalid' };           // form re-rendered with a validation message
      return { kind: 'queue' };                         // 403 (stale token), 5xx, ... → don't lose it
    } catch (e) {
      clearTimeout(timer);
      return { kind: 'queue' };                         // offline / timeout / dropped connection
    }
  }

  form.addEventListener('submit', async function (e) {
    // capture phase: also stops the page-loader handler below from firing
    e.preventDefault();
    e.stopImmediatePropagation();
    if (busy) return;
    setBusy(true);

    const fd = new FormData(form);

    if (navigator.onLine) {
      const r = await trySaveOnline(fd);
      if (r.kind === 'ok') { window.location.href = r.url; return; }
      if (r.kind === 'invalid') {                        // let Django show its own error message
        HTMLFormElement.prototype.submit.call(form);
        return;
      }
      // r.kind === 'queue' → fall through and save on this device
    }

    // ── Save on this device (IndexedDB) ────────────────────────────────────
    try {
      const hadReceipt = !!(document.getElementById('receipt-file')?.files?.length);
      await TBM.queueExpense(tripId, fd);
      showOfflineSaved(hadReceipt);
    } catch (err) {
      console.error('[OfflineSync] could not save locally', err);
      setBusy(false);
      alert('Could not save this expense on your device. Please check your storage and try again.');
    }
  }, true);

  function showOfflineSaved(hadReceipt) {
    TBM.showToast('Expense saved offline! It will automatically sync when you\'re back online.');
    const card = document.createElement('div');
    Object.assign(card.style, {
      background: '#d1fae5', border: '1.5px solid #10b981', borderRadius: '16px',
      padding: '2rem', textAlign: 'center', margin: '1rem 0',
    });
    card.innerHTML = `
      <div style="font-size:2.5rem">💾</div>
      <h3 style="color:#065f46;margin:.5rem 0 .4rem;font-size:1.1rem">Expense saved offline!</h3>
      <p style="color:#047857;font-size:.88rem;line-height:1.5">
        It will automatically sync when you're back online.<br>
        You can see it in the expense list marked <b>Pending Sync</b>.
      </p>
      ${hadReceipt ? '<p style="color:#b45309;font-size:.82rem;font-weight:600">⚠️ The receipt photo can\'t be kept offline — you can add it later from the synced expense.</p>' : ''}
      <div style="margin-top:1.2rem;display:flex;gap:.75rem;justify-content:center;flex-wrap:wrap">
        <a href="/trip/${tripId}/view-expenses/" style="background:#10b981;color:#fff;border-radius:10px;padding:.6rem 1.4rem;font-weight:600;font-size:.9rem;text-decoration:none">View expenses</a>
        <a href="/trip/${tripId}/dashboard/" style="background:#fff;color:#065f46;border:1.5px solid #10b981;border-radius:10px;padding:.6rem 1.4rem;font-weight:600;font-size:.9rem;text-decoration:none">Dashboard</a>
        <button type="button" id="add-another" style="background:#fff;color:#065f46;border:1.5px solid #10b981;border-radius:10px;padding:.6rem 1.4rem;font-weight:600;font-size:.9rem;cursor:pointer">Add another</button>
      </div>`;
    form.innerHTML = '';
    form.appendChild(card);
    document.getElementById('add-another').addEventListener('click', () => location.reload());
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
})();

// ── Feature 12: GPS helpers ────────────────────────────────────────────────
function getGPS() {
  const btn = document.getElementById('gps-btn');
  const status = document.getElementById('gps-status');
  if (!navigator.geolocation) {
    status.textContent = 'Geolocation not supported by your browser.';
    return;
  }
  btn.disabled = true;
  btn.innerHTML = '<i class="ti ti-loader"></i> Locating…';
  status.textContent = '';
  navigator.geolocation.getCurrentPosition(
    pos => {
      document.getElementById('loc-lat').value = pos.coords.latitude.toFixed(6);
      document.getElementById('loc-lng').value = pos.coords.longitude.toFixed(6);
      btn.disabled = false;
      btn.innerHTML = '<i class="ti ti-check"></i> Location Set';
      btn.style.background = 'var(--green)';
      // Auto-fill name if blank
      const nameEl = document.getElementById('loc-name');
      if (!nameEl.value.trim()) {
        nameEl.value = `${pos.coords.latitude.toFixed(4)}, ${pos.coords.longitude.toFixed(4)}`;
      }
      showLocPreview();
    },
    err => {
      btn.disabled = false;
      btn.innerHTML = '<i class="ti ti-current-location"></i> Use My Location';
      status.textContent = 'Could not get location. Please allow location access.';
    },
    { enableHighAccuracy: true, timeout: 10000 }
  );
}

function showLocPreview() {
  const lat = document.getElementById('loc-lat').value;
  const lng = document.getElementById('loc-lng').value;
  const name = document.getElementById('loc-name').value;
  if (lat && lng) {
    document.getElementById('loc-preview').style.display = 'block';
    document.getElementById('loc-preview-text').textContent =
      (name || `${lat}, ${lng}`) + ` (${lat}, ${lng})`;
  }
}

function clearGPS() {
  document.getElementById('loc-lat').value = '';
  document.getElementById('loc-lng').value = '';
  document.getElementById('loc-name').value = '';
  document.getElementById('loc-preview').style.display = 'none';
  const btn = document.getElementById('gps-btn');
  btn.disabled = false;
  btn.innerHTML = '<i class="ti ti-current-location"></i> Use My Location';
  btn.style.background = 'var(--accent)';
}

document.getElementById('loc-name').addEventListener('input', function() {
  if (document.getElementById('loc-lat').value) showLocPreview();
});
