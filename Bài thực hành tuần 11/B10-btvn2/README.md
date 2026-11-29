# BTVN 2: Áp dụng 4 lớp bảo vệ cho Orders API (Auth + CRUD từ Buổi 6)

---

## 1. Demo API

API kế thừa cơ chế xác thực JWT, RBAC (`require_roles`), Scopes (`require_scopes`) và chống BOLA (`user_owns_resource`) từ **Bài thực hành tuần 6**, đồng thời tái sử dụng 4 lớp bảo vệ của Lab 02 (`security.py`): biến môi trường, `Flask-Talisman`, `Flask-Limiter` + Redis và input validation.

### 1.1. Lấy JWT token cho `user_1` và kiểm tra security headers

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:5001/api/auth/token/1
```

**Response:**
- **Status:** `HTTP 200 OK`
- **Headers:** `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`, `X-RateLimit-Limit: 5`

![Demo lấy JWT token và kiểm tra security headers](./image/p1.png)

### 1.2. Thiếu token khi gọi `GET /api/orders` → `HTTP 401`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:5001/api/orders
```

**Expected Response:**
- **Status:** `HTTP 401 Unauthorized`

```json
{
  "err": "missing token"
}
```

![Demo GET /api/orders thiếu token trả 401](./image/p2.png)

### 1.3. Tạo đơn hàng hợp lệ (`POST /api/orders`) → `HTTP 201`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Authorization: Bearer $TOKEN_U1" -H "Content-Type: application/json" -d '{\"item_name\":\"Logitech_MX\",\"status\":\"pending\"}' http://127.0.0.1:5001/api/orders
```

**Response:**
- **Status:** `HTTP 201 Created`

```json
{
  "id": 203,
  "item_name": "Logitech_MX",
  "owner_id": 1,
  "status": "pending"
}
```

![Demo POST /api/orders hợp lệ trả 201](./image/p3.png)

### 1.4. Input validation thất bại (`item_name` rỗng / `status` sai) → `HTTP 400`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Authorization: Bearer $TOKEN_U1" -H "Content-Type: application/json" -d '{\"item_name\":\"\",\"status\":\"invalid\"}' http://127.0.0.1:5001/api/orders
```

**Expected Response:**
- **Status:** `HTTP 400 Bad Request`

```json
{
  "err": "invalid item_name (1-64 chars)"
}
```

![Demo POST /api/orders input không hợp lệ trả 400](./image/p4.png)

### 1.5. Chống BOLA: `user_1` xóa đơn hàng `202` của `user_2` → `HTTP 403`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X DELETE -H "Authorization: Bearer $TOKEN_U1" http://127.0.0.1:5001/api/orders/202
```

**Expected Response:**
- **Status:** `HTTP 403 Forbidden`

```json
{
  "error": "forbidden",
  "message": "BOLA Violated: Bạn không có quyền thao tác trên tài nguyên của người khác."
}
```

![Demo chống BOLA trả 403](./image/p5.png)

### 1.6. Vượt giới hạn rate limit (5 req/phút cho auth endpoint hoặc 10 req/phút cho `/api/orders`) → `HTTP 429`

**Lệnh thực thi (PowerShell):**
```powershell
1..6 | ForEach-Object {
  $code = curl.exe -s -o NUL -w "%{http_code}" http://127.0.0.1:5001/api/auth/token/1
  Write-Host "Req $_ -> HTTP $code"
}
curl.exe -i http://127.0.0.1:5001/api/auth/token/1
```

**Expected Response:**
- **Status:** `HTTP 429 Too Many Requests`
- **Headers:** `X-RateLimit-Limit: 5`, `X-RateLimit-Remaining: 0`, `Retry-After: ...`

```json
{
  "err": "too many requests"
}
```

![Demo vượt rate limit trả 429](./image/p6.png)
