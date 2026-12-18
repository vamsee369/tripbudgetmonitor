
(function () {
  'use strict';

  // ── Pill label map ────────────────────────────────────────────────────────
  var PILLS = { equal: 'lbl-equal', percentage: 'lbl-percentage', exact: 'lbl-exact', shares: 'lbl-shares' };
  var HINTS = {
    percentage: '📊 Enter % for each person — must total 100%.',
    exact:      '💰 Enter the exact ₹ amount each person owes.',
    shares:     '🔢 Enter shares per person (e.g. 1, 2). Bill split proportionally.'
  };

  var currentType = 'equal';

  // ── Getters ───────────────────────────────────────────────────────────────
  function allRows()     { return Array.from(document.querySelectorAll('#people-list .person-row')); }
  function checkedRows() { return allRows().filter(function(r){ return r.querySelector('.person-checkbox').checked; }); }

  function extraOf(row)    { return row.querySelector('.person-extra'); }
  function checkboxOf(row) { return row.querySelector('.person-checkbox'); }
  function personOf(row)   { return row.dataset.person; }

  // ── Show / hide the extra input ───────────────────────────────────────────
  // Using explicit 'flex' / 'none' on the element — never relying on CSS default
  function showExtra(inp) { inp.style.display = 'block'; }
  function hideExtra(inp) { inp.style.display = 'none';  }

  // ── Apply a split type ────────────────────────────────────────────────────
  function applySplitType(type) {
    currentType = type;

    // update pills
    Object.keys(PILLS).forEach(function(k){
      document.getElementById(PILLS[k]).classList.toggle('active', k === type);
    });

    var hintBox  = document.getElementById('hint-box');
    var sumCheck = document.getElementById('sum-check');

    if (type === 'equal') {
      hintBox.style.display = 'none';
    } else {
      hintBox.style.display = 'block';
      hintBox.textContent   = HINTS[type];
    }
    sumCheck.style.display = 'none';

    allRows().forEach(function(row) {
      var inp     = extraOf(row);
      var checked = checkboxOf(row).checked;
      var person  = personOf(row);

      if (type === 'equal') {
        hideExtra(inp);
        inp.removeAttribute('name');
        inp.value = '';
        inp.disabled = false;
      } else {
        // set correct name
        var prefix = type === 'percentage' ? 'pct_'
                   : type === 'exact'      ? 'exact_'
                   :                         'shares_';
        inp.name        = prefix + person;
        inp.placeholder = type === 'percentage' ? '%'
                        : type === 'exact'      ? '₹'
                        :                         'shares';
        inp.disabled = !checked;

        // default share value
        if (type === 'shares' && checked && !inp.value) {
          inp.value = '1';
        }
        if (type !== 'shares') {
          inp.value = '';
        }

        showExtra(inp);  // ← always explicitly 'block', never ''
      }
    });

    updateSumCheck();
  }

  // ── Checkbox toggled ──────────────────────────────────────────────────────
  function onCheckboxChange(row) {
    var checked = checkboxOf(row).checked;
    var inp     = extraOf(row);

    row.classList.toggle('selected', checked);
    row.classList.toggle('faded',    !checked);

    if (currentType !== 'equal') {
      inp.disabled = !checked;
      if (!checked) {
        inp.value = '';
      } else if (currentType === 'shares' && !inp.value) {
        inp.value = '1';
      }
    }
    updateSumCheck();
  }

  // ── Live sum / info display ───────────────────────────────────────────────
  function updateSumCheck() {
    var sc    = document.getElementById('sum-check');
    var rows  = checkedRows();

    if (currentType === 'percentage') {
      var sum = 0;
      rows.forEach(function(r){ sum += parseFloat(extraOf(r).value || 0); });
      sc.style.display = 'flex';
      if (Math.abs(sum - 100) < 0.01) {
        sc.className  = 'sum-check ok';
        sc.innerHTML  = '<i class="ti ti-circle-check"></i> Percentages add up to 100% ✓';
      } else {
        sc.className  = 'sum-check err';
        sc.innerHTML  = '<i class="ti ti-alert-circle"></i> Total: ' + sum.toFixed(1) + '% — must be exactly 100%';
      }

    } else if (currentType === 'exact') {
      var total = parseFloat(document.getElementById('total-amount-input').value || 0);
      if (!total) { sc.style.display = 'none'; return; }
      var entered = 0;
      rows.forEach(function(r){ entered += parseFloat(extraOf(r).value || 0); });
      sc.style.display = 'flex';
      if (Math.abs(entered - total) < 0.01) {
        sc.className = 'sum-check ok';
        sc.innerHTML = '<i class="ti ti-circle-check"></i> Amounts add up to ₹' + total.toFixed(2) + ' ✓';
      } else {
        sc.className = 'sum-check err';
        sc.innerHTML = '<i class="ti ti-alert-circle"></i> Entered: ₹' + entered.toFixed(2) + ' — need ₹' + total.toFixed(2);
      }

    } else if (currentType === 'shares') {
      var totalShares = 0;
      rows.forEach(function(r){ totalShares += parseInt(extraOf(r).value || 0); });
      var bill = parseFloat(document.getElementById('total-amount-input').value || 0);
      if (totalShares > 0 && bill > 0) {
        sc.style.display = 'flex';
        sc.className     = 'sum-check ok';
        sc.innerHTML     = '<i class="ti ti-circle-check"></i> ' + totalShares + ' total shares · ₹' + (bill / totalShares).toFixed(2) + ' per share';
      } else {
        sc.style.display = 'none';
      }

    } else {
      sc.style.display = 'none';
    }
  }

  // ── Submit validation ─────────────────────────────────────────────────────
  document.getElementById('split-form').addEventListener('submit', function(e) {
    var rows = checkedRows();

    if (rows.length === 0) {
      e.preventDefault();
      alert('Please select at least one person.');
      return;
    }

    if (currentType === 'percentage') {
      var sum = 0, missing = false;
      rows.forEach(function(r){
        var v = extraOf(r).value.trim();
        if (v === '') missing = true;
        sum += parseFloat(v || 0);
      });
      if (missing) { e.preventDefault(); alert('Please enter a percentage for every selected person.'); return; }
      if (Math.abs(sum - 100) > 0.01) { e.preventDefault(); alert('Percentages must add up to 100%. Currently: ' + sum.toFixed(1) + '%'); return; }
    }

    if (currentType === 'exact') {
      var total = parseFloat(document.getElementById('total-amount-input').value || 0);
      var entered = 0, missing2 = false;
      rows.forEach(function(r){
        var v = extraOf(r).value.trim();
        if (v === '') missing2 = true;
        entered += parseFloat(v || 0);
      });
      if (missing2) { e.preventDefault(); alert('Please enter an amount for every selected person.'); return; }
      if (Math.abs(entered - total) > 0.01) { e.preventDefault(); alert('Exact amounts must total ₹' + total.toFixed(2) + '. Currently: ₹' + entered.toFixed(2)); return; }
    }

    if (currentType === 'shares') {
      var bad = false;
      rows.forEach(function(r){
        var v = parseInt(extraOf(r).value || 0);
        if (!v || v < 1) bad = true;
      });
      if (bad) { e.preventDefault(); alert('Please enter a valid share count (min 1) for every selected person.'); return; }
    }
  });

  // ── Wire radio buttons ────────────────────────────────────────────────────
  document.querySelectorAll('input[name=split_type]').forEach(function(radio){
    radio.addEventListener('change', function(){ applySplitType(this.value); });
  });

  // ── Wire checkboxes ───────────────────────────────────────────────────────
  allRows().forEach(function(row){
    checkboxOf(row).addEventListener('change', function(){ onCheckboxChange(row); });
  });

  // ── Live input → update sum display ──────────────────────────────────────
  document.getElementById('split-form').addEventListener('input', updateSumCheck);

  // ── Init — run equal type to ensure all extras are properly hidden ────────
  applySplitType('equal');

})();
