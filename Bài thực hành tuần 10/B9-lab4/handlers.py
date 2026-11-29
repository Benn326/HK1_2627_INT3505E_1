def v1_create_order(body):
    return {
        "order_id": "ord_1001",
        "account_id": body.get("account_id", ""),
        "handler": "v1",
        "status": "created",
    }


def v2_create_order(body):
    return {
        "order_id": "ord_2001",
        "account_id": body.get("account_id", ""),
        "handler": "v2",
        "status": "confirmed",
    }
