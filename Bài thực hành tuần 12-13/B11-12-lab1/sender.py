import json
import os
import random
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

import requests
from flask import Flask, jsonify, request

from webhook_utils import (
    DEFAULT_WEBHOOK_SECRET,
    HEADER_ATTEMPT,
    HEADER_EVENT_ID,
    HEADER_SIGNATURE,
    HEADER_SIMULATE_FAIL_COUNT,
    HEADER_TIMESTAMP,
    SUPPORTED_STATUSES,
    compute_signature,
    configure_console_utf8,
    log_line,
    serialize_payload,
    utc_now_iso,
)

configure_console_utf8()

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("SENDER_DB_PATH", str(BASE_DIR / "sender.db")))
SENDER_HOST = os.getenv("SENDER_HOST", "127.0.0.1")
SENDER_PORT = int(os.getenv("SENDER_PORT", "5000"))
MERCHANT_WEBHOOK_URL = os.getenv("MERCHANT_WEBHOOK_URL", "http://127.0.0.1:5001/webhooks/payment")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", DEFAULT_WEBHOOK_SECRET)
MAX_ATTEMPTS = int(os.getenv("MAX_ATTEMPTS", "4"))
BASE_BACKOFF_SECONDS = float(os.getenv("BASE_BACKOFF_SECONDS", "1.0"))
JITTER_MAX_SECONDS = float(os.getenv("JITTER_MAX_SECONDS", "0.25"))
REQUEST_TIMEOUT_SECONDS = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "5.0"))

app = Flask(__name__)
app.json.ensure_ascii = False
app.json.compact = False


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with closing(get_db()) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS webhook_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payment_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                status TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                delivery_status TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_http_status INTEGER,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS delivery_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL,
                attempt_label TEXT NOT NULL,
                target_url TEXT NOT NULL,
                http_status INTEGER,
                backoff_seconds REAL,
                response_body TEXT,
                error_message TEXT,
                sent_at TEXT NOT NULL
            );
            """
        )
        conn.commit()


def record_delivery_log(
    event_id: str,
    attempt_label: str,
    target_url: str,
    http_status: int | None,
    backoff_seconds: float | None,
    response_body: str | None,
    error_message: str | None,
) -> None:
    with closing(get_db()) as conn:
        conn.execute(
            """
            INSERT INTO delivery_logs (
                event_id, attempt_label, target_url, http_status,
                backoff_seconds, response_body, error_message, sent_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                attempt_label,
                target_url,
                http_status,
                backoff_seconds,
                response_body,
                error_message,
                utc_now_iso(),
            ),
        )
        conn.commit()


def update_event_status(
    event_id: str,
    delivery_status: str,
    attempts: int,
    last_http_status: int | None,
) -> None:
    with closing(get_db()) as conn:
        conn.execute(
            """
            UPDATE webhook_events
            SET delivery_status = ?, attempts = ?, last_http_status = ?, updated_at = ?
            WHERE event_id = ?
            """,
            (delivery_status, attempts, last_http_status, utc_now_iso(), event_id),
        )
        conn.commit()


def is_retryable_status(status_code: int) -> bool:
    """Chỉ retry lỗi tạm thời (408, 429, 5xx); không retry mù quáng các lỗi 4xx khác."""
    return status_code in (408, 429) or status_code >= 500


def compute_backoff(attempt: int, retry_after_header: str | None = None) -> tuple[float, float, float]:
    """Tính exponential backoff: base * 2^(attempt-1) + jitter, tôn trọng Retry-After nếu có."""
    base_delay = BASE_BACKOFF_SECONDS * (2 ** (attempt - 1))
    jitter = round(random.uniform(0.0, JITTER_MAX_SECONDS), 3)
    delay = round(base_delay + jitter, 3)

    if retry_after_header:
        try:
            retry_after_val = float(retry_after_header)
            if retry_after_val > delay:
                delay = round(retry_after_val, 3)
        except ValueError:
            pass

    return base_delay, jitter, delay


