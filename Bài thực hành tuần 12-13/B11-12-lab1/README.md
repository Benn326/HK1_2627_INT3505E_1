# Lab 1: Webhook Payment System (Flask + SQLite + HMAC-SHA256 + Retry & Idempotency)

---

## 1. Thiết kế Webhook cho hệ thống thanh toán (Slide trang 33)

### 1.1. Thiết kế JSON payload cho sự kiện `payment.paid` (hỗ trợ `paid`, `failed`, `refunded`)

Mỗi sự kiện chuyển trạng thái thanh toán được cấp một `event_id` duy nhất (giữ nguyên qua mọi lần retry), đi kèm loại sự kiện (`event_type`), thời điểm phát sinh theo chuẩn ISO-8601 UTC (`occurred_at`) và đối tượng `data` chứa thông tin giao dịch (`payment_id`, `order_id`, `amount`, `currency`, `status`, `merchant_id`):

```json
{
  "event_id": "evt_demo_001",
  "event_type": "payment.paid",
  "occurred_at": "2026-12-08T09:30:00Z",
  "data": {
    "payment_id": "pay_1001",
    "order_id": "ord_5001",
    "amount": 250000,
    "currency": "VND",
    "status": "paid",
    "merchant_id": "mch_01"
  }
}
```

**Các trạng thái và loại sự kiện được hỗ trợ:**

| Trạng thái (`data.status`) | Loại sự kiện (`event_type`) | Hành động nghiệp vụ phía Merchant (`receiver.py`) |
|---|---|---|
| `paid` | `payment.paid` | Cập nhật đơn hàng sang `paid`, ghi sổ `CREDIT_REVENUE` (`+amount`) |
| `failed` | `payment.failed` | Cập nhật đơn hàng sang `failed`, ghi sổ `RECORD_FAILURE` (`0`) |
| `refunded` | `payment.refunded` | Cập nhật đơn hàng sang `refunded`, ghi sổ `REFUND_REVENUE` (`-amount`) |

### 1.2. Header xác thực HMAC-SHA256 và chống phát lại

Mỗi request `POST /webhooks/payment` do `sender.py` gửi đi đều đính kèm các header:

| Header | Ý nghĩa |
|---|---|
| `X-Webhook-Event-Id` | ID duy nhất của sự kiện (khớp với `event_id` trong JSON body) |
| `X-Webhook-Timestamp` | Unix timestamp (giây) tại thời điểm ký request; Receiver từ chối nếu lệch quá `300s` |
| `X-Webhook-Signature` | Chữ ký `sha256=<hex_digest>` tính bằng `HMAC-SHA256(WEBHOOK_SECRET, "{timestamp}.{raw_body}")` |
| `X-Webhook-Attempt` | Số thứ tự lần gửi (`1`, `2`, `3`, `4` hoặc `replay`) để theo dõi trên log |

Receiver kiểm tra chữ ký bằng `hmac.compare_digest` (constant-time) trước khi parse và xử lý nghiệp vụ; chữ ký sai hoặc thiếu header sẽ bị từ chối ngay với `HTTP 401 Unauthorized`.

### 1.3. Cơ chế Retry (Exponential Backoff) và Chống xử lý trùng Event ID (Idempotency)

- **Khi Merchant trả lỗi tạm thời (`HTTP 500` / `502` / `503` / `504` / `408` / `429` hoặc lỗi mạng):**
  - `sender.py` tự động retry theo **exponential backoff + jitter**: `delay = base * 2^(attempt - 1) + jitter` (mặc định `base = 1s` → khoảng chờ `~1s`, `~2s`, `~4s`), tôn trọng header `Retry-After` nếu có và giới hạn tối đa `MAX_ATTEMPTS = 4`.
  - Mọi lần retry đều **giữ nguyên `event_id` và payload gốc** (chỉ cập nhật `X-Webhook-Timestamp`, `X-Webhook-Signature` và `X-Webhook-Attempt`).
  - Các lỗi phía client/xác thực (`400`, `401`, `403`, `404`) **không retry mù quáng** mà dừng ngay và ghi nhận `failed`.
