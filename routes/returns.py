"""Invoice-optional refunds. Cash, stock and receipt commit in one transaction."""
import secrets
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from sqlalchemy import func, text
from sqlalchemy.exc import SQLAlchemyError
from models import db, Product, Sale, SaleReturn, SaleReturnItem

returns_bp = Blueprint('returns', __name__)


def cents(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def refunds_for_day(day):
    start = datetime.combine(day, datetime.min.time())
    return SaleReturn.query.filter(SaleReturn.created_at >= start,
                                   SaleReturn.created_at < start + timedelta(days=1)).all()


def return_lines(sale):
    """Allocate the paid invoice total in cents, retaining the final rounding cent.
    Cumulative quantity allocation makes repeated partial returns equal a full return.
    """
    items = sorted(sale.items, key=lambda i: i.id)
    total_weight = sum(cents(i.item_total) for i in items)
    paid = cents(sale.grand_total)
    weight = previous = 0
    lines = []
    for item in items:
        weight += cents(item.item_total)
        allocated = int((Decimal(paid) * weight / total_weight).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) if total_weight else 0
        line_cents = allocated - previous
        previous = allocated
        returned = db.session.query(func.coalesce(func.sum(SaleReturnItem.qty), 0)).filter_by(sale_item_id=item.id).scalar()
        refunded = db.session.query(func.coalesce(func.sum(SaleReturnItem.amount), 0)).filter_by(sale_item_id=item.id).scalar()
        lines.append(dict(item=item, returned=int(returned), remaining=item.qty-int(returned),
                          paid_cents=line_cents, refunded_cents=cents(refunded), paid=line_cents/100))
    return lines


def refund_cents(line, qty):
    cumulative = Decimal(line['paid_cents']) * (line['returned'] + qty) / line['item'].qty
    # Value depends on quantity, not cash paid on a previous return.
    previous = Decimal(line['paid_cents']) * line['returned'] / line['item'].qty
    return int(cumulative.quantize(Decimal('1'), rounding=ROUND_HALF_UP)) - int(previous.quantize(Decimal('1'), rounding=ROUND_HALF_UP))


@returns_bp.route('/returns')
def index():
    invoice = request.args.get('invoice', '').strip()
    sale = Sale.query.filter_by(invoice_number=invoice).first() if invoice else None
    if invoice and not sale:
        flash('Invoice not found. Enter the full invoice number from the receipt.', 'warning')
    if 'return_csrf' not in session:
        session['return_csrf'] = secrets.token_hex(32)
    from routes.dashboard import _cash_in_counter, _sales_total_for_day, _expenses_total_for_day
    today = datetime.now().date()
    cash = _cash_in_counter(today, _sales_total_for_day(today), _expenses_total_for_day(today))
    return render_template('returns.html', sale=sale, invoice=invoice,
                           lines=return_lines(sale) if sale else [],
                           request_token=secrets.token_hex(32), cash=cash,
                           history=SaleReturn.query.order_by(SaleReturn.id.desc()).limit(100).all())


@returns_bp.route('/returns/process', methods=['POST'])
def process():
    if not secrets.compare_digest(request.form.get('csrf_token', ''), session.get('return_csrf') or secrets.token_hex(32)):
        flash('This form has expired. Please open the return form again.', 'danger')
        return redirect(url_for('returns.index'))
    invoice = request.form.get('invoice', '').strip()
    token = request.form.get('request_token', '')
    try:
        if len(token) != 64 or any(c not in '0123456789abcdef' for c in token):
            raise ValueError('Please reopen the return form.')
        # The license hook may already have opened a read transaction. Finish it
        # before acquiring SQLite's writer lock, then re-read quantities and cash.
        db.session.rollback()
        if db.engine.dialect.name == 'sqlite':
            db.session.execute(text('BEGIN IMMEDIATE'))
        existing = SaleReturn.query.filter_by(request_token=token).first()
        if existing:
            existing_id = existing.id
            db.session.rollback()
            return redirect(url_for('returns.receipt', return_id=existing_id))
        sale = Sale.query.filter_by(invoice_number=invoice).with_for_update().first() if invoice else None
        if invoice and not sale:
            raise ValueError('The original invoice was not found.')
        reason = request.form.get('reason', '').strip()
        if len(reason) > 300:
            raise ValueError('The optional reason must be 300 characters or fewer.')
        selected = []
        if sale:
            for line in return_lines(sale):
                item = line['item']
                try:
                    qty = int(request.form.get(f'qty_{item.id}', '0') or '0')
                except ValueError:
                    raise ValueError('Return quantities must be whole numbers.')
                if qty < 0 or qty > line['remaining']:
                    raise ValueError(f"Invalid return quantity for {item.product_name}. Available to return: {line['remaining']}.")
                if not qty:
                    continue
                if not item.product:
                    raise ValueError(f'{item.product_name} is no longer in inventory.')
                selected.append(dict(item=item, product=item.product, qty=qty,
                                     suggested=max(0, refund_cents(line, qty)), cost=item.unit_cost))
        else:
            try:
                product_id = int(request.form.get('product_id', ''))
                qty = int(request.form.get('qty', '1'))
            except ValueError:
                raise ValueError('Select a medicine and enter a whole-number quantity.')
            product = db.session.query(Product).filter_by(id=product_id).with_for_update().first()
            if not product or qty <= 0 or qty > 1000000:
                raise ValueError('Select a medicine and enter a valid positive quantity.')
            selected.append(dict(item=None, product=product, qty=qty,
                                 suggested=cents(product.selling_price)*qty, cost=product.purchase_price))
        if not selected:
            raise ValueError('Enter at least one medicine quantity to return.')
        raw_amount = request.form.get('refund_amount', '').strip()
        if not raw_amount:
            raise ValueError('Enter the exact amount to repay the customer.')
        try:
            entered = Decimal(raw_amount)
            if not entered.is_finite() or entered <= 0 or entered > Decimal('999999999.99'):
                raise ValueError('Enter a positive, valid refund amount.')
            if entered != entered.quantize(Decimal('0.01')):
                raise ValueError('Use no more than two decimal places for the refund.')
            total = cents(entered)
        except InvalidOperation:
            raise ValueError('Enter a valid refund amount.')
        # Allocate the actual payment over receipt lines; the last line retains
        # rounding cents. No discarded difference is silently added to payment.
        weights = [row['suggested'] for row in selected]
        if not sum(weights):
            weights = [row['qty'] for row in selected]
        cumulative = allocated = 0
        for row, weight in zip(selected, weights):
            cumulative += weight
            next_amount = int((Decimal(total)*cumulative/sum(weights)).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
            row['amount'] = next_amount-allocated
            allocated = next_amount
        from routes.dashboard import _cash_in_counter, _sales_total_for_day, _expenses_total_for_day
        today = datetime.now().date()
        cash = _cash_in_counter(today, _sales_total_for_day(today), _expenses_total_for_day(today))
        if total > cents(cash['net']):
            raise ValueError('Not enough cash in the counter for this refund. Check the counter balance before paying.')
        record = SaleReturn(sale_id=sale.id if sale else None, request_token=token,
                            reason=reason, amount=total/100,
                            calculated_subtotal=sum(row['suggested'] for row in selected)/100,
                            restocked_cost=round(sum(row['cost']*row['qty'] for row in selected), 2))
        db.session.add(record)
        db.session.flush()
        for row in selected:
            item, product = row['item'], row['product']
            db.session.add(SaleReturnItem(return_id=record.id,
                                          sale_item_id=item.id if item else None,
                                          product_id=product.id,
                                          product_name=item.product_name if item else product.name,
                                          qty=row['qty'], amount=row['amount']/100, restocked=True))
            product.stock_qty += row['qty']
        db.session.commit()
        flash('Return recorded. Pay the customer the cash refund shown on this receipt.', 'success')
        return redirect(url_for('returns.receipt', return_id=record.id))
    except ValueError as error:
        db.session.rollback()
        flash(str(error), 'danger')
    except SQLAlchemyError:
        db.session.rollback()
        flash('The return could not be saved. No refund or stock change was recorded. Please try again.', 'danger')
    return redirect(url_for('returns.index', invoice=invoice))


@returns_bp.route('/returns/<int:return_id>/receipt')
def receipt(return_id):
    record = db.get_or_404(SaleReturn, return_id)
    width = request.args.get('width', '80')
    return render_template('return_receipt.html', record=record, width=58 if width == '58' else 80)