def build_signed_headers(
    event_id: str,
    raw_body: bytes,
    attempt_label: str,
    simulate_fail_count: int | None = None,
    tamper_signature: bool = False,
) -> dict[str, str]:
    timestamp = str(int(time.time()))
    if tamper_signature:
        signature = "sha256=invalid_signature_00000000000000000000000000000000000000000000"
    else:
        signature = compute_signature(raw_body, timestamp, WEBHOOK_SECRET)

    headers = {
        "Content-Type": "application/json; charset=utf-8",
        HEADER_EVENT_ID: event_id,
        HEADER_TIMESTAMP: timestamp,
        HEADER_SIGNATURE: signature,
        HEADER_ATTEMPT: attempt_label,
    }
    if simulate_fail_count is not None:
        headers[HEADER_SIMULATE_FAIL_COUNT] = str(simulate_fail_count)
    return headers


def deliver_with_retry(
    event_id: str,
    payload: dict[str, Any],
    raw_body: bytes,
    target_url: str,
    simulate_fail_count: int | None = None,
    tamper_signature: bool = False,
) -> dict[str, Any]:
    attempt_history: list[dict[str, Any]] = []
    final_status = "failed"
    last_http_status: int | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        headers = build_signed_headers(
            event_id=event_id,
            raw_body=raw_body,
            attempt_label=str(attempt),
            simulate_fail_count=simulate_fail_count,
            tamper_signature=tamper_signature,
        )
        log_line(
            "SENDER",
            (
                f"[ATTEMPT {attempt}/{MAX_ATTEMPTS}] POST {target_url} | event_id={event_id} "
                f"| type={payload['event_type']} | sig={headers[HEADER_SIGNATURE][:23]}..."
            ),
        )

        try:
            resp = requests.post(
                target_url,
                data=raw_body,
                headers=headers,
                timeout=REQUEST_TIMEOUT_SECONDS,
            )
            last_http_status = resp.status_code
            try:
                resp_json: Any = resp.json()
            except ValueError:
                resp_json = {"raw_text": resp.text}

            if 200 <= resp.status_code < 300:
                record_delivery_log(
                    event_id=event_id,
                    attempt_label=str(attempt),
                    target_url=target_url,
                    http_status=resp.status_code,
                    backoff_seconds=None,
                    response_body=resp.text,
                    error_message=None,
                )
                update_event_status(event_id, "delivered", attempt, resp.status_code)
                final_status = "delivered"
                attempt_history.append(
                    {
                        "attempt": attempt,
                        "event_id": event_id,
                        "http_status": resp.status_code,
                        "backoff_seconds": None,
                        "receiver_response": resp_json,
                    }
                )
                receiver_state = resp_json.get("status") if isinstance(resp_json, dict) else None
                log_line(
                    "SENDER",
                    (
                        f"[DELIVERED] Nhận HTTP {resp.status_code} sau {attempt} lần thử "
                        f"| event_id={event_id} | receiver_status={receiver_state}"
                    ),
                )
                break

            if is_retryable_status(resp.status_code):
                if attempt < MAX_ATTEMPTS:
                    base_delay, jitter, delay = compute_backoff(attempt, resp.headers.get("Retry-After"))
                    record_delivery_log(
                        event_id=event_id,
                        attempt_label=str(attempt),
                        target_url=target_url,
                        http_status=resp.status_code,
                        backoff_seconds=delay,
                        response_body=resp.text,
                        error_message=f"Retryable HTTP {resp.status_code}",
                    )
                    attempt_history.append(
                        {
                            "attempt": attempt,
                            "event_id": event_id,
                            "http_status": resp.status_code,
                            "backoff_seconds": delay,
                            "receiver_response": resp_json,
                        }
                    )
                    log_line(
                        "SENDER",
                        (
                            f"[HTTP {resp.status_code}] Lỗi tạm thời từ Receiver -> "
                            f"Chờ {delay:.3f}s (exponential backoff: base={base_delay:.1f}s + jitter={jitter:.3f}s) "
                            f"rồi retry giữ nguyên event_id={event_id}"
                        ),
                    )
                    time.sleep(delay)
                    continue

                record_delivery_log(
                    event_id=event_id,
                    attempt_label=str(attempt),
                    target_url=target_url,
                    http_status=resp.status_code,
                    backoff_seconds=None,
                    response_body=resp.text,
                    error_message=f"Exhausted retries after HTTP {resp.status_code}",
                )
                update_event_status(event_id, "failed", attempt, resp.status_code)
                attempt_history.append(
                    {
                        "attempt": attempt,
                        "event_id": event_id,
                        "http_status": resp.status_code,
                        "backoff_seconds": None,
                        "receiver_response": resp_json,
                    }
                )
                log_line(
                    "SENDER",
                    (
                        f"[EXHAUSTED] Hết giới hạn {MAX_ATTEMPTS}/{MAX_ATTEMPTS} lần thử cho "
                        f"event_id={event_id} (last HTTP {resp.status_code}) -> Đánh dấu failed"
                    ),
                )
                break

            # Lỗi 4xx không retry (400, 401, 403, 404...)
            record_delivery_log(
                event_id=event_id,
                attempt_label=str(attempt),
                target_url=target_url,
                http_status=resp.status_code,
                backoff_seconds=None,
                response_body=resp.text,
                error_message=f"Non-retryable HTTP {resp.status_code}",
            )
            update_event_status(event_id, "failed", attempt, resp.status_code)
            attempt_history.append(
                {
                    "attempt": attempt,
                    "event_id": event_id,
                    "http_status": resp.status_code,
                    "backoff_seconds": None,
                    "receiver_response": resp_json,
                }
            )
            log_line(
                "SENDER",
                (
                    f"[NO RETRY] HTTP {resp.status_code} là lỗi phía client/xác thực -> "
                    f"Dừng ngay, KHÔNG retry cho event_id={event_id}"
                ),
            )
            break

        except requests.RequestException as exc:
            last_http_status = None
            if attempt < MAX_ATTEMPTS:
                base_delay, jitter, delay = compute_backoff(attempt)
                record_delivery_log(
                    event_id=event_id,
                    attempt_label=str(attempt),
                    target_url=target_url,
                    http_status=None,
                    backoff_seconds=delay,
                    response_body=None,
                    error_message=str(exc),
                )
                attempt_history.append(
                    {
                        "attempt": attempt,
                        "event_id": event_id,
                        "http_status": None,
                        "backoff_seconds": delay,
                        "error": str(exc),
                    }
                )
                log_line(
                    "SENDER",
                    (
                        f"[NETWORK ERROR] Không kết nối được Receiver ({exc.__class__.__name__}) -> "
                        f"Chờ {delay:.3f}s (base={base_delay:.1f}s + jitter={jitter:.3f}s) "
                        f"rồi retry giữ nguyên event_id={event_id}"
                    ),
                )
                time.sleep(delay)
                continue

            record_delivery_log(
                event_id=event_id,
                attempt_label=str(attempt),
                target_url=target_url,
                http_status=None,
                backoff_seconds=None,
                response_body=None,
                error_message=str(exc),
            )
            update_event_status(event_id, "failed", attempt, None)
            attempt_history.append(
                {
                    "attempt": attempt,
                    "event_id": event_id,
                    "http_status": None,
                    "backoff_seconds": None,
                    "error": str(exc),
                }
            )
            log_line(
                "SENDER",
                f"[EXHAUSTED] Hết {MAX_ATTEMPTS}/{MAX_ATTEMPTS} lần thử do lỗi mạng cho event_id={event_id}",
            )
            break

    return {
        "event_id": event_id,
        "event_type": payload["event_type"],
        "delivery_status": final_status,
        "total_attempts": len(attempt_history),
        "max_attempts": MAX_ATTEMPTS,
        "last_http_status": last_http_status,
        "payload": payload,
        "attempts": attempt_history,
    }