- **Khi Merchant nhận cùng một sự kiện nhiều lần (chống trùng):**
  - `receiver.py` lưu `event_id` làm `PRIMARY KEY` trong bảng `processed_events` (SQLite `receiver.db`) trong **cùng một transaction atomic (`BEGIN IMMEDIATE`)** với cập nhật bảng `orders` và `merchant_ledger`.
  - Ở lần lỗi `HTTP 500` mô phỏng ban đầu, Receiver **chưa** ghi `processed_events` và **chưa** chạy nghiệp vụ.
  - Khi nhận lại một `event_id` đã có trong `processed_events`, Receiver bỏ qua nghiệp vụ (không cộng doanh thu lần thứ hai) và trả về `HTTP 200 OK` (`status: "duplicate_ignored"`, `business_executed: false`) để Sender biết sự kiện đã hoàn tất.

---

## 2. Demo hệ thống Webhook Payment (Slide trang 34)

**Cài đặt thư viện (nếu chưa có trong môi trường Python):**
```powershell
cd "Bài thực hành tuần 12-13\B11-12-lab1"
pip install -r requirements.txt
```

### 2.1. Khởi động Receiver (`:5001`) và Sender (`:5000`), kiểm tra `GET /health`

**Terminal 1 — Khởi động Merchant Receiver (PowerShell):**
```powershell
cd "Bài thực hành tuần 12-13\B11-12-lab1"
python receiver.py
```

**Terminal 2 — Khởi động Payment Gateway Sender (PowerShell):**
```powershell
cd "Bài thực hành tuần 12-13\B11-12-lab1"
python sender.py
```

