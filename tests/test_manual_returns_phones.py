import re
from datetime import datetime, timedelta
from pathlib import Path
import pytest
from sqlalchemy import inspect, text
from test_returns import app, form
from models import db, Product, Sale, SaleReturn, SaleReturnItem, Counter, CounterChange


def manual_form(client, amount='66.60'):
    html=client.get('/returns').get_data(as_text=True)
    data={name: re.search('name="'+name+'" value="([^"]*)"',html).group(1) for name in ['csrf_token','request_token']}
    data.update(product_id='1',qty='1',refund_amount=amount)
    return data


def test_no_invoice_manual_amount_optional_reason_and_duplicate(app):
    c=app.test_client()
    with app.app_context():
        Product.query.first().selling_price=6666
        db.session.add(CounterChange(date=datetime.now().date()-timedelta(days=1),amount=10000)); db.session.commit()
    data=manual_form(c,'6660')
    response=c.post('/returns/process',data=data)
    assert '/returns/1/receipt' in response.location
    receipt=c.get(response.location).get_data(as_text=True)
    assert '6,660.00' in receipt and '6666' not in receipt
    assert 'Reason:' not in receipt and 'Invoice#' not in receipt
    assert 'deducted' not in receipt and 'counter cash' not in receipt
    assert 'receipt-box' in receipt and 'width58' in receipt
    c.post('/returns/process',data=data)
    with app.app_context():
        from routes.dashboard import _cash_in_counter
        assert Product.query.first().stock_qty==8
        record=SaleReturn.query.one()
        assert record.sale_id is None and record.amount==6660 and record.reason==''
        assert record.items[0].product_id==1 and record.items[0].sale_item_id is None
        assert record.items[0].restocked and record.restocked_cost==40
        assert _cash_in_counter(datetime.now().date(),250,0)['net']==3590
    assert c.get('/returns').status_code==200
    assert c.get('/').status_code==200
    with app.app_context():
        from routes.email_service import _build_products_sold_pdf
        assert _build_products_sold_pdf(datetime.now().date(),[]).startswith(b'%PDF')


@pytest.mark.parametrize('amount',['','-1','0','NaN','Infinity','abc','1.001','1000000000'])
def test_invalid_manual_amount_rolls_back(app,amount):
    c=app.test_client()
    c.post('/returns/process',data=manual_form(c,amount))
    with app.app_context():
        assert Product.query.first().stock_qty==7
        assert SaleReturn.query.count()==0


@pytest.mark.parametrize('field,value',[('qty','0'),('qty','-1'),('qty','1.5'),('qty','abc'),('product_id','99999'),('product_id','abc'),('csrf_token','bad'),('request_token','bad'),('reason','x'*301)])
def test_invalid_manual_input_rolls_back(app,field,value):
    c=app.test_client(); data=manual_form(c);data[field]=value
    c.post('/returns/process',data=data)
    with app.app_context():
        assert Product.query.first().stock_qty==7
        assert SaleReturn.query.count()==0


def test_manual_cash_check_and_custom_invoice_refund(app):
    c=app.test_client()
    response=c.post('/returns/process',data=manual_form(c,'251'),follow_redirects=True)
    assert b'Not enough cash' in response.data
    data=form(c);data.update(refund_amount='80',reason='')
    c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.one().amount==80
        assert Product.query.first().stock_qty==8


def test_phones_optional_persist_list_search_export_and_receipts(app):
    c=app.test_client()
    with app.app_context():
        db.session.add(Counter(name='invoice',value=1));db.session.commit()
    payload=dict(cart=[dict(product_id=1,qty=1,unit_price=100)],customer_name='Test Customer',customer_phone='0300-1234567')
    first=c.post('/sales/checkout',json=payload)
    assert first.status_code==200
    invoice=c.get(first.json['redirect_url']).get_data(as_text=True)
    assert '0300-1234567' in invoice
    assert b'0300-1234567' in c.get('/sales/invoice/2/receipt').data
    payload['customer_phone']='03001234567'
    assert c.post('/sales/checkout',json=payload).status_code==200
    payload.pop('customer_phone')
    assert c.post('/sales/checkout',json=payload).status_code==200
    with app.app_context():
        assert db.session.get(Sale,4).customer_phone is None
    page=c.get('/sales/customer-phones?q=03001234567').get_data(as_text=True)
    assert '1 saved contacts' in page and '<td>2</td>' in page
    assert 'Test Customer' in page
    csv=c.get('/sales/customer-phones?export=csv')
    assert 'attachment' in csv.headers['Content-Disposition']
    assert b'03001234567' in csv.data
    assert b'NLS-0002' in c.get('/bills?q=0300-1234567').data
    assert b'Customer Phone (optional)' in c.get('/sales').data


