from collections import OrderedDict
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, request, redirect, url_for, flash
from sqlalchemy import func

from models import (
    db,
    FieldWorker,
    FieldWorkerTransaction,
    FieldWorkerTransactionItem,
    Product,
    picker_product_list,
)

field_workers_bp = Blueprint("field_workers", __name__)

# FIELD MEDICINE: workers are NOT charged for medicine. They take medicine out (stock goes
# down), and whatever comes back unused is restocked the same day from the
# Day-End Restock page, which can also be printed on the thermal printer.


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_day(raw):
    try:
        return date.fromisoformat(raw) if raw else date.today()
    except ValueError:
        return date.today()


def _day_bounds(d):
    start = datetime.combine(d, datetime.min.time())
    return start, start + timedelta(days=1)


def _items_query():
    return (
        FieldWorkerTransactionItem.query.join(
            FieldWorkerTransaction,
            FieldWorkerTransactionItem.transaction_id == FieldWorkerTransaction.id,
        )
        .join(FieldWorker, FieldWorkerTransaction.worker_id == FieldWorker.id)
        .order_by(
            func.lower(FieldWorker.name),
            func.lower(FieldWorkerTransactionItem.product_name),
            FieldWorkerTransaction.created_at,
            FieldWorkerTransactionItem.id,
        )
    )


def _build_groups(items):
    """Group items worker -> medicine.

    A worker may take the same medicine several times (morning and afternoon, or
    on different days); those are merged into one row so the check is simply
    "took 10, brought back 3". Rows remember the OLDEST take date (`since`) so a
    late restock can be spotted ("3 days ago").
    """
    today = date.today()
    workers = OrderedDict()
    for it in items:
        worker = it.transaction.worker
        g = workers.setdefault(
            worker.id, {"worker": worker, "rows": OrderedDict(), "taken": 0, "returned": 0, "pending": 0}
        )
        key = it.product_id if it.product_id else f"n:{it.product_name}"
        row = g["rows"].setdefault(
            key,
            {
                "name": it.product_name,
                "unit": it.product.unit_label if it.product else "",
                "item_ids": [],
                "taken": 0,
                "returned": 0,
                "restocked": True,
                "since": it.transaction.created_at.date(),
            },
        )
        row["item_ids"].append(it.id)
        row["taken"] += it.qty
        row["returned"] += it.returned_qty or 0
        row["since"] = min(row["since"], it.transaction.created_at.date())
        if it.restocked_at is None:
            row["restocked"] = False

    result = []
    for g in workers.values():
        g["rows"] = list(g["rows"].values())
        for r in g["rows"]:
            r["used"] = r["taken"] - r["returned"] if r["restocked"] else None
            r["days_ago"] = (today - r["since"]).days
            g["taken"] += r["taken"]
            g["returned"] += r["returned"]
            if not r["restocked"]:
                g["pending"] += 1
        g["done"] = g["pending"] == 0
        g["oldest"] = min(r["since"] for r in g["rows"])
        result.append(g)
    return result


def _day_groups(day):
    """Everything taken by field workers on `day`, grouped worker -> medicine."""
    start, end = _day_bounds(day)
    items = _items_query().filter(
        FieldWorkerTransaction.created_at >= start, FieldWorkerTransaction.created_at < end
    ).all()
    return _build_groups(items)


def _pending_groups(before=None, worker_id=None):
    """Medicine that is still out (never checked at day-end), from ANY day.

    Workers don't always come back the same day - sometimes it is 3-4 days or a
    week later. Anything not restocked simply carries over until it is checked.
    `before` limits to takes made before that date (used to show "earlier days"
    separately from today's list).
    """
    q = _items_query().filter(FieldWorkerTransactionItem.restocked_at.is_(None))
    if before is not None:
        q = q.filter(FieldWorkerTransaction.created_at < _day_bounds(before)[0])
    if worker_id is not None:
        q = q.filter(FieldWorkerTransaction.worker_id == worker_id)
    return _build_groups(q.all())


def _day_stats(groups):
    rows = [r for g in groups for r in g["rows"]]
    return {
        "workers": len(groups),
        "lines": len(rows),
        "taken": sum(r["taken"] for r in rows),
        "returned": sum(r["returned"] for r in rows),
        "pending": sum(1 for r in rows if not r["restocked"]),
    }


