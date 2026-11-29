from datetime import datetime, timedelta, timezone
import os
import jwt

secret = os.environ["JWT_SECRET"]
now = datetime.now(timezone.utc)

valid_token = jwt.encode(
    {"sub": "user_1", "exp": now + timedelta(minutes=30)},
    secret,
    algorithm="HS256",
)
expired_token = jwt.encode(
    {"sub": "user_1", "exp": now - timedelta(minutes=5)},
    secret,
    algorithm="HS256",
)
wrong_sig_token = jwt.encode(
    {"sub": "user_1", "exp": now + timedelta(minutes=30)},
    "wrong-secret-key-not-matching-server",
    algorithm="HS256",
)

print(f"VALID_TOKEN={valid_token}")
print(f"EXPIRED_TOKEN={expired_token}")
print(f"WRONG_SIG_TOKEN={wrong_sig_token}")
