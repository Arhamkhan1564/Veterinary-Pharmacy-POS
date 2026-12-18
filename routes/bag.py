from datetime import date

from flask import Blueprint, render_template, request, redirect, url_for, flash
from sqlalchemy import func

from models import db, CompanyPayment, BagTransaction
from routes.helpers import to_amount

bag_bp = Blueprint("bag", __name__)

# The Bag is the shop's cash reserve. It is NOT linked to sales any more -
# money going into or out of the Bag is entered by hand every day (manual
# add/withdraw). The only automatic movement left is money paid OUT to
# companies, which still reduces the Bag's current balance.
#
#   All-Time Balance   = everything ever manually added to the Bag (lifetime)
#   Current Balance     = all-time added - manually withdrawn - paid to companies
#   Paid to Companies   = total ever paid out to companies


def _bag_payment_filter():
    """Payments made from the cash counter never touch the Bag."""
    return func.coalesce(CompanyPayment.source, "bag") != "counter"


def _total_company_payments():
    return (
        db.session.query(func.coalesce(func.sum(CompanyPayment.amount), 0.0))
        .filter(_bag_payment_filter())
        .scalar()
        or 0.0
    )


def _total_manual(kind):
    return (
        db.session.query(func.coalesce(func.sum(BagTransaction.amount), 0.0))
        .filter(BagTransaction.kind == kind)
        .scalar()
        or 0.0
    )


def bag_summary():
    paid_to_companies = _total_company_payments()
    manual_in = _total_manual("in")
    manual_out = _total_manual("out")
    all_time_balance = round(manual_in, 2)
    current_balance = round(manual_in - manual_out - paid_to_companies, 2)
    return {
        "paid_to_companies": paid_to_companies,
        "manual_in": manual_in,
        "manual_out": manual_out,
        "all_time_balance": all_time_balance,
        "balance": current_balance,
    }


@bag_bp.route("/bag")
def bag_page():
    summary = bag_summary()
    company_payments = (
        CompanyPayment.query.filter(_bag_payment_filter())
        .order_by(CompanyPayment.created_at.desc())
        .all()
    )
    manual_moves = BagTransaction.query.order_by(BagTransaction.created_at.desc()).all()
    return render_template(
        "bag.html",
        summary=summary,
        company_payments=company_payments,
        manual_moves=manual_moves,
        today=date.today().isoformat(),
    )


@bag_bp.route("/bag/manual", methods=["POST"])
def add_manual():
    kind = request.form.get("kind")
    amount = to_amount(request.form.get("amount"))
    note = request.form.get("note", "").strip()[:300]

    if kind not in ("in", "out") or amount <= 0:
        flash("Please choose add/withdraw and enter a valid amount.", "danger")
        return redirect(url_for("bag.bag_page"))

    summary = bag_summary()
    if kind == "out" and amount > summary["balance"]:
        flash(f"Only Rs. {summary['balance']:,.2f} is in the Bag - cannot take out more than that.", "danger")
        return redirect(url_for("bag.bag_page"))

    db.session.add(BagTransaction(kind=kind, amount=round(amount, 2), note=note or None))
    db.session.commit()
    if kind == "in":
        flash(f"Rs. {amount:,.2f} added to the Bag.", "success")
    else:
        flash(f"Rs. {amount:,.2f} taken out of the Bag.", "success")
    return redirect(url_for("bag.bag_page"))
