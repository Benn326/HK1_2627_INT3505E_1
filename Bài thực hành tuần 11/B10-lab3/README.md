# Lab 3 & BTVN 3: Monitoring Flask API với Prometheus và Grafana (RED Metrics)

---

## 1. Demo hệ thống Monitoring

### 1.1. Khởi chạy Docker Compose (Flask + Prometheus + Grafana)

**Lệnh thực thi (PowerShell):**
```powershell
docker compose up -d --build
docker compose ps
```

**Expected Output:**
- 3 container `b10-mon-app` (`:8000`), `b10-mon-prometheus` (`:9090`), `b10-mon-grafana` (`:3000`) đều ở trạng thái `Up`.

![Docker Compose chạy thành công](./image/p1.png)

### 1.2. Tạo request mẫu và kiểm tra endpoint `/metrics`

**Lệnh thực thi (PowerShell):**
```powershell
# Tạo traffic thật gồm POST /orders (201), GET /health (200), request chậm và lỗi 500
1..30 | ForEach-Object {
  curl.exe -s -X POST http://127.0.0.1:8000/orders | Out-Null
  curl.exe -s http://127.0.0.1:8000/health | Out-Null
  if ($_ % 5 -eq 0)  { curl.exe -s -X POST "http://127.0.0.1:8000/orders?delay=0.35" | Out-Null }
  if ($_ % 10 -eq 0) { curl.exe -s -X POST "http://127.0.0.1:8000/orders?fail=1" | Out-Null }
  Start-Sleep -Milliseconds 500
}

# Kiểm tra metrics Flask xuất ra
curl.exe -s http://127.0.0.1:8000/metrics | Select-String "flask_http_request"
```

**Expected Output:**
- Endpoint `/metrics` trả về các time-series thật: `flask_http_request_duration_seconds_bucket`, `flask_http_request_duration_seconds_count`, `flask_http_request_duration_seconds_sum`, `flask_http_request_total`.

![Endpoint /metrics trả metrics thực tế](./image/p2.png)

### 1.3. Kiểm tra Prometheus Targets trạng thái `UP`

- Mở trình duyệt: `http://127.0.0.1:9090/targets`
- Job `flask-api` (`http://app:8000/metrics`) hiển thị trạng thái **`UP`** với nhãn `env="prod"`.

![Prometheus Targets trạng thái UP](./image/p3.png)

### 1.4. Kiểm tra Alert Rule `ApiP95High` đã được nạp

- Mở trình duyệt: `http://127.0.0.1:9090/rules` (hoặc `http://127.0.0.1:9090/alerts`).
- Nhóm `flask-api-alerts` hiển thị rule **`ApiP95High`** (`p95 > 1s` trong `for: 5m`) ở trạng thái **`OK`**.

![Alert Rule ApiP95High trong Prometheus](./image/p4.png)

### 1.5. Grafana Dashboard (4 panel RED) & Xuất PNG Dashboard

- Mở trình duyệt: `http://127.0.0.1:3000` (đăng nhập `admin` / `admin`) → **Dashboards** → **`Flask API - RED Metrics`**.
- Dashboard hiển thị dữ liệu thực tế từ Prometheus trên 4 panel:
  1. **Request Rate (req/s)**
  2. **Error Rate (%)**
  3. **p95 Latency (s)**
  4. **p99 Latency (s)**
- Xuất PNG dashboard (từ Chrome/Edge: mở DevTools `F12` → `Ctrl + Shift + P` → gõ `Capture full size screenshot` → lưu thành `image/p5.png`).

![Grafana Dashboard 4 panel RED](./image/p5.png)