**Terminal 3 — Kiểm tra trạng thái hoạt động của 2 service (PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:5001/health
curl.exe -i http://127.0.0.1:5000/health
```

**Postman:** Import file `postman/webhook-payment.postman_collection.json` và chạy `01a - Health Check Receiver` cùng `01b - Health Check Sender`.

**Expected Response:**
- **Status:** `HTTP 200 OK` cho cả 2 service (`merchant-receiver` ở cổng `5001`, `payment-gateway-sender` ở cổng `5000`).

```json
{
  "db_path": "receiver.db",
  "fail_first_attempts": 1,
  "port": 5001,
  "service": "merchant-receiver",
  "status": "ok"
}
```

![Khởi động Receiver, Sender và kiểm tra health](./image/p1.png)

### 2.2. Gửi sự kiện `payment.paid` (Receiver trả HTTP 500 lần đầu → Sender tự động retry → HTTP 200)

**Lệnh thực thi (Terminal 3 — PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{\"event_id\":\"evt_demo_001\",\"payment_id\":\"pay_1001\",\"order_id\":\"ord_5001\",\"amount\":250000,\"currency\":\"VND\",\"status\":\"paid\",\"merchant_id\":\"mch_01\"}' http://127.0.0.1:5000/payments/events
```

**Postman:** Chạy request `02 - Trigger payment.paid (500 lần đầu -> Retry Backoff -> 200 OK)`.

**Request:**
```http
POST /payments/events
Content-Type: application/json

{
  "event_id": "evt_demo_001",
  "payment_id": "pay_1001",
  "order_id": "ord_5001",
  "amount": 250000,
  "currency": "VND",
  "status": "paid",
  "merchant_id": "mch_01"
}
```

**Response:**
- **Status:** `HTTP 200 OK`
- `attempts[0]` trả `http_status: 500` kèm `backoff_seconds: 1.109` (`base=1.0s + jitter=0.109s`).
- `attempts[1]` giữ nguyên `event_id: "evt_demo_001"`, trả `http_status: 200`, `business_executed: true`, `business_apply_count: 1`, `merchant_total_revenue: 250000`.

```json
{
  "delivery_status": "delivered",
  "event_id": "evt_demo_001",
  "event_type": "payment.paid",
  "last_http_status": 200,
  "max_attempts": 4,
  "total_attempts": 2,
  "attempts": [
    {
      "attempt": 1,
      "backoff_seconds": 1.109,
      "event_id": "evt_demo_001",
      "http_status": 500,
      "receiver_response": {
        "error": "simulated_temporary_failure",
        "event_id": "evt_demo_001",
        "status": "error"
      }
    },
    {
      "attempt": 2,
      "backoff_seconds": null,
      "event_id": "evt_demo_001",
      "http_status": 200,
      "receiver_response": {
        "action": "CREDIT_REVENUE",
        "business_apply_count": 1,
        "business_executed": true,
        "delta_amount": 250000,
        "event_id": "evt_demo_001",
        "merchant_total_revenue": 250000,
        "order_status": "paid",
        "status": "processed"
      }
    }
  ]
}
```

![Gửi sự kiện payment.paid nhận 500 lần đầu và retry thành công 200](./image/p2.png)

### 2.3. Quan sát log Terminal của Receiver và Sender (HTTP 500 → Exponential Backoff → HTTP 200)

**Expected Output trên Terminal 1 (Receiver) và Terminal 2 (Sender):**
- **Receiver:**
  - Lần 1 (`attempt=1`): `[AUTH OK]` → `[SIMULATE 500]` (KHÔNG lưu `processed_events`, KHÔNG chạy nghiệp vụ) → trả `HTTP 500`.
  - Lần 2 (`attempt=2`, cùng `event_id=evt_demo_001`): `[AUTH OK]` → `[BUSINESS] ... +250,000 VND` → `[PROCESSED] apply_count=1 | total_revenue=250,000 VND` → trả `HTTP 200 OK`.
- **Sender:**
  - `[ATTEMPT 1/4]` → `[HTTP 500]` → chờ exponential backoff (`base=1.0s + jitter`) và giữ nguyên `event_id=evt_demo_001`.
  - `[ATTEMPT 2/4]` → `[DELIVERED] Nhận HTTP 200 sau 2 lần thử`.

![Log terminal Receiver và Sender trong quá trình lỗi 500 và retry](./image/p3.png)

### 2.4. Gửi lại cùng Event ID `evt_demo_001` — chứng minh không xử lý nghiệp vụ lần thứ hai

**Lệnh thực thi (Terminal 3 — PowerShell):**
```powershell
curl.exe -i -X POST -H "Content-Type: application/json" -d '{}' http://127.0.0.1:5000/webhooks/replay/evt_demo_001
curl.exe -i http://127.0.0.1:5001/merchant/state
```

**Postman:** Chạy request `04 - Replay cùng Event ID evt_demo_001 (Chống xử lý trùng)` và `03 - Kiểm tra trạng thái Merchant (GET /merchant/state)`.

**Request:**
```http
POST /webhooks/replay/evt_demo_001
Content-Type: application/json

{}
```

**Expected Response:**
- **Status:** `HTTP 200 OK`
- Receiver trả `status: "duplicate_ignored"`, `business_executed: false`, `business_apply_count: 1`, `merchant_total_revenue: 250000` (không bị cộng thành `500000`).
- Trên terminal Receiver xuất hiện log `[DUPLICATE] event_id=evt_demo_001 đã được xử lý lúc ... -> BỎ QUA nghiệp vụ`.

```json
{
  "event_id": "evt_demo_001",
  "event_type": "payment.paid",
  "http_status": 200,
  "replayed": true,
  "receiver_response": {
    "business_apply_count": 1,
    "business_executed": false,
    "event_id": "evt_demo_001",
    "merchant_total_revenue": 250000,
    "message": "Sự kiện đã được xử lý trước đó; bỏ qua để đảm bảo idempotency.",
    "order_id": "ord_5001",
    "payment_id": "pay_1001",
    "status": "duplicate_ignored"
  }
}
```

![Gửi lại cùng Event ID và kiểm tra trạng thái Merchant chứng minh idempotency](./image/p4.png)

### 2.5. Kiểm tra webhook có chữ ký HMAC-SHA256 không hợp lệ → `HTTP 401`

**Lệnh thực thi (Terminal 3 — PowerShell):**
```powershell
$ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
curl.exe -i -X POST -H "Content-Type: application/json" -H "X-Webhook-Event-Id: evt_invalid_sig_001" -H "X-Webhook-Timestamp: $ts" -H "X-Webhook-Signature: sha256=0000000000000000000000000000000000000000000000000000000000000000" -H "X-Webhook-Attempt: 1" -d '{\"event_id\":\"evt_invalid_sig_001\",\"event_type\":\"payment.paid\",\"occurred_at\":\"2026-12-08T09:30:00Z\",\"data\":{\"payment_id\":\"pay_9999\",\"order_id\":\"ord_9999\",\"amount\":500000,\"currency\":\"VND\",\"status\":\"paid\",\"merchant_id\":\"mch_01\"}}' http://127.0.0.1:5001/webhooks/payment
```

**Postman:** Chạy request `05 - Kiểm tra chữ ký HMAC-SHA256 không hợp lệ (HTTP 401)`.

**Request:**
```http
POST /webhooks/payment
Content-Type: application/json
X-Webhook-Event-Id: evt_invalid_sig_001
X-Webhook-Timestamp: <unix_timestamp>
X-Webhook-Signature: sha256=0000000000000000000000000000000000000000000000000000000000000000
X-Webhook-Attempt: 1

{
  "event_id": "evt_invalid_sig_001",
  "event_type": "payment.paid",
  "occurred_at": "2026-12-08T09:30:00Z",
  "data": {
    "payment_id": "pay_9999",
    "order_id": "ord_9999",
    "amount": 500000,
    "currency": "VND",
    "status": "paid",
    "merchant_id": "mch_01"
  }
}
```

**Expected Response:**
- **Status:** `HTTP 401 Unauthorized`
- Trên terminal Receiver xuất hiện log `[AUTH FAILED] invalid_signature: Chữ ký HMAC-SHA256 không hợp lệ. -> Từ chối, trả HTTP 401 Unauthorized`.

```json
{
  "error": "invalid_signature",
  "message": "Chữ ký HMAC-SHA256 không hợp lệ.",
  "status": "rejected"
}
```

![Kiểm tra webhook chữ ký HMAC-SHA256 không hợp lệ trả 401](./image/p5.png)

### 2.6. Kiểm thử thêm các trạng thái `payment.failed`, `payment.refunded` và tổng hợp `GET /merchant/state`

**Lệnh thực thi (Terminal 3 — PowerShell):**
```powershell
# Sự kiện payment.failed
curl.exe -s -X POST -H "Content-Type: application/json" -d '{\"event_id\":\"evt_demo_002\",\"payment_id\":\"pay_1002\",\"order_id\":\"ord_5002\",\"amount\":150000,\"currency\":\"VND\",\"status\":\"failed\",\"reason\":\"insufficient_funds\"}' http://127.0.0.1:5000/payments/events | ConvertFrom-Json | Select-Object event_id,event_type,delivery_status,total_attempts,last_http_status | Format-Table -AutoSize

# Sự kiện payment.refunded (hoàn tiền cho đơn ord_5001)
curl.exe -s -X POST -H "Content-Type: application/json" -d '{\"event_id\":\"evt_demo_003\",\"payment_id\":\"pay_1001\",\"order_id\":\"ord_5001\",\"amount\":250000,\"currency\":\"VND\",\"status\":\"refunded\",\"reason\":\"customer_requested\"}' http://127.0.0.1:5000/payments/events | ConvertFrom-Json | Select-Object event_id,event_type,delivery_status,total_attempts,last_http_status | Format-Table -AutoSize

# Xem trạng thái tổng hợp (orders + merchant_ledger) trên Merchant
$state = curl.exe -s http://127.0.0.1:5001/merchant/state | ConvertFrom-Json
Write-Host "processed_events_count=$($state.processed_events_count) | merchant_total_revenue=$($state.merchant_total_revenue) VND"
$state.orders | Format-Table order_id,payment_id,status,amount,business_apply_count -AutoSize
$state.ledger | Format-Table id,event_id,order_id,action,delta_amount,currency -AutoSize
```

**Postman (tùy chọn):** Import `postman/webhook-payment.postman_collection.json` và chạy các request `06`, `07`, `03` để kiểm thử tương đương trên Postman.

**Response:**
- `payment.failed` (`evt_demo_002`): lỗi 500 lần đầu → retry thành công `200`, ghi sổ `RECORD_FAILURE` (`delta_amount: 0`), đơn `ord_5002` sang trạng thái `failed`.
- `payment.refunded` (`evt_demo_003`): lỗi 500 lần đầu → retry thành công `200`, ghi sổ `REFUND_REVENUE` (`delta_amount: -250000`), đơn `ord_5001` sang trạng thái `refunded`, `merchant_total_revenue` về `0 VND`.
- Tổng cộng `processed_events_count = 3` (tương ứng đúng 3 sự kiện hợp lệ `paid`, `failed`, `refunded`; sự kiện replay trùng và webhook chữ ký sai đều không làm sai lệch doanh thu).

![Kiểm thử các trạng thái payment.failed, payment.refunded và trạng thái Merchant](./image/p6.png)
