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
