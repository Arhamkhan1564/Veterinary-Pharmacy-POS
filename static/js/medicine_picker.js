(function () {
  "use strict";

  // Searchable medicine picker.
  //  - Type (or scan a barcode) -> matching medicines with highlighted text + stock badge.
  //  - Tap one -> it is added and the list stays open (with an "in list x N" badge
  //    on it), so several medicines can be picked one after another without
  //    retyping the search each time. Use Escape, the clear (x) button, or click
  //    outside to close the list.
  //  - Each added medicine is a card with a big  - [qty] +  stepper and quick +5 / +10.
  //  - "sale" mode also shows price / discount / totals; "issue" mode (field workers) is
  //    just medicine + quantity.
  // All products are embedded in the page, so filtering hundreds of items is instant.
  // Each selected medicine holds real inputs (product_id[], qty[], discount[]) so the
  // normal form POST carries them - the server side is unchanged.

  const root = document.getElementById("medicinePicker");
  if (!root) return;

  const issueMode = root.dataset.mode === "issue";
  const products = JSON.parse(document.getElementById("pickerProductsData").textContent || "[]");
  const searchInput = root.querySelector(".picker-search");
  const clearBtn = root.querySelector(".mp-clear");
  const resultsBox = root.querySelector(".picker-results");
  const rowsBox = root.querySelector(".picker-rows");
  const emptyMsg = root.querySelector(".picker-empty");
  const totalsBox = root.querySelector(".picker-totals"); // null in issue mode
  const summaryBox = root.querySelector(".mp-summary");
  const summaryText = root.querySelector(".mp-summary-text");
  const MAX_RESULTS = 15;

  products.forEach((p) => {
    p._hay = (p.name + " " + p.barcode + " " + p.category).toLowerCase();
    p._name = p.name.toLowerCase();
  });

  const rows = new Map(); // product id -> { product, el }
  let matches = [];
  let activeIndex = 0;

  // ---------- small helpers ----------
  function money(v) {
    return "Rs. " + (Number(v) || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function esc(str) {
    const d = document.createElement("div");
    d.textContent = str == null ? "" : String(str);
    return d.innerHTML;
  }
  function round2(n) { return Math.round(n * 100) / 100; }

  // Bold the part of the name that matched what was typed (safe: escapes every piece).
  function highlight(name, words) {
    const parts = words.filter(Boolean).map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    if (!parts.length) return esc(name);
    const re = new RegExp("(" + parts.join("|") + ")", "ig");
    return String(name).split(re).map((piece, i) => (i % 2 ? "<mark>" + esc(piece) + "</mark>" : esc(piece))).join("");
  }

  function stockBadge(p) {
    if (p.stock <= 0) return '<span class="mp-badge mp-out">Out of stock</span>';
    if (p.stock <= 3) return '<span class="mp-badge mp-low">Only ' + p.stock + " left</span>";
    return '<span class="mp-badge mp-ok">Stock ' + p.stock + "</span>";
  }

  // ---------- search ----------
  function search(term) {
    const words = term.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return [];
    const found = products.filter((p) => words.every((w) => p._hay.includes(w)));
    const t = term.toLowerCase();
    // exact barcode, then names starting with the term, then names containing it, then the rest
    found.sort((a, b) => score(a, t) - score(b, t));
    return found;
  }
  function score(p, t) {
    if (p.barcode && p.barcode.toLowerCase() === t) return 0;
    if (p._name.startsWith(t)) return 1;
    if (p._name.includes(t)) return 2;
    return 3;
  }

  function closeResults() {
    matches = [];
    activeIndex = 0;
    resultsBox.innerHTML = "";
    resultsBox.classList.add("d-none");
    resultsBox.style.display = "none"; // belt-and-suspenders: hide even if a stale class/style lingers
  }

  function renderResults() {
    const term = searchInput.value.trim();
    clearBtn.classList.toggle("d-none", !term);
    if (!term) { closeResults(); return; }

    const words = term.toLowerCase().split(/\s+/).filter(Boolean);
    resultsBox.classList.remove("d-none");
    resultsBox.style.display = ""; // undo the forced "none" from closeResults()
    resultsBox.innerHTML = "";

    if (!matches.length) {
      resultsBox.innerHTML =
        '<div class="mp-none"><i class="bi bi-emoji-frown me-1"></i>No medicine matches "' + esc(term) + '"</div>';
      return;
    }

    matches.slice(0, MAX_RESULTS).forEach((p, i) => {
      const out = p.stock <= 0;
      const inList = rows.get(p.id);
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mp-item" + (i === activeIndex ? " active" : "") + (out ? " is-out" : "");
      btn.setAttribute("role", "option");
      if (issueMode) {
        // Simple, plain results row - same idea as the Sales & Billing search:
        // just the name, unit, and a plain stock count.
        btn.innerHTML =
          '<span class="mp-item-main">' +
            '<span class="mp-item-name">' + esc(p.name) + "</span>" +
            '<span class="mp-item-sub">' + esc(p.unit) + "</span>" +
          "</span>" +
          '<span class="mp-item-side mp-item-side-plain">' +
            (inList ? '<span class="mp-badge mp-added"><i class="bi bi-check2"></i> in list &times;' + qtyOf(inList) + '</span> ' : "") +
            (out ? "out of stock" : "stock: " + p.stock) +
          "</span>";
      } else {
        btn.innerHTML =
          '<span class="mp-item-main">' +
            '<span class="mp-item-name">' + highlight(p.name, words) + "</span>" +
            '<span class="mp-item-sub">' + esc(p.unit) + (p.category ? " &middot; " + esc(p.category) : "") + "</span>" +
          "</span>" +
          '<span class="mp-item-side">' +
            (inList ? '<span class="mp-badge mp-added"><i class="bi bi-check2"></i> in list &times;' + qtyOf(inList) + "</span>" : "") +
            '<span class="mp-price">' + money(p.price) + "</span>" +
            stockBadge(p) +
          "</span>";
      }
      // keep focus in the search box while clicking a result
      btn.addEventListener("mousedown", (e) => e.preventDefault());
      btn.addEventListener("click", () => choose(p));
      btn.addEventListener("mouseenter", () => {
        activeIndex = i;
        resultsBox.querySelectorAll(".mp-item").forEach((el, k) => el.classList.toggle("active", k === i));
      });
      resultsBox.appendChild(btn);
    });

    if (matches.length > MAX_RESULTS) {
      const more = document.createElement("div");
      more.className = "mp-more";
      more.textContent = (matches.length - MAX_RESULTS) + " more - keep typing to narrow down";
      resultsBox.appendChild(more);
    }
    // keep the highlighted item visible when using arrow keys
    const act = resultsBox.querySelector(".mp-item.active");
    if (act) act.scrollIntoView({ block: "nearest" });
  }

  searchInput.addEventListener("input", () => {
    matches = search(searchInput.value.trim());
    activeIndex = 0;
    renderResults();
  });

  // On phones the keyboard can cover the dropdown; nudge the search box into
  // view when it opens so the results list is actually visible above it.
  searchInput.addEventListener("focus", () => {
    setTimeout(() => searchInput.scrollIntoView({ block: "center", behavior: "smooth" }), 150);
  });

  searchInput.addEventListener("keydown", (e) => {
    const shown = Math.min(matches.length, MAX_RESULTS);
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (shown) { activeIndex = (activeIndex + 1) % shown; renderResults(); }
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      if (shown) { activeIndex = (activeIndex - 1 + shown) % shown; renderResults(); }
    } else if (e.key === "Enter") {
      e.preventDefault(); // never submit the form from the search box
      const term = searchInput.value.trim();
      if (!term) return;
      // Barcode scanners type the code then press Enter: exact barcode wins.
      const exact = products.find((p) => p.barcode && p.barcode === term);
      if (exact) return choose(exact);
      if (matches[activeIndex]) choose(matches[activeIndex]);
    } else if (e.key === "Escape") {
      closeResults();
    }
  });

  clearBtn.addEventListener("click", () => {
    searchInput.value = "";
    closeResults();
    clearBtn.classList.add("d-none");
    searchInput.focus();
  });

  document.addEventListener("click", (e) => { if (!root.contains(e.target)) closeResults(); });
  searchInput.addEventListener("focus", () => {
    if (searchInput.value.trim()) { matches = search(searchInput.value.trim()); renderResults(); }
  });

  // Picking a medicine: add it, keep the search box text and results list open
  // (re-rendered so the item just picked shows its "in list x N" badge), then
  // refocus the box so the next medicine can be picked right away - same
  // behavior as the Sales & Billing search box.
  function choose(p) {
    addMedicine(p);
    renderResults(); // keep the box + list open, just refresh the "in list" badge
    searchInput.focus();
  }

  // ---------- selected medicines ----------
  function qtyOf(row) {
    const v = parseInt(row.el.querySelector(".pk-qty").value, 10);
    return isNaN(v) ? 1 : v;
  }

  function addMedicine(p) {
    if (p.stock <= 0) { toast(`"${p.name}" is out of stock.`, true); return; }

    const existing = rows.get(p.id);
    if (existing) {
      // Already in the list: choosing it again just adds one more.
      setQty(existing, qtyOf(existing) + 1, true);
      flash(existing.el);
      return;
    }

    const el = document.createElement("div");
    el.className = "picker-row mp-card";
    const priceLine = issueMode
      ? esc(p.unit) + " &middot; in stock " + p.stock
      : money(p.price) + " per " + esc(p.unit) + " &middot; stock " + p.stock;
    const saleCols = issueMode
      ? ""
      : `<div class="mp-sale">
           <label class="mp-mini-label">Discount (Rs.)</label>
           <input type="number" name="discount[]" class="form-control form-control-sm pk-discount" min="0" step="0.01" value="0">
         </div>
         <div class="mp-linebox"><div class="mp-mini-label">Line total</div><div class="fw-bold pk-line">${money(p.price)}</div></div>`;

    el.innerHTML = `
      <input type="hidden" name="product_id[]" value="${p.id}">
      <div class="mp-card-top">
        <div class="mp-card-title">
          <div class="mp-name">${esc(p.name)}</div>
          <div class="mp-meta">${priceLine}</div>
        </div>
        <button type="button" class="mp-remove" title="Remove" aria-label="Remove ${esc(p.name)}"><i class="bi bi-trash3"></i></button>
      </div>
      <div class="mp-card-controls">
        <div class="mp-stepper">
          <button type="button" class="mp-minus" aria-label="Decrease quantity"><i class="bi bi-dash-lg"></i></button>
          <input type="number" inputmode="numeric" name="qty[]" class="pk-qty" min="1" max="${p.stock}" value="1" required>
          <button type="button" class="mp-plus" aria-label="Increase quantity"><i class="bi bi-plus-lg"></i></button>
        </div>
        <div class="mp-quick">
          <button type="button" class="mp-chip" data-add="5">+5</button>
          <button type="button" class="mp-chip" data-add="10">+10</button>
        </div>
        ${saleCols}
      </div>
      <div class="mp-limit d-none"><i class="bi bi-info-circle me-1"></i>Only ${p.stock} in stock</div>`;

    const row = { product: p, el };
    rows.set(p.id, row);
    rowsBox.insertBefore(el, rowsBox.firstChild); // newest on top: always visible under the search box

    const qty = el.querySelector(".pk-qty");
    const disc = el.querySelector(".pk-discount"); // null in issue mode

    el.querySelector(".mp-minus").addEventListener("click", () => setQty(row, qtyOf(row) - 1));
    el.querySelector(".mp-plus").addEventListener("click", () => setQty(row, qtyOf(row) + 1, true));
    el.querySelectorAll(".mp-chip").forEach((chip) =>
      chip.addEventListener("click", () => setQty(row, qtyOf(row) + parseInt(chip.dataset.add, 10), true))
    );
    el.querySelector(".mp-remove").addEventListener("click", () => {
      rows.delete(p.id);
      el.remove();
      refreshAll();
    });

    // typing a quantity directly: live update, clamp when done
    qty.addEventListener("input", () => refreshRow(row));
    qty.addEventListener("change", () => setQty(row, qty.value === "" ? 1 : parseInt(qty.value, 10), true));
    qty.addEventListener("focus", () => qty.select());
    if (disc) {
      disc.addEventListener("input", () => refreshRow(row));
      disc.addEventListener("change", () => refreshRow(row, true));
    }
    // Enter in a quantity/discount box = "done": back to the search box for the next medicine
    [qty, disc].filter(Boolean).forEach((inp) =>
      inp.addEventListener("keydown", (e) => {
        if (e.key !== "Enter") return;
        e.preventDefault();
        if (inp === qty) setQty(row, qty.value === "" ? 1 : parseInt(qty.value, 10), true); // clamp + show the stock hint
        else refreshRow(row, true);
        searchInput.focus();
      })
    );

    refreshRow(row);
    flash(el);
    // make sure the newly added card is on screen
    el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // Set the quantity, clamped to 1..stock. `warn` shows the "only N in stock" hint.
  function setQty(row, value, warn) {
    const p = row.product;
    let q = parseInt(value, 10);
    if (isNaN(q) || q < 1) q = 1;
    const hitMax = q > p.stock;
    if (hitMax) q = p.stock;
    row.el.querySelector(".pk-qty").value = q;
    const limit = row.el.querySelector(".mp-limit");
    limit.classList.toggle("d-none", !(hitMax && warn));
    if (hitMax && warn) setTimeout(() => limit.classList.add("d-none"), 2500);
    refreshRow(row, true);
  }

  // Compute the line's values (clamped) and update its display.
  function lineValues(row) {
    const p = row.product;
    const qtyEl = row.el.querySelector(".pk-qty");
    const discEl = row.el.querySelector(".pk-discount");
    let qty = parseInt(qtyEl.value, 10);
    if (isNaN(qty) || qty < 1) qty = 1;
    if (qty > p.stock) qty = p.stock;
    const gross = round2(qty * p.price);
    let disc = discEl ? parseFloat(discEl.value) : 0;
    if (isNaN(disc) || disc < 0) disc = 0;
    if (disc > gross) disc = gross; // a discount can never exceed the line value
    return { qty, gross, disc: round2(disc), net: round2(gross - disc), qtyEl, discEl };
  }

  function refreshRow(row, writeBack) {
    const v = lineValues(row);
    if (writeBack) {
      v.qtyEl.value = v.qty;
      if (v.discEl) v.discEl.value = v.disc;
    }
    row.el.querySelector(".mp-minus").disabled = v.qty <= 1;
    row.el.querySelector(".mp-plus").disabled = v.qty >= row.product.stock;
    row.el.querySelectorAll(".mp-chip").forEach((chip) => {
      chip.disabled = v.qty >= row.product.stock;
    });
    const lineEl = row.el.querySelector(".pk-line");
    if (lineEl) lineEl.textContent = money(v.net);
    refreshAll();
  }

  function refreshAll() {
    let subtotal = 0, discount = 0, units = 0;
    rows.forEach((row) => {
      const v = lineValues(row);
      subtotal += v.gross;
      discount += v.disc;
      units += v.qty;
    });
    const has = rows.size > 0;
    emptyMsg.classList.toggle("d-none", has);
    summaryBox.classList.toggle("d-none", !has);
    summaryText.innerHTML = has
      ? "<b>" + rows.size + "</b> medicine" + (rows.size === 1 ? "" : "s") + " &middot; <b>" + units + "</b> unit" + (units === 1 ? "" : "s")
      : "";
    if (!totalsBox) return; // issue mode: no money shown
    totalsBox.classList.toggle("d-none", !has);
    root.querySelector(".picker-subtotal").textContent = money(subtotal);
    root.querySelector(".picker-discount").textContent = "- " + money(discount);
    root.querySelector(".picker-total").textContent = money(subtotal - discount);
  }

  root.querySelector(".mp-clearall").addEventListener("click", () => {
    if (!confirm("Remove all medicines from the list?")) return;
    rows.forEach((row) => row.el.remove());
    rows.clear();
    refreshAll();
    searchInput.focus();
  });

  function flash(el) {
    el.classList.remove("mp-flash");
    void el.offsetWidth; // restart the animation
    el.classList.add("mp-flash");
  }

  // Small inline message under the search box (instead of a blocking alert()).
  let toastTimer = null;
  function toast(msg, isError) {
    let t = root.querySelector(".mp-toast");
    if (!t) {
      t = document.createElement("div");
      t.className = "mp-toast";
      root.querySelector(".mp-search").after(t);
    }
    t.textContent = msg;
    t.classList.toggle("is-error", !!isError);
    t.classList.remove("d-none");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.add("d-none"), 2500);
  }

  // Make sure clamped values are what actually gets submitted, and don't send an empty list.
  const form = root.closest("form");
  if (form) {
    form.addEventListener("submit", (e) => {
      if (rows.size === 0 && !root.dataset.optional) {
        e.preventDefault();
        toast("Add at least one medicine first.", true);
        searchInput.focus();
        return;
      }
      rows.forEach((row) => refreshRow(row, true));
    });
  }

  refreshAll();
})();
