import os
from datetime import date, timedelta, datetime
from flask import Blueprint, render_template, redirect, url_for, flash, request
from sqlalchemy import func

from models import db, Product, Sale, SaleItem, Expense, ShopLog, CounterChange, CustomerPayment, CompanyPayment
from routes.field_workers import _pending_groups, _day_stats
from routes.email_service import (
    try_send_shop_open_email,
    try_send_shop_close_email,
    build_and_save_today_summary_pdf,
    list_saved_summaries,
    summary_pdf_path,
)
from flask import send_file, abort

dashboard_bp = Blueprint("dashboard", __name__)


def _day_bounds(d):
    start = datetime.combine(d, datetime.min.time())
    end = start + timedelta(days=1)
    return start, end


def _sales_total_for_day(d):
    start, end = _day_bounds(d)
    total = (
        db.session.query(func.coalesce(func.sum(Sale.grand_total), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
    )
    return total or 0.0


def _cogs_total_for_day(d):
    start, end = _day_bounds(d)
    total = (
        db.session.query(func.coalesce(func.sum(Sale.cost_of_goods), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
    )
    return total or 0.0


def _invoice_count_for_day(d):
    start, end = _day_bounds(d)
    return Sale.query.filter(Sale.created_at >= start, Sale.created_at < end).count()


def _expenses_total_for_day(d):
    total = (
        db.session.query(func.coalesce(func.sum(Expense.amount), 0.0))
        .filter(Expense.date == d)
        .scalar()
    )
    return total or 0.0


def _change_left_on(d):
    """Change that was left in the counter at the end of day `d` (0 if none saved)."""
    row = CounterChange.query.filter_by(date=d).first()
    return row.amount if row else 0.0


def _customer_payment_rows_for_day(d):
    """Every customer payment received on day `d`, newest first, so the cash
    popup can show WHO paid along with the amount."""
    start, end = _day_bounds(d)
    return (
        CustomerPayment.query.filter(CustomerPayment.created_at >= start, CustomerPayment.created_at < end)
        .order_by(CustomerPayment.created_at.desc())
        .all()
    )


def _counter_company_payment_rows_for_day(d):
    """Payments to companies made from the cash counter (not the Bag) on day `d`."""
    start, end = _day_bounds(d)
    return (
        CompanyPayment.query.filter(
            CompanyPayment.created_at >= start,
            CompanyPayment.created_at < end,
            CompanyPayment.source == "counter",
        )
        .order_by(CompanyPayment.created_at.desc())
        .all()
    )


def _cash_in_counter(today, todays_sales, todays_expenses):
    """Net cash in counter = today's sales + customer payments received today
    + change carried over from yesterday - all of today's expenses - payments
    made to companies from the counter today. (Payments made from the Bag are
    NOT subtracted here, and cost of goods is NOT subtracted: that is profit,
    not cash that physically left the counter.)"""
    carried = _change_left_on(today - timedelta(days=1))
    customer_rows = _customer_payment_rows_for_day(today)
    company_rows = _counter_company_payment_rows_for_day(today)
    payments = round(sum(p.amount for p in customer_rows), 2)
    company_paid = round(sum(p.amount for p in company_rows), 2)
    from routes.returns import refunds_for_day
    refund_rows = refunds_for_day(today)
    refunds = round(sum(r.amount for r in refund_rows), 2)
    return {
        "refunds": refunds,
        "refund_rows": refund_rows,
        "carried": carried,
        "sales": todays_sales,
        "payments": payments,
        "payment_rows": customer_rows,
        "expenses": todays_expenses,
        "company_paid": company_paid,
        "company_rows": company_rows,
        "net": round(carried + todays_sales + payments - todays_expenses - company_paid - refunds, 2),
    }


def _todays_sale_items():
    """Every SaleItem sold today, each annotated with the profit it contributed."""
    today = date.today()
    start, end = _day_bounds(today)
    items = (
        db.session.query(SaleItem)
        .join(Sale, SaleItem.sale_id == Sale.id)
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .order_by(Sale.created_at.desc())
        .all()
    )
    breakdown = []
    for item in items:
        profit = round((item.unit_price - item.unit_cost) * item.qty, 2)
        breakdown.append(
            {
                "product_name": item.product_name,
                "qty": item.qty,
                "unit_price": item.unit_price,
                "item_total": item.item_total,
                "profit": profit,
                "invoice_number": item.sale.invoice_number if item.sale else "",
            }
        )
    return breakdown


@dashboard_bp.route("/")
@dashboard_bp.route("/dashboard")
def index():
    today = date.today()

    total_products = Product.query.count()
    todays_sales = _sales_total_for_day(today)
    todays_invoices = _invoice_count_for_day(today)
    low_stock_products = Product.query.filter(Product.stock_qty <= 3).order_by(Product.stock_qty.asc()).all()
    low_stock_count = len(low_stock_products)
    todays_expenses = _expenses_total_for_day(today)
    todays_cogs = _cogs_total_for_day(today)
    from routes.returns import refunds_for_day
    net_profit_today = todays_sales - todays_expenses - todays_cogs - sum(r.amount - r.restocked_cost for r in refunds_for_day(today))

    start, end = _day_bounds(today)
    todays_invoice_list = (
        Sale.query.filter(Sale.created_at >= start, Sale.created_at < end)
        .order_by(Sale.created_at.desc())
        .all()
    )
    todays_expense_list = Expense.query.filter(Expense.date == today).order_by(Expense.id.desc()).all()
    todays_profit_breakdown = _todays_sale_items()

    # Last 7 days sales for Chart.js
    labels, values = [], []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        labels.append(d.strftime("%d %b"))
        values.append(round(_sales_total_for_day(d), 2))

    cash = _cash_in_counter(today, todays_sales, todays_expenses)
    todays_change = _change_left_on(today)

    restock_pending = _day_stats(_pending_groups())["pending"]  # still out, from any day

    return render_template(
        "dashboard.html",
        restock_pending=restock_pending,
        cash=cash,
        todays_change=todays_change,
        total_products=total_products,
        todays_sales=todays_sales,
        todays_invoices=todays_invoices,
        low_stock_count=low_stock_count,
        low_stock_products=low_stock_products,
        todays_expenses=todays_expenses,
        net_profit_today=net_profit_today,
        todays_invoice_list=todays_invoice_list,
        todays_expense_list=todays_expense_list,
        todays_profit_breakdown=todays_profit_breakdown,
        chart_labels=labels,
        chart_values=values,
    )


@dashboard_bp.route("/shop/open", methods=["POST"])
def open_shop():
    db.session.add(ShopLog(action="open"))
    db.session.commit()
    sent, error = try_send_shop_open_email()
    if sent:
        flash("Shop marked as opened. Notification email sent.", "success")
    elif error is None:
        flash("Shop marked as opened. No internet connection, so the email was skipped.", "warning")
    else:
        flash(f"Shop marked as opened, but email failed to send: {error}", "warning")
    return redirect(url_for("dashboard.index"))


@dashboard_bp.route("/shop/close", methods=["POST"])
def close_shop():
    db.session.add(ShopLog(action="close"))
    db.session.commit()
    # Always build and save today's summary PDF to disk first, so it's
    # available to download from the app even if there's no internet to
    # email it (see "Day Summaries" on the dashboard).
    build_and_save_today_summary_pdf()
    sent, error = try_send_shop_close_email()
    if sent:
        flash("Shop marked as closed. Summary email sent and PDF saved.", "success")
    elif error is None:
        flash("Shop marked as closed. No internet, so the email was skipped - but the summary PDF was saved "
              "and can be downloaded from the dashboard.", "warning")
    else:
        flash(f"Shop marked as closed, but email failed to send: {error}. The summary PDF was still saved.",
              "warning")
    return redirect(url_for("dashboard.index"))


@dashboard_bp.route("/summaries")
def summaries_list():
    """List every saved day-end summary PDF, newest first, each downloadable."""
    summaries = list_saved_summaries()
    return render_template("summaries.html", summaries=summaries)


@dashboard_bp.route("/summaries/<string:day_str>/download")
def download_summary(day_str):
    try:
        d = datetime.strptime(day_str, "%d-%m-%Y").date()
    except ValueError:
        abort(404)
    path = summary_pdf_path(d)
    if not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=os.path.basename(path))


@dashboard_bp.route("/summaries/<string:day_str>/view")
def view_summary(day_str):
    """Serve the PDF inline so the browser can display it without downloading."""
    try:
        d = datetime.strptime(day_str, "%d-%m-%Y").date()
    except ValueError:
        abort(404)
    path = summary_pdf_path(d)
    if not os.path.exists(path):
        abort(404)
    return send_file(
        path,
        as_attachment=False,
        download_name=os.path.basename(path),
        mimetype="application/pdf",
    )


@dashboard_bp.route("/summaries/today/refresh", methods=["POST"])
def refresh_today_summary():
    """Rebuild today's summary PDF on demand (without closing the shop or
    emailing), so it always reflects the latest payments/sales so far."""
    build_and_save_today_summary_pdf()
    flash("Today's summary PDF has been refreshed.", "success")
    return redirect(url_for("dashboard.summaries_list"))


@dashboard_bp.route("/counter/change", methods=["POST"])
def save_counter_change():
    """Save the change left in the counter tonight; it is added to tomorrow's cash."""
    try:
        amount = round(max(float(request.form.get("amount") or 0), 0.0), 2)
    except ValueError:
        amount = 0.0
    today = date.today()
    row = CounterChange.query.filter_by(date=today).first()
    if row:
        row.amount = amount
    else:
        db.session.add(CounterChange(date=today, amount=amount))
    db.session.commit()
    flash(f"Rs. {amount:,.2f} change saved. It will be added to tomorrow's sales.", "success")
    return redirect(url_for("dashboard.index"))
