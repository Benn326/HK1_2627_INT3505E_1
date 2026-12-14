# Buổi 13: API Productization và Business Model

---

## 1. Lab 01 – Pricing & Usage API (Trang 13)

API cung cấp bảng giá 3 tier (`free`, `pro`, `ent`) kèm version header `X-Pricing-Version: 2026-08-31` và endpoint tính chi phí theo lượng request lưu trong SQLite (SQLAlchemy):

| Tier | Quota (calls) | USD / 1 000 calls vượt quota |
|---|---|---|
| `free` | `10 000` | `0.50` |
| `pro` | `1 000 000` | `0.30` |
| `ent` | `None` (không giới hạn) | `0.10` |

**Khởi chạy môi trường và API server (Terminal 1 — PowerShell):**
```powershell
cd "Bài thực hành tuần 14"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

### 1.1. Gọi Pricing API (`GET /api/v1/pricing`) và kiểm tra response headers

**Lệnh thực thi (Terminal 2 — PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:5000/api/v1/pricing
```

**Request:**
```http
GET /api/v1/pricing
```

**Response:**
- **Status:** `HTTP 200 OK`
- **Headers:** `X-Pricing-Version: 2026-08-31`, `Cache-Control: public, max-age=60`

```json
{
  "tiers": {
    "ent": [null, 0.1],
    "free": [10000, 0.5],
    "pro": [1000000, 0.3]
  },
  "v": "2026-08-31"
}
```

![Demo GET /api/v1/pricing và headers](./image/p1.png)

### 1.2. Gọi Usage API (`GET /api/v1/usage/<cid>`) — chưa vượt quota, vượt quota và tier không hợp lệ

**Lệnh thực thi (Terminal 2 — PowerShell):**
```powershell
curl.exe -i "http://127.0.0.1:5000/api/v1/usage/c1?tier=free"
curl.exe -i "http://127.0.0.1:5000/api/v1/usage/c2?tier=free"
curl.exe -i "http://127.0.0.1:5000/api/v1/usage/c1?tier=invalid"
```

**Request:**
```http
GET /api/v1/usage/c1?tier=free
GET /api/v1/usage/c2?tier=free
GET /api/v1/usage/c1?tier=invalid
```

**Response:**
- `c1?tier=free` (`2500 <= 10000`): `HTTP 200 OK`, `Cache-Control: no-store`, `cost_usd: 0.0`.
- `c2?tier=free` (`25000 > 10000`, vượt `15000` calls): `HTTP 200 OK`, `Cache-Control: no-store`, `cost_usd: 7.5`.
- `c1?tier=invalid`: `HTTP 400 Bad Request`, `Cache-Control: no-store`, `error.code: "invalid_tier"`.

![Demo GET /api/v1/usage với dưới quota, vượt quota và tier sai](./image/p2.png)

### 1.3. Kiểm thử tự động với `pytest`

**Lệnh thực thi (PowerShell):**
```powershell
.\.venv\Scripts\python.exe -m pytest -v tests/test_pricing.py
```

**Output:**
```text
tests/test_pricing.py::test_pricing_200 PASSED                           [ 16%]
tests/test_pricing.py::test_version_match PASSED                         [ 33%]
tests/test_pricing.py::test_free_zero PASSED                             [ 50%]
tests/test_pricing.py::test_pricing_cache_and_usage_no_cache PASSED      [ 66%]
tests/test_pricing.py::test_over_quota_billing_free_pro_ent PASSED       [ 83%]
tests/test_pricing.py::test_invalid_tier_returns_400 PASSED              [100%]

6 passed in 0.14s
```

![Kết quả chạy pytest Lab 01](./image/p3.png)

