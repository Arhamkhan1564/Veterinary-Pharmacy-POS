"""Small helpers shared by the customer-credit and field-worker routes."""
from local_settings import required

# Password required to edit/delete anything that changes how much money is
# owed to (or already paid to) a company. Keeps a wrong click or curious
# staff member from quietly changing supplier money figures.
MONEY_EDIT_PASSWORD = required("MONEY_EDIT_PASSWORD")


def check_money_password(request):
    """True if the submitted form has the correct money-edit password."""
    return request.form.get("password", "") == MONEY_EDIT_PASSWORD


def to_amount(raw):
    """Parse a form value into a non-negative float (invalid/blank -> 0)."""
    try:
        return max(float(raw or 0), 0.0)
    except (TypeError, ValueError):
        return 0.0


def to_source(raw):
    """Where a company payment is paid from: 'counter' (cash counter) or the
    default 'bag'. Anything unrecognised falls back to the Bag."""
    return "counter" if (raw or "").strip().lower() == "counter" else "bag"


def line_total_with_discount(unit_price, qty, discount_raw):
    """Return (gross, discount, net) for one medicine line.

    The discount is a FLAT amount in Rs. taken off the whole line and can never
    exceed the line's gross value, so a line can't go negative. Prices always
    come from the database - only the discount is taken from the form.
    """
    gross = round(unit_price * qty, 2)
    discount = round(min(to_amount(discount_raw), gross), 2)
    return gross, discount, round(gross - discount, 2)