def _outstanding_by_worker():
    """worker_id -> {"units": still out, "oldest": date of oldest unrestocked take}."""
    out = {}
    for g in _pending_groups():
        units = sum(r["taken"] - r["returned"] for r in g["rows"] if not r["restocked"])
        out[g["worker"].id] = {"units": units, "oldest": g["oldest"], "days": (date.today() - g["oldest"]).days}
    return out


# ---------------------------------------------------------------------------
# Workers
# ---------------------------------------------------------------------------

@field_workers_bp.route("/field-workers")
def worker_list():
    workers = FieldWorker.query.order_by(FieldWorker.name.asc()).all()
    return render_template("field_workers.html", workers=workers, outstanding=_outstanding_by_worker())


@field_workers_bp.route("/field-workers/add", methods=["POST"])
def add_worker():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Worker name is required.", "danger")
        return redirect(url_for("field_workers.worker_list"))

    worker = FieldWorker(name=name, phone=phone)
    db.session.add(worker)
    db.session.commit()
    flash(f'Field worker "{worker.name}" added.', "success")
    return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))


@field_workers_bp.route("/field-workers/<int:worker_id>")
def worker_profile(worker_id):
    worker = FieldWorker.query.get_or_404(worker_id)
    today_groups = [g for g in _day_groups(date.today()) if g["worker"].id == worker.id]
    today = today_groups[0] if today_groups else None
    pending = (_pending_groups(worker_id=worker.id) or [None])[0]
    return render_template(
        "field_worker_profile.html",
        worker=worker,
        today=today,
        pending=pending,
        today_iso=date.today().isoformat(),
        pending_units=sum(r["taken"] - r["returned"] for r in pending["rows"]) if pending else 0,
        picker_products=picker_product_list(),
    )


@field_workers_bp.route("/field-workers/<int:worker_id>/edit", methods=["POST"])
def edit_worker(worker_id):
    worker = FieldWorker.query.get_or_404(worker_id)
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Worker name is required.", "danger")
        return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))

    worker.name = name
    worker.phone = phone
    db.session.commit()
    flash("Worker profile updated.", "success")
    return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))


@field_workers_bp.route("/field-workers/<int:worker_id>/delete", methods=["POST"])
def delete_worker(worker_id):
    worker = FieldWorker.query.get_or_404(worker_id)
    name = worker.name
    db.session.delete(worker)
    db.session.commit()
    flash(f'Field worker "{name}" deleted.', "info")
    return redirect(url_for("field_workers.worker_list"))


# ---------------------------------------------------------------------------
# Taking medicine out (no money involved)
# ---------------------------------------------------------------------------

@field_workers_bp.route("/field-workers/<int:worker_id>/take-medicine", methods=["POST"])
def take_medicine(worker_id):
    worker = FieldWorker.query.get_or_404(worker_id)

    product_ids = request.form.getlist("product_id[]")
    qtys = request.form.getlist("qty[]")

    # Merge duplicate products so stock is checked against the combined quantity.
    wanted = OrderedDict()  # product_id -> [product, qty]
    for pid, qty_raw in zip(product_ids, qtys):
        if not pid:
            continue
        try:
            qty = int(qty_raw or 0)
        except ValueError:
            qty = 0
        if qty <= 0:
            continue
        product = Product.query.get(pid)
        if not product:
            continue
        if product.id in wanted:
            wanted[product.id][1] += qty
        else:
            wanted[product.id] = [product, qty]

    if not wanted:
        flash("Please select at least one medicine with a valid quantity.", "danger")
        return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))

    # Validate all stock first so nothing is half-saved.
    for product, qty in wanted.values():
        if qty > product.stock_qty:
            flash(f'Not enough stock for "{product.name}" (available: {product.stock_qty}).', "danger")
            return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))

    lines = list(wanted.values())
    summary = ", ".join(f"{p.name} x{q}" for p, q in lines)
    transaction = FieldWorkerTransaction(
        worker_id=worker.id,
        product_id=lines[0][0].id if len(lines) == 1 else None,
        product_name=summary[:200],
        qty=sum(q for _, q in lines),
        unit_price=0,
        total_amount=0,
        payment_status="paid",  # legacy column - workers are not charged
    )
    db.session.add(transaction)
    db.session.flush()

    for product, qty in lines:
        db.session.add(
            FieldWorkerTransactionItem(
                transaction_id=transaction.id,
                product_id=product.id,
                product_name=product.name,
                qty=qty,
                unit_price=0,
                discount=0,
                item_total=0,
            )
        )
        product.stock_qty -= qty

    db.session.commit()
    flash(f"{worker.name} took {len(lines)} medicine(s). Stock updated.", "success")
    return redirect(url_for("field_workers.worker_profile", worker_id=worker.id))


