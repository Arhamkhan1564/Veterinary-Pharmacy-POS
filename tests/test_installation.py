"""Smoke tests for the public setup and the product price dialog."""
import json
import os
import stat

import pytest

from app import create_app
from config import Config
from models import Product, db
from setup_pos import new_settings, write_settings


def test_fresh_settings_are_private_and_never_overwritten(tmp_path):
    path = tmp_path / ".pos-settings.json"
    code = "sample code for unit tests"
    first, second = new_settings(code), new_settings(code)
    assert first["LICENSE_SIGN_KEY"] != second["LICENSE_SIGN_KEY"]
    assert first["ADMIN_PASSWORD"] != second["ADMIN_PASSWORD"]
    write_settings(path, first)
    assert code not in path.read_text()
    with pytest.raises(FileExistsError):
        write_settings(path, second)
    assert json.loads(path.read_text()) == first
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


@pytest.fixture
def installation(tmp_path):
    class TestConfig(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + str(tmp_path / "shop.db")
        MAIL_SUPPRESS_SEND = True

    return create_app(TestConfig)


def test_first_activation_survives_restart(installation):
    client = installation.test_client()
    assert b"Software Activation Required" in client.get("/", follow_redirects=True).data
    assert b"Invalid code" in client.post("/license/activate", data={"code": "wrong"}).data
    response = client.post("/license/activate", data={"code": "temporary test code"})
    assert response.status_code == 302
    assert b"Medicine Returns" in client.get("/").data
    class Restart(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = installation.config["SQLALCHEMY_DATABASE_URI"]
        MAIL_SUPPRESS_SEND = True

    assert b"Medicine Returns" in create_app(Restart).test_client().get("/").data


def test_product_list_checks_password_on_server(installation):
    with installation.app_context():
        product = Product(name="Sample", category="other", unit="piece", stock_qty=5,
                          purchase_price=123.45, selling_price=210)
        db.session.add(product)
        db.session.commit()
        product_id = product.id
    client = installation.test_client()
    client.post("/license/activate", data={"code": "temporary test code"})
    endpoint = "/products/purchase-price"
    password = os.environ["PURCHASE_PASSWORD"]
    payload = {"id": product_id, "password": password}
    assert client.post(endpoint, json=payload).status_code == 403
    client.post("/mode/set", data={"mode": "admin", "password": os.environ["ADMIN_PASSWORD"]})
    page = client.get("/products").get_data(as_text=True)
    assert "purchasePricePasswordForm" in page
    assert password not in page and "123.45" not in page
    assert client.post(endpoint, json={**payload, "password": "invalid"}).status_code == 403
    assert "123.45" in client.post(endpoint, json=payload).json["price"]


def test_all_templates_parse(installation):
    for template in installation.jinja_env.list_templates():
        installation.jinja_env.get_template(template)
