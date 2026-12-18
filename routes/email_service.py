import io
import os
import socket
from datetime import date, timedelta, datetime
from xml.sax.saxutils import escape as xml_escape

from flask import current_app
from flask_mail import Message
from sqlalchemy import func

from models import (
    db, Sale, SaleItem, Expense, ExpenseCategory, Product, CompanyPayment, BagTransaction,
    CustomerPayment, Company, Customer,
)


def has_internet(timeout=1.0):
    """Quick check for an internet connection (max ~2 seconds total).

    Tries a couple of well-known, always-on hosts in turn so a single
    outage (e.g. one DNS server down) doesn't wrongly report "offline".
    Returns True/False fast instead of letting a later SMTP call hang
    for a long time on a dead connection.
    """
    hosts_to_try = [("8.8.8.8", 53), ("1.1.1.1", 53)]
    for host, port in hosts_to_try:
        try:
            s = socket.create_connection((host, port), timeout=timeout)
            s.close()
            return True
        except OSError:
            continue
    return False


def send_mail_safely(build_message_fn):
    """Check for internet, then send with a short timeout so the UI never
    hangs. Returns (sent: bool, error: str | None).
      sent=True            -> email sent
      sent=False, error=None   -> skipped, no internet
      sent=False, error="..."  -> tried, but SMTP itself failed
    """
    if not current_app.config.get("OWNER_EMAIL") or not current_app.config.get("MAIL_DEFAULT_SENDER"):
        return False, "Set OWNER_EMAIL and the mail sender to enable email."
    if not has_internet():
        return False, None

    from app import mail  # local import avoids circular import at module load

    old_timeout = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(8.0)  # cap SMTP connect/send time
        msg = build_message_fn()
        mail.send(msg)
        return True, None
    except Exception as exc:  # noqa: BLE001 - report any SMTP failure back
        return False, str(exc)
    finally:
        socket.setdefaulttimeout(old_timeout)


def _summaries_dir():
    folder = os.path.join(current_app.instance_path, "day_summaries")
    os.makedirs(folder, exist_ok=True)
    return folder


def summary_pdf_filename(d):
    return f"Summary_{d.strftime('%d-%m-%Y')}.pdf"


def summary_pdf_path(d):
    return os.path.join(_summaries_dir(), summary_pdf_filename(d))


def save_daily_summary_pdf(d, pdf_bytes):
    """Save the day's summary PDF to disk so it's always available, even if
    there was no internet to email it. Overwrites if re-generated same day."""
    path = summary_pdf_path(d)
    with open(path, "wb") as f:
        f.write(pdf_bytes)
    return path


def list_saved_summaries():
    """(date, filename) for every saved summary PDF, newest first."""
    folder = _summaries_dir()
    out = []
    for fname in os.listdir(folder):
        if not fname.startswith("Summary_") or not fname.endswith(".pdf"):
            continue
        try:
            d = datetime.strptime(fname[len("Summary_"):-4], "%d-%m-%Y").date()
        except ValueError:
            continue
        out.append((d, fname))
    out.sort(key=lambda x: x[0], reverse=True)
    return out


def build_and_save_today_summary_pdf():
    """Build today's summary PDF from current data and save it to disk,
    without sending any email. Used so the PDF is always generated/refreshed
    when the shop is closed, regardless of internet. Returns the file path."""
    today = date.today()
    todays_sales = _sales_total(today)
    todays_cogs = _cogs_total(today)
    from routes.returns import refunds_for_day
    net_profit = todays_sales - _expenses_total(today) - todays_cogs - sum(r.amount - r.restocked_cost for r in refunds_for_day(today))
    sold_rows = _products_sold_summary(today)
    bag_stats = _bag_summary_for_email()
    bag_snapshot_png = _build_bag_snapshot_png(today, bag_stats)
    performance_snapshot_png = _build_performance_snapshot_png(today, todays_sales, net_profit)
    expense_snapshots = _expense_snapshots(today)
    pdf_bytes = _build_products_sold_pdf(
        today,
        sold_rows,
        extra_snapshots=[("Bag", bag_snapshot_png), ("Performance", performance_snapshot_png)] + expense_snapshots,
        company_payment_rows=_company_payments_today(today),
        customer_payment_rows=_customer_payments_today(today),
        all_sales_rows=_all_sales_today(today),
    )
    return save_daily_summary_pdf(today, pdf_bytes)


def _expense_snapshots(d):
    """[(title, png)] for the Expenses tab snapshot(s) of day `d`."""
    return [("Expenses", png) for png in _build_expenses_snapshot_pngs(d, _expenses_today(d))]


def _day_bounds(d):
    start = datetime.combine(d, datetime.min.time())
    end = start + timedelta(days=1)
    return start, end