| Bước | Lệnh demo | Kết quả cần thấy | Nội dung cần chụp | Tên ảnh |
|---|---|---|---|---|
| 1.1 | `curl.exe -i http://127.0.0.1:5000/api/v1/pricing` | `200 OK`, `X-Pricing-Version: 2026-08-31`, `Cache-Control: public, max-age=60`, 3 tier | Request `curl.exe`, response headers và JSON bảng giá | `image/p1.png` |
| 1.2 | `curl.exe -i "http://127.0.0.1:5000/api/v1/usage/c1?tier=free"` / `c2` / `invalid` | `Cache-Control: no-store`, `c1 -> 0.0`, `c2 -> 7.5`, `invalid -> 400` | Cả 3 lệnh `curl.exe` và JSON response tương ứng | `image/p2.png` |
| 1.3 | `.\.venv\Scripts\python.exe -m pytest -v tests/test_pricing.py` | `6 passed` | Toàn bộ kết quả chạy `pytest -v` | `image/p3.png` |

---

## 2. Lab 02 – Python SDK (`uetshop_sdk` – Trang 17)

Đóng gói client gọi Pricing & Usage API thành package `uetshop-sdk` (`uetshop-sdk/pyproject.toml`, `uetshop_sdk/__init__.py`, `uetshop_sdk/client.py`):
- `UetShopClient`: dùng `requests.Session`, gắn Bearer token `Authorization: Bearer <api_key>`, kiểm tra tiền tố `sk_test_` / `sk_live_`, cấu hình `timeout` & `retries`.
- Retry tự động cho `HTTP 429` và `5xx` với **exponential backoff** (`2**i` giây), không retry lỗi `4xx` thông thường và ném `APIError(code, message, status)`.
- Method `pricing(self) -> dict[str, Any]` và `usage(self, cid: str, tier: str = "free") -> dict[str, Any]` có đầy đủ type hint.

### 2.1. Cài đặt local (`pip install -e .`) và gọi `client.pricing()`

**Lệnh thực thi (PowerShell — đảm bảo `app.py` đang chạy ở cổng `5000`):**
```powershell
cd uetshop-sdk
..\.venv\Scripts\python.exe -m pip install --no-build-isolation -e .
cd ..
.\.venv\Scripts\python.exe -c "from uetshop_sdk import UetShopClient; c = UetShopClient(api_key='sk_test_demo_01', base='http://127.0.0.1:5000'); print(c.pricing())"
```

**Output:**
```text
Successfully installed uetshop-sdk-0.1.0
{'tiers': {'ent': [None, 0.1], 'free': [10000, 0.5], 'pro': [1000000, 0.3]}, 'v': '2026-08-31'}
```

![Cài đặt local uetshop-sdk và gọi client.pricing()](./image/p4.png)

### 2.2. Kiểm tra API Key sai định dạng, lỗi `4xx` không retry và cơ chế retry `429`/`5xx`

**Lệnh thực thi (PowerShell):**
```powershell
# 1. API Key không có tiền tố sk_test_ / sk_live_ -> ValueError
.\.venv\Scripts\python.exe -c "from uetshop_sdk import UetShopClient; UetShopClient(api_key='bad_key')"

# 2. Lỗi 4xx (tier='gold') -> ném APIError ngay, không retry
.\.venv\Scripts\python.exe -c "from uetshop_sdk import APIError, UetShopClient
c = UetShopClient('sk_test_01', 'http://127.0.0.1:5000')
try:
    c.usage('c1', tier='gold')
except APIError as e:
    print(f'APIError (no retry): status={e.status}, code={e.code}, message={e.message}')"

# 3. Retry HTTP 429 -> 503 -> 200 OK với exponential backoff (1s -> 2s)
@'
import http.server, threading, time
from uetshop_sdk import UetShopClient

seq = iter([429, 503, 200])
t0 = time.perf_counter()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        code = next(seq)
        print(f"[t+{time.perf_counter()-t0:.2f}s] Server nhan request -> tra HTTP {code}")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"v":"2026-08-31","tiers":{"free":[10000,0.5]}}' if code == 200 else b'{"error":{"code":"busy","message":"retry"}}')
    def log_message(self, *a): pass

srv = http.server.HTTPServer(("127.0.0.1", 5055), H)
threading.Thread(target=lambda: [srv.handle_request() for _ in range(3)], daemon=True).start()
c2 = UetShopClient(api_key="sk_live_demo_01", base="http://127.0.0.1:5055", retries=3)
print("Ket qua sau retry:", c2.pricing())
'@ | .\.venv\Scripts\python.exe -
```

