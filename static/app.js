// Small progressive enhancements. The app still works without JavaScript.
(function () {
  // Live fare calculator on the scooter page
  var form = document.querySelector('[data-fare]');
  if (form) {
    var rate = +form.dataset.rate, ins = +form.dataset.ins;
    var input = form.querySelector('input[name=hours]');
    var min = +input.min, max = +input.max;
    var sub = form.querySelector('[data-out=sub]'), total = form.querySelector('[data-out=total]');
    function update() {
      var h = Math.max(min, Math.min(max, parseInt(input.value, 10) || min));
      input.value = h;
      sub.textContent = '₹' + rate * h;
      total.textContent = '₹' + (rate * h + ins);
    }
    form.querySelectorAll('[data-step]').forEach(function (b) {
      b.addEventListener('click', function () { input.value = (parseInt(input.value, 10) || min) + +b.dataset.step; update(); });
    });
    input.addEventListener('input', update);
  }

  // Auto-apply discover filters
  document.querySelectorAll('[data-autosubmit]').forEach(function (el) {
    el.addEventListener('change', function () { el.form.submit(); });
  });

  // Show owner earnings while setting a rate
  var rateInput = document.querySelector('[data-rate-input]');
  var hint = document.getElementById('earn-hint');
  if (rateInput && hint) {
    var base = hint.textContent;
    var show = function () {
      var r = parseInt(rateInput.value, 10);
      hint.textContent = (r >= 30 && r <= 80) ? 'You keep ₹' + Math.round(r * 0.8) + ' per hour after the 20% platform fee.' : base;
    };
    rateInput.addEventListener('input', show); show();
  }

  // Demo login helper
  var fill = document.querySelector('[data-fill-demo]');
  if (fill) {
    fill.addEventListener('click', function () {
      document.querySelector('input[name=college_id]').value = 'ADTU/1/2025-28/BBAO/001';
      document.querySelector('input[name=password]').value = 'demo1234';
    });
  }
})();
