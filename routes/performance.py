from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, request, flash, redirect, url_for, session
from sqlalchemy import func

from models import db, Sale, Expense

performance_bp = Blueprint("performance", __name__)


def _get_performance_password():
    from routes.passwords import get_password
    return get_password("performance")


def _day_bounds(d):
    start = datetime.combine(d, datetime.min.time())
    end = start + timedelta(days=1)
    return start, end


def _todays_sales_and_profit():
    today = date.today()
    start, end = _day_bounds(today)
    sales = (
        db.session.query(func.coalesce(func.sum(Sale.grand_total), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
        or 0.0
    )
    cogs = (
        db.session.query(func.coalesce(func.sum(Sale.cost_of_goods), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
        or 0.0
    )
    expenses = (
        db.session.query(func.coalesce(func.sum(Expense.amount), 0.0))
        .filter(Expense.date == today)
        .scalar()
        or 0.0
    )
    from routes.returns import refunds_for_day
    net_profit = round(sales - cogs - expenses - sum(r.amount - r.restocked_cost for r in refunds_for_day(today)), 2)
    return round(sales, 2), net_profit


def _daily_figures():
    """Return {"YYYY-MM-DD": [sales, cost_of_goods, expenses, invoices]} for every
    day that has at least one sale or expense, from the very first record until now.

    Profit is worked out in the browser as  sales - cost_of_goods - expenses,
    which is exactly how the dashboard's "Net Profit Today" is calculated.
    """
    days = {}

    sale_day = func.date(Sale.created_at)
    sale_rows = (
        db.session.query(
            sale_day,
            func.coalesce(func.sum(Sale.grand_total), 0.0),
            func.coalesce(func.sum(Sale.cost_of_goods), 0.0),
            func.count(Sale.id),
        )
        .filter(Sale.created_at.isnot(None))
        .group_by(sale_day)
        .all()
    )
    for day, sales, cogs, invoices in sale_rows:
        if not day:
            continue
        days[str(day)] = [round(sales or 0.0, 2), round(cogs or 0.0, 2), 0.0, int(invoices or 0)]

    expense_rows = (
        db.session.query(Expense.date, func.coalesce(func.sum(Expense.amount), 0.0))
        .filter(Expense.date.isnot(None))
        .group_by(Expense.date)
        .all()
    )
    for day, amount in expense_rows:
        key = str(day)
        row = days.setdefault(key, [0.0, 0.0, 0.0, 0])
        row[2] = round(amount or 0.0, 2)

    from models import SaleReturn
    for record in SaleReturn.query.all():
        row = days.setdefault(str(record.created_at.date()), [0.0, 0.0, 0.0, 0])
        row[0] = round(row[0] - record.amount, 2)
        row[1] = round(row[1] - record.restocked_cost, 2)
    return days


@performance_bp.route("/performance", methods=["GET", "POST"])
def performance_page():
    """Performance is password protected and locks itself again every time
    it is left - there is no persistent 'stay unlocked' state, so returning
    to this tab (even via back/refresh) always asks for the password again.

    The tab is only visible in Admin mode, and is enforced here as well."""
    if session.get("app_mode") != "admin":
        flash("Performance is available in Admin mode only.", "warning")
        return redirect(url_for("dashboard.index"))

    if request.method == "POST":
        entered = request.form.get("password", "")
        if entered == _get_performance_password():
            todays_sales, todays_net_profit = _todays_sales_and_profit()
            return render_template(
                "performance.html",
                perf_data={"days": _daily_figures(), "today": date.today().isoformat()},
                todays_sales=todays_sales,
                todays_net_profit=todays_net_profit,
            )
        flash("Incorrect password.", "danger")
        return render_template("performance_lock.html")

    return render_template("performance_lock.html")
