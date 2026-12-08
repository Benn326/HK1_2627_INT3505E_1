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

---

## 3. Bài tập về nhà: Phân tích GitHub REST API (Slide trang 40)

Nguồn tài liệu tham khảo chính thức: [GitHub REST API Documentation (`docs.github.com`)](https://docs.github.com/en/rest) — phiên bản `X-GitHub-Api-Version: 2022-11-28`, base URL `https://api.github.com`.

### 3.1. Các API Design Patterns đang được sử dụng trên GitHub REST API

| STT | API Design Pattern (theo slide B11-12) | Endpoint thực tế (tài liệu chính thức) | Mục đích sử dụng |
|---|---|---|---|
| 1 | **Standard Methods (CRUD lõi)** | `GET /repos/{owner}/{repo}`<br>`POST /repos/{owner}/{repo}/issues`<br>`DELETE /repos/{owner}/{repo}/issues/comments/{comment_id}` | Chuẩn hóa thao tác đọc, tạo mới, xóa theo đúng ngữ nghĩa HTTP giúp client dự đoán được hành vi. |
| 2 | **Partial Update (`PATCH`)** | `PATCH /repos/{owner}/{repo}/issues/{issue_number}`<br>`PATCH /repos/{owner}/{repo}` | Chỉ gửi các trường cần thay đổi (`title`, `state`, `body`, `labels`…), tránh bẫy ghi đè mất trường của `PUT`. |
| 3 | **Custom Methods (hành vi ngoài CRUD)** | `PUT /repos/{owner}/{repo}/pulls/{pull_number}/merge`<br>`PUT /repos/{owner}/{repo}/issues/{issue_number}/lock`<br>`POST /repos/{owner}/{repo}/actions/runs/{run_id}/rerun` | Diễn đạt rõ các động tác nghiệp vụ đặc thù (`merge`, `lock`, `rerun`) gắn trực tiếp vào tài nguyên đích thay vì nhét action vào query flag. |
| 4 | **Filtering + Pagination (`Link` header & Cursor)** | `GET /repos/{owner}/{repo}/issues?state=open&per_page=2&page=1`<br>`GET /repos/{owner}/{repo}/hooks/{hook_id}/deliveries?per_page=30&cursor={cursor}` | Thu hẹp tập dữ liệu bằng query params (`state`, `sort`) trước khi chia trang; trả header `Link` kèm con trỏ `after=...` / `cursor` để tránh lệch trang và giảm tải bộ nhớ. |
| 5 | **Resource Relationships (Nested, Cross-Reference, Association Resource)** | Nested: `GET /repos/{owner}/{repo}/issues/{issue_number}/comments`<br>Cross-reference: `owner` trong `GET /repos/{owner}/{repo}` (`owner.login`, `owner.url`)<br>Association resource: `GET/PUT/DELETE /orgs/{org}/teams/{team_slug}/memberships/{username}` | Diễn đạt quan hệ cha–con qua đường dẫn lồng nhau; nhúng gọn thông tin tham chiếu kèm URL tránh lặp toàn bộ profile; dùng tài nguyên cầu nối `memberships` khi quan hệ nhiều–nhiều mang metadata (`role`, `state`). |
| 6 | **Long-Running Operations & Rerunnable Jobs** | Operation dài: `POST /orgs/{org}/migrations` (`202 Accepted`) → poll `GET /orgs/{org}/migrations/{migration_id}`<br>Job chạy lại: `POST /repos/{owner}/{repo}/actions/workflows/{workflow_id}/dispatches` → mỗi lần chạy tạo một run tại `GET /repos/{owner}/{repo}/actions/runs/{run_id}` | Tách tác vụ tốn thời gian (xuất dữ liệu migration, chạy CI/CD workflow) khỏi một HTTP request đồng bộ; khai báo workflow một lần và kích hoạt chạy lại nhiều lần với lịch sử thực thi riêng. |
| 7 | **Event-Driven Webhook + HMAC-SHA256 & Deduplication / Rate Limiting** | Đăng ký: `POST /repos/{owner}/{repo}/hooks`<br>Gửi lại delivery: `POST /repos/{owner}/{repo}/hooks/{hook_id}/deliveries/{delivery_id}/attempts`<br>Headers gửi đến receiver: `X-GitHub-Event`, `X-Hub-Signature-256`, `X-GitHub-Delivery`<br>Rate limit & Caching: `X-RateLimit-*`, `Retry-After`, `ETag` / `If-None-Match` | Đẩy sự kiện chủ động thay cho polling; xác thực tính toàn vẹn bằng chữ ký HMAC-SHA256; dùng `X-GitHub-Delivery` (UUID duy nhất) để receiver chống xử lý trùng; bảo vệ server bằng rate limit và giảm băng thông bằng `ETag`. |

### 3.2. Kiểm chứng thực tế các Pattern trên `https://api.github.com`

**Lệnh thực thi (PowerShell):**
```powershell
# 1. Kiểm tra Filtering, Cursor/Link Pagination, ETag, RateLimit headers
curl.exe -sI -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: SOA-B11-12-Lab" "https://api.github.com/repos/octocat/Spoon-Knife/issues?state=open&per_page=2&page=1" | Select-String "^(HTTP/|ETag:|Link:|X-GitHub-Api-Version:|X-RateLimit-)"

# 2. Kiểm tra Standard GET, Selective Embedding / Cross-Reference và Nested URLs
curl.exe -s -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: SOA-B11-12-Lab" "https://api.github.com/repos/octocat/Hello-World" | ConvertFrom-Json | Select-Object id,full_name,@{N='owner_login';E={$_.owner.login}},@{N='owner_url';E={$_.owner.url}},issues_url,hooks_url,collaborators_url | Format-List
```

**Kết quả quan sát thực tế:**
- Endpoint `GET /repos/octocat/Spoon-Knife/issues?state=open&per_page=2&page=1` trả `HTTP/1.1 200 OK` kèm:
  - `Link: <https://api.github.com/repositories/1300192/issues?state=open&per_page=2&page=2&after=Y3Vyc29yOnYy...>; rel="next"` (minh chứng filtering + cursor pagination qua header `Link`).
  - `ETag: W/"..."` và bộ header `X-RateLimit-Limit: 60`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.
- Endpoint `GET /repos/octocat/Hello-World` trả về đối tượng nhúng gọn `owner` (`owner_login: octocat`, `owner_url: https://api.github.com/users/octocat`) và các liên kết tài nguyên con (`issues_url`, `hooks_url`, `collaborators_url`).

![Kiểm chứng các API Design Patterns trên GitHub REST API](./image/p7.png)

### 3.3. Anti-patterns phát hiện trên GitHub REST API và đề xuất cải thiện

#### 1. Lẫn lộn tài nguyên (Resource Conflation) tại `GET /repos/{owner}/{repo}/issues`

- **Hiện trạng (theo tài liệu chính thức & kiểm chứng thực tế):** GitHub mô hình hóa mọi Pull Request như một Issue nên `GET /repos/{owner}/{repo}/issues` trả về **lẫn cả Issue lẫn Pull Request**; client buộc phải tự kiểm tra sự tồn tại của trường `pull_request` để lọc bỏ.
- **Tác hại:** Khi gọi `?state=open&per_page=5` trên `octocat/Spoon-Knife`, cả **5/5 bản ghi trả về đều là Pull Request** (`is_pull_request = True`), khiến client cần đọc Issue nhận về `0` Issue thực sự, làm sai lệch kích thước trang (`per_page`) và vi phạm nguyên tắc tài nguyên nhất quán, dự đoán được.
- **Đề xuất cải thiện:** Tách hẳn tài nguyên tại tầng collection (`/issues` chỉ trả Issue thuần túy, `/pulls` chỉ trả Pull Request), hoặc tối thiểu hỗ trợ query param lọc phía server trước khi phân trang (ví dụ `?type=issue` / `?include_pull_requests=false`).

#### 2. Không hỗ trợ Field Mask (Over-fetching — Slide 9) tại `GET /repos/{owner}/{repo}`

- **Hiện trạng:** Khi gọi `GET /repos/octocat/Hello-World?fields=id,name`, server bỏ qua tham số `fields` và vẫn trả về đầy đủ **84 thuộc tính** (gồm hàng chục trường `*_url` ít dùng), gây lãng phí băng thông và chi phí parse JSON cho client di động hoặc script nhỏ.
- **Đề xuất cải thiện:** Hỗ trợ mẫu **Partial Retrieval / Field Mask** (ví dụ `?fields=id,name,full_name`) với danh sách trường cho phép (allow-list) để giảm kích thước payload mà không buộc mọi client phải chuyển sang GraphQL.

#### 3. Phân cấp URL quá sâu (Slide 38) và `GET` tạo tác vụ nền `202 Accepted` không có Operation ID (Slide 7 & 12)

- **Hiện trạng (tài liệu chính thức):**
  - Một số endpoint có đường dẫn lồng 4–5 cấp như `GET /repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt_number}/jobs` hoặc `PUT /orgs/{org}/teams/{team_slug}/repos/{owner}/{repo}`, phụ thuộc chặt vào cấu trúc phân cấp và tên (`owner`/`repo`/`team_slug`) có thể thay đổi.
  - Endpoint `GET /repos/{owner}/{repo}/stats/contributors` trả `HTTP 202 Accepted` với body rỗng `{}` để kích hoạt tính toán nền khi chưa có cache, nhưng không trả `operation_id` nên client chỉ biết đoán thời gian chờ rồi gọi lại `GET`.
- **Đề xuất cải thiện:**
  - Làm phẳng đường dẫn với các tài nguyên đã có định danh duy nhất (ví dụ `GET /actions/runs/{run_id}/jobs?attempt={attempt_number}`).
  - Tách thao tác tính toán nặng sang `POST /repos/{owner}/{repo}/stats:compute` trả `202 Accepted` kèm `operation_id`, sau đó cho client poll `GET /operations/{operation_id}` theo đúng mẫu Long-Running Operation.

**Lệnh kiểm chứng trực tiếp Anti-pattern 1 & 2 (PowerShell):**
```powershell
# 1. Chứng minh GET /issues?per_page=5 trả lẫn 5/5 Pull Requests (Resource Conflation)
$issues = curl.exe -s -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: SOA-B11-12-Lab" "https://api.github.com/repos/octocat/Spoon-Knife/issues?state=open&per_page=5" | ConvertFrom-Json
$issues | Select-Object number,state,@{N='is_pull_request';E={$null -ne $_.pull_request}},@{N='user';E={$_.user.login}},@{N='pull_url';E={$_.pull_request.url}} | Format-Table -AutoSize

# 2. Chứng minh GET /repos/{owner}/{repo}?fields=id,name bỏ qua Field Mask (trả đủ 84 trường - Over-fetching)
$repo = curl.exe -s -H "Accept: application/vnd.github+json" -H "X-GitHub-Api-Version: 2022-11-28" -H "User-Agent: SOA-B11-12-Lab" "https://api.github.com/repos/octocat/Hello-World?fields=id,name" | ConvertFrom-Json
Write-Host "Total fields returned even with ?fields=id,name: $(($repo.PSObject.Properties | Measure-Object).Count) fields"
```

![Kiểm chứng Anti-patterns trên GitHub REST API (Resource Conflation và Over-fetching)](./image/p8.png)
