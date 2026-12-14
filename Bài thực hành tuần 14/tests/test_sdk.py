import pytest

from uetshop_sdk import APIError, UetShopClient


class _FakeResponse:
    def __init__(self, status_code: int, json_data=None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data
        self.text = text

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300

    def json(self):
        if self._json_data is None:
            raise ValueError("No JSON")
        return self._json_data


def test_invalid_api_key_prefix_raises_value_error():
    with pytest.raises(ValueError, match="sk_test_"):
        UetShopClient(api_key="bad_key_123")


def test_bearer_header_set_on_session():
    client = UetShopClient(api_key="sk_live_abc123", base="http://127.0.0.1:5000/")
    assert client.session.headers["Authorization"] == "Bearer sk_live_abc123"
    assert client.base == "http://127.0.0.1:5000"


def test_pricing_returns_dict_from_api(monkeypatch):
    client = UetShopClient(api_key="sk_test_001")
    captured = {}

    def fake_request(method, url, timeout=None, **kwargs):
        captured["method"] = method
        captured["url"] = url
        captured["timeout"] = timeout
        return _FakeResponse(200, {"v": "2026-08-31", "tiers": {"free": [10000, 0.5]}})

    monkeypatch.setattr(client.session, "request", fake_request)
    data = client.pricing()
    assert captured == {
        "method": "GET",
        "url": "http://localhost:5000/api/v1/pricing",
        "timeout": 10.0,
    }
    assert data["v"] == "2026-08-31"


def test_retries_on_429_and_5xx_with_exponential_backoff(monkeypatch):
    client = UetShopClient(api_key="sk_test_001", retries=3, timeout=5.0)
    responses = iter(
        [
            _FakeResponse(429, {"error": {"code": "rate_limit", "message": "slow down"}}),
            _FakeResponse(503, {"error": {"code": "unavailable", "message": "busy"}}),
            _FakeResponse(200, {"v": "2026-08-31", "tiers": {}}),
        ]
    )
    sleeps = []

    monkeypatch.setattr(client.session, "request", lambda *a, **kw: next(responses))
    monkeypatch.setattr("uetshop_sdk.client.time.sleep", lambda sec: sleeps.append(sec))

    result = client.pricing()
    assert result["v"] == "2026-08-31"
    assert sleeps == [1, 2]


def test_exhausted_retries_raises_api_error(monkeypatch):
    client = UetShopClient(api_key="sk_test_001", retries=3)
    sleeps = []

    monkeypatch.setattr(
        client.session,
        "request",
        lambda *a, **kw: _FakeResponse(502, text="bad gateway"),
    )
    monkeypatch.setattr("uetshop_sdk.client.time.sleep", lambda sec: sleeps.append(sec))

    with pytest.raises(APIError) as exc_info:
        client.pricing()

    assert exc_info.value.code == "max_retries"
    assert exc_info.value.status == 502
    assert sleeps == [1, 2]


def test_does_not_retry_4xx_raises_api_error_immediately(monkeypatch):
    client = UetShopClient(api_key="sk_test_001", retries=3)
    calls = []

    def fake_request(*args, **kwargs):
        calls.append(1)
        return _FakeResponse(
            400,
            {"error": {"code": "invalid_tier", "message": "Tier không hợp lệ."}},
        )

    sleeps = []
    monkeypatch.setattr(client.session, "request", fake_request)
    monkeypatch.setattr("uetshop_sdk.client.time.sleep", lambda sec: sleeps.append(sec))

    with pytest.raises(APIError) as exc_info:
        client.usage("c1", tier="gold")

    assert len(calls) == 1
    assert sleeps == []
    assert exc_info.value.status == 400
    assert exc_info.value.code == "invalid_tier"
