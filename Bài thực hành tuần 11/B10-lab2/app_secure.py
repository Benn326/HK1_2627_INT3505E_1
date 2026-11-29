from contextlib import closing
from functools import wraps
import os
import sqlite3
import jwt
from flask import Flask, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman

# (1) Secrets & config từ environment variables (không hardcode)
JWT_SECRET = os.environ["JWT_SECRET"]
DATABASE_URL = os.environ["DATABASE_URL"]
REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379")
FORCE_HTTPS = os.environ.get("FORCE_HTTPS", "false").lower() == "true"

DB_PATH = DATABASE_URL.replace("sqlite:///", "", 1)

app = Flask(__name__)
app.json.ensure_ascii = False
app.config["DEBUG"] = False

# (2) HTTPS / security headers
Talisman(
    app,
    force_https=FORCE_HTTPS,
    strict_transport_security=True,
    frame_options="DENY",
    content_security_policy={"default-src": "'none'"},
)


@app.after_request
def add_extra_headers(resp):
    resp.cache_control.no_store = True
    resp.headers.pop("Server", None)
    return resp


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_item(name: str, owner: str) -> int:
    with closing(sqlite3.connect(DB_PATH)) as conn:
        cur = conn.execute(
            "INSERT INTO items (name, owner) VALUES (?, ?)",
            (name, owner),
        )
        conn.commit()
        return cur.lastrowid


# (3) Rate-limit: theo user đã verify JWT hoặc IP
def client_key():
    a = request.headers.get("Authorization", "")
    if a.startswith("Bearer "):
        try:
            c = jwt.decode(
                a[7:],
                JWT_SECRET,
                algorithms=["HS256"],
                options={"require": ["sub", "exp"]},
            )
            return "u:" + str(c["sub"])
        except (jwt.PyJWTError, KeyError):
            pass
    return "ip:" + get_remote_address()


limiter = Limiter(
    client_key,
    app=app,
    storage_uri=REDIS_URL,
    headers_enabled=True,
)


@app.errorhandler(429)
def too_many(e):
    return jsonify(err="too many requests"), 429


# (4) Decorator: reject missing/invalid/expired JWT
def jwt_required(f):
    @wraps(f)
    def w(*a, **k):
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return jsonify(err="missing token"), 401
        try:
            g.user = jwt.decode(
                auth[7:],
                JWT_SECRET,
                algorithms=["HS256"],
                options={"require": ["sub", "exp"]},
            )
        except jwt.PyJWTError:
            return jsonify(err="invalid token"), 401
        return f(*a, **k)

    return w


@app.post("/items")
@limiter.limit("10/minute")
@jwt_required
def create_item():
    body = request.get_json(silent=True)
    name = body.get("name") if isinstance(body, dict) else None
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64:
        return jsonify(err="invalid name"), 400
    clean_name = name.strip()
    item_id = save_item(clean_name, str(g.user["sub"]))
    return jsonify(id=item_id, name=clean_name, owner=str(g.user["sub"])), 201


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
