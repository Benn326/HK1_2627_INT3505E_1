import time
from typing import Any

import requests


class APIError(Exception):
    """Exception chuẩn cho mọi lỗi trả về từ UETShop API hoặc hết lượt retry."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.code = code
        self.message = message
        self.status = status


class UetShopClient:
    """Client Python đồng bộ tích hợp Bearer Auth, Timeout và Retry 429/5xx."""

    def __init__(
        self,
        api_key: str,
        base: str = "http://localhost:5000",
        retries: int = 3,
        timeout: float = 10.0,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.startswith(("sk_live_", "sk_test_")):
            raise ValueError("API key phải có tiền tố sk_test_ hoặc sk_live_")
        if retries < 1:
            raise ValueError("retries phải >= 1")
        if timeout <= 0:
            raise ValueError("timeout phải > 0")

        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {api_key}"
        self.base = base.rstrip("/")
        self.retries = retries
        self.timeout = timeout

    def pricing(self) -> dict[str, Any]:
        """Lấy bảng giá các tier hiện hành từ API."""
        return self._request("GET", "/api/v1/pricing")

    def usage(self, cid: str, tier: str = "free") -> dict[str, Any]:
        """Tính chi phí sử dụng hiện tại của khách hàng theo tier."""
        return self._request("GET", f"/api/v1/usage/{cid}", params={"tier": tier})

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        last_status = 500
        for attempt in range(self.retries):
            response = self.session.request(
                method,
                f"{self.base}{path}",
                timeout=self.timeout,
                **kwargs,
            )
            last_status = response.status_code

            if response.status_code == 429 or response.status_code >= 500:
                if attempt < self.retries - 1:
                    time.sleep(2 ** attempt)
                    continue
                raise APIError(
                    "max_retries",
                    f"exhausted after {self.retries} attempts",
                    last_status,
                )

            if response.ok:
                return response.json()

            try:
                body = response.json()
                err = body.get("error", {}) if isinstance(body, dict) else {}
            except ValueError:
                err = {}

            code = err.get("code", "http_error") if isinstance(err, dict) else "http_error"
            message = err.get("message", response.text) if isinstance(err, dict) else response.text
            raise APIError(code, message, response.status_code)

        raise APIError("max_retries", f"exhausted after {self.retries} attempts", last_status)
