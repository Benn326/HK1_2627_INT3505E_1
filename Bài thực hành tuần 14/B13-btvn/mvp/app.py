import hashlib
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from sqlalchemy import Column, DateTime, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from analytics import install_analytics, query_metrics
from auth import init_auth_tables, require_api_key, seed_default_keys

BASE_DIR = Path(__file__).resolve().parent
Base = declarative_base()


def configure_console_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Product(Base):
    __tablename__ = "products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sku = Column(String(32), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    description = Column(String(255), nullable=False, default="")
    price_cents = Column(Integer, nullable=False)
    qty_in_stock = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utc_now_naive)
    updated_at = Column(DateTime, nullable=False, default=utc_now_naive)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "sku": self.sku,
            "name": self.name,
            "description": self.description,
            "price_cents": self.price_cents,
            "qty_in_stock": self.qty_in_stock,
        }


def _seed_products(session_factory) -> None:
    now = utc_now_naive()
    with session_factory() as db:
        if db.query(Product).count() == 0:
            db.add_all(
                [
                    Product(
                        sku="SP-KB-001",
                        name="Mechanical Keyboard",
                        description="Bàn phím cơ không dây 75%",
                        price_cents=350_000,
                        qty_in_stock=10,
                        created_at=now,
                        updated_at=now,
                    ),
                    Product(
                        sku="SP-MS-002",
                        name="Wireless Mouse",
                        description="Chuột không dây cảm biến quang học",
                        price_cents=180_000,
                        qty_in_stock=25,
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            db.commit()


def _rate_limit_key() -> str:
    raw_key = (request.headers.get("X-API-Key") or "").strip()
    if raw_key:
        return "key:" + hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
    return "ip:" + get_remote_address()


def create_app(
    db_url: Optional[str] = None,
    seed: bool = True,
    rate_limit: Optional[str] = None,
) -> Flask:
    configure_console_utf8()

    target_db = db_url or os.getenv("DATABASE_URL") or f"sqlite:///{BASE_DIR / 'mvp.db'}"
    connect_args = {"check_same_thread": False} if target_db.startswith("sqlite") else {}
    engine = create_engine(target_db, connect_args=connect_args)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    Base.metadata.create_all(bind=engine)
    init_auth_tables(engine)
    if seed:
        seed_default_keys(SessionLocal)
        _seed_products(SessionLocal)

    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.json.compact = False

    app.extensions["db_engine"] = engine
    app.extensions["db_session_factory"] = SessionLocal

    install_analytics(app, SessionLocal, engine)

    effective_limit = rate_limit or os.getenv("RATE_LIMIT", "10 per minute")
    limiter = Limiter(
        key_func=_rate_limit_key,
        app=app,
        storage_uri="memory://",
        headers_enabled=True,
        default_limits=[effective_limit],
    )

    @app.errorhandler(429)
    def handle_rate_limit(e):
        return (
            jsonify(
                {
                    "error": {
                        "code": "rate_limit_exceeded",
                        "message": "Vượt quá giới hạn số request cho phép.",
                    }
                }
            ),
            429,
        )

    @app.get("/health")
    @limiter.exempt
    def health():
        return jsonify({"status": "ok"}), 200

    @app.get("/api/v1/products")
    @require_api_key(SessionLocal, required_scope="products:read")
    def list_products():
        try:
            page = max(1, int(request.args.get("page", 1)))
            size = min(100, max(1, int(request.args.get("size", 20))))
        except ValueError:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Tham số page và size phải là số nguyên dương.",
                        }
                    }
                ),
                400,
            )

        q = (request.args.get("q") or "").strip()
        with SessionLocal() as db:
            query = db.query(Product)
            if q:
                query = query.filter(Product.name.ilike(f"%{q}%"))
            total = query.count()
            rows = (
                query.order_by(Product.id.asc())
                .offset((page - 1) * size)
                .limit(size)
                .all()
            )

        return (
            jsonify(
                {
                    "items": [r.to_dict() for r in rows],
                    "page": page,
                    "size": size,
                    "total": total,
                }
            ),
            200,
        )

    @app.post("/api/v1/products")
    @require_api_key(SessionLocal, required_scope="products:write")
    def create_product():
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Body phải là đối tượng JSON hợp lệ.",
                        }
                    }
                ),
                400,
            )

        sku = body.get("sku")
        name = body.get("name")
        description = body.get("description", "")
        price_cents = body.get("price_cents")
        qty_in_stock = body.get("qty_in_stock", 0)

        if not isinstance(sku, str) or not (3 <= len(sku.strip()) <= 32):
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Trường 'sku' phải dài từ 3 đến 32 ký tự.",
                        }
                    }
                ),
                400,
            )
        if not isinstance(name, str) or not (1 <= len(name.strip()) <= 120):
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Trường 'name' không được rỗng (tối đa 120 ký tự).",
                        }
                    }
                ),
                400,
            )
        if isinstance(price_cents, bool) or not isinstance(price_cents, int) or price_cents < 0:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Trường 'price_cents' phải là số nguyên >= 0.",
                        }
                    }
                ),
                400,
            )
        if isinstance(qty_in_stock, bool) or not isinstance(qty_in_stock, int) or qty_in_stock < 0:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Trường 'qty_in_stock' phải là số nguyên >= 0.",
                        }
                    }
                ),
                400,
            )

        sku_clean = sku.strip()
        now = utc_now_naive()
        with SessionLocal() as db:
            existing = db.query(Product).filter(Product.sku == sku_clean).first()
            if existing is not None:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "conflict",
                                "message": f"SKU '{sku_clean}' đã tồn tại.",
                            }
                        }
                    ),
                    409,
                )

            item = Product(
                sku=sku_clean,
                name=name.strip(),
                description=str(description)[:255],
                price_cents=price_cents,
                qty_in_stock=qty_in_stock,
                created_at=now,
                updated_at=now,
            )
            db.add(item)
            db.commit()
            db.refresh(item)
            result = item.to_dict()

        return jsonify(result), 201

    @app.get("/api/v1/products/<int:product_id>")
    @require_api_key(SessionLocal, required_scope="products:read")
    def get_product(product_id: int):
        with SessionLocal() as db:
            item = db.get(Product, product_id)
            if item is None:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "not_found",
                                "message": f"Không tìm thấy sản phẩm id={product_id}.",
                            }
                        }
                    ),
                    404,
                )
            return jsonify(item.to_dict()), 200

    @app.post("/api/v1/products/<int:product_id>/reserve")
    @require_api_key(SessionLocal, required_scope="products:write")
    def reserve_product(product_id: int):
        body = request.get_json(silent=True) or {}
        qty = body.get("qty") if isinstance(body, dict) else None
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
            return (
                jsonify(
                    {
                        "error": {
                            "code": "validation_error",
                            "message": "Trường 'qty' phải là số nguyên >= 1.",
                        }
                    }
                ),
                400,
            )

        with SessionLocal() as db:
            item = db.get(Product, product_id)
            if item is None:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "not_found",
                                "message": f"Không tìm thấy sản phẩm id={product_id}.",
                            }
                        }
                    ),
                    404,
                )
            if item.qty_in_stock < qty:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "out_of_stock",
                                "message": f"Chỉ còn {item.qty_in_stock} sản phẩm trong kho.",
                            }
                        }
                    ),
                    409,
                )
            item.qty_in_stock -= qty
            item.updated_at = utc_now_naive()
            db.commit()
            db.refresh(item)
            result = item.to_dict()

        return jsonify(result), 200

    @app.get("/api/v1/admin/metrics")
    @limiter.exempt
    @require_api_key(SessionLocal, required_scope="admin:metrics")
    def admin_metrics():
        metrics = query_metrics(SessionLocal)
        with SessionLocal() as db:
            total_products = db.query(Product).count()
            low_stock_products = db.query(Product).filter(Product.qty_in_stock < 5).count()

        metrics["total_products"] = int(total_products)
        metrics["low_stock_products"] = int(low_stock_products)
        resp = jsonify(metrics)
        resp.headers["Cache-Control"] = "no-store"
        return resp, 200

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5002")), debug=False)
