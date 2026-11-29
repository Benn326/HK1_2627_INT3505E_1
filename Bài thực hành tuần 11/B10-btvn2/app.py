from contextlib import closing
from datetime import timedelta
from flask import Flask, g, jsonify, request
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    get_jwt_identity,
    jwt_required,
    verify_jwt_in_request,
)
from flask_limiter.util import get_remote_address

from auth import get_db, require_roles, require_scopes, user_owns_resource
from security import (
    apply_security_headers,
    create_limiter,
    load_config,
    validate_order_payload,
)

cfg = load_config()

app = Flask(__name__)
app.json.ensure_ascii = False
app.config["DEBUG"] = False
app.config["JWT_SECRET_KEY"] = cfg["JWT_SECRET"]
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(minutes=30)
app.config["JWT_ALGORITHM"] = "HS256"

# Áp dụng security headers (Talisman) & rate-limit (Flask-Limiter + Redis) từ Lab 02
apply_security_headers(app, force_https=cfg["FORCE_HTTPS"])
limiter = create_limiter(app, jwt_secret=cfg["JWT_SECRET"], redis_url=cfg["REDIS_URL"])
jwt_mgr = JWTManager(app)

USERS_LOOKUP = {
    "1": {"id": 1, "email": "userA@vnu.edu.vn", "roles": ["customer"], "scopes": ["orders:read", "orders:write"]},
    "2": {"id": 2, "email": "userB@vnu.edu.vn", "roles": ["customer"], "scopes": ["orders:read", "orders:write"]},
    "3": {"id": 3, "email": "viewer@vnu.edu.vn", "roles": ["viewer"], "scopes": ["orders:read"]},
    "99": {"id": 99, "email": "admin@vnu.edu.vn", "roles": ["admin"], "scopes": ["orders:read", "orders:write"]},
}


def init_database():
    with closing(get_db()) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_id INTEGER NOT NULL,
                item_name TEXT NOT NULL,
                status TEXT DEFAULT 'pending'
            );
            """
        )
        count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        if count == 0:
            conn.execute("INSERT INTO orders (id, owner_id, item_name, status) VALUES (101, 1, 'Laptop Dell XPS', 'pending');")
            conn.execute("INSERT INTO orders (id, owner_id, item_name, status) VALUES (202, 2, 'Bàn phím cơ', 'pending');")
        conn.commit()


@app.before_request
def load_current_user():
    try:
        verify_jwt_in_request(optional=True)
        identity = get_jwt_identity()
        if identity and str(identity) in USERS_LOOKUP:
            g.current_user = USERS_LOOKUP[str(identity)]
        else:
            g.current_user = {"id": None, "roles": []}
    except Exception:
        g.current_user = {"id": None, "roles": []}


@jwt_mgr.unauthorized_loader
def missing_token(reason):
    return jsonify(err="missing token"), 401


@jwt_mgr.invalid_token_loader
def invalid_token(reason):
    return jsonify(err="invalid token"), 401


@jwt_mgr.expired_token_loader
def expired_token(jwt_header, jwt_payload):
    return jsonify(err="expired token"), 401


# Cấp JWT (tương tự Buổi 6) — rate-limit theo IP chống brute-force
@app.get("/api/auth/token/<user_id>")
@limiter.limit("5/minute", key_func=get_remote_address)
def get_token(user_id):
    if user_id not in USERS_LOOKUP:
        return jsonify(error="user_not_found"), 404
    u = USERS_LOOKUP[user_id]
    claims = {"roles": u["roles"], "scopes": u["scopes"]}
    token = create_access_token(identity=str(u["id"]), additional_claims=claims)
    return jsonify(user=u["email"], roles=u["roles"], scopes=u["scopes"], token=token), 200


@app.get("/api/orders")
@limiter.limit("10/minute")
@jwt_required()
@require_scopes("orders:read")
def list_orders():
    with closing(get_db()) as conn:
        if "admin" in g.current_user.get("roles", []):
            rows = conn.execute("SELECT id, owner_id, item_name, status FROM orders ORDER BY id").fetchall()
        else:
            rows = conn.execute(
                "SELECT id, owner_id, item_name, status FROM orders WHERE owner_id = ? ORDER BY id",
                (g.current_user["id"],),
            ).fetchall()
    return jsonify(orders=[dict(r) for r in rows]), 200


@app.post("/api/orders")
@limiter.limit("10/minute")
@jwt_required()
@require_roles("customer", "admin")
@require_scopes("orders:write")
def create_order():
    cleaned, err = validate_order_payload(request.get_json(silent=True), partial=False)
    if err:
        return jsonify(err=err), 400
    with closing(get_db()) as conn:
        cur = conn.execute(
            "INSERT INTO orders (owner_id, item_name, status) VALUES (?, ?, ?)",
            (g.current_user["id"], cleaned["item_name"], cleaned["status"]),
        )
        conn.commit()
        order_id = cur.lastrowid
    return jsonify(
        id=order_id,
        owner_id=g.current_user["id"],
        item_name=cleaned["item_name"],
        status=cleaned["status"],
    ), 201


@app.put("/api/orders/<int:id>")
@limiter.limit("10/minute")
@jwt_required()
@require_roles("customer", "admin")
@require_scopes("orders:write")
@user_owns_resource(param="id")
def update_order(id):
    cleaned, err = validate_order_payload(request.get_json(silent=True), partial=True)
    if err:
        return jsonify(err=err), 400
    with closing(get_db()) as conn:
        row = conn.execute("SELECT id, owner_id, item_name, status FROM orders WHERE id = ?", (id,)).fetchone()
        new_name = cleaned.get("item_name", row["item_name"])
        new_status = cleaned.get("status", row["status"])
        conn.execute(
            "UPDATE orders SET item_name = ?, status = ? WHERE id = ?",
            (new_name, new_status, id),
        )
        conn.commit()
    return jsonify(id=id, owner_id=row["owner_id"], item_name=new_name, status=new_status), 200


@app.delete("/api/orders/<int:id>")
@limiter.limit("10/minute")
@jwt_required()
@require_roles("customer", "admin")
@require_scopes("orders:write")
@user_owns_resource(param="id")
def delete_order(id):
    with closing(get_db()) as conn:
        conn.execute("DELETE FROM orders WHERE id = ?", (id,))
        conn.commit()
    return jsonify(
        status="success",
        message=f"Đơn hàng {id} đã được xóa thành công bởi user_id={g.current_user['id']}.",
    ), 200


init_database()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)
