/* Performance tab
 * Data comes from the server as {days: {"YYYY-MM-DD": [sales, cogs, expenses, invoices]}, today}.
 * Profit = sales - cost of goods - expenses (same as the dashboard's Net Profit).
 */
(function () {
  "use strict";

  var raw = JSON.parse(document.getElementById("perfData").textContent);
  var DAYS = raw.days || {};
  var TODAY = raw.today;
  var THIS_YEAR = TODAY.slice(0, 4);
  var THIS_MONTH = TODAY.slice(0, 7);
  var MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December"];
  var MONTH_SHORT = MONTH_NAMES.map(function (m) { return m.slice(0, 3); });

  var allKeys = Object.keys(DAYS).sort();
  var FIRST_DAY = allKeys.length ? allKeys[0] : null;

  var state = { group: null, metric: "sales", month: THIS_MONTH, year: THIS_YEAR };
  var charts = { month: null, year: null, all: null };

  /* ---------- helpers ---------- */
  function money(n, decimals) {
    var d = decimals === undefined ? 0 : decimals;
    var v = Number(n) || 0;
    var s = Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
    return (v < 0 ? "-" : "") + "Rs. " + s;
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  // Days are rolled up into months ONCE; every later total (month / year / all-time)
  // then only loops over a handful of months instead of every day, and is cached.
  var BY_MONTH = {};
  allKeys.forEach(function (k) {
    var m = k.slice(0, 7), r = DAYS[k];
    var t = BY_MONTH[m] || (BY_MONTH[m] = { sales: 0, cogs: 0, exp: 0, inv: 0 });
    t.sales += r[0]; t.cogs += r[1]; t.exp += r[2]; t.inv += r[3];
  });
  var MONTH_KEYS = Object.keys(BY_MONTH);
  var aggCache = {};
  function agg(prefix) {
    if (aggCache[prefix]) return aggCache[prefix];
    var t = { sales: 0, cogs: 0, exp: 0, inv: 0 };
    MONTH_KEYS.forEach(function (m) {
      if (m.indexOf(prefix) === 0) {
        var r = BY_MONTH[m];
        t.sales += r.sales; t.cogs += r.cogs; t.exp += r.exp; t.inv += r.inv;
      }
    });
    t.profit = t.sales - t.cogs - t.exp;
    return (aggCache[prefix] = t);
  }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function prettyDate(iso) {
    var p = iso.split("-");
    return parseInt(p[2], 10) + " " + MONTH_SHORT[parseInt(p[1], 10) - 1] + " " + p[0];
  }
  function tone(v) { return v >= 0 ? "text-success" : "text-danger"; }
  function statBox(label, value, cls) {
    return '<div class="col-6 col-md-3"><div class="perf-stat"><div class="text-muted small">' +
      esc(label) + '</div><div class="fw-bold ' + (cls || "") + '">' + value + "</div></div></div>";
  }
  function years() {
    var set = {};
    allKeys.forEach(function (k) { set[k.slice(0, 4)] = true; });
    set[THIS_YEAR] = true;
    return Object.keys(set).sort();
  }

  /* ---------- top summary cards ---------- */
  function renderCards() {
    var m = agg(THIS_MONTH), y = agg(THIS_YEAR), a = agg("");
    document.getElementById("lblMonth").textContent = "- " + MONTH_NAMES[parseInt(THIS_MONTH.slice(5), 10) - 1] + " " + THIS_YEAR;
    document.getElementById("lblYear").textContent = "- " + THIS_YEAR;
    document.getElementById("lblAll").textContent = FIRST_DAY ? "- since " + prettyDate(FIRST_DAY) : "";

    setVal("valMonthlySales", m.sales, false);
    setVal("valMonthlyProfit", m.profit, true);
    setVal("valYearlySales", y.sales, false);
    setVal("valYearlyProfit", y.profit, true);
    setVal("valAllSales", a.sales, false);
    setVal("valAllProfit", a.profit, true);
  }
  function setVal(id, v, colored) {
    var el = document.getElementById(id);
    el.textContent = money(v);
    el.classList.remove("text-success", "text-danger");
    if (colored) el.classList.add(tone(v));
  }

  /* ---------- 1) MONTHLY: a card for every day ---------- */
  /* ---------- chart toolkit ---------- */
  var BLUE = ["#5b9dff", "#0d6efd"], GREEN = ["#4cc38a", "#198754"], RED = ["#ff7b86", "#dc3545"];
  var BLUE_DARK = "#0a58ca", GREEN_DARK = "#146c43";

  Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
  Chart.defaults.font.size = 12;
  Chart.defaults.color = "#6c757d";
  Chart.defaults.animation.duration = 350;

  function compact(v) {
    var a = Math.abs(v), sign = v < 0 ? "-" : "";
    if (a >= 1e6) return sign + (a / 1e6).toFixed(a >= 1e7 ? 0 : 1).replace(/\.0$/, "") + "M";
    if (a >= 1e3) return sign + (a / 1e3).toFixed(a >= 1e4 ? 0 : 1).replace(/\.0$/, "") + "K";
    return sign + Math.round(a);
  }
  // Vertical fade for one bar: pair = [lightColor, strongColor].
  function grad(ctx, pair) {
    var area = ctx.chart.chartArea;
    if (!area) return pair[1];
    var g = ctx.chart.ctx.createLinearGradient(0, area.top, 0, area.bottom);
    g.addColorStop(0, pair[1]); g.addColorStop(1, pair[0]);
    return g;
  }
  // Chart.js only resolves functions given as the whole option (not inside an array),
  // so each fill is ONE function that looks at the bar's own value.
  function blueFill(ctx) { return grad(ctx, BLUE); }
  function profitFill(ctx) { return grad(ctx, ctx.raw >= 0 ? GREEN : RED); }

  // Create the chart the first time; afterwards just swap the data and update in place
  // (much cheaper than destroying and rebuilding the canvas on every click).
  function upsertChart(key, canvasId, labels, datasets, extra) {
    var c = charts[key];
    if (c) {
      c.data.labels = labels;
      c.data.datasets = datasets;
      c.$meta = extra;
      c.update();
      return c;
    }
    c = new Chart(document.getElementById(canvasId).getContext("2d"), {
      type: "bar",
      data: { labels: labels, datasets: datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        layout: { padding: { top: 6, right: 6 } },
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: {
            position: "top", align: "end",
            labels: { usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, boxHeight: 10, padding: 14 }
          },
          tooltip: {
            backgroundColor: "rgba(33,37,41,0.94)", padding: 10, cornerRadius: 8, boxPadding: 4,
            titleFont: { weight: "600" }, usePointStyle: true,
            callbacks: {
              title: function (items) { var m = items[0].chart.$meta; return m.title(items[0].dataIndex); },
              label: function (item) { return " " + item.dataset.label + ": " + money(item.parsed.y); },
              footer: function (items) { var m = items[0].chart.$meta; return m.footer ? m.footer(items[0].dataIndex) : ""; }
            }
          }
        },
        scales: {
          x: { grid: { display: false }, border: { display: false } },
          y: {
            border: { display: false },
            grid: { color: "rgba(0,0,0,0.06)", borderDash: [4, 4] },
            ticks: { maxTicksLimit: 6, callback: function (v) { return compact(v); } }
          }
        }
      }
    });
    c.$meta = extra;
    charts[key] = c;
    return c;
  }
  function two(n) { return Math.round(n * 100) / 100; }

  function drawMonthChart(rows, isProfit) {
    var vals = rows.map(function (r) { return two(r.val); });
    var best = -1;
    rows.forEach(function (r, i) { if (r.active && (best < 0 || r.val > rows[best].val)) best = i; });

    function monthFill(ctx) {
      if (ctx.dataIndex === best) return isProfit ? GREEN_DARK : BLUE_DARK;   // best day stands out
      return isProfit ? profitFill(ctx) : blueFill(ctx);
    }
    var c = upsertChart("month", "monthChart",
      rows.map(function (r) { return r.day; }),
      [{
        label: isProfit ? "Profit" : "Sales",
        data: vals, backgroundColor: monthFill,
        borderRadius: 6, borderSkipped: false, maxBarThickness: 26,
        borderColor: rows.map(function (r) { return r.iso === TODAY ? "#212529" : "transparent"; }),
        borderWidth: rows.map(function (r) { return r.iso === TODAY ? 2 : 0; })
      }],
      {
        title: function (i) { return prettyDate(rows[i].iso) + (i === best ? "  \u2605 best day" : ""); },
        footer: function (i) {
          var r = rows[i];
          if (isProfit) return "Sales " + money(r.sales) + "\nCost " + money(r.cogs) + "\nExpenses " + money(r.exp);
          return r.inv + (r.inv === 1 ? " invoice" : " invoices");
        }
      });
    c.options.scales.x.title = { display: true, text: "Day of month", color: "#adb5bd" };
    c.options.plugins.legend.display = false;
    c.update("none");
  }

  function drawPairChart(key, canvasId, rows, labelOf, titleOf) {
    var sales = rows.map(function (r) { return two(r.sales); });
    var profit = rows.map(function (r) { return two(r.profit); });
    upsertChart(key, canvasId, rows.map(labelOf), [
      { label: "Sales", data: sales, backgroundColor: blueFill, borderRadius: 6, borderSkipped: false, maxBarThickness: 34 },
      {
        label: "Profit", data: profit, borderRadius: 6, borderSkipped: false, maxBarThickness: 34,
        backgroundColor: profitFill
      }
    ], {
      title: function (i) { return titleOf(rows[i]); },
      footer: function (i) {
        var r = rows[i];
        return r.sales > 0 ? "Profit margin: " + (r.profit / r.sales * 100).toFixed(1) + "%" : "";
      }
    });
  }

  function renderMonthly() {
    var isProfit = state.metric === "profit";
    var parts = state.month.split("-");
    var y = parseInt(parts[0], 10), mo = parseInt(parts[1], 10);
    var totalDays = new Date(y, mo, 0).getDate();
    var lastDay = state.month === THIS_MONTH ? parseInt(TODAY.slice(8), 10) : totalDays;
    if (state.month > THIS_MONTH) lastDay = 0;

    document.getElementById("monthlyTitle").textContent =
      (isProfit ? "Daily Profit" : "Daily Sales") + " - " + MONTH_NAMES[mo - 1] + " " + y;
    document.querySelectorAll("[data-switch-metric]").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-switch-metric") === state.metric);
    });
    document.getElementById("monthPicker").value = state.month;

    var rows = [], maxAbs = 0, bestIdx = -1;
    for (var d = 1; d <= lastDay; d++) {
      var iso = state.month + "-" + pad(d);
      var r = DAYS[iso] || [0, 0, 0, 0];
      var profit = r[0] - r[1] - r[2];
      var val = isProfit ? profit : r[0];
      rows.push({ iso: iso, day: d, sales: r[0], cogs: r[1], exp: r[2], inv: r[3], profit: profit, val: val,
        active: !!DAYS[iso] });
      maxAbs = Math.max(maxAbs, Math.abs(val));
    }
    rows.forEach(function (row, i) {
      if (row.active && (bestIdx < 0 || row.val > rows[bestIdx].val)) bestIdx = i;
    });

    var t = agg(state.month);
    var activeDays = rows.filter(function (r) { return r.active; }).length;
    var stats = "";
    if (isProfit) {
      stats += statBox("Month Profit", money(t.profit), tone(t.profit));
      stats += statBox("Sales", money(t.sales));
      stats += statBox("Cost of Goods", money(t.cogs));
      stats += statBox("Expenses", money(t.exp));
    } else {
      stats += statBox("Month Sales", money(t.sales));
      stats += statBox("Invoices", t.inv.toLocaleString("en-US"));
      stats += statBox("Average / Day", money(lastDay ? t.sales / lastDay : 0));
      stats += statBox("Best Day", bestIdx >= 0 ? prettyDate(rows[bestIdx].iso).slice(0, -5) + " - " + money(rows[bestIdx].val) : "-");
    }
    document.getElementById("monthlyStats").innerHTML = stats;

    drawMonthChart(rows, isProfit);

    var grid = document.getElementById("dayGrid");
    if (!rows.length) {
      grid.innerHTML = '<div class="text-muted text-center py-4">Nothing to show for this month yet.</div>';
      return;
    }
    var html = "";
    rows.forEach(function (row, i) {
      var wd = new Date(y, mo - 1, row.day).toLocaleDateString("en-GB", { weekday: "short" });
      var cls = "perf-day";
      if (!row.active) cls += " perf-day-empty";
      if (row.iso === TODAY) cls += " perf-day-today";
      if (i === bestIdx) cls += " perf-day-best";
      var valCls = isProfit && row.active ? tone(row.val) : "";
      var sub;
      if (!row.active) sub = "No activity";
      else if (isProfit) sub = "Sales " + money(row.sales) + "<br>Cost " + money(row.cogs) + "<br>Expenses " + money(row.exp);
      else sub = row.inv + (row.inv === 1 ? " invoice" : " invoices");
      html += '<div class="' + cls + '">' +
        '<div class="d-flex justify-content-between align-items-baseline">' +
        '<span class="perf-day-num">' + row.day + "</span>" +
        '<span class="text-muted small">' + wd + (row.iso === TODAY ? " &middot; Today" : "") + "</span></div>" +
        '<div class="perf-day-val ' + valCls + '">' + (row.active ? money(row.val) : "&mdash;") + "</div>" +
        '<div class="perf-day-sub text-muted">' + sub + "</div>" +
        "</div>";
    });
    grid.innerHTML = html;
  }

  /* ---------- 2) YEARLY: graph of monthly sales and profit ---------- */
  function monthFigures(year) {
    var out = [];
    var lastMonth = year === THIS_YEAR ? parseInt(TODAY.slice(5, 7), 10) : 12;
    if (year > THIS_YEAR) lastMonth = 0;
    for (var m = 1; m <= lastMonth; m++) {
      var t = agg(year + "-" + pad(m));
      t.label = MONTH_SHORT[m - 1];
      t.full = MONTH_NAMES[m - 1];
      out.push(t);
    }
    return out;
  }
  function renderYearly() {
    var year = state.year;
    var picker = document.getElementById("yearPicker");
    picker.innerHTML = years().map(function (y) {
      return '<option value="' + y + '"' + (y === year ? " selected" : "") + ">" + y + "</option>";
    }).join("");

    var months = monthFigures(year);
    var t = agg(year);
    document.getElementById("yearlyTitle").textContent = "Monthly Sales & Profit - " + year;
    document.getElementById("yearlyStats").innerHTML =
      statBox("Year Sales", money(t.sales)) +
      statBox("Year Profit", money(t.profit), tone(t.profit)) +
      statBox("Cost of Goods", money(t.cogs)) +
      statBox("Expenses", money(t.exp));

    drawPairChart("year", "yearChart", months,
      function (m) { return m.label; },
      function (m) { return m.full + " " + year; });

    var body = document.querySelector("#yearTable tbody");
    body.innerHTML = months.length ? months.map(function (m) {
      return "<tr><td>" + m.label + '</td><td class="text-end col-sales">' + money(m.sales, 2) +
        '</td><td class="text-end">' + money(m.cogs, 2) + '</td><td class="text-end">' + money(m.exp, 2) +
        '</td><td class="text-end col-profit fw-semibold ' + tone(m.profit) + '">' + money(m.profit, 2) + "</td></tr>";
    }).join("") : '<tr><td colspan="5" class="text-center text-muted py-3">No data for this year.</td></tr>';
    highlightColumns("yearTable");
  }

  /* ---------- 3) TILL NOW: yearly performance ---------- */
  function renderAlltime() {
    var ys = years();
    var rows = ys.map(function (y) { var t = agg(y + "-"); t.year = y; return t; });
    var a = agg("");

    document.getElementById("alltimeSub").textContent = FIRST_DAY ? "since " + prettyDate(FIRST_DAY) : "";
    document.getElementById("alltimeStats").innerHTML =
      statBox("Total Sales", money(a.sales)) +
      statBox("Total Profit", money(a.profit), tone(a.profit)) +
      statBox("Cost of Goods", money(a.cogs)) +
      statBox("Expenses", money(a.exp));

    drawPairChart("all", "allChart", rows,
      function (r) { return r.year; },
      function (r) { return "Year " + r.year; });

    var body = document.querySelector("#allTable tbody");
    body.innerHTML = rows.slice().reverse().map(function (r) {
      return '<tr class="perf-year-row" data-year="' + r.year + '" role="button"><td class="fw-semibold">' + r.year +
        '</td><td class="text-end">' + r.inv.toLocaleString("en-US") +
        '</td><td class="text-end col-sales">' + money(r.sales, 2) +
        '</td><td class="text-end">' + money(r.cogs, 2) + '</td><td class="text-end">' + money(r.exp, 2) +
        '</td><td class="text-end col-profit fw-semibold ' + tone(r.profit) + '">' + money(r.profit, 2) + "</td></tr>";
    }).join("");
    highlightColumns("allTable");
  }

  function highlightColumns(tableId) {
    var t = document.getElementById(tableId);
    t.classList.toggle("hl-sales", state.metric === "sales");
    t.classList.toggle("hl-profit", state.metric === "profit");
  }

  /* ---------- open / close the drop-downs ---------- */
  var PANELS = { monthly: "panelMonthly", yearly: "panelYearly", alltime: "panelAlltime" };
  var RENDER = { monthly: renderMonthly, yearly: renderYearly, alltime: renderAlltime };

  function syncCards() {
    document.querySelectorAll(".perf-card").forEach(function (c) {
      var on = c.getAttribute("data-group") === state.group && c.getAttribute("data-metric") === state.metric;
      c.classList.toggle("perf-card-active", on);
      c.setAttribute("aria-expanded", on ? "true" : "false");
    });
  }
  function showPanels() {
    Object.keys(PANELS).forEach(function (g) {
      var el = document.getElementById(PANELS[g]);
      var inst = bootstrap.Collapse.getOrCreateInstance(el, { toggle: false });
      if (g === state.group) inst.show(); else inst.hide();
    });
  }
  function openDetail(group, metric) {
    var same = state.group === group && state.metric === metric;
    if (same) {                      // clicking the open card again closes it
      state.group = null;
    } else {
      state.group = group;
      state.metric = metric;
      RENDER[group]();
    }
    syncCards();
    showPanels();
  }

  /* ---------- events ---------- */
  document.querySelectorAll(".perf-card").forEach(function (card) {
    function go() { openDetail(card.getAttribute("data-group"), card.getAttribute("data-metric")); }
    card.addEventListener("click", go);
    card.addEventListener("keydown", function (e) {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); }
    });
  });
  document.querySelectorAll("[data-switch-metric]").forEach(function (b) {
    b.addEventListener("click", function () {
      state.metric = b.getAttribute("data-switch-metric");
      renderMonthly(); syncCards();
    });
  });
  document.getElementById("monthPicker").addEventListener("change", function (e) {
    if (e.target.value) { state.month = e.target.value; renderMonthly(); }
  });
  document.getElementById("yearPicker").addEventListener("change", function (e) {
    state.year = e.target.value; renderYearly();
  });
  document.querySelector("#allTable tbody").addEventListener("click", function (e) {
    var tr = e.target.closest("tr[data-year]");
    if (!tr) return;
    state.year = tr.getAttribute("data-year");
    state.group = "yearly";
    renderYearly(); syncCards(); showPanels();
    document.getElementById("panelYearly").scrollIntoView({ behavior: "smooth", block: "start" });
  });

  // Charts drawn while a panel is still collapsed can be mis-sized: redraw once it is visible.
  document.getElementById("panelMonthly").addEventListener("shown.bs.collapse", function () { if (charts.month) charts.month.resize(); });
  document.getElementById("panelYearly").addEventListener("shown.bs.collapse", function () { if (charts.year) charts.year.resize(); });
  document.getElementById("panelAlltime").addEventListener("shown.bs.collapse", function () { if (charts.all) charts.all.resize(); });

  document.getElementById("monthPicker").max = THIS_MONTH;
  if (FIRST_DAY) document.getElementById("monthPicker").min = FIRST_DAY.slice(0, 7);

  renderCards();
})();
