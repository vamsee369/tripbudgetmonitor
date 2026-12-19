/* dd/mm/yyyy dates everywhere.
 *
 * A native <input type="date"> always shows the phone's / browser's own order
 * (mm/dd/yyyy on US-language devices) and a page cannot change that. So every
 * date box is upgraded to a small calendar picker that SHOWS dd/mm/yyyy while the
 * form still SENDS the ISO date (yyyy-mm-dd) the server and the offline sync
 * already expect. Nothing else in the app needs to know.
 *
 * Opt out for one box:  <input type="date" data-native-date>
 * Helpers for other scripts:  TBMDate.fmt("2026-12-18") -> "18/12/2026"
 */
(function () {
  "use strict";
  var fp = window.flatpickr;

  function fmt(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return m ? m[3] + "/" + m[2] + "/" + m[1] : (iso || "");
  }
  window.TBMDate = { fmt: fmt };
  if (!fp) return;                                   // vendor file missing: keep the native boxes

  function upgrade(el) {
    if (el._flatpickr || el.hasAttribute("data-native-date")) return;
    fp(el, {
      altInput: true,
      altFormat: "d/m/Y",
      dateFormat: "Y-m-d",
      allowInput: true,                              // type 18/12/2026 on a keyboard; required still validates
      disableMobile: true,                           // use this picker on phones, not the native one
      defaultDate: el.value || null,
      minDate: el.getAttribute("min") || null,
      maxDate: el.getAttribute("max") || null,
      altInputClass: "",
      locale: { firstDayOfWeek: 1 },
      onReady: function (_sel, _str, inst) {
        var box = inst.altInput;
        box.placeholder = "dd/mm/yyyy";
        box.setAttribute("inputmode", "none");       // no phone keyboard, the calendar opens instead
        box.setAttribute("autocomplete", "off");
        var label = el.id && document.querySelector('label[for="' + el.id + '"]');
        if (label) box.id = el.id + "_display", label.setAttribute("for", box.id);
      }
    });
  }

  // From / To pairs: the end can never be before the start.
  function link(startEl, endEl) {
    if (!startEl || !endEl || !startEl._flatpickr || !endEl._flatpickr) return;
    function sync() {
      var d = startEl._flatpickr.selectedDates[0];
      endEl._flatpickr.set("minDate", d || endEl.getAttribute("min") || null);
    }
    startEl._flatpickr.config.onChange.push(sync);
    sync();
  }

  function run() {
    Array.prototype.forEach.call(document.querySelectorAll('input[type="date"]'), upgrade);
    Array.prototype.forEach.call(document.querySelectorAll("form"), function (f) {
      link(f.querySelector('[name="start_date"]'), f.querySelector('[name="end_date"]'));
    });
    link(document.getElementById("f-from"), document.getElementById("f-to"));
  }
  run();
})();
