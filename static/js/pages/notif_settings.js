
(function () {
  var pill = document.getElementById('pushPill'), btn = document.getElementById('pushToggle'),
      test = document.getElementById('pushTest'), note = document.getElementById('pushNote');
  var T = {
    on:             ['On for this device', 'on', 'Turn off', 'Push is working on this device.'],
    off:            ['Off for this device', '', 'Turn on push', 'Allow notifications when your browser asks.'],
    blocked:        ['Blocked in browser settings', 'bad', null, 'You blocked notifications for this site. Allow them in your browser or phone site settings, then reload this page.'],
    unsupported:    ['Not supported here', 'bad', null, 'This browser cannot receive push. Try Chrome or Edge, or install the app to your home screen.'],
    'ios-install':  ['Install the app first', '', null, 'On iPhone/iPad: tap Share → Add to Home Screen, open the app from there, then come back to this page.'],
    'not-configured': ['Not set up on the server', 'bad', null, 'The site owner still needs to add the VAPID keys (see README). In-app notifications work already.']
  };
  function paint(st) {
    var t = T[st] || T.unsupported;
    pill.textContent = t[0]; pill.className = 'pill ' + t[1];
    note.textContent = t[3];
    btn.hidden = !t[2]; if (t[2]) { btn.textContent = t[2]; btn.dataset.st = st; }
    test.hidden = st !== 'on';
  }
  function init() { window.TBMNotif.pushStatus().then(paint); }
  window.addEventListener('load', function () {
    if (!window.TBMNotif) return paint('unsupported');
    // wait for /api/state/ (csrf + public key) to arrive
    var tries = 0, t = setInterval(function () { tries++; window.TBMNotif.pushStatus().then(function (st) { if (st !== 'not-configured' || tries > 12) { clearInterval(t); paint(st); } }); }, 250);
  });
  btn.addEventListener('click', function () {
    btn.disabled = true;
    var p = btn.dataset.st === 'on' ? window.TBMNotif.disablePush() : window.TBMNotif.enablePush();
    p.then(function () { return window.TBMNotif.pushStatus(); }).then(function (st) { paint(st); if (st === 'on' || btn.dataset.st === 'on') location.reload(); })
     .catch(function () { note.textContent = 'Something went wrong. Please try again.'; }).finally(function () { btn.disabled = false; });
  });
  test.addEventListener('click', function () {
    test.disabled = true;
    window.TBMNotif.api('/notifications/api/test/', {method: 'POST'}).then(function (r) {
      note.textContent = r.devices ? 'Test sent — it should appear in a few seconds.' : 'Test added to your inbox, but no device is registered yet.';
    }).catch(function () { note.textContent = 'Could not send the test.'; }).finally(function () { test.disabled = false; });
  });
  document.querySelectorAll('.rm-dev').forEach(function (b) {
    b.addEventListener('click', function () {
      window.TBMNotif.api('/notifications/api/unsubscribe/', {method: 'POST', body: {id: parseInt(b.dataset.id, 10)}}).then(function () { location.reload(); });
    });
  });
})();