@app.get("/health")
def health() -> tuple[Any, int]:
    return (
        jsonify(
            service="payment-gateway-sender",
            status="ok",
            port=SENDER_PORT,
            merchant_webhook_url=MERCHANT_WEBHOOK_URL,
            max_attempts=MAX_ATTEMPTS,
            base_backoff_seconds=BASE_BACKOFF_SECONDS,
            db_path=str(DB_PATH.name),
        ),
        200,
    )


@app.post("/payments/events")
def trigger_payment_event() -> tuple[Any, int]:
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify(error="invalid_json", message="Request body phải là JSON object."), 400

    status = str(body.get("status", "paid")).strip().lower()
    if status not in SUPPORTED_STATUSES:
        return (
            jsonify(
                error="invalid_status",
                message=f"Trạng thái không hợp lệ. Hỗ trợ: {list(SUPPORTED_STATUSES)}.",
            ),
            400,
        )

    amount = body.get("amount", 250000)
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return jsonify(error="invalid_amount", message="'amount' phải là số nguyên dương."), 400

    currency = str(body.get("currency", "VND")).strip().upper()
    payment_id = str(body.get("payment_id") or f"pay_{uuid.uuid4().hex[:8]}").strip()
    order_id = str(body.get("order_id") or f"ord_{uuid.uuid4().hex[:8]}").strip()
    merchant_id = str(body.get("merchant_id", "mch_01")).strip()
    event_id = str(body.get("event_id") or f"evt_{uuid.uuid4().hex[:12]}").strip()
    target_url = str(body.get("target_url") or MERCHANT_WEBHOOK_URL).strip()
    tamper_signature = bool(body.get("tamper_signature", False))

    simulate_fail_count: int | None = None
    if "simulate_fail_count" in body and body["simulate_fail_count"] is not None:
        raw_sim = body["simulate_fail_count"]
        if isinstance(raw_sim, bool) or not isinstance(raw_sim, int) or not (0 <= raw_sim <= 10):
            return (
                jsonify(
                    error="invalid_simulate_fail_count",
                    message="'simulate_fail_count' phải là số nguyên từ 0 đến 10.",
                ),
                400,
            )
        simulate_fail_count = raw_sim

    occurred_at = utc_now_iso()
    event_type = f"payment.{status}"
    payload: dict[str, Any] = {
        "event_id": event_id,
        "event_type": event_type,
        "occurred_at": occurred_at,
        "data": {
            "payment_id": payment_id,
            "order_id": order_id,
            "amount": amount,
            "currency": currency,
            "status": status,
            "merchant_id": merchant_id,
        },
    }
    if "reason" in body and isinstance(body["reason"], str) and body["reason"].strip():
        payload["data"]["reason"] = body["reason"].strip()

    raw_body = serialize_payload(payload)
    now_iso = utc_now_iso()

    try:
        with closing(get_db()) as conn:
            conn.execute(
                """
                INSERT INTO webhook_events (
                    event_id, event_type, payment_id, order_id, status,
                    amount, currency, occurred_at, payload_json,
                    delivery_status, attempts, last_http_status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, NULL, ?, ?)
                """,
                (
                    event_id,
                    event_type,
                    payment_id,
                    order_id,
                    status,
                    amount,
                    currency,
                    occurred_at,
                    raw_body.decode("utf-8"),
                    now_iso,
                    now_iso,
                ),
            )
            conn.commit()
    except sqlite3.IntegrityError:
        return (
            jsonify(
                error="event_id_already_exists",
                event_id=event_id,
                message=(
                    f"Event ID '{event_id}' đã tồn tại trên Sender. "
                    f"Dùng POST /webhooks/replay/{event_id} để gửi lại sự kiện này."
                ),
            ),
            409,
        )

    log_line("SENDER", "=" * 68)
    log_line(
        "SENDER",
        (
            f"NEW EVENT | event_id={event_id} | type={event_type} "
            f"| payment_id={payment_id} | order_id={order_id} | amount={amount:,} {currency}"
        ),
    )

    result = deliver_with_retry(
        event_id=event_id,
        payload=payload,
        raw_body=raw_body,
        target_url=target_url,
        simulate_fail_count=simulate_fail_count,
        tamper_signature=tamper_signature,
    )
    http_code = 200 if result["delivery_status"] == "delivered" else 502
    return jsonify(result), http_code


