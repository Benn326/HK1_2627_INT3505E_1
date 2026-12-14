# uetshop-sdk

Python SDK chính thức cho UETShop Pricing & Usage API (SOA – Buổi 13, Lab 02).

## Cài đặt (Local Editable)

```powershell
cd uetshop-sdk
..\.venv\Scripts\python.exe -m pip install --no-build-isolation -e .
```

## Quickstart

```python
from uetshop_sdk import APIError, UetShopClient

client = UetShopClient(api_key="sk_test_demo_123", base="http://127.0.0.1:5000")
print(client.pricing())

try:
    print(client.usage("c1", tier="free"))
except APIError as err:
    print(f"API error {err.status} [{err.code}]: {err.message}")
```