**Output:**
- Sai tiền tố key ném `ValueError: API key phải có tiền tố sk_test_ hoặc sk_live_`.
- Lỗi `400` trả `APIError (no retry): status=400, code=invalid_tier`.
- Chuỗi `429` (`t+0.01s`) → chờ `1s` → `503` (`t+1.03s`) → chờ `2s` → `200 OK` (`t+3.05s`) hoạt động đúng exponential backoff.

![Demo validate API key, 4xx APIError và exponential backoff retry](./image/p5.png)

### 2.3. Kiểm thử tự động SDK với `pytest`

**Lệnh thực thi (PowerShell):**
```powershell
.\.venv\Scripts\python.exe -m pytest -v tests/test_sdk.py
```

**Output:**
```text
tests/test_sdk.py::test_invalid_api_key_prefix_raises_value_error PASSED [ 16%]
tests/test_sdk.py::test_bearer_header_set_on_session PASSED              [ 33%]
tests/test_sdk.py::test_pricing_returns_dict_from_api PASSED             [ 50%]
tests/test_sdk.py::test_retries_on_429_and_5xx_with_exponential_backoff PASSED [ 66%]
tests/test_sdk.py::test_exhausted_retries_raises_api_error PASSED        [ 83%]
tests/test_sdk.py::test_does_not_retry_4xx_raises_api_error_immediately PASSED [100%]

6 passed in 0.16s
```

![Kết quả chạy pytest Lab 02](./image/p6.png)

| Bước | Lệnh demo | Kết quả cần thấy | Nội dung cần chụp | Tên ảnh |
|---|---|---|---|---|
| 2.1 | `pip install --no-build-isolation -e .` và `c.pricing()` | `Successfully installed uetshop-sdk-0.1.0` và dict bảng giá `2026-08-31` | Cài editable thành công và output `c.pricing()` | `image/p4.png` |
| 2.2 | Validate key sai, `c.usage('c1', tier='gold')`, retry `429 -> 503 -> 200` | `ValueError`, `APIError status=400` (không retry), và mốc thời gian backoff `~1s -> ~2s -> 200` | Output của cả 3 kịch bản kiểm tra trên PowerShell | `image/p5.png` |
| 2.3 | `.\.venv\Scripts\python.exe -m pytest -v tests/test_sdk.py` | `6 passed` | Toàn bộ kết quả chạy `pytest -v` của SDK | `image/p6.png` |

---

## 3. Lab 03 – Analytics Middleware (Trang 21)

Tích hợp `analytics.py` vào Flask API hiện tại bằng `install_analytics(app, SessionLocal, engine)`:
- Dùng hook `before_request` / `after_request` đo `latency_ms` bằng `time.perf_counter()`.
- Lưu model `ApiEvent` (`id`, `customer_id`, `endpoint`, `status`, `latency_ms`, `timestamp`) vào SQLite thông qua SQLAlchemy.
- Loại trừ `/api/v1/admin/*`, `/admin/*`, `/health` để không làm sai lệch metrics; chỉ ghi `X-Customer-Id` (mặc định `"anon"`), không lưu API Key, Bearer token hay PII.
- Endpoint `GET /api/v1/admin/metrics` tính `today_calls` (từ `00:00:00` UTC hôm nay) và `api_mau_30d` (số `customer_id` riêng biệt trong 30 ngày gần nhất).

### 3.1. Gửi request với các `X-Customer-Id` khác nhau và kiểm tra bảng `api_events` trong SQLite

