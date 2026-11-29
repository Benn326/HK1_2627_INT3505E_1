# Lab 4: Blue-Green Routing cho POST /orders

---

## 1. Demo API

### 1.1. Định tuyến theo Cohort (`X-Cohort: beta` → `v2`)

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -H "X-Cohort: beta" -d '{\"account_id\":\"any\"}' http://127.0.0.1:5000/orders
```

**Request:**
```http
POST /orders
Content-Type: application/json
X-Cohort: beta

{
  "account_id": "any"
}
```

**Response:**
- **Status:** `HTTP 201 Created`
- **Header:** `X-Order-Handler: v2`

```json
{
  "account_id": "any",
  "handler": "v2",
  "order_id": "ord_2001",
  "status": "confirmed"
}
```

![Demo POST /orders với header X-Cohort: beta](./image/p1.png)

### 1.2. Định tuyến theo Account allow-list (`acct_42` → `v2`)

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"account_id\":\"acct_42\"}' http://127.0.0.1:5000/orders
```

**Request:**
```http
POST /orders
Content-Type: application/json

{
  "account_id": "acct_42"
}
```

**Response:**
- **Status:** `HTTP 201 Created`
- **Header:** `X-Order-Handler: v2`

```json
{
  "account_id": "acct_42",
  "handler": "v2",
  "order_id": "ord_2001",
  "status": "confirmed"
}
```

![Demo POST /orders với account allow-list acct_42](./image/p2.png)

### 1.3. Account thường ngoài bucket 5% (`acct_1` với `V2_PERCENT=5` → `v1`)

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"account_id\":\"acct_1\"}' http://127.0.0.1:5000/orders
```

**Request:**
```http
POST /orders
Content-Type: application/json

{
  "account_id": "acct_1"
}
```

**Response:**
- **Status:** `HTTP 200 OK`
- **Header:** `X-Order-Handler: v1`

```json
{
  "account_id": "acct_1",
  "handler": "v1",
  "order_id": "ord_1001",
  "status": "created"
}
```

![Demo POST /orders với acct_1 rơi vào v1 khi V2_PERCENT=5](./image/p3.png)

### 1.4. Account thường trong bucket 5% (`acct_72` với `V2_PERCENT=5` → `v2`)

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"account_id\":\"acct_72\"}' http://127.0.0.1:5000/orders
```

**Request:**
```http
POST /orders
Content-Type: application/json

{
  "account_id": "acct_72"
}
```

**Response:**
- **Status:** `HTTP 201 Created`
- **Header:** `X-Order-Handler: v2`

```json
{
  "account_id": "acct_72",
  "handler": "v2",
  "order_id": "ord_2001",
  "status": "confirmed"
}
```

![Demo POST /orders với acct_72 rơi vào bucket 5% sang v2](./image/p4.png)

### 1.5. Chuyển tỷ lệ `V2_PERCENT` lên `100%` (`acct_1` → `v2`)

**Khởi động lại server với `V2_PERCENT=100` (Terminal 1 — PowerShell):**
```powershell
$env:V2_PERCENT="100"
python app.py
```

**Lệnh thực thi (Terminal 2 — PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"account_id\":\"acct_1\"}' http://127.0.0.1:5000/orders
```

**Request:**
```http
POST /orders
Content-Type: application/json

{
  "account_id": "acct_1"
}
```

**Response:**
- **Status:** `HTTP 201 Created`
- **Header:** `X-Order-Handler: v2`

```json
{
  "account_id": "acct_1",
  "handler": "v2",
  "order_id": "ord_2001",
  "status": "confirmed"
}
```

![Demo POST /orders với acct_1 khi tăng V2_PERCENT=100](./image/p5.png)
