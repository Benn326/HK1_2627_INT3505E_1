import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request

from webhook_utils import (
    DEFAULT_WEBHOOK_SECRET,
    HEADER_ATTEMPT,
    HEADER_EVENT_ID,
    HEADER_SIGNATURE,
    HEADER_SIMULATE_FAIL_COUNT,
    HEADER_TIMESTAMP,
    configure_console_utf8,
    log_line,
    utc_now_iso,
    validate_webhook_payload,
    verify_signature,
)

configure_console_utf8()

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("RECEIVER_DB_PATH", str(BASE_DIR / "receiver.db")))
RECEIVER_HOST = os.getenv("RECEIVER_HOST", "127.0.0.1")
RECEIVER_PORT = int(os.getenv("RECEIVER_PORT", "5001"))
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", DEFAULT_WEBHOOK_SECRET)
FAIL_FIRST_ATTEMPTS = int(os.getenv("FAIL_FIRST_ATTEMPTS", "1"))
MAX_TIMESTAMP_SKEW_SECONDS = int(os.getenv("MAX_TIMESTAMP_SKEW_SECONDS", "300"))

STATUS_ACTION_MAP = {
    "paid": ("CREDIT_REVENUE", 1),
    "failed": ("RECORD_FAILURE", 0),
    "refunded": ("REFUND_REVENUE", -1),
}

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
            CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                event_type TEXT NOT NULL,
                payment_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                status TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                processed_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS orders (
                order_id TEXT PRIMARY KEY,
                payment_id TEXT NOT NULL,
                status TEXT NOT NULL,
                amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                business_apply_count INTEGER NOT NULL DEFAULT 0,
                last_occurred_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS merchant_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL UNIQUE,
                payment_id TEXT NOT NULL,
                order_id TEXT NOT NULL,
                action TEXT NOT NULL,
                delta_amount INTEGER NOT NULL,
                currency TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS simulated_failures (
                event_id TEXT PRIMARY KEY,
                fail_count INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        conn.commit()


def get_total_revenue(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COALESCE(SUM(delta_amount), 0) AS total FROM merchant_ledger").fetchone()
    return int(row["total"])


def get_order_apply_count(conn: sqlite3.Connection, order_id: str) -> int:
    row = conn.execute(
        "SELECT business_apply_count FROM orders WHERE order_id = ?",
        (order_id,),
    ).fetchone()
    return int(row["business_apply_count"]) if row else 0


@app.get("/health")
def health() -> tuple[Any, int]:
    return (
        jsonify(
            service="merchant-receiver",
            status="ok",
            port=RECEIVER_PORT,
            fail_first_attempts=FAIL_FIRST_ATTEMPTS,
            db_path=str(DB_PATH.name),
        ),
        200,
    )


@app.post("/webhooks/payment")
def receive_payment_webhook() -> tuple[Any, int]:
    raw_body = request.get_data()
    header_event_id = request.headers.get(HEADER_EVENT_ID)
    header_timestamp = request.headers.get(HEADER_TIMESTAMP)
    header_signature = request.headers.get(HEADER_SIGNATURE)
    header_attempt = request.headers.get(HEADER_ATTEMPT, "1")
    header_sim_fail = request.headers.get(HEADER_SIMULATE_FAIL_COUNT)

    log_line("RECEIVER", "=" * 68)
    log_line(
        "RECEIVER",
        f"INCOMING WEBHOOK | event_id={header_event_id or '(chưa rõ)'} | attempt={header_attempt}",
    )

    # Bước 1: Xác thực chữ ký HMAC-SHA256 và timestamp
    is_valid, err_code, err_msg, skew = verify_signature(
        raw_body=raw_body,
        timestamp_header=header_timestamp,
        signature_header=header_signature,
        secret=WEBHOOK_SECRET,
        max_skew_seconds=MAX_TIMESTAMP_SKEW_SECONDS,
    )
    if not is_valid:
        log_line(
            "RECEIVER",
            f"[AUTH FAILED] {err_code}: {err_msg} -> Từ chối, trả HTTP 401 Unauthorized",
        )
        return (
            jsonify(
                status="rejected",
                error=err_code,
                message=err_msg,
            ),
            401,
        )

    log_line(
        "RECEIVER",
        f"[AUTH OK] Xác thực chữ ký HMAC-SHA256 thành công (timestamp skew={skew}s)",
    )

    # Bước 2: Parse và validate JSON payload
    try:
        raw_json = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        log_line("RECEIVER", "[BAD REQUEST] Body không phải JSON hợp lệ -> Trả HTTP 400")
        return (
            jsonify(
                status="rejected",
                error="invalid_json",
                message="Body không phải JSON hợp lệ.",
            ),
            400,
        )

    normalized, val_err = validate_webhook_payload(raw_json, header_event_id=header_event_id)
    if val_err or normalized is None:
        log_line("RECEIVER", f"[BAD REQUEST] {val_err} -> Trả HTTP 400")
        return (
            jsonify(
                status="rejected",
                error="invalid_payload",
                message=val_err,
            ),
            400,
        )

    event_id = normalized["event_id"]
    event_type = normalized["event_type"]
    occurred_at = normalized["occurred_at"]
    data = normalized["data"]
    payment_id = data["payment_id"]
    order_id = data["order_id"]
    amount = data["amount"]
    currency = data["currency"]
    status = data["status"]

    with closing(get_db()) as conn:
        # Bước 3: Kiểm tra chống xử lý trùng theo event_id (Idempotency)
        existing = conn.execute(
            """
            SELECT event_id, event_type, payment_id, order_id, status, processed_at
            FROM processed_events
            WHERE event_id = ?
            """,
            (event_id,),
        ).fetchone()
        if existing is not None:
            total_revenue = get_total_revenue(conn)
            apply_count = get_order_apply_count(conn, order_id)
            log_line(
                "RECEIVER",
                (
                    f"[DUPLICATE] event_id={event_id} đã được xử lý lúc {existing['processed_at']} "
                    f"-> BỎ QUA nghiệp vụ (apply_count={apply_count}, "
                    f"total_revenue={total_revenue:,} {currency}) -> Trả HTTP 200 OK"
                ),
            )
            return (
                jsonify(
                    status="duplicate_ignored",
                    event_id=event_id,
                    event_type=event_type,
                    payment_id=payment_id,
                    order_id=order_id,
                    business_executed=False,
                    business_apply_count=apply_count,
                    merchant_total_revenue=total_revenue,
                    originally_processed_at=existing["processed_at"],
                    message="Sự kiện đã được xử lý trước đó; bỏ qua để đảm bảo idempotency.",
                ),
                200,
            )

        # Bước 4: Mô phỏng lỗi HTTP 500 ở lần gửi đầu tiên (hoặc theo X-Simulate-Fail-Count)
        target_fail_count = FAIL_FIRST_ATTEMPTS
        if header_sim_fail is not None:
            try:
                parsed_fail = int(header_sim_fail)
                if 0 <= parsed_fail <= 10:
                    target_fail_count = parsed_fail
            except ValueError:
                pass

        sim_row = conn.execute(
            "SELECT fail_count FROM simulated_failures WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        current_fail_count = int(sim_row["fail_count"]) if sim_row else 0

        if current_fail_count < target_fail_count:
            new_fail_count = current_fail_count + 1
            conn.execute(
                """
                INSERT INTO simulated_failures (event_id, fail_count)
                VALUES (?, ?)
                ON CONFLICT(event_id) DO UPDATE SET fail_count = excluded.fail_count
                """,
                (event_id, new_fail_count),
            )
            conn.commit()
            log_line(
                "RECEIVER",
                (
                    f"[SIMULATE 500] event_id={event_id} | type={event_type} | attempt={header_attempt} "
                    f"(fail {new_fail_count}/{target_fail_count}) -> Mô phỏng lỗi tạm thời phía Merchant, "
                    "trả HTTP 500 (KHÔNG lưu processed_events, KHÔNG chạy nghiệp vụ)"
                ),
            )
            return (
                jsonify(
                    status="error",
                    error="simulated_temporary_failure",
                    event_id=event_id,
                    event_type=event_type,
                    attempt=header_attempt,
                    simulated_fail_number=new_fail_count,
                    target_fail_count=target_fail_count,
                    message="Mô phỏng lỗi tạm thời HTTP 500 phía Merchant ở lần gửi đầu tiên.",
                ),
                500,
            )

        # Bước 5: Thực thi nghiệp vụ + lưu event_id trong CÙNG 1 transaction SQLite (atomic)
        processed_at = utc_now_iso()
        action, sign = STATUS_ACTION_MAP[status]
        delta_amount = sign * amount

        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO processed_events (
                    event_id, event_type, payment_id, order_id, status,
                    amount, currency, occurred_at, processed_at, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    processed_at,
                    raw_body.decode("utf-8"),
                ),
            )

            existing_order = conn.execute(
                "SELECT order_id, status, last_occurred_at, business_apply_count FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()

            out_of_order = False
            if existing_order is None:
                conn.execute(
                    """
                    INSERT INTO orders (
                        order_id, payment_id, status, amount, currency,
                        business_apply_count, last_occurred_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (order_id, payment_id, status, amount, currency, occurred_at, processed_at),
                )
            elif existing_order["status"] == "refunded" and status != "refunded" and occurred_at < existing_order["last_occurred_at"]:
                out_of_order = True
                log_line(
                    "RECEIVER",
                    (
                        f"[OUT-OF-ORDER] Sự kiện đến muộn event_id={event_id} ({occurred_at}) "
                        f"cũ hơn trạng thái refunded ({existing_order['last_occurred_at']}) -> Giữ nguyên trạng thái refunded"
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE orders
                    SET payment_id = ?,
                        status = ?,
                        amount = ?,
                        currency = ?,
                        business_apply_count = business_apply_count + 1,
                        last_occurred_at = ?,
                        updated_at = ?
                    WHERE order_id = ?
                    """,
                    (payment_id, status, amount, currency, occurred_at, processed_at, order_id),
                )

            if not out_of_order:
                conn.execute(
                    """
                    INSERT INTO merchant_ledger (
                        event_id, payment_id, order_id, action, delta_amount, currency, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (event_id, payment_id, order_id, action, delta_amount, currency, processed_at),
                )

            conn.commit()
        except sqlite3.IntegrityError:
            conn.rollback()
            total_revenue = get_total_revenue(conn)
            apply_count = get_order_apply_count(conn, order_id)
            log_line(
                "RECEIVER",
                f"[DUPLICATE RACE] event_id={event_id} trùng đồng thời -> Bỏ qua nghiệp vụ, trả HTTP 200 OK",
            )
            return (
                jsonify(
                    status="duplicate_ignored",
                    event_id=event_id,
                    event_type=event_type,
                    payment_id=payment_id,
                    order_id=order_id,
                    business_executed=False,
                    business_apply_count=apply_count,
                    merchant_total_revenue=total_revenue,
                    message="Sự kiện trùng đã bị chặn bởi ràng buộc UNIQUE/PRIMARY KEY.",
                ),
                200,
            )

        total_revenue = get_total_revenue(conn)
        apply_count = get_order_apply_count(conn, order_id)

    log_line(
        "RECEIVER",
        (
            f"[BUSINESS] Xử lý {event_type} | payment_id={payment_id} | order_id={order_id} "
            f"| action={action} | delta={delta_amount:+,} {currency}"
        ),
    )
    log_line(
        "RECEIVER",
        (
            f"[PROCESSED] Đã commit event_id={event_id} | apply_count={apply_count} "
            f"| total_revenue={total_revenue:,} {currency} -> Trả HTTP 200 OK"
        ),
    )

    return (
        jsonify(
            status="processed",
            event_id=event_id,
            event_type=event_type,
            payment_id=payment_id,
            order_id=order_id,
            order_status=status,
            action=action,
            delta_amount=delta_amount,
            currency=currency,
            business_executed=not out_of_order,
            business_apply_count=apply_count,
            merchant_total_revenue=total_revenue,
            processed_at=processed_at,
        ),
        200,
    )


@app.get("/merchant/state")
def merchant_state() -> tuple[Any, int]:
    with closing(get_db()) as conn:
        total_revenue = get_total_revenue(conn)
        orders = [
            dict(r)
            for r in conn.execute(
                """
                SELECT order_id, payment_id, status, amount, currency,
                       business_apply_count, last_occurred_at, updated_at
                FROM orders
                ORDER BY updated_at DESC
                """
            ).fetchall()
        ]
        ledger = [
            dict(r)
            for r in conn.execute(
                """
                SELECT id, event_id, payment_id, order_id, action, delta_amount, currency, created_at
                FROM merchant_ledger
                ORDER BY id ASC
                """
            ).fetchall()
        ]
        processed_events = [
            dict(r)
            for r in conn.execute(
                """
                SELECT event_id, event_type, payment_id, order_id, status,
                       amount, currency, occurred_at, processed_at
                FROM processed_events
                ORDER BY processed_at ASC
                """
            ).fetchall()
        ]

    return (
        jsonify(
            merchant_total_revenue=total_revenue,
            processed_events_count=len(processed_events),
            orders=orders,
            ledger=ledger,
            processed_events=processed_events,
        ),
        200,
    )


@app.post("/merchant/reset")
def reset_merchant() -> tuple[Any, int]:
    with closing(get_db()) as conn:
        conn.executescript(
            """
            DELETE FROM processed_events;
            DELETE FROM orders;
            DELETE FROM merchant_ledger;
            DELETE FROM simulated_failures;
            """
        )
        conn.commit()
    log_line("RECEIVER", "[RESET] Đã xóa toàn bộ dữ liệu trong receiver.db")
    return jsonify(status="reset_ok", message="Đã làm sạch dữ liệu Merchant."), 200


init_db()

if __name__ == "__main__":
    log_line(
        "RECEIVER",
        (
            f"Khởi động Merchant Webhook Receiver tại http://{RECEIVER_HOST}:{RECEIVER_PORT} "
            f"(DB={DB_PATH.name}, FAIL_FIRST_ATTEMPTS={FAIL_FIRST_ATTEMPTS})"
        ),
    )
    app.run(host=RECEIVER_HOST, port=RECEIVER_PORT, debug=False)
