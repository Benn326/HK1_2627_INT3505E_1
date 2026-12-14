import hashlib
from datetime import datetime, timezone
from functools import wraps
from typing import Optional

from flask import g, jsonify, request
from sqlalchemy import Boolean, Column, DateTime, Integer, String
from sqlalchemy.orm import declarative_base

AuthBase = declarative_base()

DEMO_MERCHANT_KEY = "sk_test_uetshop_merchant_001"
DEMO_ADMIN_KEY = "sk_live_uetshop_admin_001"


def hash_api_key(plain_key: str) -> str:
    return hashlib.sha256(plain_key.encode("utf-8")).hexdigest()


class ApiKeyRecord(AuthBase):
    __tablename__ = "api_keys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(String(64), nullable=False, index=True)
    key_prefix = Column(String(16), nullable=False)
    key_hash = Column(String(64), nullable=False, unique=True, index=True)
    scopes = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
    )


def init_auth_tables(engine) -> None:
    AuthBase.metadata.create_all(bind=engine)


def seed_default_keys(session_factory) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_factory() as db:
        if db.query(ApiKeyRecord).count() == 0:
            db.add_all(
                [
                    ApiKeyRecord(
                        customer_id="cust_merchant_1",
                        key_prefix="sk_test_",
                        key_hash=hash_api_key(DEMO_MERCHANT_KEY),
                        scopes="products:read,products:write",
                        is_active=True,
                        created_at=now,
                    ),
                    ApiKeyRecord(
                        customer_id="cust_admin",
                        key_prefix="sk_live_",
                        key_hash=hash_api_key(DEMO_ADMIN_KEY),
                        scopes="products:read,products:write,admin:metrics",
                        is_active=True,
                        created_at=now,
                    ),
                ]
            )
            db.commit()


def require_api_key(session_factory, required_scope: Optional[str] = None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            raw_key = (request.headers.get("X-API-Key") or "").strip()
            if not raw_key:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "missing_api_key",
                                "message": "Thiếu header X-API-Key.",
                            }
                        }
                    ),
                    401,
                )

            hashed = hash_api_key(raw_key)
            with session_factory() as db:
                rec = (
                    db.query(ApiKeyRecord)
                    .filter(ApiKeyRecord.key_hash == hashed)
                    .first()
                )

            if rec is None or not rec.is_active:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "invalid_api_key",
                                "message": "API Key không hợp lệ hoặc đã bị thu hồi.",
                            }
                        }
                    ),
                    401,
                )

            granted_scopes = {s.strip() for s in rec.scopes.split(",") if s.strip()}
            if required_scope and required_scope not in granted_scopes:
                return (
                    jsonify(
                        {
                            "error": {
                                "code": "insufficient_scope",
                                "message": "API Key không đủ quyền truy cập endpoint này.",
                            }
                        }
                    ),
                    403,
                )

            g.analytics_customer_id = rec.customer_id
            g.api_scopes = granted_scopes
            return fn(*args, **kwargs)

        return wrapper

    return decorator
