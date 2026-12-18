from datetime import datetime, date
from collections import OrderedDict
from flask import Blueprint, render_template, request, redirect, url_for, flash

from models import db, Expense, ExpenseCategory

expenses_bp = Blueprint("expenses", __name__)


def _parse_date(value, default=None):
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return default


@expenses_bp.route("/expenses", methods=["GET", "POST"])
def expenses_page():
    if request.method == "POST":
        form_type = request.form.get("form_type")

        if form_type == "add_category":
            name = request.form.get("category_name", "").strip()
            if name:
                if ExpenseCategory.query.filter_by(name=name).first():
                    flash("That category already exists.", "warning")
                else:
                    db.session.add(ExpenseCategory(name=name))
                    db.session.commit()
                    flash(f'Category "{name}" added.', "success")
            return redirect(url_for("expenses.expenses_page"))

        # Otherwise: add a new expense
        category_id = request.form.get("category_id")
        description = request.form.get("description", "").strip()
        amount = float(request.form.get("amount") or 0)
        expense_date = _parse_date(request.form.get("date"), date.today())

        category = ExpenseCategory.query.get(category_id)
        if not category or amount <= 0:
            flash("Please choose a category and enter a valid amount.", "danger")
        else:
            db.session.add(
                Expense(category_id=category.id, description=description, amount=amount, date=expense_date)
            )
            db.session.commit()
            flash("Expense recorded.", "success")
        return redirect(url_for("expenses.expenses_page"))

    # --- Filtering ---
    filter_mode = request.args.get("filter_mode", "month")  # 'day' or 'month'
    day = request.args.get("day", "")
    month = request.args.get("month", "")  # format YYYY-MM

    query = Expense.query
    if filter_mode == "day" and day:
        d = _parse_date(day)
        if d:
            query = query.filter(Expense.date == d)
    elif filter_mode == "month":
        month = month or date.today().strftime("%Y-%m")
        try:
            year, mon = [int(x) for x in month.split("-")]
            query = query.filter(db.extract("year", Expense.date) == year, db.extract("month", Expense.date) == mon)
        except (ValueError, AttributeError):
            pass

    expenses = query.order_by(Expense.date.desc(), Expense.id.desc()).all()
    daily_total = sum(e.amount for e in expenses) if filter_mode == "day" else None

    # Monthly summary grouped by category (always for the selected month)
    summary_month = month or date.today().strftime("%Y-%m")
    try:
        year, mon = [int(x) for x in summary_month.split("-")]
        month_expenses = Expense.query.filter(
            db.extract("year", Expense.date) == year, db.extract("month", Expense.date) == mon
        ).all()
    except ValueError:
        month_expenses = []

    summary = OrderedDict()
    for e in month_expenses:
        cat_name = e.category_ref.name if e.category_ref else "Uncategorized"
        summary[cat_name] = summary.get(cat_name, 0) + e.amount
    monthly_total = sum(summary.values())

    categories = ExpenseCategory.query.order_by(ExpenseCategory.name.asc()).all()

    return render_template(
        "expenses.html",
        expenses=expenses,
        categories=categories,
        filter_mode=filter_mode,
        day=day,
        month=month or date.today().strftime("%Y-%m"),
        daily_total=daily_total,
        summary=summary,
        monthly_total=monthly_total,
        today=date.today().isoformat(),
    )


@expenses_bp.route("/expenses/<int:expense_id>/edit", methods=["POST"])
def edit_expense(expense_id):
    expense = Expense.query.get_or_404(expense_id)
    category_id = request.form.get("category_id")
    description = request.form.get("description", "").strip()
    amount = float(request.form.get("amount") or 0)
    expense_date = _parse_date(request.form.get("date"), expense.date)

    category = ExpenseCategory.query.get(category_id)
    if category and amount > 0:
        expense.category_id = category.id
        expense.description = description
        expense.amount = amount
        expense.date = expense_date
        db.session.commit()
        flash("Expense updated.", "success")
    else:
        flash("Please choose a category and enter a valid amount.", "danger")

    return redirect(url_for("expenses.expenses_page"))


@expenses_bp.route("/expenses/<int:expense_id>/delete", methods=["POST"])
def delete_expense(expense_id):
    expense = Expense.query.get_or_404(expense_id)
    db.session.delete(expense)
    db.session.commit()
    flash("Expense deleted.", "info")
    return redirect(url_for("expenses.expenses_page"))