@app.post("/webhooks/replay/<event_id>")
def replay_event(event_id: str) -> tuple[Any, int]:
    """Gửi lại ĐÚNG sự kiện (cùng event_id và payload) để chứng minh Receiver chống trùng."""
    with closing(get_db()) as conn:
        row = conn.execute(
            "SELECT event_id, event_type, payload_json FROM webhook_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()

    if row is None:
        return (
            jsonify(
                error="event_not_found",
                event_id=event_id,
                message=f"Không tìm thấy event_id '{event_id}' trong sender.db.",
            ),
            404,
        )

    body = request.get_json(silent=True) or {}
    target_url = str(body.get("target_url") or MERCHANT_WEBHOOK_URL).strip()
    tamper_signature = bool(body.get("tamper_signature", False))
    raw_body = row["payload_json"].encode("utf-8")

    headers = build_signed_headers(
        event_id=event_id,
        raw_body=raw_body,
        attempt_label="replay",
        tamper_signature=tamper_signature,
    )

    log_line("SENDER", "=" * 68)
    log_line(
        "SENDER",
        f"[REPLAY] Gửi lại sự kiện đã xử lý | event_id={event_id} | type={row['event_type']} (giữ nguyên event_id & payload)",
    )

    try:
        resp = requests.post(
            target_url,
            data=raw_body,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        try:
            resp_json: Any = resp.json()
        except ValueError:
            resp_json = {"raw_text": resp.text}

        record_delivery_log(
            event_id=event_id,
            attempt_label="replay",
            target_url=target_url,
            http_status=resp.status_code,
            backoff_seconds=None,
            response_body=resp.text,
            error_message=None,
        )

        receiver_status = resp_json.get("status") if isinstance(resp_json, dict) else None
        business_executed = resp_json.get("business_executed") if isinstance(resp_json, dict) else None
        log_line(
            "SENDER",
            (
                f"[REPLAY RESULT] HTTP {resp.status_code} | event_id={event_id} "
                f"| receiver_status={receiver_status} | business_executed={business_executed}"
            ),
        )
        return (
            jsonify(
                replayed=True,
                event_id=event_id,
                event_type=row["event_type"],
                http_status=resp.status_code,
                receiver_response=resp_json,
            ),
            200 if 200 <= resp.status_code < 300 else resp.status_code,
        )
    except requests.RequestException as exc:
        record_delivery_log(
            event_id=event_id,
            attempt_label="replay",
            target_url=target_url,
            http_status=None,
            backoff_seconds=None,
            response_body=None,
            error_message=str(exc),
        )
        log_line("SENDER", f"[REPLAY ERROR] Không kết nối được Receiver: {exc}")
        return jsonify(error="receiver_unreachable", message=str(exc)), 502


@app.get("/webhooks/events")
def list_events() -> tuple[Any, int]:
    with closing(get_db()) as conn:
        rows = conn.execute(
            """
            SELECT event_id, event_type, payment_id, order_id, status, amount, currency,
                   delivery_status, attempts, last_http_status, occurred_at, updated_at
            FROM webhook_events
            ORDER BY created_at DESC
            """
        ).fetchall()
    return jsonify(events=[dict(r) for r in rows]), 200


@app.get("/webhooks/events/<event_id>")
def get_event_detail(event_id: str) -> tuple[Any, int]:
    with closing(get_db()) as conn:
        event_row = conn.execute(
            """
            SELECT event_id, event_type, payment_id, order_id, status, amount, currency,
                   occurred_at, payload_json, delivery_status, attempts,
                   last_http_status, created_at, updated_at
            FROM webhook_events
            WHERE event_id = ?
            """,
            (event_id,),
        ).fetchone()
        if event_row is None:
            return jsonify(error="event_not_found", event_id=event_id), 404

        logs = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, attempt_label, target_url, http_status,
                       backoff_seconds, response_body, error_message, sent_at
                FROM delivery_logs
                WHERE event_id = ?
                ORDER BY id ASC
                """,
                (event_id,),
            ).fetchall()
        ]

    event_dict = dict(event_row)
    event_dict["payload"] = json.loads(event_dict.pop("payload_json"))
    event_dict["delivery_logs"] = logs
    return jsonify(event_dict), 200


@app.post("/sender/reset")
def reset_sender() -> tuple[Any, int]:
    with closing(get_db()) as conn:
        conn.executescript(
            """
            DELETE FROM webhook_events;
            DELETE FROM delivery_logs;
            """
        )
        conn.commit()
    log_line("SENDER", "[RESET] Đã xóa toàn bộ dữ liệu trong sender.db")
    return jsonify(status="reset_ok", message="Đã làm sạch dữ liệu Sender."), 200


init_db()

if __name__ == "__main__":
    log_line(
        "SENDER",
        (
            f"Khởi động Payment Gateway Webhook Sender tại http://{SENDER_HOST}:{SENDER_PORT} "
            f"(Target={MERCHANT_WEBHOOK_URL}, MAX_ATTEMPTS={MAX_ATTEMPTS}, BASE_BACKOFF={BASE_BACKOFF_SECONDS}s)"
        ),
    )
    app.run(host=SENDER_HOST, port=SENDER_PORT, debug=False)
