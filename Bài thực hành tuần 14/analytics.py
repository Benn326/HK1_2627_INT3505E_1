import time
from datetime import datetime, timedelta, timezone

from flask import Flask, g, jsonify, request
from sqlalchemy import Column, DateTime, Float, Integer, String, func
from sqlalchemy.orm import declarative_base

AnalyticsBase = declarative_base()

EXCLUDED_PREFIXES = ("/api/v1/admin", "/admin", "/health")


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ApiEvent(AnalyticsBase):
    __tablename__ = "api_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(String(64), index=True, nullable=False)
    endpoint = Column(String(128), index=True, nullable=False)
    status = Column(Integer, index=True, nullable=False)
    latency_ms = Column(Float, nullable=False)
    timestamp = Column(DateTime, index=True, nullable=False, default=utc_now_naive)


def query_metrics(session_factory) -> dict[str, int]:
    now = utc_now_naive()
    start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_30d = now - timedelta(days=30)

    with session_factory() as db:
        today_calls = (
            db.query(func.count(ApiEvent.id))
            .filter(ApiEvent.timestamp >= start_of_today)
            .scalar()
        )
        api_mau_30d = (
            db.query(func.count(func.distinct(ApiEvent.customer_id)))
            .filter(ApiEvent.timestamp >= cutoff_30d)
            .scalar()
        )

    return {
        "today_calls": int(today_calls or 0),
        "api_mau_30d": int(api_mau_30d or 0),
    }


def install_analytics(
    app: Flask,
    session_factory,
    engine,
    register_metrics_route: bool = True,
) -> None:
    """Gắn analytics middleware (before_request / after_request) vào Flask app."""
    AnalyticsBase.metadata.create_all(bind=engine)

    @app.before_request
    def _analytics_start_timer() -> None:
        g.analytics_t0 = time.perf_counter()

    @app.after_request
    def _analytics_record_event(response):
        if request.path.startswith(EXCLUDED_PREFIXES):
            return response

        t0 = getattr(g, "analytics_t0", None)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3) if t0 is not None else 0.0

        # Chỉ lưu định danh an toàn (customer_id), tuyệt đối không ghi API key, token hay PII
        raw_cid = getattr(g, "analytics_customer_id", None) or request.headers.get("X-Customer-Id") or "anon"
        customer_id = str(raw_cid).strip()[:64] or "anon"

        with session_factory() as db:
            db.add(
                ApiEvent(
                    customer_id=customer_id,
                    endpoint=request.endpoint or request.path,
                    status=int(response.status_code),
                    latency_ms=latency_ms,
                    timestamp=utc_now_naive(),
                )
            )
            db.commit()

        return response

    if register_metrics_route:
        @app.get("/api/v1/admin/metrics")
        def admin_metrics():
            resp = jsonify(query_metrics(session_factory))
            resp.headers["Cache-Control"] = "no-store"
            return resp, 200
