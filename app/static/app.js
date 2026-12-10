// Drag & drop: submit as soon as a file is chosen or dropped.
document.querySelectorAll('[data-dropzone]').forEach(function (form) {
  var input = form.querySelector('input[type=file]');
  var autoSubmit = !form.querySelector('select');
  ['dragenter', 'dragover'].forEach(function (ev) {
    form.addEventListener(ev, function (e) { e.preventDefault(); form.classList.add('over'); });
  });
  ['dragleave', 'drop'].forEach(function (ev) {
    form.addEventListener(ev, function () { form.classList.remove('over'); });
  });
  form.addEventListener('drop', function (e) {
    e.preventDefault();
    if (e.dataTransfer && e.dataTransfer.files.length) {
      input.files = e.dataTransfer.files;
      if (autoSubmit) { form.classList.add('busy'); form.submit(); }
    }
  });
  input.addEventListener('change', function () {
    if (autoSubmit && input.files.length) { form.classList.add('busy'); form.submit(); }
  });
  form.addEventListener('submit', function () { form.classList.add('busy'); });
});

// Converter: add/remove lines, live totals, highlight required fields.
(function () {
  var form = document.querySelector('[data-converter]');
  if (!form) return;
  var tbody = form.querySelector('[data-lines] tbody');
  function num(v) {
    v = (v || '').trim().replace(/\s/g, '');
    if (v.indexOf(',') >= 0) v = v.replace(/\./g, '').replace(',', '.');
    var n = parseFloat(v); return isNaN(n) ? 0 : n;
  }
  function fmt(n) { return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }); }
  function recalc() {
    var groups = {}, net = 0;
    tbody.querySelectorAll('tr').forEach(function (tr) {
      var name = tr.querySelector('[name=line_name]').value.trim();
      if (!name) return;
      var lineNet = Math.round(num(tr.querySelector('[name=line_quantity]').value) * num(tr.querySelector('[name=line_price]').value) * 100) / 100;
      var cat = tr.querySelector('[name=line_vat_category]').value;
      var rate = cat === 'S' ? num(tr.querySelector('[name=line_vat_rate]').value) : 0;
      groups[cat + rate] = groups[cat + rate] || { base: 0, rate: rate };
      groups[cat + rate].base += lineNet; net += lineNet;
    });
    var tax = 0;
    Object.keys(groups).forEach(function (k) { tax += Math.round(groups[k].base * groups[k].rate) / 100; });
    form.querySelector('[data-total=net]').textContent = fmt(net);
    form.querySelector('[data-total=tax]').textContent = fmt(tax);
    form.querySelector('[data-total=gross]').textContent = fmt(net + tax);
  }
  form.addEventListener('input', recalc);
  form.addEventListener('change', recalc);
  form.querySelector('[data-add-line]').addEventListener('click', function () {
    var row = tbody.querySelector('tr').cloneNode(true);
    row.querySelectorAll('input').forEach(function (i) { i.value = i.name === 'line_quantity' ? '1' : (i.name === 'line_vat_rate' ? '19' : ''); });
    tbody.appendChild(row);
    row.querySelector('[name=line_name]').focus();
  });
  tbody.addEventListener('click', function (e) {
    if (e.target.matches('[data-remove-line]') && tbody.querySelectorAll('tr').length > 1) {
      e.target.closest('tr').remove(); recalc();
    }
  });
  var required = ['number', 'issue_date', 'seller_name', 'seller_street', 'seller_zip', 'seller_city',
    'buyer_name', 'buyer_street', 'buyer_zip', 'buyer_city'];
  function mark() {
    required.forEach(function (n) {
      var el = form.querySelector('[name=' + n + ']');
      if (el) el.classList.toggle('need', !el.value.trim());
    });
    var vat = form.querySelector('[name=seller_vat_id]'), tax = form.querySelector('[name=seller_tax_number]');
    var none = !vat.value.trim() && !tax.value.trim();
    vat.classList.toggle('need', none); tax.classList.toggle('need', none);
    var dd = form.querySelector('[name=delivery_date]'), ps = form.querySelector('[name=period_start]');
    dd.classList.toggle('need', !dd.value && !ps.value);
  }
  form.addEventListener('input', mark); mark();
})();
