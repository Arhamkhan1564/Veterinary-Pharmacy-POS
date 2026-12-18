from datetime import datetime, date

from flask import Blueprint, render_template, request, redirect, url_for, flash

from models import (
    db,
    Company,
    CompanyPreviousAmount,
    CompanyPayment,
    CompanyBill,
)
from routes.helpers import to_amount, to_source, check_money_password

companies_bp = Blueprint("companies", __name__)


def _resync_company_payment_running_balances(company):
    """Recompute each payment's stored running balance in date order, using
    the company's current total owed. Needed after a payment is edited or
    deleted so the running-balance column stays consistent."""
    payments = sorted(company.payments, key=lambda p: (p.created_at, p.id))
    total_owed = company.total_owed
    paid_so_far = 0.0
    for p in payments:
        paid_so_far += p.amount
        p.running_balance = round(total_owed - paid_so_far, 2)

# Companies are the mirror of Customers: instead of money owed TO us, this is
# money WE owe a supplier. A "bill" entry against a company is either:
#   - a stock purchase recorded on the Company Purchase page (see routes/purchase.py), or
#   - a PREVIOUS PENDING AMOUNT typed in directly (no product involved).
# Every payment we make to a company also comes out of the Bag automatically.


def _parse_date(value, default=None):
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return default


@companies_bp.route("/companies")
def company_list():
    companies = Company.query.order_by(Company.name.asc()).all()
    return render_template("companies.html", companies=companies)


@companies_bp.route("/companies/add", methods=["POST"])
def add_company():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Company name is required.", "danger")
        return redirect(url_for("companies.company_list"))

    company = Company(name=name, phone=phone)
    db.session.add(company)
    db.session.commit()
    flash(f'Company "{company.name}" added.', "success")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>")
def company_profile(company_id):
    company = Company.query.get_or_404(company_id)
    return render_template("company_profile.html", company=company, today=date.today().isoformat())


@companies_bp.route("/companies/<int:company_id>/edit", methods=["POST"])
def edit_company(company_id):
    company = Company.query.get_or_404(company_id)
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Company name is required.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    company.name = name
    company.phone = phone
    db.session.commit()
    flash("Company profile updated.", "success")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>/delete", methods=["POST"])
def delete_company(company_id):
    company = Company.query.get_or_404(company_id)
    name = company.name
    # Purchases stay in stock history but stop being linked to this company.
    for p in list(company.purchases):
        p.company_id = None
    db.session.delete(company)
    db.session.commit()
    flash(f'Company "{name}" deleted.', "info")
    return redirect(url_for("companies.company_list"))


