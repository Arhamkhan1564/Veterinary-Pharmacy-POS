(function () {
  "use strict";

  // Turns any <select data-searchable> into a search-as-you-type box.
  //
  // The original <select> stays in the page (visually hidden) and is kept in
  // sync, so form posting, `required` validation, `change` listeners and code
  // that does `select.value = x` all keep working exactly as before.
  //
  // Optional attributes on the <select>:
  //   data-max="50"            how many rows to show at once (default 50)
  //   data-focus-next="<css>"  element to focus right after a choice is made
  // Optional attributes on an <option>:
  //   data-barcode / data-search   extra text that the search should match

  const nativeValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");

  function enhance(select) {
    if (select.dataset.ssReady) return;
    select.dataset.ssReady = "1";

    const MAX = parseInt(select.dataset.max || "50", 10);
    const options = Array.from(select.options).map((o) => ({
      value: o.value,
      label: o.text.trim(),
      lower: o.text.trim().toLowerCase(),
      hay: (o.text + " " + (o.dataset.barcode || "") + " " + (o.dataset.search || "")).toLowerCase(),
      barcode: (o.dataset.barcode || "").toLowerCase(),
      empty: o.value === "",
    }));
    const emptyOpt = options.find((o) => o.empty) || null;

    // ---- Build the UI ----
    const wrap = document.createElement("div");
    wrap.className = "searchable-select position-relative";
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);
    select.classList.add("ss-native");
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");

    const input = document.createElement("input");
    input.type = "text";
    input.autocomplete = "off";
    input.className = "form-control ss-input" + (select.classList.contains("form-select-sm") ? " form-control-sm" : "");
    input.placeholder = emptyOpt && emptyOpt.label ? emptyOpt.label : "Type to search...";
    input.setAttribute("role", "combobox");

    const chevron = document.createElement("i");
    chevron.className = "bi bi-chevron-expand ss-chevron";

    const list = document.createElement("div");
    list.className = "list-group shadow ss-results d-none";

    wrap.appendChild(input);
    wrap.appendChild(chevron);
    wrap.appendChild(list);

    let matches = [];    // all real matches for the current text (never includes the "clear" row)
    let view = [];       // rows actually drawn: optional "clear" row + first MAX matches
    let active = 0;      // highlighted row (index into view)
    let typed = false;   // has the user typed since focusing?

    // ---- Keep the visible box in sync with the real <select> ----
    function selectedOption() {
      const v = nativeValue.get.call(select);
      return options.find((o) => o.value === v) || null;
    }
    function syncFromSelect() {
      const sel = selectedOption();
      input.value = sel && !sel.empty ? sel.label : "";
    }
    // Code that sets select.value = ... (e.g. barcode scan) updates the box too.
    Object.defineProperty(select, "value", {
      configurable: true,
      get() { return nativeValue.get.call(this); },
      set(v) { nativeValue.set.call(this, v); syncFromSelect(); },
    });

    // ---- Search ----
    function score(o, t) {
      if (o.barcode && o.barcode === t) return 0;
      if (o.lower.startsWith(t)) return 1;
      if (o.lower.includes(t)) return 2;
      return 3;
    }
    function filter(query) {
      const q = query.trim().toLowerCase();
      if (!q) return options.filter((o) => !o.empty); // everything, in the page's own order
      const words = q.split(/\s+/);
      return options
        .filter((o) => !o.empty && words.every((w) => o.hay.includes(w)))
        .sort((a, b) => score(a, q) - score(b, q));
    }

    function render() {
      list.innerHTML = "";
      const total = matches.length;
      if (!view.length) {
        const none = document.createElement("div");
        none.className = "list-group-item text-muted";
        none.textContent = "No matches.";
        list.appendChild(none);
        return;
      }
      const cur = nativeValue.get.call(select);
      view.forEach((o, i) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "list-group-item list-group-item-action d-flex justify-content-between align-items-center"
          + (i === active ? " active" : "") + (o.empty ? " fst-italic text-muted" : "");
        const span = document.createElement("span");
        span.textContent = o.label || "-";
        b.appendChild(span);
        if (o.value === cur && !o.empty) {
          const tick = document.createElement("i");
          tick.className = "bi bi-check2 ms-2";
          b.appendChild(tick);
        }
        b.addEventListener("mousedown", (e) => e.preventDefault()); // keep focus in the box
        b.addEventListener("click", () => choose(o));
        list.appendChild(b);
      });
      if (total > MAX) {
        const more = document.createElement("div");
        more.className = "list-group-item small text-muted";
        more.textContent = `Showing ${MAX} of ${total} - keep typing to narrow down.`;
        list.appendChild(more);
      }
      const act = list.children[active];
      if (act && act.scrollIntoView) act.scrollIntoView({ block: "nearest" });
    }

    function open() {
      matches = filter(typed ? input.value : "");
      // The "clear / none" row is offered (uncounted) whenever the box isn't being searched.
      view = (!typed && emptyOpt ? [emptyOpt] : []).concat(matches.slice(0, MAX));
      // Start on the currently selected item (or the first match while typing).
      const cur = nativeValue.get.call(select);
      const idx = typed ? 0 : view.findIndex((o) => o.value === cur && !o.empty);
      active = idx >= 0 ? idx : 0;
      list.classList.remove("d-none");
      render();
    }
    function close() { list.classList.add("d-none"); }
    function isOpen() { return !list.classList.contains("d-none"); }

    function choose(o) {
      const changed = nativeValue.get.call(select) !== o.value;
      nativeValue.set.call(select, o.value);
      typed = false;
      syncFromSelect();
      close();
      if (changed) select.dispatchEvent(new Event("change", { bubbles: true }));
      const next = select.dataset.focusNext && document.querySelector(select.dataset.focusNext);
      if (next) { next.focus(); if (next.select) next.select(); }
    }

    // ---- Events ----
    input.addEventListener("focus", () => { typed = false; input.select(); open(); });
    input.addEventListener("click", () => { if (!isOpen()) open(); });
    input.addEventListener("input", () => { typed = true; open(); });

    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!isOpen()) return open();
        const n = view.length;
        if (!n) return;
        active = (active + (e.key === "ArrowDown" ? 1 : -1) + n) % n;
        render();
      } else if (e.key === "Enter") {
        if (!isOpen()) return; // list closed: let Enter submit the form as normal
        e.preventDefault();
        if (typed) {
          // A scanned/typed exact barcode wins over the highlighted row.
          const t = input.value.trim().toLowerCase();
          const exact = t && options.find((o) => o.barcode && o.barcode === t);
          if (exact) return choose(exact);
        }
        if (view[active]) choose(view[active]);
      } else if (e.key === "Escape") {
        typed = false;
        syncFromSelect();
        close();
      }
    });

    input.addEventListener("blur", () => {
      close();
      // Emptied the box on purpose -> clear the selection (if the list allows it).
      if (typed && input.value.trim() === "" && emptyOpt && nativeValue.get.call(select) !== "") {
        choose(emptyOpt);
      } else {
        typed = false;
        syncFromSelect();
      }
    });

    syncFromSelect();
  }

  function scan(scope) {
    (scope || document).querySelectorAll("select[data-searchable]").forEach((s) => {
      // Selects inside modals are enhanced when the modal opens (keeps big pages fast).
      if (!scope && s.closest(".modal")) return;
      enhance(s);
    });
  }

  document.addEventListener("show.bs.modal", (e) => scan(e.target));
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => scan());
  } else {
    scan();
  }
  window.SearchableSelect = { enhance, scan };
})();
