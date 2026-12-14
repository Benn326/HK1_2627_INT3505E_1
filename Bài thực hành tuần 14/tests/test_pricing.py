def test_pricing_200(client):
    resp = client.get("/api/v1/pricing")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["v"] == "2026-08-31"
    assert set(data["tiers"].keys()) == {"free", "pro", "ent"}


def test_version_match(client):
    resp = client.get("/api/v1/pricing")
    assert resp.headers["X-Pricing-Version"] == "2026-08-31"


def test_free_zero(client):
    resp = client.get("/api/v1/usage/c1?tier=free")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["cid"] == "c1"
    assert data["calls"] == 2_500
    assert data["cost_usd"] == 0.0


def test_pricing_cache_and_usage_no_cache(client):
    pricing_resp = client.get("/api/v1/pricing")
    assert pricing_resp.headers["Cache-Control"] == "public, max-age=60"

    usage_resp = client.get("/api/v1/usage/c1?tier=free")
    assert usage_resp.headers["Cache-Control"] == "no-store"
    assert usage_resp.headers["X-Pricing-Version"] == "2026-08-31"


def test_over_quota_billing_free_pro_ent(client):
    free_over = client.get("/api/v1/usage/c2?tier=free").get_json()
    assert free_over["calls"] == 25_000
    assert free_over["cost_usd"] == 7.5

    pro_over = client.get("/api/v1/usage/c3?tier=pro").get_json()
    assert pro_over["calls"] == 1_200_000
    assert pro_over["cost_usd"] == 60.0

    ent_unlimited = client.get("/api/v1/usage/c3?tier=ent").get_json()
    assert ent_unlimited["cost_usd"] == 0.0


def test_invalid_tier_returns_400(client):
    resp = client.get("/api/v1/usage/c1?tier=invalid")
    assert resp.status_code == 400
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.get_json()["error"]["code"] == "invalid_tier"
