(function () {
  "use strict";
  // Restock form: "Brought back" boxes, live "Used" column, All / All back buttons.
  var form = document.getElementById("restockForm");
  if (!form) return;

  function taken(tr) { return parseInt(tr.dataset.taken, 10) || 0; }

  function refresh(tr) {
    var input = tr.querySelector(".de-back");
    var cell = tr.querySelector(".de-used-cell");
    var raw = input.value.trim();
    if (raw === "") {
      cell.innerHTML = '<span class="text-muted">&ndash;</span>';
      tr.classList.remove("is-touched");
      return;
    }
    var v = Math.max(0, Math.min(taken(tr), parseInt(raw, 10) || 0));
    cell.textContent = taken(tr) - v;
    tr.classList.add("is-touched");
  }

  function fillAll(tr) {
    tr.querySelector(".de-back").value = taken(tr);
    refresh(tr);
  }

  var backs = function () { return Array.prototype.slice.call(form.querySelectorAll(".de-back")); };

  form.querySelectorAll(".de-row").forEach(function (tr) {
    var input = tr.querySelector(".de-back");
    input.addEventListener("input", function () { refresh(tr); });
    input.addEventListener("change", function () {
      if (input.value.trim() !== "") input.value = Math.max(0, Math.min(taken(tr), parseInt(input.value, 10) || 0));
      refresh(tr);
    });
    // Enter jumps to the next box instead of submitting the form.
    input.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      e.preventDefault();
      var all = backs(), next = all[all.indexOf(input) + 1];
      if (next) { next.focus(); next.select(); }
    });
    tr.querySelector(".de-all").addEventListener("click", function () { fillAll(tr); });
  });

  // "All back" on a worker's card: everything that worker took came back.
  form.querySelectorAll(".de-all-worker").forEach(function (btn) {
    btn.addEventListener("click", function () {
      btn.closest(".restock-card").querySelectorAll(".de-row").forEach(fillAll);
    });
  });

  // "Everyone: all back" (Day-End page header).
  var everyone = document.getElementById("fillEveryone");
  if (everyone) {
    everyone.addEventListener("click", function () {
      if (!confirm("Mark EVERYTHING as brought back for all workers? You can still change any box before saving.")) return;
      form.querySelectorAll(".de-row").forEach(function (tr) {
        if (tr.classList.contains("is-pending")) fillAll(tr);
      });
    });
  }

  // "Restock All": everything still pending came back -> fill every box AND save now.
  var restockAll = document.getElementById("restockAll");
  if (restockAll) {
    restockAll.addEventListener("click", function () {
      if (!confirm("Restock ALL medicine now? Everything not yet checked will be marked as fully brought back and added to stock.")) return;
      form.querySelectorAll(".de-row").forEach(function (tr) {
        if (tr.classList.contains("is-pending")) fillAll(tr);
      });
      form.submit();
    });
  }
})();
