import sys
from pathlib import Path

import pytest

MVP_DIR = Path(__file__).resolve().parent.parent
if str(MVP_DIR) not in sys.path:
    sys.path.insert(0, str(MVP_DIR))

from analytics import ApiEvent
from app import create_app
from auth import DEMO_ADMIN_KEY, DEMO_MERCHANT_KEY

MERCHANT_HEADERS = {"X-API-Key": DEMO_MERCHANT_KEY}
ADMIN_HEADERS = {"X-API-Key": DEMO_ADMIN_KEY}


@pytest.fixture()
def mvp_app(tmp_path):
    db_file = tmp_path / "mvp_test.db"
    application = create_app(
        db_url=f"sqlite:///{db_file}",
        seed=True,
        rate_limit="50 per minute",
    )
    application.config["TESTING"] = True
    return application


@pytest.fixture()
def client(mvp_app):
    return mvp_app.test_client()


def test_missing_api_key_returns_401(client):
    resp = client.get("/api/v1/products")
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "missing_api_key"


def test_invalid_api_key_returns_401(client):
    resp = client.get("/api/v1/products", headers={"X-API-Key": "sk_test_wrong_key"})
    assert resp.status_code == 401
    assert resp.get_json()["error"]["code"] == "invalid_api_key"


def test_list_products_success_and_ratelimit_header(client):
    resp = client.get("/api/v1/products", headers=MERCHANT_HEADERS)
    assert resp.status_code == 200
    assert "X-RateLimit-Remaining" in resp.headers
    data = resp.get_json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["items"][0]["sku"] == "SP-KB-001"


def test_create_product_success_201(client):
    resp = client.post(
        "/api/v1/products",
        headers=MERCHANT_HEADERS,
        json={
            "sku": "SP-MN-003",
            "name": "USB-C Hub",
            "description": "Hub 6 trong 1",
            "price_cents": 450000,
            "qty_in_stock": 15,
        },
    )
    assert resp.status_code == 201
    assert "X-RateLimit-Remaining" in resp.headers
    data = resp.get_json()
    assert data["sku"] == "SP-MN-003"
    assert data["qty_in_stock"] == 15


def test_create_product_duplicate_sku_returns_409(client):
    resp = client.post(
        "/api/v1/products",
        headers=MERCHANT_HEADERS,
        json={
            "sku": "SP-KB-001",
            "name": "Duplicate Keyboard",
            "price_cents": 100000,
            "qty_in_stock": 5,
        },
    )
    assert resp.status_code == 409
    assert resp.get_json()["error"]["code"] == "conflict"


def test_get_product_by_id_success_and_404(client):
    ok_resp = client.get("/api/v1/products/1", headers=MERCHANT_HEADERS)
    assert ok_resp.status_code == 200
    assert ok_resp.get_json()["sku"] == "SP-KB-001"

    missing_resp = client.get("/api/v1/products/999", headers=MERCHANT_HEADERS)
    assert missing_resp.status_code == 404
    assert missing_resp.get_json()["error"]["code"] == "not_found"


def test_reserve_stock_success_and_out_of_stock_409(client):
    ok_resp = client.post(
        "/api/v1/products/1/reserve",
        headers=MERCHANT_HEADERS,
        json={"qty": 3},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.get_json()["qty_in_stock"] == 7

    fail_resp = client.post(
        "/api/v1/products/1/reserve",
        headers=MERCHANT_HEADERS,
        json={"qty": 50},
    )
    assert fail_resp.status_code == 409
    assert fail_resp.get_json()["error"]["code"] == "out_of_stock"


def test_rate_limit_hit_returns_429(tmp_path):
    limited_app = create_app(
        db_url=f"sqlite:///{tmp_path / 'limit.db'}",
        seed=True,
        rate_limit="3 per minute",
    )
    limited_app.config["TESTING"] = True
    limited_client = limited_app.test_client()

    for expected_remaining in ("2", "1", "0"):
        r = limited_client.get("/api/v1/products", headers=MERCHANT_HEADERS)
        assert r.status_code == 200
        assert r.headers["X-RateLimit-Remaining"] == expected_remaining

    r_blocked = limited_client.get("/api/v1/products", headers=MERCHANT_HEADERS)
    assert r_blocked.status_code == 429
    assert r_blocked.headers["X-RateLimit-Remaining"] == "0"
    assert r_blocked.get_json()["error"]["code"] == "rate_limit_exceeded"


def test_admin_metrics_forbidden_for_merchant_key_403(client):
    resp = client.get("/api/v1/admin/metrics", headers=MERCHANT_HEADERS)
    assert resp.status_code == 403
    assert resp.get_json()["error"]["code"] == "insufficient_scope"


def test_admin_metrics_success_and_analytics_event_recorded(mvp_app, client):
    client.get("/api/v1/products", headers=MERCHANT_HEADERS)
    client.get("/api/v1/products/1", headers=ADMIN_HEADERS)

    metrics_resp = client.get("/api/v1/admin/metrics", headers=ADMIN_HEADERS)
    assert metrics_resp.status_code == 200
    data = metrics_resp.get_json()
    assert data["today_calls"] == 2
    assert data["api_mau_30d"] == 2
    assert data["total_products"] == 2

    session_factory = mvp_app.extensions["db_session_factory"]
    with session_factory() as db:
        events = db.query(ApiEvent).all()
    assert len(events) == 2
    assert {e.customer_id for e in events} == {"cust_merchant_1", "cust_admin"}
