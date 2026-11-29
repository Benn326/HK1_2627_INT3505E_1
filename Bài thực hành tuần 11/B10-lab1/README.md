# Lab 1: CI/CD Pipeline cho Flask API (Docker + GitHub Actions + GHCR)

---

## 1. Demo kiểm thử và triển khai

### 1.1. Chạy unit test với `pytest`

**Lệnh thực thi (PowerShell):**
```powershell
pytest -v
```

**Expected Output:**
```text
test_app.py::test_healthz PASSED                                         [ 50%]
test_app.py::test_readyz PASSED                                          [100%]

2 passed
```

![Kết quả chạy pytest](./image/p1.png)

### 1.2. Build Docker image (multi-stage, Gunicorn, non-root user)

**Lệnh thực thi (PowerShell):**
```powershell
$SHA = git rev-parse --short HEAD
docker build -t "b10-lab1:$SHA" .
```

**Expected Output:**
- Stage `build` cài dependencies từ `requirements.txt` vào `/opt/venv`.
- Stage runtime copy `/opt/venv`, chạy dưới `USER 65532:65532` và `CMD ["gunicorn", "-b", "0.0.0.0:8000", "app:app"]`.
- Build thành công với tag theo Git SHA (`b10-lab1:<git_sha>`).

![Kết quả docker build](./image/p2.png)

### 1.3. Chạy container và kiểm tra trạng thái

**Lệnh thực thi (PowerShell):**
```powershell
docker run -d --name b10-api -p 8000:8000 "b10-lab1:$SHA"
docker ps --filter "name=b10-api"
```

**Expected Output:**
- Container `b10-api` có trạng thái `Up ...` và ánh xạ cổng `0.0.0.0:8000->8000/tcp`.

![Container đang chạy với docker ps](./image/p3.png)

### 1.4. Kiểm tra endpoint `GET /healthz` bằng `curl`

**Lệnh thực thi (PowerShell):**
```powershell
curl.exe -i http://127.0.0.1:8000/healthz
```

**Request:**
```http
GET /healthz
```

**Response:**
- **Status:** `HTTP 200 OK`

```json
{
  "status": "ok"
}
```

![Demo GET /healthz](./image/p4.png)

### 1.5. Kết quả GitHub Actions và GHCR

Sau khi commit và push lên nhánh `main`, workflow [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml) tự động chạy các job `test` → `publish` → `deploy`:
- Job `test`: cài `requirements.txt` và chạy `pytest -q` trong `Bài thực hành tuần 11/B10-lab1`.
- Job `publish`: build image từ `Dockerfile` và push lên `ghcr.io/<owner>/<repo>:<git_sha>`.

![Kết quả GitHub Actions workflow ci-cd](./image/p5.png)

![Docker image trên GHCR được tag theo Git SHA](./image/p6.png)

---

## 2. Cấu hình Deploy VM Ubuntu & Phạm vi thực tế

- **Workflow:** `.github/workflows/ci.yml` sử dụng GitHub Secrets (`PROD_HOST`, `PROD_USER`, `SSH_KEY`) để SSH vào VM Ubuntu và gọi `/opt/api/deploy.sh ${{ github.sha }}` (không hardcode thông tin đăng nhập).
- **Script deploy (`deploy.sh`):** Pull image theo Git SHA từ GHCR, lưu lại image cũ, khởi chạy container mới trên cổng `8000`, kiểm tra readiness tại `GET /readyz` (tối đa 10 lần) và tự động rollback về image cũ nếu readiness không đạt.
- **Phần chưa chạy thực tế:** Bước SSH deploy lên VM Ubuntu chưa chạy thực tế do chưa có máy chủ VM Ubuntu; khi `PROD_HOST` secret chưa được cấu hình, job `deploy` sẽ ghi thông báo bỏ qua bước SSH thay vì gây lỗi pipeline. Các bước `pytest`, `docker build`, `docker run`, `GET /healthz`, GitHub Actions (`test`, `publish`) và GHCR được demo thực tế bằng Docker local và GitHub.
