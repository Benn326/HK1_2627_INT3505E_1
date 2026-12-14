# UETShop Inventory & Catalog API (Flask MVP)

MVP API quản lý sản phẩm & giữ tồn kho (tái sử dụng schema Tuần 7, API Key băm SHA-256 Tuần 6, `Flask-Limiter` Tuần 11 và Analytics Lab 03). Demo keys mặc định:
- Merchant (`products:read,products:write`): `sk_test_uetshop_merchant_001`
- Admin (`+ admin:metrics`): `sk_live_uetshop_admin_001`

## Khởi chạy & Kiểm thử

```powershell
# Chạy từ thư mục Bài thực hành tuần 14
$env:PORT = "5002"; $env:RATE_LIMIT = "5 per minute"
.\.venv\Scripts\python.exe B13-btvn\mvp\app.py
.\.venv\Scripts\python.exe -m pytest -v B13-btvn\mvp\tests\test_mvp.py
```

## Ví dụ `curl.exe` & Expected Response

```powershell
# 1. GET list (200 OK + X-RateLimit-Remaining)
curl.exe -i -H "X-API-Key: sk_test_uetshop_merchant_001" http://127.0.0.1:5002/api/v1/products
# -> HTTP/1.1 200 OK | X-RateLimit-Remaining: 4 | {"items":[...],"page":1,"size":20,"total":2}

# 2. POST create (201 Created)
curl.exe -i -X POST -H "X-API-Key: sk_test_uetshop_merchant_001" -H "Content-Type: application/json" -d '{\"sku\":\"SP-MN-003\",\"name\":\"USB-C_Hub\",\"description\":\"Hub_6_in_1\",\"price_cents\":450000,\"qty_in_stock\":15}' http://127.0.0.1:5002/api/v1/products
# -> HTTP/1.1 201 CREATED | {"id":3,"sku":"SP-MN-003","name":"USB-C_Hub","price_cents":450000,"qty_in_stock":15}

# 3. GET by-id (200 OK)
curl.exe -i -H "X-API-Key: sk_test_uetshop_merchant_001" http://127.0.0.1:5002/api/v1/products/3
# -> HTTP/1.1 200 OK | {"id":3,"sku":"SP-MN-003",...}

# 4. Sai API Key (401) & Admin Metrics (403 với merchant / 200 với admin)
curl.exe -i -H "X-API-Key: wrong_key" http://127.0.0.1:5002/api/v1/products
# -> HTTP/1.1 401 UNAUTHORIZED | {"error":{"code":"invalid_api_key",...}}
curl.exe -i -H "X-API-Key: sk_live_uetshop_admin_001" http://127.0.0.1:5002/api/v1/admin/metrics
# -> HTTP/1.1 200 OK | {"api_mau_30d":1,"low_stock_products":0,"today_calls":3,"total_products":3}
```