def test_header_removed_everywhere_and_no_restock_checkbox(app):
    c=app.test_client()
    for url in ['/','/sales','/returns','/bills','/sales/customer-phones']:
        html=c.get(url).get_data(as_text=True)
        assert 'Shop workspace' not in html
    html=c.get('/returns').get_data(as_text=True)
    assert 'name="restock_' not in html
    assert 'Reason for return (optional)' in html


def test_upgrade_real_legacy_tables_retains_records_and_constraints(app):
    c=app.test_client();c.post('/returns/process',data=form(c))
    with app.app_context():
        from schema_updates import ensure_returns_and_phone_schema
        db.session.remove()
        with db.engine.connect() as conn:
            conn.exec_driver_sql('PRAGMA foreign_keys=OFF')
            for table,column in [('sale_returns','sale_id'),('sale_return_items','sale_item_id')]:
                ddl=conn.exec_driver_sql("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(table,)).scalar()
                ddl=ddl.replace('CREATE TABLE '+table, 'CREATE TABLE '+table+'_old').replace(column+' INTEGER,',column+' INTEGER NOT NULL,')
                if table=='sale_return_items':
                    ddl=re.sub(r'\s*product_id INTEGER,','',ddl)
                    ddl=re.sub(r',?\s*FOREIGN KEY\(product_id\) REFERENCES products \(id\)','',ddl)
                columns=[r[1] for r in conn.exec_driver_sql(f'PRAGMA table_info({table})') if r[1]!='product_id']
                names=','.join(columns)
                conn.exec_driver_sql(ddl)
                conn.exec_driver_sql(f'INSERT INTO {table}_old ({names}) SELECT {names} FROM {table}')
                conn.exec_driver_sql(f'DROP TABLE {table}')
                conn.exec_driver_sql(f'ALTER TABLE {table}_old RENAME TO {table}')
            conn.exec_driver_sql('CREATE INDEX ix_sale_returns_sale_id ON sale_returns(sale_id)')
            conn.exec_driver_sql('CREATE INDEX ix_sale_return_items_sale_item_id ON sale_return_items(sale_item_id)')
            conn.exec_driver_sql('ALTER TABLE sales DROP COLUMN customer_phone')
            conn.commit()
            conn.exec_driver_sql('PRAGMA foreign_keys=ON')
        ensure_returns_and_phone_schema()
        ensure_returns_and_phone_schema()
        assert Sale.query.one().grand_total==250
        assert SaleReturn.query.one().amount==83.33
        assert SaleReturnItem.query.one().sale_item_id==1
        assert Product.query.one().stock_qty==8
        assert next(c for c in inspect(db.engine).get_columns('sale_returns') if c['name']=='sale_id')['nullable']
        assert next(c for c in inspect(db.engine).get_columns('sale_return_items') if c['name']=='sale_item_id')['nullable']
        assert db.session.execute(text('PRAGMA foreign_key_check')).all()==[]
        assert list(Path(db.engine.url.database).parent.glob('*.bak'))
    response=c.post('/returns/process',data=manual_form(c,'10'))
    assert '/returns/2/receipt' in response.location


def test_145_value_140_cash_and_internal_subtotal(app):
    c=app.test_client()
    with app.app_context():
        Product.query.first().selling_price=72.50
        db.session.commit()
    data=manual_form(c,'140');data['qty']='2'
    response=c.post('/returns/process',data=data)
    receipt=c.get(response.location).text
    assert '140.00' in receipt and '145.00' not in receipt
    assert 'subtotal' not in receipt.lower()
    with app.app_context():
        from routes.dashboard import _cash_in_counter
        r=SaleReturn.query.one()
        assert r.calculated_subtotal==145 and r.amount==140
        assert Product.query.first().stock_qty==9
        assert _cash_in_counter(datetime.now().date(),250,0)['net']==110


def test_reduced_refund_does_not_inflate_later_value(app):
    from routes.returns import return_lines, refund_cents
    c=app.test_client();data=form(c);data['refund_amount']='80'
    c.post('/returns/process',data=data)
    with app.app_context():
        line=return_lines(Sale.query.first())[0]
        assert refund_cents(line,1)==8334
        assert refund_cents(line,2)==16667
    data=form(c);data['refund_amount']='80';c.post('/returns/process',data=data)
    with app.app_context():
        assert [r.calculated_subtotal for r in SaleReturn.query.order_by(SaleReturn.id)]==[83.33,83.34]


def test_subtotal_upgrade_keeps_old_refunds_unknown(app):
    c=app.test_client();c.post('/returns/process',data=manual_form(c))
    with app.app_context():
        from schema_updates import ensure_returns_and_phone_schema
        db.session.remove()
        with db.engine.begin() as conn:
            conn.exec_driver_sql('ALTER TABLE sale_returns DROP COLUMN calculated_subtotal')
        ensure_returns_and_phone_schema();ensure_returns_and_phone_schema()
        assert SaleReturn.query.one().calculated_subtotal is None
        assert SaleReturn.query.one().amount==66.60
