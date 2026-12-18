(function () {
  "use strict";

  // ---- State ----
  // cart is an array of { product_id, name, unit, qty, unit_price, stock_qty }
  let cart = [];

  const searchInput = document.getElementById("productSearch");
  const searchResults = document.getElementById("searchResults");
  const cartBody = document.getElementById("cartBody");
  const emptyCartRow = document.getElementById("emptyCartRow");
  const customerNameInput = document.getElementById("customerName");
  const discountTypeSelect = document.getElementById("discountType");
  const discountValueInput = document.getElementById("discountValue");
  const subtotalDisplay = document.getElementById("subtotalDisplay");
  const discountDisplay = document.getElementById("discountDisplay");
  const grandTotalDisplay = document.getElementById("grandTotalDisplay");
  const checkoutBtn = document.getElementById("checkoutBtn");
  const checkoutError = document.getElementById("checkoutError");

  let searchTimer = null;

  function money(value) {
    const n = Number(value) || 0;
    return "Rs. " + n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  // ---- Live product search / barcode lookup ----
  searchInput.addEventListener("input", function () {
    const term = searchInput.value.trim();
    clearTimeout(searchTimer);

    if (!term) {
      searchResults.innerHTML = "";
      return;
    }

    searchTimer = setTimeout(() => {
      fetch(`/sales/product-search?q=${encodeURIComponent(term)}`)
        .then((res) => res.json())
        .then((products) => renderSearchResults(products, term))
        .catch(() => {
          searchResults.innerHTML = "";
        });
    }, 200);
  });

  // ---- Barcode scanner support ----
  // A barcode scanner types the code very fast and then sends an "Enter"
  // keypress. We catch that Enter here and resolve + add the product to the
  // cart immediately, instead of waiting on the normal typing-search flow.
  searchInput.addEventListener("keydown", function (e) {
    if (e.key !== "Enter") return;
    e.preventDefault();

    const term = searchInput.value.trim();
    if (!term) return;

    clearTimeout(searchTimer); // cancel any pending debounced search

    fetch(`/sales/product-search?q=${encodeURIComponent(term)}`)
      .then((res) => res.json())
      .then((products) => {
        // Exact barcode match -> add straight to the bill, skip the search list entirely.
        const barcodeMatch = products.find((p) => p.barcode && p.barcode === term);
        if (barcodeMatch) {
          addToCart(barcodeMatch);
          searchInput.value = "";
          searchResults.innerHTML = "";
          searchInput.focus();
          return;
        }

        // Not a barcode, but Enter with a single unambiguous name match -> add it too.
        if (products.length === 1) {
          addToCart(products[0]);
          searchInput.value = "";
          searchResults.innerHTML = "";
          searchInput.focus();
          return;
        }

        // Ambiguous or no match -> fall back to showing the search list.
        renderSearchResults(products, term);
      })
      .catch(() => {
        searchResults.innerHTML = "";
      });
  });

  function renderSearchResults(products, term) {
    searchResults.innerHTML = "";
    if (!products.length) {
      searchResults.innerHTML = '<div class="list-group-item text-muted">No matching products.</div>';
      return;
    }

    // If it's an exact barcode match (single result whose barcode === term), auto-add instantly.
    if (products.length === 1 && products[0].barcode && products[0].barcode === term) {
      addToCart(products[0]);
      searchInput.value = "";
      searchResults.innerHTML = "";
      searchInput.focus();
      return;
    }

    products.forEach((p) => {
      const inCart = cart.find((c) => c.product_id === p.id);
      const item = document.createElement("button");
      item.type = "button";
      item.className = "list-group-item list-group-item-action d-flex justify-content-between align-items-center";
      item.innerHTML = `
        <span>${escapeHtml(p.name)} <small class="text-muted">(${escapeHtml(p.unit)})</small></span>
        <span class="text-nowrap ms-2">
          ${inCart ? `<span class="badge bg-success me-1"><i class="bi bi-check2"></i> in bill &times;${inCart.qty}</span>` : ""}
          ${money(p.selling_price)} &middot; stock: ${p.stock_qty}
        </span>
      `;
      // Selecting an item adds it and keeps the list open (re-rendered so the
      // "in bill" badge updates) so several medicines can be added back-to-back
      // without the dropdown closing or the search box being cleared each time.
      item.addEventListener("click", () => {
        addToCart(p);
        renderSearchResults(products, term);
        searchInput.focus();
      });
      searchResults.appendChild(item);
    });
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  // ---- Cart management ----
  function addToCart(product) {
    if (product.stock_qty <= 0) {
      alert(`"${product.name}" is out of stock.`);
      return;
    }
    const existing = cart.find((c) => c.product_id === product.id);
    if (existing) {
      if (existing.qty + 1 > product.stock_qty) {
        alert(`Only ${product.stock_qty} unit(s) of "${product.name}" available.`);
        return;
      }
      existing.qty += 1;
    } else {
      cart.push({
        product_id: product.id,
        name: product.name,
        unit: product.unit,
        qty: 1,
        unit_price: product.selling_price,
        stock_qty: product.stock_qty,
      });
    }
    renderCart();
  }

  function removeFromCart(productId) {
    cart = cart.filter((c) => c.product_id !== productId);
    renderCart();
  }

  function updateQty(productId, qty) {
    const item = cart.find((c) => c.product_id === productId);
    if (!item) return;
    qty = Math.max(1, Math.min(parseInt(qty || 1, 10), item.stock_qty));
    item.qty = qty;
    renderCart();
  }

  function updatePrice(productId, price) {
    const item = cart.find((c) => c.product_id === productId);
    if (!item) return;
    item.unit_price = Math.max(0, parseFloat(price || 0));
    renderCart();
  }

  function renderCart() {
    cartBody.innerHTML = "";

    if (cart.length === 0) {
      cartBody.appendChild(emptyCartRow);
      checkoutBtn.disabled = true;
      recalcTotals();
      return;
    }

    cart.forEach((item) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${escapeHtml(item.name)} <div class="small text-muted">${escapeHtml(item.unit)}</div></td>
        <td><input type="number" min="1" max="${item.stock_qty}" value="${item.qty}" class="form-control form-control-sm qty-input"></td>
        <td><input type="number" min="0" step="0.01" value="${item.unit_price}" class="form-control form-control-sm price-input"></td>
        <td class="row-subtotal">${money(item.qty * item.unit_price)}</td>
        <td><button type="button" class="btn btn-sm btn-outline-danger remove-btn"><i class="bi bi-x-lg"></i></button></td>
      `;

      tr.querySelector(".qty-input").addEventListener("input", (e) => updateQty(item.product_id, e.target.value));
      tr.querySelector(".price-input").addEventListener("input", (e) => updatePrice(item.product_id, e.target.value));
      tr.querySelector(".remove-btn").addEventListener("click", () => removeFromCart(item.product_id));

      cartBody.appendChild(tr);
    });

    checkoutBtn.disabled = false;
    recalcTotals();
  }

  // ---- Live discount / totals calculation (no page reload) ----
  function recalcTotals() {
    const subtotal = cart.reduce((sum, item) => sum + item.qty * item.unit_price, 0);
    const discountType = discountTypeSelect.value;
    let discountValue = parseFloat(discountValueInput.value || 0);
    if (isNaN(discountValue) || discountValue < 0) discountValue = 0;

    let discountAmount = 0;
    if (discountType === "percentage") {
      discountValue = Math.min(discountValue, 100);
      discountAmount = subtotal * (discountValue / 100);
    } else {
      discountAmount = Math.min(discountValue, subtotal);
    }

    const grandTotal = Math.max(0, subtotal - discountAmount);

    subtotalDisplay.textContent = money(subtotal);
    discountDisplay.textContent = "- " + money(discountAmount);
    grandTotalDisplay.textContent = money(grandTotal);
  }

  discountTypeSelect.addEventListener("change", recalcTotals);
  discountValueInput.addEventListener("input", recalcTotals);

  // ---- Checkout ----
  checkoutBtn.addEventListener("click", function () {
    if (cart.length === 0) return;

    checkoutError.classList.add("d-none");
    checkoutBtn.disabled = true;
    checkoutBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span>Processing...';

    const payload = {
      cart: cart.map((c) => ({ product_id: c.product_id, qty: c.qty, unit_price: c.unit_price })),
      customer_name: customerNameInput.value.trim(),
      customer_phone: document.getElementById("customerPhone").value.trim(),
      discount_type: discountTypeSelect.value,
      discount_value: parseFloat(discountValueInput.value || 0),
    };

    fetch("/sales/checkout", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    })
      .then((res) => res.json())
      .then((data) => {
        if (data.success) {
          window.location.href = data.redirect_url;
        } else {
          showCheckoutError(data.message || "Checkout failed.");
        }
      })
      .catch(() => showCheckoutError("Network error. Please try again."))
      .finally(() => {
        checkoutBtn.disabled = false;
        checkoutBtn.innerHTML = '<i class="bi bi-check2-circle me-1"></i>Confirm Sale & Generate Invoice';
      });
  });

  function showCheckoutError(message) {
    checkoutError.textContent = message;
    checkoutError.classList.remove("d-none");
  }

  // Close search results when clicking elsewhere
  document.addEventListener("click", (e) => {
    if (!searchResults.contains(e.target) && e.target !== searchInput) {
      searchResults.innerHTML = "";
    }
  });

  renderCart();
})();
