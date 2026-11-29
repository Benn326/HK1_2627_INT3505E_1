import os
import jwt
from flask import jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman

ALLOWED_STATUSES = {"pending", "processing", "completed"}


def load_config():
    jwt_secret = os.environ["JWT_SECRET"]
    database_url = os.environ["DATABASE_URL"]
    redis_url = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379")
    force_https = os.environ.get("FORCE_HTTPS", "false").lower() == "true"
    db_path = database_url.replace("sqlite:///", "", 1)
    return {
        "JWT_SECRET": jwt_secret,
        "DB_PATH": db_path,
        "REDIS_URL": redis_url,
        "FORCE_HTTPS": force_https,
    }


def apply_security_headers(app, force_https: bool):
    Talisman(
        app,
        force_https=force_https,
        strict_transport_security=True,
        frame_options="DENY",
        content_security_policy={"default-src": "'none'"},
    )

    @app.after_request
    def add_extra_headers(resp):
        resp.cache_control.no_store = True
        resp.headers.pop("Server", None)
        return resp


def create_limiter(app, jwt_secret: str, redis_url: str) -> Limiter:
    def client_key():
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            try:
                claims = jwt.decode(
                    auth[7:],
                    jwt_secret,
                    algorithms=["HS256"],
                    options={"require": ["sub", "exp"]},
                )
                return "u:" + str(claims["sub"])
            except (jwt.PyJWTError, KeyError):
                pass
        return "ip:" + get_remote_address()

    limiter = Limiter(
        client_key,
        app=app,
        storage_uri=redis_url,
        headers_enabled=True,
    )

    @app.errorhandler(429)
    def too_many(e):
        return jsonify(err="too many requests"), 429

    return limiter


def validate_order_payload(body, partial=False):
    if not isinstance(body, dict):
        return None, "request body must be a JSON object"

    cleaned = {}
    if not partial or "item_name" in body:
        item_name = body.get("item_name")
        if not isinstance(item_name, str) or not 1 <= len(item_name.strip()) <= 64:
            return None, "invalid item_name (1-64 chars)"
        cleaned["item_name"] = item_name.strip()

    if "status" in body:
        status = body.get("status")
        if not isinstance(status, str) or status not in ALLOWED_STATUSES:
            return None, "invalid status (pending|processing|completed)"
        cleaned["status"] = status
    elif not partial:
        cleaned["status"] = "pending"

    if partial and not cleaned:
        return None, "no valid fields to update"

    return cleaned, None
