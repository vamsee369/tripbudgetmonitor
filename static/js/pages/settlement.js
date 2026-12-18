
  function toggleQr(btn) {
    var panel = btn.closest('.upi-panel');
    var box = panel.querySelector('.upi-qr');
    var img = box.querySelector('img');
    if (box.hidden) {
      if (!img.getAttribute('src')) {
        img.onerror = function () { box.querySelector('.upi-hint').textContent = 'QR code unavailable right now - use the Pay button instead.'; img.style.display = 'none'; };
        img.src = btn.dataset.src;
      }
      box.hidden = false; btn.textContent = 'Hide QR';
    } else { box.hidden = true; btn.textContent = 'Show QR'; }
  }

  // Copy a value (UPI ID / amount) with a clipboard fallback for older browsers.
  function copyText(btn) {
    var text = btn.dataset.copy, label = btn.textContent;
    function done(ok) { btn.textContent = ok ? 'Copied ✓' : 'Copy failed'; setTimeout(function () { btn.textContent = label; }, 1500); }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
    } else {
      var ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      var ok = false; try { ok = document.execCommand('copy'); } catch (e) {}
      document.body.removeChild(ta); done(ok);
    }
  }

  // The claim form asks "are you sure?" unless the payer already answered "Yes" on the return prompt.
  function confirmClaim(form) {
    if (form.dataset.skipConfirm) return true;
    return confirm('Confirm you have paid ₹' + form.querySelector('[name=amount]').value + ' to ' + form.querySelector('[name=to_person]').value + '?');
  }

  // ── Device-aware payment buttons + "Did you pay?" prompt on return ───────────
  // A plain upi:// link has no callback, so the server never learns the payment happened.
  // Instead: remember that the payer tapped Pay, notice when they come back to this tab,
  // and ask. The receiver still confirms; nothing is auto-verified.
  (function () {
    var KEY = window.TBM_PAGE.upiKey;
    var ua = navigator.userAgent || '';
    var isIOS = /iPhone|iPad|iPod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var isMobile = isIOS || /Android/i.test(ua);

    function load() { try { return JSON.parse(sessionStorage.getItem(KEY) || 'null'); } catch (e) { return null; } }
    function save(v) { try { if (v) sessionStorage.setItem(KEY, JSON.stringify(v)); else sessionStorage.removeItem(KEY); } catch (e) {} }

    function panels() { return Array.prototype.slice.call(document.querySelectorAll('.upi-pay')); }

    function setup(pay) {
      var generic = pay.querySelector('.upi-generic');
      if (!isMobile) {
        generic.hidden = true;                         // upi:// can't open on a computer
        pay.querySelector('.upi-desk').hidden = false; // QR + copy buttons instead
        var qrBtn = pay.querySelector('[data-src]');
        if (qrBtn && pay.querySelector('.upi-qr').hidden) toggleQr(qrBtn);
      } else if (isIOS) {
        pay.querySelector('.upi-apps').hidden = false; // pick the app directly on iOS
      }
      // Tapping any pay link marks "left to pay".
      pay.querySelectorAll('a[href]').forEach(function (a) {
        a.addEventListener('click', function () {
          save({to: pay.dataset.to, amount: pay.dataset.amount, left: false, at: Date.now()});
        });
      });
      var form = pay.closest('.upi-panel').querySelector('.upi-claim');
      var box = pay.querySelector('.upi-return');
      pay.querySelector('.upi-return-no').addEventListener('click', function () { box.hidden = true; save(null); });
      pay.querySelector('.upi-return-yes').addEventListener('click', function () {
        var typed = pay.querySelector('.upi-return-utr').value.trim();
        if (typed) form.querySelector('[name=utr]').value = typed;
        form.dataset.skipConfirm = '1';
        save(null);
        if (form.requestSubmit) form.requestSubmit(); else form.submit();
      });
    }

    function showPrompt() {
      var st = load();
      if (!st || !st.left || Date.now() - st.at > 30 * 60 * 1000) { if (st && Date.now() - st.at > 30 * 60 * 1000) save(null); return; }
      var pay = panels().filter(function (p) { return p.dataset.to === st.to && p.dataset.amount === st.amount; })[0];
      if (!pay) { save(null); return; }  // amount changed or already claimed
      var box = pay.querySelector('.upi-return');
      if (!box.hidden) return;
      box.hidden = false;
      pay.scrollIntoView({block: 'center', behavior: 'smooth'});
      pay.classList.add('flash');
    }

    function markLeft() { var st = load(); if (st && !st.left) { st.left = true; save(st); } }

    panels().forEach(setup);
    document.addEventListener('visibilitychange', function () {
      if (document.visibilityState === 'hidden') markLeft(); else showPrompt();
    });
    window.addEventListener('pagehide', markLeft);  // some mobile browsers discard the page instead
    window.addEventListener('pageshow', showPrompt);
    showPrompt();                                    // page was reloaded while the UPI app was open
  })();
