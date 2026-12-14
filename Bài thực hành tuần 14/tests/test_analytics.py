from datetime import timedelta

from analytics import ApiEvent, utc_now_naive


def test_records_api_events_with_latency_and_customer_id(app, client):
    resp1 = client.get("/api/v1/pricing", headers={"X-Customer-Id": "cust_alpha"})
    resp2 = client.get("/api/v1/usage/c1?tier=invalid", headers={"X-Customer-Id": "cust_beta"})
    assert resp1.status_code == 200
    assert resp2.status_code == 400

    session_factory = app.extensions["db_session_factory"]
    with session_factory() as db:
        events = db.query(ApiEvent).order_by(ApiEvent.id.asc()).all()

    assert len(events) == 2
    assert events[0].customer_id == "cust_alpha"
    assert events[0].status == 200
    assert events[0].latency_ms >= 0.0
    assert events[0].timestamp is not None

    assert events[1].customer_id == "cust_beta"
    assert events[1].status == 400
    assert events[1].endpoint == "get_usage"


def test_excludes_admin_metrics_and_health_endpoints(app, client):
    client.get("/health", headers={"X-Customer-Id": "cust_ignored"})
    client.get("/api/v1/admin/metrics", headers={"X-Customer-Id": "cust_ignored"})
    client.get("/api/v1/pricing", headers={"X-Customer-Id": "cust_real"})

    session_factory = app.extensions["db_session_factory"]
    with session_factory() as db:
        events = db.query(ApiEvent).all()

    assert len(events) == 1
    assert events[0].customer_id == "cust_real"
    assert events[0].endpoint == "get_pricing"


def test_metrics_time_windows_today_and_30d_mau(app, client):
    now = utc_now_naive()
    session_factory = app.extensions["db_session_factory"]
    with session_factory() as db:
        db.add_all(
            [
                ApiEvent(
                    customer_id="cust_5d_ago",
                    endpoint="get_pricing",
                    status=200,
                    latency_ms=2.1,
                    timestamp=now - timedelta(days=5),
                ),
                ApiEvent(
                    customer_id="cust_45d_ago",
                    endpoint="get_pricing",
                    status=200,
                    latency_ms=3.4,
                    timestamp=now - timedelta(days=45),
                ),
            ]
        )
        db.commit()

    client.get("/api/v1/pricing", headers={"X-Customer-Id": "cust_today_1"})
    client.get("/api/v1/usage/c1?tier=free", headers={"X-Customer-Id": "cust_today_1"})
    client.get("/api/v1/pricing", headers={"X-Customer-Id": "cust_today_2"})

    metrics_resp = client.get("/api/v1/admin/metrics")
    assert metrics_resp.status_code == 200
    assert metrics_resp.headers["Cache-Control"] == "no-store"
    data = metrics_resp.get_json()

    # Chỉ đếm 3 request trong ngày hôm nay (không đếm event 5 ngày trước và 45 ngày trước)
    assert data["today_calls"] == 3
    # MAU 30 ngày gồm cust_today_1, cust_today_2 và cust_5d_ago (loại trừ cust_45d_ago)
    assert data["api_mau_30d"] == 3


def test_sensitive_headers_not_stored_in_events(app, client):
    secret = "sk_live_super_secret_token_999"
    client.get(
        "/api/v1/pricing",
        headers={
            "Authorization": f"Bearer {secret}",
            "X-API-Key": secret,
            "X-Customer-Id": "cust_safe",
        },
    )

    session_factory = app.extensions["db_session_factory"]
    with session_factory() as db:
        row = db.query(ApiEvent).one()

    serialized = f"{row.customer_id}|{row.endpoint}|{row.status}|{row.latency_ms}"
    assert secret not in serialized
    assert row.customer_id == "cust_safe"
