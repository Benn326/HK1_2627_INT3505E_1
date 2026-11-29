# Lab 2: Bảo vệ Flask API với 4 lớp bảo mật (`app_secure.py`)

---

## 1. Demo API

### 1.1. Thiếu token → `HTTP 401`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"name\":\"book\"}' http://127.0.0.1:5000/items
```

**Request:**
```http
POST /items
Content-Type: application/json

{
  "name": "book"
}
```

**Response:**
- **Status:** `HTTP 401 Unauthorized`
- **Security Headers (Flask-Talisman):** `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`

```json
{
  "err": "missing token"
}
```

![Demo POST /items thiếu token trả 401](./image/p1.png)

### 1.2. Token sai chữ ký hoặc hết hạn → `HTTP 401`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Authorization: Bearer $EXPIRED_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"book\"}' http://127.0.0.1:5000/items
curl.exe -i -X POST -H "Authorization: Bearer $WRONG_SIG_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"book\"}' http://127.0.0.1:5000/items
```

**Expected Response:**
- **Status:** `HTTP 401 Unauthorized`

```json
{
  "err": "invalid token"
}
```

![Demo POST /items token hết hạn hoặc sai chữ ký trả 401](./image/p2.png)

### 1.3. Token hợp lệ và input hợp lệ → `HTTP 201` (lưu SQLite DB thật)

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Authorization: Bearer $VALID_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"book\"}' http://127.0.0.1:5000/items
```

**Request:**
```http
POST /items
Authorization: Bearer <VALID_TOKEN>
Content-Type: application/json

{
  "name": "book"
}
```

**Response:**
- **Status:** `HTTP 201 Created`
- **Headers:** `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `X-RateLimit-Limit: 10`, `X-RateLimit-Remaining: ...`

```json
{
  "id": 1,
  "name": "book",
  "owner": "user_1"
}
```

![Demo POST /items token hợp lệ và input hợp lệ trả 201](./image/p3.png)

### 1.4. Input không hợp lệ (`name` rỗng hoặc > 64 ký tự) → `HTTP 400`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Authorization: Bearer $VALID_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"\"}' http://127.0.0.1:5000/items
```

**Expected Response:**
- **Status:** `HTTP 400 Bad Request`

```json
{
  "err": "invalid name"
}
```

![Demo POST /items input không hợp lệ trả 400](./image/p4.png)

### 1.5. Vượt giới hạn rate limit (10 request/phút cùng key) → `HTTP 429`

**Lệnh thực thi (PowerShell):**
```powershell
1..11 | ForEach-Object {
  $code = curl.exe -s -o NUL -w "%{http_code}" -X POST -H "Authorization: Bearer $VALID_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"item\"}' http://127.0.0.1:5000/items
  Write-Host "Req $_ -> HTTP $code"
}
curl.exe -i -X POST -H "Authorization: Bearer $VALID_TOKEN" -H "Content-Type: application/json" -d '{\"name\":\"item\"}' http://127.0.0.1:5000/items
```

**Expected Response:**
- **Status:** `HTTP 429 Too Many Requests`
- **Headers:** `X-RateLimit-Limit: 10`, `X-RateLimit-Remaining: 0`, `Retry-After: ...`

```json
{
  "err": "too many requests"
}
```

![Demo vượt rate limit 10/phút trả 429](./image/p5.png)

### 1.6. Kiểm tra Security Headers (Local HTTP & cấu hình Production HTTPS)

- **Local (`FORCE_HTTPS=false`):** Response có đầy đủ `Content-Security-Policy: default-src 'none'`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store` và ẩn header `Server`.
- **Production (`FORCE_HTTPS=true`):** `Talisman` tự động chuyển hướng HTTP → HTTPS (`302`) và đính kèm `Strict-Transport-Security: max-age=31536000; includeSubDomains` trên kết nối HTTPS.

![Kiểm tra security headers của Flask-Talisman](./image/p6.png)
