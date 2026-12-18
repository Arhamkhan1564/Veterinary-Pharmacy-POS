(() => {
  'use strict';
  const form = document.getElementById('returnForm');
  const search = document.getElementById('returnSearch');
  const error = document.getElementById('returnError');
  let timer, version = 0, unitCents = 0, refundEdited = false;
  const refund = document.getElementById('refundAmount');
  const qtyInput = document.getElementById('returnQty');
  const lines = [...document.querySelectorAll('[data-return-line]')];
  refund.addEventListener('input', () => { refundEdited = refund.value !== ''; });
  // Integer cumulative allocation agrees with the server's half-up rounding.
  const share = (paid, qty, sold) => Number((2n * BigInt(paid) * BigInt(qty) + BigInt(sold)) / (2n * BigInt(sold)));
  function updateSubtotal() {
    let total = 0;
    if (search) {
      const qty = Number(qtyInput.value);
      if (Number.isSafeInteger(qty) && qty > 0 && qty <= 1000000) total = unitCents * qty;
    } else {
      lines.forEach(input => {
        const qty = Number(input.value), returned = Number(input.dataset.returned);
        if (Number.isSafeInteger(qty) && qty > 0 && qty <= Number(input.max)) {
          total += share(input.dataset.paidCents, returned + qty, input.dataset.sold) - share(input.dataset.paidCents, returned, input.dataset.sold);
        }
      });
    }
    document.getElementById('returnSubtotal').textContent = 'Rs. ' + (total / 100).toLocaleString('en-PK', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    if (!refundEdited) refund.value = total > 0 ? (total / 100).toFixed(2) : '';
  }
  if (qtyInput) qtyInput.addEventListener('input', updateSubtotal);
  lines.forEach(input => input.addEventListener('input', updateSubtotal));
  if (search) {
    const results = document.getElementById('returnSearchResults');
    const id = document.getElementById('returnProductId');
    search.addEventListener('keydown', e => { if (e.key === 'Enter') e.preventDefault(); });
    search.addEventListener('input', () => {
      clearTimeout(timer);
      const requestVersion = ++version;
      const term = search.value.trim();
      id.value = '';
      unitCents = 0;
      updateSubtotal();
      document.getElementById('selectedMedicine').classList.add('d-none');
      results.replaceChildren();
      if (!term) return;
      timer = setTimeout(async () => {
        try {
          const response = await fetch('/sales/product-search?q=' + encodeURIComponent(term));
          if (!response.ok) throw new Error('Search failed');
          const products = await response.json();
          if (requestVersion !== version) return;
          results.replaceChildren();
          if (!products.length) results.textContent = 'No medicine found. Try another name.';
          products.forEach(product => {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'list-group-item list-group-item-action';
            button.textContent = product.name + ' · ' + product.unit + ' · Stock: ' + product.stock_qty + (product.batch_number ? ' · Batch: ' + product.batch_number : '');
            button.addEventListener('click', () => {
              ++version;
              id.value = product.id;
              unitCents = Math.round((Number(product.selling_price) + Number.EPSILON) * 100);
              updateSubtotal();
              search.value = product.name;
              document.getElementById('returnProductName').textContent = product.name;
              document.getElementById('returnStock').textContent = 'Current stock: ' + product.stock_qty + ' · ' + product.unit + ' · Unit price: Rs. ' + (unitCents / 100).toFixed(2);
              document.getElementById('selectedMedicine').classList.remove('d-none');
              results.replaceChildren();
              error.textContent = '';
              document.getElementById('refundAmount').focus();
            });
            results.append(button);
          });
        } catch (_) {
          if (requestVersion === version) results.textContent = 'Unable to search. Please try again.';
        }
      }, 180);
    });
  }
  form.addEventListener('submit', event => {
    error.textContent = '';
    if (search && !document.getElementById('returnProductId').value) {
      event.preventDefault();
      error.textContent = 'Choose a medicine from the search results.';
      search.focus();
      return;
    }
    document.getElementById('refundSubmit').disabled = true;
  });
  window.addEventListener('pageshow', () => { document.getElementById('refundSubmit').disabled = false; });
})();
