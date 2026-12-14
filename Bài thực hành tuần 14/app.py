import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, request
from sqlalchemy import Column, DateTime, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from analytics import install_analytics

BASE_DIR = Path(__file__).resolve().parent
VERSION = "2026-08-31"
TIERS = {
    "free": (10_000, 0.50),
    "pro": (1_000_000, 0.30),
    "ent": (None, 0.10),
}

Base = declarative_base()


def configure_console_utf8() -> None:
    """Đảm bảo in log tiếng Việt không lỗi mã hóa trên Windows PowerShell."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


class CustomerUsage(Base):
    __tablename__ = "customer_usage"

    customer_id = Column(String(64), primary_key=True)
    calls = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, nullable=False)


def _seed_usage(session_factory) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    samples = [
        CustomerUsage(customer_id="c1", calls=2_500, updated_at=now),
        CustomerUsage(customer_id="c2", calls=25_000, updated_at=now),
        CustomerUsage(customer_id="c3", calls=1_200_000, updated_at=now),
    ]
    with session_factory() as db:
        if db.query(CustomerUsage).count() == 0:
            db.add_all(samples)
            db.commit()


def create_app(db_url: Optional[str] = None, seed: bool = True) -> Flask:
    configure_console_utf8()

    target_db = db_url or os.getenv("DATABASE_URL") or f"sqlite:///{BASE_DIR / 'app.db'}"
    connect_args = {"check_same_thread": False} if target_db.startswith("sqlite") else {}
    engine = create_engine(target_db, connect_args=connect_args)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    if seed:
        _seed_usage(SessionLocal)

    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.compact = False

    app.extensions["db_engine"] = engine
    app.extensions["db_session_factory"] = SessionLocal
    app.extensions["db_base"] = Base

    install_analytics(app, SessionLocal, engine, register_metrics_route=True)

    def _call_count(cid: str) -> int:
        with SessionLocal() as db:
            row = db.get(CustomerUsage, cid)
            return int(row.calls) if row is not None else 0

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.get("/api/v1/pricing")
    def get_pricing():
        resp = jsonify({"v": VERSION, "tiers": TIERS})
        resp.headers["X-Pricing-Version"] = VERSION
        resp.headers["Cache-Control"] = "public, max-age=60"
        return resp, 200

    @app.get("/api/v1/usage/<cid>")
    def get_usage(cid: str):
        tier = request.args.get("tier", "free")
        info = TIERS.get(tier)
        if info is None:
            resp = jsonify(
                {
                    "error": {
                        "code": "invalid_tier",
                        "message": "Tier không hợp lệ. Chỉ hỗ trợ: free, pro, ent.",
                    }
                }
            )
            resp.headers["X-Pricing-Version"] = VERSION
            resp.headers["Cache-Control"] = "no-store"
            return resp, 400

        q, rate = info
        calls = _call_count(cid)
        billable = 0 if q is None else max(0, calls - q)
        cost_usd = round(billable / 1000 * rate, 4)

        resp = jsonify(
            {
                "cid": cid,
                "calls": calls,
                "cost_usd": cost_usd,
                "v": VERSION,
            }
        )
        resp.headers["X-Pricing-Version"] = VERSION
        resp.headers["Cache-Control"] = "no-store"
        return resp, 200

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
