import hashlib
import hmac
import json
import sys
import time
from datetime import datetime, timezone
from typing import Any

SUPPORTED_STATUSES = ("paid", "failed", "refunded")
SUPPORTED_EVENT_TYPES = {f"payment.{status}" for status in SUPPORTED_STATUSES}

DEFAULT_WEBHOOK_SECRET = "soa-b11-12-webhook-secret-demo"

HEADER_EVENT_ID = "X-Webhook-Event-Id"
HEADER_TIMESTAMP = "X-Webhook-Timestamp"
HEADER_SIGNATURE = "X-Webhook-Signature"
HEADER_ATTEMPT = "X-Webhook-Attempt"
HEADER_SIMULATE_FAIL_COUNT = "X-Simulate-Fail-Count"


def configure_console_utf8() -> None:
    """Đảm bảo in log tiếng Việt không lỗi mã hóa trên Windows PowerShell."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def log_line(service: str, message: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] [{service}] {message}", flush=True)


def serialize_payload(payload: dict[str, Any]) -> bytes:
    """Serialize JSON theo dạng chuẩn (không khoảng trắng thừa) để ký và gửi nhất quán."""
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_signature(raw_body: bytes, timestamp: str, secret: str) -> str:
    """Tính chữ ký HMAC-SHA256 cho chuỗi '{timestamp}.{raw_body}'."""
    signed_content = f"{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_signature(
    raw_body: bytes,
    timestamp_header: str | None,
    signature_header: str | None,
    secret: str,
    max_skew_seconds: int = 300,
) -> tuple[bool, str, str, int | None]:
    """Xác thực chữ ký HMAC-SHA256 (constant-time) và kiểm tra độ lệch timestamp."""
    if not signature_header:
        return False, "missing_signature", "Thiếu header X-Webhook-Signature.", None

    if not signature_header.startswith("sha256="):
        return (
            False,
            "invalid_signature_format",
            "Header X-Webhook-Signature phải có định dạng 'sha256=<hex>'.",
            None,
        )

    if not timestamp_header:
        return False, "missing_timestamp", "Thiếu header X-Webhook-Timestamp.", None

    try:
        ts = int(timestamp_header)
    except ValueError:
        return (
            False,
            "invalid_timestamp",
            "Header X-Webhook-Timestamp phải là số nguyên Unix timestamp.",
            None,
        )

    expected = compute_signature(raw_body, timestamp_header, secret)
    if not hmac.compare_digest(signature_header, expected):
        return False, "invalid_signature", "Chữ ký HMAC-SHA256 không hợp lệ.", None

    skew = abs(int(time.time()) - ts)
    if max_skew_seconds > 0 and skew > max_skew_seconds:
        return (
            False,
            "expired_timestamp",
            f"Timestamp đã quá hạn cho phép ({skew}s > {max_skew_seconds}s).",
            skew,
        )

    return True, "", "", skew


def validate_webhook_payload(
    payload: Any,
    header_event_id: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Kiểm tra cấu trúc payload webhook thanh toán."""
    if not isinstance(payload, dict):
        return None, "Payload phải là đối tượng JSON."

    event_id = payload.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip():
        return None, "Thiếu hoặc sai kiểu trường 'event_id'."

    if header_event_id and header_event_id != event_id:
        return None, "Header X-Webhook-Event-Id không khớp với 'event_id' trong body."

    event_type = payload.get("event_type")
    if not isinstance(event_type, str) or event_type not in SUPPORTED_EVENT_TYPES:
        return (
            None,
            f"Trường 'event_type' phải thuộc {sorted(SUPPORTED_EVENT_TYPES)}.",
        )

    occurred_at = payload.get("occurred_at")
    if not isinstance(occurred_at, str) or not occurred_at.strip():
        return None, "Thiếu hoặc sai kiểu trường 'occurred_at'."

    data = payload.get("data")
    if not isinstance(data, dict):
        return None, "Thiếu hoặc sai kiểu đối tượng 'data'."

    payment_id = data.get("payment_id")
    if not isinstance(payment_id, str) or not payment_id.strip():
        return None, "Thiếu hoặc sai kiểu 'data.payment_id'."

    order_id = data.get("order_id")
    if not isinstance(order_id, str) or not order_id.strip():
        return None, "Thiếu hoặc sai kiểu 'data.order_id'."

    status = data.get("status")
    if not isinstance(status, str) or status not in SUPPORTED_STATUSES:
        return None, f"Trường 'data.status' phải thuộc {list(SUPPORTED_STATUSES)}."

    expected_type = f"payment.{status}"
    if event_type != expected_type:
        return None, f"'event_type' ({event_type}) không khớp với 'data.status' ({status})."

    amount = data.get("amount")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return None, "Trường 'data.amount' phải là số nguyên dương."

    currency = data.get("currency", "VND")
    if not isinstance(currency, str) or not currency.strip():
        return None, "Trường 'data.currency' không hợp lệ."

    merchant_id = data.get("merchant_id", "mch_01")
    if not isinstance(merchant_id, str) or not merchant_id.strip():
        return None, "Trường 'data.merchant_id' không hợp lệ."

    normalized = {
        "event_id": event_id.strip(),
        "event_type": event_type,
        "occurred_at": occurred_at.strip(),
        "data": {
            "payment_id": payment_id.strip(),
            "order_id": order_id.strip(),
            "amount": amount,
            "currency": currency.strip().upper(),
            "status": status,
            "merchant_id": merchant_id.strip(),
        },
    }
    if "reason" in data and isinstance(data["reason"], str) and data["reason"].strip():
        normalized["data"]["reason"] = data["reason"].strip()

    return normalized, None
