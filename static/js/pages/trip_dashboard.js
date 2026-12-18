
  (function() {
    const list    = document.getElementById('activity-list');
    const empty   = document.getElementById('activity-empty');
    const sub     = document.getElementById('activity-sub');
    const feedUrl = window.TBM_PAGE.feedUrl;
    let   loaded  = false;

    // Show skeleton while loading
    list.innerHTML = [1,2,3,4].map(() => '<div class="feed-skeleton"></div>').join('');

    function loadFeed() {
      fetch(feedUrl)
        .then(r => r.json())
        .then(data => {
          list.innerHTML = '';
          loaded = true;
          const acts = data.activities || [];
          if (!acts.length) {
            empty.style.display = 'block';
            sub.textContent = 'No activity yet';
            return;
          }
          sub.textContent = acts.length + ' events';
          acts.forEach(a => {
            const el = document.createElement('div');
            el.className = 'feed-item';
            el.innerHTML = `
              <div class="feed-dot ${a.color}">${a.icon}</div>
              <div class="feed-body">
                <div class="feed-title">${a.title}</div>
                <div class="feed-meta">${a.meta}</div>
                <div class="feed-time">${a.time}</div>
              </div>
              <div class="feed-amount">₹${a.amount.toLocaleString('en-IN')}</div>
            `;
            list.appendChild(el);
          });
        })
        .catch(() => {
          list.innerHTML = '<p style="color:var(--muted-lt);font-size:.85rem;padding:12px 0;">Could not load activity.</p>';
        });
    }

    loadFeed();
  })();

  function toggleFeed() {
    const list = document.getElementById('activity-list');
    const btn  = document.getElementById('feed-toggle-btn');
    const collapsed = list.classList.toggle('collapsed');
    btn.textContent = collapsed ? 'Show ▼' : 'Hide ▲';
  }
  