**Lệnh thực thi (Terminal 2 — PowerShell, khi `app.py` đang chạy tại `:5000`):**
```powershell
curl.exe -s -H "X-Customer-Id: cust_a" http://127.0.0.1:5000/api/v1/pricing | Out-Null
curl.exe -s -H "X-Customer-Id: cust_a" "http://127.0.0.1:5000/api/v1/usage/c1?tier=free" | Out-Null
curl.exe -s -H "X-Customer-Id: cust_b" "http://127.0.0.1:5000/api/v1/usage/c2?tier=free" | Out-Null
curl.exe -s -H "X-Customer-Id: cust_c" "http://127.0.0.1:5000/api/v1/usage/c1?tier=invalid" | Out-Null
curl.exe -s -H "X-Customer-Id: ignored" http://127.0.0.1:5000/health | Out-Null

.\.venv\Scripts\python.exe -c "import sqlite3; con = sqlite3.connect('app.db'); print('\n'.join(str(r) for r in con.execute('SELECT id, customer_id, endpoint, status, round(latency_ms,3), timestamp FROM api_events')))"
```

**Output:**
- Ghi nhận đúng `4` bản ghi của `cust_a` (2 calls), `cust_b` (1 call), `cust_c` (1 call `400`) kèm `latency_ms` và `timestamp`; `/health` không bị ghi vào bảng `api_events`.

![Gửi nhiều request với X-Customer-Id và kiểm tra SQLite api_events](./image/p7.png)

### 3.2. Gọi `GET /api/v1/admin/metrics` trước và sau khi phát sinh thêm traffic từ khách hàng mới

**Lệnh thực thi (Terminal 2 — PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:5000/api/v1/admin/metrics
curl.exe -s -H "X-Customer-Id: cust_d" http://127.0.0.1:5000/api/v1/pricing | Out-Null
curl.exe -s -H "X-Customer-Id: cust_d" "http://127.0.0.1:5000/api/v1/usage/c3?tier=pro" | Out-Null
curl.exe -i http://127.0.0.1:5000/api/v1/admin/metrics
```

**Response:**
- Lần gọi đầu trả `{"api_mau_30d": 3, "today_calls": 4}`.
- Sau khi `cust_d` gửi thêm 2 request, lần gọi tiếp theo trả `{"api_mau_30d": 4, "today_calls": 6}` (chứng minh metric cập nhật đúng theo traffic thực tế và bản thân endpoint admin không tự cộng thêm lượt gọi).

![Demo GET /api/v1/admin/metrics thay đổi theo traffic mới](./image/p8.png)

### 3.3. Kiểm thử toàn bộ bộ test Lab 01 – Lab 03 bằng `pytest`

**Lệnh thực thi (PowerShell):**
```powershell
.\.venv\Scripts\python.exe -m pytest -v tests/
```

**Output:**
```text
tests/test_analytics.py::test_records_api_events_with_latency_and_customer_id PASSED [  6%]
tests/test_analytics.py::test_excludes_admin_metrics_and_health_endpoints PASSED [ 12%]
tests/test_analytics.py::test_metrics_time_windows_today_and_30d_mau PASSED [ 18%]
tests/test_analytics.py::test_sensitive_headers_not_stored_in_events PASSED [ 25%]
...
16 passed in 0.65s
```

![Kết quả chạy pytest toàn bộ Lab 01-03](./image/p9.png)

| Bước | Lệnh demo | Kết quả cần thấy | Nội dung cần chụp | Tên ảnh |
|---|---|---|---|---|
| 3.1 | Gửi request với `cust_a`, `cust_b`, `cust_c`, `/health` và truy vấn `api_events` | Có đúng 4 dòng (`cust_a`..`cust_c`), đủ 6 cột, không ghi `/health` và không lộ token | Các lệnh gửi request và kết quả truy vấn `app.db` | `image/p7.png` |
| 3.2 | `GET /api/v1/admin/metrics` trước và sau 2 request của `cust_d` | `today_calls` tăng `4 -> 6`, `api_mau_30d` tăng `3 -> 4` | Output của cả 2 lần gọi `/api/v1/admin/metrics` | `image/p8.png` |
| 3.3 | `.\.venv\Scripts\python.exe -m pytest -v tests/` | `16 passed` (gồm test kiểm chứng khung thời gian hôm nay / 30 ngày) | Kết quả chạy `pytest -v tests/` | `image/p9.png` |