def _sales_total(d):
    start, end = _day_bounds(d)
    return (
        db.session.query(func.coalesce(func.sum(Sale.grand_total), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
        or 0.0
    )


def _cogs_total(d):
    start, end = _day_bounds(d)
    return (
        db.session.query(func.coalesce(func.sum(Sale.cost_of_goods), 0.0))
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .scalar()
        or 0.0
    )


def _invoice_count(d):
    start, end = _day_bounds(d)
    return Sale.query.filter(Sale.created_at >= start, Sale.created_at < end).count()


def _expenses_total(d):
    return db.session.query(func.coalesce(func.sum(Expense.amount), 0.0)).filter(Expense.date == d).scalar() or 0.0


def _expenses_today(d):
    """Every expense recorded on day `d`, oldest first.
    Returns (category_name, description, amount)."""
    rows = (
        db.session.query(ExpenseCategory.name, Expense.description, Expense.amount)
        .join(ExpenseCategory, ExpenseCategory.id == Expense.category_id)
        .filter(Expense.date == d)
        .order_by(Expense.id.asc())
        .all()
    )
    return [(cat or "Uncategorized", desc or "", float(amt or 0.0)) for cat, desc, amt in rows]


def _products_sold_today(d):
    start, end = _day_bounds(d)
    rows = (
        db.session.query(SaleItem.product_name, func.sum(SaleItem.qty))
        .join(Sale, Sale.id == SaleItem.sale_id)
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .group_by(SaleItem.product_name)
        .order_by(func.sum(SaleItem.qty).desc())
        .all()
    )
    return rows


def _products_sold_summary(d):
    """Every product sold on day `d`, ONE row per product.

    If the same product was sold on several invoices (e.g. 2 + 4 pieces) it
    is combined into a single row with the total quantity (6).
    Returns a list of (product_name, total_qty, total_amount).
    """
    start, end = _day_bounds(d)
    rows = (
        db.session.query(
            SaleItem.product_name,
            func.sum(SaleItem.qty),
            func.sum(SaleItem.item_total),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .group_by(SaleItem.product_name)
        .order_by(func.sum(SaleItem.qty).desc(), SaleItem.product_name.asc())
        .all()
    )
    return [(name, int(qty or 0), float(amount or 0.0)) for name, qty, amount in rows]


def _company_payments_today(d):
    """Every payment WE made to a company today, from either the counter or
    the Bag, newest first. Returns (company_name, amount, source, time)."""
    start, end = _day_bounds(d)
    rows = (
        db.session.query(Company.name, CompanyPayment.amount, CompanyPayment.source, CompanyPayment.created_at)
        .join(Company, Company.id == CompanyPayment.company_id)
        .filter(CompanyPayment.created_at >= start, CompanyPayment.created_at < end)
        .order_by(CompanyPayment.created_at.asc())
        .all()
    )
    return [(name, float(amount or 0), (source or "bag"), created_at) for name, amount, source, created_at in rows]


def _customer_payments_today(d):
    """Every credit payment received from a customer today (partial or full),
    newest first. Returns (customer_name, amount, running_balance, time)."""
    start, end = _day_bounds(d)
    rows = (
        db.session.query(
            Customer.name, CustomerPayment.amount, CustomerPayment.running_balance, CustomerPayment.created_at
        )
        .join(Customer, Customer.id == CustomerPayment.customer_id)
        .filter(CustomerPayment.created_at >= start, CustomerPayment.created_at < end)
        .order_by(CustomerPayment.created_at.asc())
        .all()
    )
    return [
        (name, float(amount or 0), float(running_balance or 0), created_at)
        for name, amount, running_balance, created_at in rows
    ]


def _all_sales_today(d):
    """Every individual sale (invoice) made today, in time order.
    Returns (invoice_number, customer_name, grand_total, created_at)."""
    start, end = _day_bounds(d)
    rows = (
        db.session.query(Sale.invoice_number, Sale.customer_name, Sale.grand_total, Sale.created_at)
        .filter(Sale.created_at >= start, Sale.created_at < end)
        .order_by(Sale.created_at.asc())
        .all()
    )
    return [
        (inv or "", cust or "Cash Customer", float(amt or 0), created_at)
        for inv, cust, amt, created_at in rows
    ]


def _thirty_day_average_sales(today):
    total = 0.0
    days = 30
    for i in range(1, days + 1):
        total += _sales_total(today - timedelta(days=i))
    return total / days if days else 0.0


def _performance_rating(today_sales, avg_sales):
    if avg_sales <= 0:
        return "Not enough history yet"

    diff_pct = ((today_sales - avg_sales) / avg_sales) * 100

    if diff_pct >= 20:
        return "Excellent Day \U0001F31F"
    elif diff_pct >= -20:
        return "Good Day \U0001F44D"
    elif diff_pct >= -40:
        return "Below Average Day \u26A0\uFE0F"
    else:
        return "Poor Day \U0001F534"


def _build_shop_open_message():
    now = datetime.now()
    body = (
        f"Shop Opened Notification\n\n"
        f"Date: {now.strftime('%d-%m-%Y')}\n"
        f"Time: {now.strftime('%I:%M %p')}\n\n"
        f"{current_app.config['SHOP_NAME']} has been marked as OPEN."
    )
    return Message(
        subject=f"[{current_app.config['SHOP_NAME']}] Shop Opened",
        recipients=[current_app.config["OWNER_EMAIL"]],
        body=body,
    )


def try_send_shop_open_email():
    """Send the shop-open email only if internet is available.
    Returns (sent: bool, error: str | None) - see send_mail_safely()."""
    return send_mail_safely(_build_shop_open_message)


class _MailHeaders(list):
    """Extra MIME headers for an attachment, as (name, value) pairs.

    Flask-Mail 0.9.x iterates the headers as pairs, while 0.10+ calls
    `.items()`. A list of pairs that also has `.items()` works with both,
    so the inline dashboard image keeps working whichever version is installed.
    """

    def items(self):
        return list(self)


# ---------------------------------------------------------------------------
# Daily-summary attachments: dashboard snapshot (PNG) and products-sold (PDF)
# ---------------------------------------------------------------------------

def _pil_font(size):
    from PIL import ImageFont

    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1 (scalable)
    except TypeError:  # very old Pillow: fixed-size bitmap font
        return ImageFont.load_default()


def _build_dashboard_snapshot_png(today, stats, chart_labels, chart_values):
    """Draw a picture that mirrors the dashboard (summary cards + last-7-days
    sales chart). Drawn with Pillow so no browser/screenshot tool is needed
    - it works the same inside the packaged Windows .exe."""
    from PIL import Image, ImageDraw

    W, H = 1000, 640
    img = Image.new("RGB", (W, H), "#f4f6f9")
    d = ImageDraw.Draw(img)

    f_title, f_label = _pil_font(28), _pil_font(17)
    f_value, f_small = _pil_font(28), _pil_font(15)

    d.text((30, 22), f"Dashboard - {current_app.config['SHOP_NAME']}", fill="#212529", font=f_title)
    d.text((30, 60), today.strftime("%A, %d-%m-%Y"), fill="#6c757d", font=f_label)

    net = stats["net_profit"]
    cards = [
        ("Total Products", f"{stats['total_products']}", "#212529", "#dee2e6"),
        ("Today's Sales", f"Rs. {stats['sales']:,.2f}", "#212529", "#dee2e6"),
        ("Today's Invoices", f"{stats['invoices']}", "#212529", "#dee2e6"),
        ("Low Stock Alerts", f"{stats['low_stock']}",
         "#dc3545" if stats["low_stock"] else "#212529", "#dc3545" if stats["low_stock"] else "#dee2e6"),
        ("Today's Expenses", f"Rs. {stats['expenses']:,.2f}", "#212529", "#dee2e6"),
        ("Net Profit Today", f"Rs. {net:,.2f}",
         "#198754" if net >= 0 else "#dc3545", "#198754" if net >= 0 else "#dc3545"),
    ]
    card_w, card_h, gap, x0, y0 = 300, 100, 20, 30, 100
    for i, (label, value, vcolor, border) in enumerate(cards):
        col, row = i % 3, i // 3
        x = x0 + col * (card_w + gap)
        y = y0 + row * (card_h + gap)
        d.rounded_rectangle([x, y, x + card_w, y + card_h], radius=12, fill="white", outline=border, width=2)
        d.text((x + 18, y + 16), label, fill="#6c757d", font=f_label)
        d.text((x + 18, y + 50), value, fill=vcolor, font=f_value)

    # --- last 7 days sales bar chart ---
    cy = y0 + 2 * (card_h + gap) + 10
    d.text((30, cy), "Sales - Last 7 Days", fill="#212529", font=f_label)
    left, right = 30, W - 30
    top, bottom = cy + 40, H - 50
    d.line([left, bottom, right, bottom], fill="#adb5bd", width=2)

    max_v = max(chart_values) if chart_values and max(chart_values) > 0 else 1
    n = len(chart_values)
    slot = (right - left) / n
    bar_w = slot * 0.55
    for i, (lab, val) in enumerate(zip(chart_labels, chart_values)):
        cx = left + slot * i + slot / 2
        bh = (bottom - top - 24) * (val / max_v)
        is_today = i == n - 1
        d.rectangle([cx - bar_w / 2, bottom - bh, cx + bar_w / 2, bottom],
                    fill="#0d6efd" if is_today else "#9ec5fe")
        val_txt = f"{val:,.0f}"
        tw = d.textlength(val_txt, font=f_small)
        d.text((cx - tw / 2, bottom - bh - 22), val_txt, fill="#212529", font=f_small)
        lw = d.textlength(lab, font=f_small)
        d.text((cx - lw / 2, bottom + 10), lab, fill="#6c757d", font=f_small)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _bag_summary_for_email():
    """Same figures as the Bag tab: all-time balance, current balance, paid to companies."""
    paid_to_companies = db.session.query(
        func.coalesce(func.sum(CompanyPayment.amount), 0.0)
    ).filter(func.coalesce(CompanyPayment.source, "bag") != "counter").scalar() or 0.0
    manual_in = db.session.query(
        func.coalesce(func.sum(BagTransaction.amount), 0.0)
    ).filter(BagTransaction.kind == "in").scalar() or 0.0
    manual_out = db.session.query(
        func.coalesce(func.sum(BagTransaction.amount), 0.0)
    ).filter(BagTransaction.kind == "out").scalar() or 0.0
    return {
        "all_time_balance": round(manual_in, 2),
        "balance": round(manual_in - manual_out - paid_to_companies, 2),
        "paid_to_companies": round(paid_to_companies, 2),
    }


def _build_tab_snapshot_png(title, subtitle, cards):
    """Draw a simple 'screenshot-style' snapshot of a tab: a title bar and a
    row of summary cards. Used for the Bag tab and Performance tab snapshots
    that get embedded in the daily-summary PDF. Drawn with Pillow (no
    browser/screenshot tool needed) so it works inside the packaged .exe too."""
    from PIL import Image, ImageDraw

    n = len(cards)
    W, H = 1000, 250
    img = Image.new("RGB", (W, H), "#f4f6f9")
    d = ImageDraw.Draw(img)

    f_title, f_label, f_value = _pil_font(26), _pil_font(16), _pil_font(26)

    d.text((30, 22), title, fill="#212529", font=f_title)
    d.text((30, 58), subtitle, fill="#6c757d", font=f_label)

    card_w = (W - 60 - (n - 1) * 20) / n
    card_h, gap, x0, y0 = 120, 20, 30, 110
    for i, (label, value, vcolor) in enumerate(cards):
        x = x0 + i * (card_w + gap)
        d.rounded_rectangle([x, y0, x + card_w, y0 + card_h], radius=12, fill="white", outline="#dee2e6", width=2)
        d.text((x + 18, y0 + 18), label, fill="#6c757d", font=f_label)
        d.text((x + 18, y0 + 55), value, fill=vcolor, font=f_value)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_bag_snapshot_png(today, bag_stats):
    balance_color = "#198754" if bag_stats["balance"] >= 0 else "#dc3545"
    return _build_tab_snapshot_png(
        "Bag",
        today.strftime("%A, %d-%m-%Y"),
        [
            ("Current Balance of Bag", f"Rs. {bag_stats['balance']:,.2f}", balance_color),
            ("Amount Paid to Companies", f"Rs. {bag_stats['paid_to_companies']:,.2f}", "#dc3545"),
        ],
    )


def _build_performance_snapshot_png(today, todays_sales, todays_net_profit):
    profit_color = "#198754" if todays_net_profit >= 0 else "#dc3545"
    return _build_tab_snapshot_png(
        "Performance",
        today.strftime("%A, %d-%m-%Y"),
        [
            ("Today's Sales", f"Rs. {todays_sales:,.2f}", "#212529"),
            ("Today's Net Profit", f"Rs. {todays_net_profit:,.2f}", profit_color),
        ],
    )


def _fit_text(draw, text, font, max_width):
    """Shorten `text` with '...' so it fits in `max_width` pixels."""
    text = text or ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "...", font=font) > max_width:
        text = text[:-1]
    return text.rstrip() + "..."


def _build_expenses_snapshot_pngs(today, expense_rows, rows_per_image=14):
    """'Screenshot-style' snapshot(s) of the Expenses tab for the given date:
    every expense of that day plus the total (sum). Long lists are split over
    several images so each one fits on a PDF page without leaving gaps.
    Returns a list of PNG bytes (the total row is on the last image)."""
    from PIL import Image, ImageDraw

    total = sum(a for _, _, a in expense_rows)
    chunks = [expense_rows[i:i + rows_per_image] for i in range(0, len(expense_rows), rows_per_image)] or [[]]

    W = 1000
    f_title, f_label, f_row, f_bold = _pil_font(26), _pil_font(16), _pil_font(17), _pil_font(19)
    row_h, head_h, x0, y0 = 40, 40, 30, 100
    col_no, col_cat, col_desc, col_amt_right = x0 + 16, x0 + 66, x0 + 300, W - x0 - 16

    pngs = []
    for ci, chunk in enumerate(chunks):
        is_last = ci == len(chunks) - 1
        body_rows = max(len(chunk), 1)  # at least one row for the "no expenses" message
        card_h = head_h + body_rows * row_h + (row_h + 6 if is_last else 0)
        H = y0 + card_h + 30
        img = Image.new("RGB", (W, H), "#f4f6f9")
        d = ImageDraw.Draw(img)

        part = f"  (part {ci + 1} of {len(chunks)})" if len(chunks) > 1 else ""
        d.text((30, 22), f"Expenses{part}", fill="#212529", font=f_title)
        d.text((30, 58), today.strftime("%A, %d-%m-%Y"), fill="#6c757d", font=f_label)

        d.rounded_rectangle([x0, y0, W - x0, y0 + card_h], radius=12, fill="white", outline="#dee2e6", width=2)
        # header row
        d.rounded_rectangle([x0, y0, W - x0, y0 + head_h], radius=12, fill="#fd7e14")
        d.rectangle([x0, y0 + head_h - 12, W - x0, y0 + head_h], fill="#fd7e14")
        hy = y0 + 11
        d.text((col_no, hy), "#", fill="white", font=f_label)
        d.text((col_cat, hy), "Category", fill="white", font=f_label)
        d.text((col_desc, hy), "Description", fill="white", font=f_label)
        hw = d.textlength("Amount (Rs.)", font=f_label)
        d.text((col_amt_right - hw, hy), "Amount (Rs.)", fill="white", font=f_label)

        y = y0 + head_h
        if not chunk:
            d.text((col_no, y + 10), "No expenses were recorded today.", fill="#6c757d", font=f_row)
            y += row_h
        for i, (cat, desc, amt) in enumerate(chunk):
            if i % 2 == 1:
                d.rectangle([x0 + 2, y, W - x0 - 2, y + row_h], fill="#f8f9fa")
            n = ci * rows_per_image + i + 1
            ty = y + 10
            d.text((col_no, ty), str(n), fill="#212529", font=f_row)
            d.text((col_cat, ty), _fit_text(d, cat, f_row, col_desc - col_cat - 14), fill="#212529", font=f_row)
            d.text((col_desc, ty), _fit_text(d, desc, f_row, col_amt_right - 150 - col_desc), fill="#495057", font=f_row)
            amt_txt = f"{amt:,.2f}"
            aw = d.textlength(amt_txt, font=f_row)
            d.text((col_amt_right - aw, ty), amt_txt, fill="#212529", font=f_row)
            y += row_h

        if is_last:
            d.rounded_rectangle([x0 + 2, y + 4, W - x0 - 2, y + row_h + 4], radius=8, fill="#fff3e0")
            ty = y + 4 + 9
            d.text((col_no, ty), "Total Expenses", fill="#212529", font=f_bold)
            tot_txt = f"Rs. {total:,.2f}"
            tw = d.textlength(tot_txt, font=f_bold)
            d.text((col_amt_right - tw, ty), tot_txt, fill="#dc3545", font=f_bold)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        pngs.append(buf.getvalue())
    return pngs


def _build_products_sold_pdf(
    today, rows, extra_snapshots=None, company_payment_rows=None, customer_payment_rows=None,
    all_sales_rows=None
):
    """PDF listing every product sold today - each product ONCE with its
    total quantity (e.g. 2 + 4 sold across invoices -> one row, qty 6).
    `extra_snapshots` is an optional list of (title, png_bytes) tuples - each
    is added as its own page at the end (used for the Bag/Performance tab
    snapshots). `company_payment_rows` and `customer_payment_rows` add two
    more detailed tables: every payment made out (to companies, from the
    counter or the Bag) and every credit payment received from a customer
    (partial or full) during the day."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image
    from reportlab.lib.utils import ImageReader

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title=f"Products Sold - {today.strftime('%d-%m-%Y')}",
        author=current_app.config["SHOP_NAME"],
    )
    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=10, leading=13)

    story = [
        Paragraph(xml_escape(current_app.config["SHOP_NAME"]), styles["Title"]),
        Paragraph(f"Products Sold - {today.strftime('%A, %d-%m-%Y')}", styles["Heading2"]),
        Spacer(1, 4 * mm),
    ]

    if not rows:
        story.append(Paragraph("No products were sold today.", styles["BodyText"]))
    else:
        data = [["#", "Product", "Qty Sold", "Amount (Rs.)"]]
        for i, (name, qty, amount) in enumerate(rows, start=1):
            data.append([str(i), Paragraph(xml_escape(name or ""), cell), str(qty), f"{amount:,.2f}"])
        total_qty = sum(r[1] for r in rows)
        total_amt = sum(r[2] for r in rows)
        data.append(["", "Total", str(total_qty), f"{total_amt:,.2f}"])

        table = Table(data, colWidths=[12 * mm, 90 * mm, 28 * mm, 42 * mm], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0d6efd")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 10),
            ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f4f6f9")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#ced4da")),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#e7f1ff")),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table)

    # ---- All individual sales (invoices) made today ----
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("All Sales / Invoices Today", styles["Heading2"]))
    story.append(Spacer(1, 2 * mm))
    all_sales_rows = all_sales_rows or []
    if not all_sales_rows:
        story.append(Paragraph("No sales were made today.", styles["BodyText"]))
    else:
        data_s = [["#", "Time", "Invoice No.", "Customer", "Amount (Rs.)"]]
        for i, (inv, cust, amt, created_at) in enumerate(all_sales_rows, start=1):
            data_s.append([
                str(i),
                created_at.strftime("%I:%M %p") if created_at else "",
                inv,
                Paragraph(xml_escape(cust or ""), cell),
                f"{amt:,.2f}",
            ])
        total_sales_amt = sum(a for _, _, a, _ in all_sales_rows)
        data_s.append(["", "", "", "Total", f"{total_sales_amt:,.2f}"])
        table_s = Table(data_s, colWidths=[9*mm, 22*mm, 30*mm, 65*mm, 46*mm], repeatRows=1)
        table_s.setStyle(TableStyle([
            ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#0d6efd")),
            ("TEXTCOLOR", (0,0), (-1,0), colors.white),
            ("FONTNAME", (0,0), (-1,0), "Helvetica-Bold"),
            ("FONTSIZE", (0,0), (-1,-1), 9.5),
            ("ALIGN", (4,0), (4,-1), "RIGHT"),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0,1), (-1,-2), [colors.white, colors.HexColor("#f4f6f9")]),
            ("GRID", (0,0), (-1,-1), 0.4, colors.HexColor("#ced4da")),
            ("BACKGROUND", (0,-1), (-1,-1), colors.HexColor("#e7f1ff")),
            ("FONTNAME", (0,-1), (-1,-1), "Helvetica-Bold"),
            ("TOPPADDING", (0,0), (-1,-1), 5),
            ("BOTTOMPADDING", (0,0), (-1,-1), 5),
        ]))
        story.append(table_s)

    # ---- Payments made today (to companies, from counter or Bag) ----
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Payments Made Today (Counter &amp; Bag)", styles["Heading2"]))
    story.append(Spacer(1, 2 * mm))
    company_payment_rows = company_payment_rows or []
    if not company_payment_rows:
        story.append(Paragraph("No payments were made to any company today.", styles["BodyText"]))
    else:
        data = [["#", "Time", "Company", "Paid From", "Amount (Rs.)"]]
        for i, (name, amount, source, created_at) in enumerate(company_payment_rows, start=1):
            data.append([
                str(i),
                created_at.strftime("%I:%M %p") if created_at else "",
                Paragraph(xml_escape(name or ""), cell),
                "Cash Counter" if source == "counter" else "Bag",
                f"{amount:,.2f}",
            ])
        total_counter = sum(a for _, a, s, _ in company_payment_rows if s == "counter")
        total_bag = sum(a for _, a, s, _ in company_payment_rows if s != "counter")
        data.append(["", "", "Total", f"Counter: {total_counter:,.2f}  /  Bag: {total_bag:,.2f}",
                     f"{(total_counter + total_bag):,.2f}"])

        table2 = Table(data, colWidths=[10 * mm, 22 * mm, 55 * mm, 48 * mm, 37 * mm], repeatRows=1)
        table2.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#6610f2")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9.5),
            ("ALIGN", (4, 0), (4, -1), "RIGHT"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f4f6f9")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#ced4da")),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#eee3fb")),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table2)

    # ---- Customer credit payments received today (partial or full) ----
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Customer Credit Payments Received Today", styles["Heading2"]))
    story.append(Spacer(1, 2 * mm))
    customer_payment_rows = customer_payment_rows or []
    if not customer_payment_rows:
        story.append(Paragraph("No customer made a credit payment today.", styles["BodyText"]))
    else:
        data = [["#", "Time", "Customer", "Amount Paid (Rs.)", "Balance Left (Rs.)", "Status"]]
        for i, (name, amount, running_balance, created_at) in enumerate(customer_payment_rows, start=1):
            status = "Fully Paid" if running_balance <= 0.004 else "Partial"
            data.append([
                str(i),
                created_at.strftime("%I:%M %p") if created_at else "",
                Paragraph(xml_escape(name or ""), cell),
                f"{amount:,.2f}",
                f"{running_balance:,.2f}",
                status,
            ])
        total_recv = sum(a for _, a, _, _ in customer_payment_rows)
        data.append(["", "", "Total", f"{total_recv:,.2f}", "", ""])

        table3 = Table(data, colWidths=[9 * mm, 20 * mm, 45 * mm, 33 * mm, 33 * mm, 25 * mm], repeatRows=1)
        table3.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#198754")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 9.5),
            ("ALIGN", (3, 0), (4, -1), "RIGHT"),
            ("ALIGN", (5, 0), (5, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f4f6f9")]),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#ced4da")),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#d7f3e3")),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.append(table3)

    from routes.returns import refunds_for_day
    from routes.dashboard import _cash_in_counter
    refund_rows = refunds_for_day(today)
    cash = _cash_in_counter(today, _sales_total(today), _expenses_total(today))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph("Cash refunds and counter balance", styles["Heading2"]))
    refund_data = [["Receipt", "Original invoice", "Cash refunded"]]
    for record in refund_rows:
        refund_data.append([record.receipt_number, record.invoice_label, f"Rs. {record.amount:,.2f}"])
    refund_data.append(["Total refunds", "", f"Rs. {cash['refunds']:,.2f}"])
    refund_data.append(["Net cash in counter", "", f"Rs. {cash['net']:,.2f}"])
    refund_table = Table(refund_data, colWidths=[60 * mm, 60 * mm, 52 * mm], repeatRows=1)
    refund_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f4f6f9")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
        ("GRID", (0, 0), (-1, -1), .4, colors.HexColor("#ced4da")),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(refund_table)

    for snap_title, png_bytes in (extra_snapshots or []):
        img_reader = ImageReader(io.BytesIO(png_bytes))
        iw, ih = img_reader.getSize()
        avail_w = A4[0] - 36 * mm
        img_w = avail_w
        img_h = img_w * ih / iw
        # No forced page break and no extra heading (each snapshot already
        # carries its own title and date): the snapshot follows the previous
        # section directly, so the PDF has no big empty gaps.
        story.append(Spacer(1, 4 * mm))
        story.append(Image(io.BytesIO(png_bytes), width=img_w, height=img_h))

    doc.build(story)
    return buf.getvalue()


def _build_shop_close_message():
    now = datetime.now()
    today = now.date()

    todays_sales = _sales_total(today)
    todays_cogs = _cogs_total(today)
    todays_invoices = _invoice_count(today)
    todays_expenses = _expenses_total(today)
    from routes.returns import refunds_for_day
    net_profit = todays_sales - todays_expenses - todays_cogs - sum(r.amount - r.restocked_cost for r in refunds_for_day(today))
    products_sold = _products_sold_today(today)
    avg_sales = _thirty_day_average_sales(today)
    rating = _performance_rating(todays_sales, avg_sales)

    lines = [
        "Shop Closed - Daily Summary",
        "",
        f"Date: {today.strftime('%d-%m-%Y')}",
        f"Closing Time: {now.strftime('%I:%M %p')}",
        "",
        f"Total Invoices Today: {todays_invoices}",
        f"Total Sales Amount: Rs. {todays_sales:,.2f}",
        f"Total Expenses: Rs. {todays_expenses:,.2f}",
        f"Cash refunds today: Rs. {sum(r.amount for r in refunds_for_day(today)):,.2f}",
        f"Net Profit/Loss Today: Rs. {net_profit:,.2f}",
        "",
        "Products Sold Today:",
    ]

    if products_sold:
        for name, qty in products_sold:
            lines.append(f"  - {name}: {qty}")
    else:
        lines.append("  (no sales today)")

    lines += [
        "",
        f"30-Day Average Daily Sales: Rs. {avg_sales:,.2f}",
        f"Performance Rating: {rating}",
    ]

    body = "\n".join(lines)

    # ---- dashboard snapshot (image) + products-sold PDF (attachment) ----
    sold_rows = _products_sold_summary(today)
    chart_labels, chart_values = [], []
    for i in range(6, -1, -1):
        day = today - timedelta(days=i)
        chart_labels.append(day.strftime("%d %b"))
        chart_values.append(round(_sales_total(day), 2))

    stats = {
        "total_products": Product.query.count(),
        "sales": todays_sales,
        "invoices": todays_invoices,
        "low_stock": Product.query.filter(
            Product.stock_qty <= current_app.config["LOW_STOCK_THRESHOLD"]
        ).count(),
        "expenses": todays_expenses,
        "net_profit": net_profit,
    }
    snapshot_png = _build_dashboard_snapshot_png(today, stats, chart_labels, chart_values)

    bag_stats = _bag_summary_for_email()
    bag_snapshot_png = _build_bag_snapshot_png(today, bag_stats)
    performance_snapshot_png = _build_performance_snapshot_png(today, todays_sales, net_profit)

    company_payment_rows = _company_payments_today(today)
    customer_payment_rows = _customer_payments_today(today)
    all_sales_rows = _all_sales_today(today)

    pdf_bytes = _build_products_sold_pdf(
        today,
        sold_rows,
        extra_snapshots=[
            ("Bag", bag_snapshot_png),
            ("Performance", performance_snapshot_png),
        ] + _expense_snapshots(today),
        company_payment_rows=company_payment_rows,
        customer_payment_rows=customer_payment_rows,
        all_sales_rows=all_sales_rows,
    )
    save_daily_summary_pdf(today, pdf_bytes)

    html_body = (
        f"<div style=\"font-family:Arial,Helvetica,sans-serif;color:#212529;\">"
        f"<h2 style=\"margin-bottom:4px;\">Shop Closed - Daily Summary</h2>"
        f"<p style=\"margin-top:0;color:#6c757d;\">{today.strftime('%d-%m-%Y')} &middot; "
        f"Closing time {now.strftime('%I:%M %p')}</p>"
        f"<p><img src=\"cid:dashboard_snapshot\" alt=\"Dashboard snapshot\" "
        f"style=\"max-width:100%;border:1px solid #dee2e6;border-radius:8px;\"></p>"
        f"<p>Performance: <strong>{rating}</strong><br>"
        f"30-day average daily sales: Rs. {avg_sales:,.2f}</p>"
        f"<p>The complete list of products sold today "
        f"(<strong>{len(sold_rows)}</strong> product(s), each listed once with its total quantity) "
        f"is attached as a PDF, along with a snapshot of the Bag and Performance tabs.</p></div>"
    )

    msg = Message(
        subject=f"[{current_app.config['SHOP_NAME']}] Shop Closed - Daily Summary ({today.strftime('%d-%m-%Y')})",
        recipients=[current_app.config["OWNER_EMAIL"]],
        body=body,          # plain-text version (shown by clients that don't render HTML)
        html=html_body,
    )
    msg.attach(
        "dashboard_snapshot.png", "image/png", snapshot_png,
        disposition="inline", headers=_MailHeaders([("Content-ID", "<dashboard_snapshot>")]),
    )
    msg.attach(
        f"Products_Sold_{today.strftime('%d-%m-%Y')}.pdf", "application/pdf", pdf_bytes,
        disposition="attachment",
    )
    return msg


def try_send_shop_close_email():
    """Send the shop-close summary email only if internet is available.
    Returns (sent: bool, error: str | None) - see send_mail_safely()."""
    return send_mail_safely(_build_shop_close_message)


# ---------------------------------------------------------------------------
# Licence: "database maintenance due" email to the owner
# ---------------------------------------------------------------------------
def _build_maintenance_message(period_start, period_end):
    cfg = current_app.config
    owner = cfg.get("OWNER_NAME", "Owner")
    dev_name = cfg.get("DEVELOPER_NAME", "the developer")
    dev_phone = cfg.get("DEVELOPER_PHONE", "")
    years = max(1, round(cfg.get("LICENSE_PERIOD_DAYS", 365) / 365))
    shop = cfg["SHOP_NAME"]
    db_label = cfg.get("LICENSE_DB_LABEL", "SQL Server")
    db_user = cfg.get("LICENSE_DB_USER", "")

    try:
        from models import LicenseState
        _row = LicenseState.query.first()
        is_rent = bool(_row and (_row.renewals or 0) >= 1)
    except Exception:  # noqa: BLE001
        is_rent = False

    started = period_start.strftime("%d-%m-%Y")
    ended = period_end.strftime("%d-%m-%Y")
    contact = f"{dev_name} - {dev_phone}" if dev_phone else dev_name

    if is_rent:
        lead = (f"The annual rent for the {db_label} database used by this software (user: {db_user}) is now due "
                f"(period {started} to {ended}), so the software is locked.")
        ask = "Please contact the developer to pay the rent and continue using the software:"
        subject = f"[{shop}] Annual Rent Due"
    else:
        lead = (f"The {years}-year free trial of the {db_label} database used by this software (user: {db_user}) "
                f"has ended (started {started}, ended {ended}), so the software is locked.")
        ask = "Please contact the developer for further inquiries:"
        subject = f"[{shop}] Free Trial Period Ended"

    body = (
        f"Dear {owner},\n\n"
        f"{lead}\n\n"
        f"{ask}\n"
        f"  {contact}\n\n"
        f"All of your shop data is safe and untouched.\n\n"
        f"Regards,\n{shop}"
    )
    html_body = (
        "<div style=\"font-family:Arial,Helvetica,sans-serif;color:#212529;max-width:560px;\">"
        f"<p>Dear {xml_escape(owner)},</p>"
        f"<p>{xml_escape(lead)}</p>"
        f"<p>{xml_escape(ask)}<br><strong>{xml_escape(contact)}</strong></p>"
        f"<p style=\"color:#6c757d;\">All of your shop data is safe and untouched.</p>"
        f"<p>Regards,<br>{xml_escape(shop)}</p></div>"
    )
    return Message(
        subject=subject,
        recipients=[cfg["OWNER_EMAIL"]],
        body=body,
        html=html_body,
    )


def try_send_maintenance_email(period_start, period_end):
    """Send the maintenance-due email to the owner (needs internet).
    Returns (sent: bool, error: str | None) - see send_mail_safely()."""
    return send_mail_safely(lambda: _build_maintenance_message(period_start, period_end))