@companies_bp.route("/companies/<int:company_id>/previous/add", methods=["POST"])
def add_previous(company_id):
    """Add an amount straight to what we owe the company - no product, no
    stock change. Used for a previous pending balance from before the app."""
    company = Company.query.get_or_404(company_id)
    amount = to_amount(request.form.get("amount"))
    note = request.form.get("note", "").strip()[:300]

    if amount <= 0:
        flash("Please enter a valid amount.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    db.session.add(CompanyPreviousAmount(company_id=company.id, amount=round(amount, 2), note=note or None))
    db.session.commit()
    flash(f"Rs. {amount:,.2f} added to {company.name}'s previous pending amount.", "success")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>/previous/<int:previous_id>/edit", methods=["POST"])
def edit_previous(company_id, previous_id):
    """Correct a previous-pending amount entry. Password protected because it
    changes how much we owe the company."""
    company = Company.query.get_or_404(company_id)
    entry = CompanyPreviousAmount.query.filter_by(id=previous_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. That amount was not changed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    amount = to_amount(request.form.get("amount"))
    note = request.form.get("note", "").strip()[:300]
    if amount <= 0:
        flash("Please enter a valid amount.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    entry.amount = round(amount, 2)
    entry.note = note or None
    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Previous pending amount updated.", "success")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>/previous/<int:previous_id>/delete", methods=["POST"])
def delete_previous(company_id, previous_id):
    """Remove a previous-pending amount entry that was added by mistake.
    Password protected because it changes how much we owe the company."""
    company = Company.query.get_or_404(company_id)
    entry = CompanyPreviousAmount.query.filter_by(id=previous_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. Nothing was removed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    db.session.delete(entry)
    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Previous pending amount removed.", "info")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>/payments/add", methods=["POST"])
def add_payment(company_id):
    """Record a payment WE made to this company. By default the money comes out
    of the Bag; if 'Pay from' is the cash counter it is subtracted from Net Cash
    in Counter instead. Then goes to a printable receipt - the receipt page has its own Print
    button, and a Back link if you don't want to print."""
    company = Company.query.get_or_404(company_id)
    amount = to_amount(request.form.get("amount"))

    if amount <= 0:
        flash("Please enter a valid payment amount.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    source = to_source(request.form.get("source"))
    running_balance = round(company.balance - amount, 2)
    payment = CompanyPayment(company_id=company.id, amount=amount, running_balance=running_balance, source=source)
    db.session.add(payment)
    db.session.commit()
    where = "the cash counter" if source == "counter" else "the Bag"
    flash(f"Rs. {amount:,.2f} paid to {company.name}. It has been deducted from {where}.", "success")
    return redirect(url_for("companies.company_payment_receipt", company_id=company.id, payment_id=payment.id))


@companies_bp.route("/companies/<int:company_id>/payments/<int:payment_id>/receipt")
def company_payment_receipt(company_id, payment_id):
    """Printable thermal receipt for a general payment made to a company
    (the 'Pay Company' card - not tied to one individual purchase line)."""
    company = Company.query.get_or_404(company_id)
    payment = CompanyPayment.query.filter_by(id=payment_id, company_id=company.id).first_or_404()
    return render_template("company_payment_receipt.html", company=company, payment=payment)


@companies_bp.route("/companies/<int:company_id>/payments/<int:payment_id>/edit", methods=["POST"])
def edit_company_payment(company_id, payment_id):
    """Correct a payment amount we recorded as paid to a company. Password
    protected because it changes the Bag total and how much we still owe."""
    company = Company.query.get_or_404(company_id)
    payment = CompanyPayment.query.filter_by(id=payment_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. That payment was not changed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    amount = to_amount(request.form.get("amount"))
    if amount <= 0:
        flash("Please enter a valid payment amount.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    payment.amount = round(amount, 2)
    if "source" in request.form:
        payment.source = to_source(request.form.get("source"))
    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Payment updated.", "success")
    return redirect(url_for("companies.company_profile", company_id=company.id))


@companies_bp.route("/companies/<int:company_id>/payments/<int:payment_id>/delete", methods=["POST"])
def delete_company_payment(company_id, payment_id):
    """Remove a payment entry that was recorded by mistake. Password
    protected because it changes the Bag total and how much we still owe."""
    company = Company.query.get_or_404(company_id)
    payment = CompanyPayment.query.filter_by(id=payment_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. Nothing was removed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    db.session.delete(payment)
    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Payment removed.", "info")
    return redirect(url_for("companies.company_profile", company_id=company.id))


# ---------------------------------------------------------------------------
# Day Bills - combine everything purchased from one company on one day into a
# single bill, apply one flat discount to the whole thing, record what was
# paid right then, and print a receipt (total, discount, paid, remaining).
# ---------------------------------------------------------------------------

@companies_bp.route("/companies/<int:company_id>/bills/create", methods=["POST"])
def create_day_bill(company_id):
    company = Company.query.get_or_404(company_id)
    bill_date = _parse_date(request.form.get("bill_date"), date.today())

    days_purchases = [p for p in company.purchases if p.date == bill_date]
    gross = round(sum(p.total_cost for p in days_purchases), 2)

    if gross <= 0:
        flash(
            f"No purchases recorded from {company.name} on {bill_date.strftime('%d-%m-%Y')} - nothing to bill.",
            "danger",
        )
        return redirect(url_for("companies.company_profile", company_id=company.id))

    discount = 0.0  # whole-bill discount removed - discounts are now per individual purchase line
    paid_amount = round(to_amount(request.form.get("paid_amount")), 2)

    bill = CompanyBill(company_id=company.id, bill_date=bill_date, gross_amount=gross, discount=discount)
    db.session.add(bill)
    db.session.flush()  # so company.balance below already reflects this bill's discount

    if paid_amount > 0:
        running_balance = round(company.balance - paid_amount, 2)
        payment = CompanyPayment(
            company_id=company.id,
            amount=paid_amount,
            running_balance=running_balance,
            source=to_source(request.form.get("source")),
        )
        db.session.add(payment)
        db.session.flush()
        bill.payment_id = payment.id

    db.session.commit()
    flash(
        f"Bill created for {company.name} ({bill_date.strftime('%d-%m-%Y')}): "
        f"Rs. {gross:,.2f} - Rs. {discount:,.2f} discount = Rs. {bill.net_amount:,.2f} due.",
        "success",
    )
    return redirect(url_for("companies.view_day_bill", company_id=company.id, bill_id=bill.id))


@companies_bp.route("/companies/<int:company_id>/bills/<int:bill_id>")
def view_day_bill(company_id, bill_id):
    """Printable receipt for one day-bill: gross, discount, paid, remaining."""
    company = Company.query.get_or_404(company_id)
    bill = CompanyBill.query.filter_by(id=bill_id, company_id=company.id).first_or_404()
    purchases = [p for p in company.purchases if p.date == bill.bill_date]
    return render_template("company_bill_receipt.html", company=company, bill=bill, purchases=purchases)


@companies_bp.route("/companies/<int:company_id>/bills/<int:bill_id>/edit", methods=["POST"])
def edit_day_bill(company_id, bill_id):
    """Correct a day-bill's discount and/or the amount actually paid.
    Password protected because both change how much we owe/paid a company -
    this is the "enter it wrong, need to correct it" edit."""
    company = Company.query.get_or_404(company_id)
    bill = CompanyBill.query.filter_by(id=bill_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. That bill was not changed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    # Whole-bill discount removed - discounts are now given per individual
    # purchase line instead. Only the amount paid can be corrected here.
    paid_amount = round(to_amount(request.form.get("paid_amount")), 2)
    if bill.payment:
        if paid_amount > 0:
            bill.payment.amount = paid_amount
            if "source" in request.form:
                bill.payment.source = to_source(request.form.get("source"))
        else:
            db.session.delete(bill.payment)
            bill.payment_id = None
    elif paid_amount > 0:
        payment = CompanyPayment(
            company_id=company.id, amount=paid_amount, running_balance=0,
            source=to_source(request.form.get("source")),
        )
        db.session.add(payment)
        db.session.flush()
        bill.payment_id = payment.id

    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Bill updated.", "success")
    return redirect(url_for("companies.view_day_bill", company_id=company.id, bill_id=bill.id))


@companies_bp.route("/companies/<int:company_id>/bills/<int:bill_id>/delete", methods=["POST"])
def delete_day_bill(company_id, bill_id):
    """Remove a day-bill (and its linked payment, if any) recorded by mistake."""
    company = Company.query.get_or_404(company_id)
    bill = CompanyBill.query.filter_by(id=bill_id, company_id=company.id).first_or_404()

    if not check_money_password(request):
        flash("Wrong password. That bill was not removed.", "danger")
        return redirect(url_for("companies.company_profile", company_id=company.id))

    payment = bill.payment
    db.session.delete(bill)
    if payment:
        db.session.delete(payment)
    db.session.commit()
    _resync_company_payment_running_balances(company)
    db.session.commit()
    flash("Bill removed.", "info")
    return redirect(url_for("companies.company_profile", company_id=company.id))
