import re
from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from app import create_app
from config import Config
from models import db, Product, Sale, SaleItem, SaleReturn, SaleReturnItem, CounterChange, Expense, ExpenseCategory, AppPassword

@pytest.fixture()
def app(tmp_path, monkeypatch):
    import routes.license as license
    monkeypatch.setattr(license, 'enforce_license', lambda: None)
    monkeypatch.setattr(license, 'get_status', lambda: SimpleNamespace(state='active', days_left=300))
    class TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(tmp_path / 'test.db')
        MAIL_SUPPRESS_SEND = True
    app = create_app(TestConfig)
    with app.app_context():
        product = Product(name='Test Medicine', category='medicine', unit='piece', stock_qty=7, purchase_price=40, selling_price=100)
        db.session.add(product); db.session.flush()
        sale = Sale(invoice_number='NLS-0001', subtotal=300, grand_total=250, discount_amount=50, cost_of_goods=120)
        db.session.add(sale); db.session.flush()
        db.session.add(SaleItem(sale_id=sale.id, product_id=product.id, product_name=product.name, qty=3, unit_price=100, unit_cost=40, item_total=300))
        db.session.commit()
    return app


def form(client):
    response = client.get('/returns?invoice=NLS-0001')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    fields = {name: re.search('name="'+name+'" value="([^"]+)"', html).group(1) for name in ['csrf_token','request_token','invoice']}
    fields.update(reason='Unopened pack', qty_1='1', refund_amount='83.33')
    return fields


def test_cash_stock_receipt_and_duplicate(app):
    c=app.test_client(); data=form(c)
    response=c.post('/returns/process', data=data)
    assert '/returns/1/receipt' in response.location
    assert b'RET-000001' in c.get(response.location).data
    assert b'window.print()' in c.get(response.location).data
    c.post('/returns/process', data=data)
    with app.app_context():
        from routes.dashboard import _cash_in_counter
        assert SaleReturn.query.count()==1
        assert Product.query.first().stock_qty==8
        assert SaleReturn.query.first().amount==83.33
        assert _cash_in_counter(datetime.now().date(),250,0)['net']==166.67
    data=form(c); data['qty_1']='2'; data['refund_amount']='166.67'
    c.post('/returns/process',data=data)
    with app.app_context():
        assert sum(r.amount for r in SaleReturn.query.all())==250
        assert Product.query.first().stock_qty==10
        assert SaleReturn.query.count()==2

@pytest.mark.parametrize('qty',['4','-1','1.5','abc','0'])
def test_invalid_quantities_no_changes(app,qty):
    c=app.test_client(); data=form(c); data['qty_1']=qty
    c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.count()==0
        assert Product.query.first().stock_qty==7


def test_overreturn_and_automatic_restock(app):
    c=app.test_client(); data=form(c);data['qty_1']='3';data['refund_amount']='250'
    c.post('/returns/process',data=data)
    data=form(c);c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.count()==1
        assert Product.query.first().stock_qty==10
        assert SaleReturn.query.first().restocked_cost==120


def test_no_cash_or_csrf(app):
    c=app.test_client(); data=form(c)
    with app.app_context():
        db.session.add(Expense(category_id=ExpenseCategory.query.first().id,amount=240,date=datetime.now().date()))
        db.session.commit()
    result=c.post('/returns/process',data=data,follow_redirects=True)
    assert b'Not enough cash' in result.data
    data['csrf_token']='bad';c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.count()==0


def test_restock_tracks_existing_batch_without_checkbox(app):
    c=app.test_client(); data=form(c)
    with app.app_context():
        Product.query.first().expiry_date=datetime.now().date()-timedelta(days=1);db.session.commit()
    c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.count()==1
        assert Product.query.first().stock_qty==8
        assert Product.query.first().is_expired


def test_prior_day_sale_refund_affects_today(app):
    c=app.test_client()
    with app.app_context():
        yesterday=datetime.now().date()-timedelta(days=1)
        Sale.query.first().created_at=datetime.combine(yesterday,datetime.min.time())
        db.session.add(CounterChange(date=yesterday,amount=200));db.session.commit()
    c.post('/returns/process',data=form(c))
    with app.app_context():
        from routes.dashboard import _cash_in_counter
        from routes.performance import _daily_figures
        assert _cash_in_counter(datetime.now().date(),0,0)['net']==116.67
        row=_daily_figures()[str(datetime.now().date())]
        assert row[0]==-83.33 and row[1]==-40


def test_mode_switch_and_page_access(app):
    c=app.test_client()
    with c.session_transaction() as s:
        s['app_mode']='admin';s['password_manager_unlocked']=True
    assert b'Admin only' in c.get('/').data
    response=c.post('/mode/set',data={'mode':'salesman'},headers={'Referer':'http://localhost/products'},follow_redirects=True)
    assert b'Admin only' not in response.data
    assert b'Medicine Returns' in response.data
    assert 'no-store' in response.headers['Cache-Control']
    with c.session_transaction() as s: assert not s.get('password_manager_unlocked')
    for url in ['/products','/stock','/passwords','/performance','/summaries']:
        assert c.get(url).status_code==302
    c.post('/mode/set',data={'mode':'admin','password':'wrong'})
    with c.session_transaction() as s: assert s['app_mode']=='salesman'
    with app.app_context(): password=AppPassword.query.filter_by(key='admin_mode').first().password
    c.post('/mode/set',data={'mode':'admin','password':password})
    assert b'Admin only' in c.get('/').data


def test_dashboard_cards_and_summary_pdf(app):
    c=app.test_client();c.post('/returns/process',data=form(c))
    html=c.get('/').get_data(as_text=True)
    assert 'cash refunds today' in html
    assert 'data-bs-target="#cashModal"' in html
    # Only the sidebar link remains, no Day-End Restock dashboard card.
    assert html.count('Day-End Restock')==1
    assert b'All Time' not in c.get('/bag').data
    with app.app_context():
        from routes.email_service import _build_products_sold_pdf
        pdf=_build_products_sold_pdf(datetime.now().date(),[])
        assert pdf.startswith(b'%PDF')


def test_multiple_line_discount_rounding(app):
    c=app.test_client()
    with app.app_context():
        sale=Sale.query.first();sale.subtotal=3;sale.grand_total=1;sale.discount_amount=2
        item=SaleItem.query.first();item.qty=1;item.item_total=1;item.unit_price=1
        for name in ['Second','Third']:
            db.session.add(SaleItem(sale_id=sale.id,product_id=item.product_id,product_name=name,qty=1,unit_price=1,unit_cost=0,item_total=1))
        db.session.commit()
    data=form(c);data.update(qty_2='1',qty_3='1',refund_amount='1');c.post('/returns/process',data=data)
    with app.app_context():
        assert SaleReturn.query.first().amount==1
        assert [i.amount for i in SaleReturnItem.query.order_by(SaleReturnItem.id)]==[.33,.34,.33]


def test_database_upgrade_preserves_existing_sales(app):
    with app.app_context():
        SaleReturnItem.__table__.drop(db.engine)
        SaleReturn.__table__.drop(db.engine)
        # The production startup uses create_all: existing sales remain untouched.
        db.create_all()
        assert Sale.query.first().grand_total==250
        assert Product.query.first().stock_qty==7
        assert SaleReturn.query.count()==0