@field_workers_bp.route("/field-workers/transaction/<int:transaction_id>/undo", methods=["POST"])
def undo_take(transaction_id):
    """Entered by mistake? Cancel the entry and put the stock back.
    Only allowed while none of its medicines has been checked at day-end."""
    transaction = FieldWorkerTransaction.query.get_or_404(transaction_id)
    worker_id = transaction.worker_id

    if not transaction.can_undo:
        flash("This entry was already restocked at day-end, so it can't be cancelled.", "danger")
        return redirect(url_for("field_workers.worker_profile", worker_id=worker_id))

    for it in transaction.items:
        if it.product:
            it.product.stock_qty += it.qty
    db.session.delete(transaction)
    db.session.commit()
    flash("Entry cancelled and stock put back.", "info")
    return redirect(url_for("field_workers.worker_profile", worker_id=worker_id))


@field_workers_bp.route("/field-workers/transaction/<int:transaction_id>/print")
def print_transaction(transaction_id):
    """Printable slip (thermal printer) for one worker's medicine-take entry."""
    transaction = FieldWorkerTransaction.query.get_or_404(transaction_id)
    return render_template(
        "field_worker_slip.html",
        transaction=transaction,
        worker=transaction.worker,
    )


# ---------------------------------------------------------------------------
# Day-end restock
# ---------------------------------------------------------------------------

@field_workers_bp.route("/field-workers/day-end")
def day_end():
    day = _parse_day(request.args.get("date"))
    groups = _day_groups(day)
    earlier = _pending_groups(before=day)  # still out from previous days
    stats = _day_stats(groups)
    stats["earlier"] = _day_stats(earlier)["pending"]
    stats["pending"] += stats["earlier"]
    return render_template(
        "day_end.html",
        day=day,
        is_today=(day == date.today()),
        groups=groups,
        earlier=earlier,
        stats=stats,
    )


@field_workers_bp.route("/field-workers/day-end/save", methods=["POST"])
def day_end_save():
    """Save what each worker brought back. Only rows whose 'Back' box was filled
    in are touched (blank = still pending). Returned units go straight back into
    stock; editing a value later just applies the difference."""
    day = _parse_day(request.form.get("date"))
    worker_id = request.form.get("worker_id", type=int)
    now = datetime.now()
    rows_saved = 0
    units_back = 0

    for n in request.form.getlist("row"):
        raw = (request.form.get(f"back_{n}") or "").strip()
        if raw == "":
            continue
        try:
            total_back = int(float(raw))
        except ValueError:
            continue

        ids = [int(x) for x in (request.form.get(f"ids_{n}") or "").split(",") if x.strip().isdigit()]
        if not ids:
            continue
        items = (
            FieldWorkerTransactionItem.query.filter(FieldWorkerTransactionItem.id.in_(ids))
            .order_by(FieldWorkerTransactionItem.id)
            .all()
        )
        if not items:
            continue

        remaining = max(0, min(total_back, sum(i.qty for i in items)))
        for it in items:
            new_ret = min(it.qty, remaining)
            remaining -= new_ret
            delta = new_ret - (it.returned_qty or 0)
            if delta and it.product:
                it.product.stock_qty = max(0, it.product.stock_qty + delta)
            units_back += max(delta, 0)
            it.returned_qty = new_ret
            it.restocked_at = now
        rows_saved += 1

    db.session.commit()
    if rows_saved:
        flash(f"Saved {rows_saved} medicine(s). {units_back} unit(s) added back to stock.", "success")
    else:
        flash("Nothing to save - enter the returned quantity for at least one medicine.", "warning")
    if worker_id and FieldWorker.query.get(worker_id):
        return redirect(url_for("field_workers.worker_profile", worker_id=worker_id))
    return redirect(url_for("field_workers.day_end", date=day.isoformat()))


@field_workers_bp.route("/field-workers/day-end/print")
def day_end_print():
    day = _parse_day(request.args.get("date"))
    groups = _day_groups(day)
    earlier = _pending_groups(before=day)
    return render_template(
        "day_end_print.html",
        day=day,
        groups=groups,
        earlier=earlier,
        stats=_day_stats(groups),
        earlier_stats=_day_stats(earlier),
        printed_at=datetime.now(),
    )
