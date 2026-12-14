import asyncio

from sqlalchemy import select

from app.core.logging_config import LOG_FILE
from app.models.order import OrderItem
from tests.conftest import TestingAsyncSession


def _get_order_items_sync(order_pk: int) -> list[OrderItem]:
    async def _inner():
        async with TestingAsyncSession() as session:
            return list(await session.scalars(select(OrderItem).where(OrderItem.order_fk == order_pk)))

    return asyncio.run(_inner())


def _sample_order(order_id: str = "DH-TEST-001", **overrides) -> dict:
    payload = {
        "order_id": order_id,
        "customer_id": "KH00001",
        "customer_name": "Nguyễn Văn Hùng",
        "customer_tier": "Kim Cương",
        "product": "Máy tính xách tay Gaming RTX",
        "product_description": (
            "Máy tính xách tay chính hãng nguyên seal dễ vỡ — "
            "Khách doanh nghiệp cần giao hỏa tốc trong ngày, xuất hóa đơn VAT ngay."
        ),
        "quantity": 2,
        "unit_price": 25000000.0,
        "total": 50000000.0,
        "priority": "High",
        "status": "Chờ xử lý",
        "shipping_address": "123 Lê Lợi, Quận 1, TP.HCM",
        "payment_method": "Chuyển khoản ngân hàng",
        "tracking_number": "VTP001",
        "items_in_cart": 2,
        "coupon_code": "FREESHIP",
        "referral_source": "Google",
    }
    payload.update(overrides)
    return payload


def test_health_web_no_hardcoded_secrets_and_logging(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/").status_code == 200
    r_web = client.get("/web")
    assert r_web.status_code == 200
    # Đảm bảo mã nguồn HTML không chứa bất kỳ mật khẩu hay API Key hardcode nào
    html = r_web.text
    assert "Admin@12345" not in html
    assert "asm2-api-key-2026" not in html
    assert "escapeHtml(" in html
    assert LOG_FILE.exists()
    assert "/health" in LOG_FILE.read_text(encoding="utf-8")


def test_orders_protected_crud_auto_ai_conflict_409_and_sql_stats(client, user_headers, api_key_headers):
    # 1. Mọi API đọc/ghi đơn hàng đều phải yêu cầu xác thực (401 nếu thiếu auth)
    assert client.get("/api/v1/orders").status_code == 401
    assert client.get("/api/v1/orders/stats").status_code == 401
    assert client.get("/api/v1/orders/search").status_code == 401
    assert client.post("/api/v1/orders", json=_sample_order()).status_code == 401

    # 2. Tạo đơn KHÔNG truyền priority -> Backend tự động dùng AI phân loại & liên kết khóa ngoại customer_fk
    auto_payload = _sample_order(order_id="DH-AUTO-AI-001", priority=None)
    r = client.post("/api/v1/orders", json=auto_payload, headers=user_headers)
    assert r.status_code == 201
    created = r.json()
    pk = created["id"]
    assert created["priority"] in {"High", "Medium", "Low"}
    assert created["customer_fk"] is not None
    assert created["total"] == 50000000.0

    # 3. Tạo đơn thứ 2 bằng X-API-Key với total = 0.0 (mã giảm giá 100%, không bị ghi đè sai)
    r_apikey = client.post(
        "/api/v1/orders",
        json=_sample_order(order_id="DH-APIKEY-002", priority="Low", total=0.0),
        headers=api_key_headers,
    )
    assert r_apikey.status_code == 201
    pk2 = r_apikey.json()["id"]
    assert r_apikey.json()["total"] == 0.0

    # 4. Trùng order_id khi POST -> 409 Conflict
    assert client.post("/api/v1/orders", json=auto_payload, headers=user_headers).status_code == 409

    # 5. Trùng order_id với đơn khác khi PUT & PATCH -> 409 Conflict (không bị crash 500 IntegrityError)
    assert (
        client.put(
            f"/api/v1/orders/{pk}",
            json=_sample_order(order_id="DH-APIKEY-002"),
            headers=user_headers,
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/api/v1/orders/{pk}",
            json={"order_id": "DH-APIKEY-002"},
            headers=user_headers,
        ).status_code
        == 409
    )

    # 6. List, keyword, search, giới hạn limit <= 200 & SQL GROUP BY stats (có xác thực)
    assert client.get("/api/v1/orders?limit=5000", headers=user_headers).status_code == 422
    assert len(client.get("/api/v1/orders", headers=user_headers).json()) == 2
    assert len(client.get("/api/v1/orders?keyword=Gaming", headers=api_key_headers).json()) == 2
    assert len(client.get("/api/v1/orders/search?min_total=10000000", headers=user_headers).json()) == 1

    r_stats = client.get("/api/v1/orders/stats", headers=api_key_headers)
    assert r_stats.status_code == 200
    stats = r_stats.json()
    assert stats["total_orders"] == 2
    assert stats["total_revenue"] == 50000000.0
    assert len(stats["monthly_revenue"]) >= 1

    # 7. Partial update (PATCH) & Full update (PUT) & Delete
    r_patch = client.patch(
        f"/api/v1/orders/{pk}",
        json={"status": "Đang vận chuyển"},
        headers=user_headers,
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["status"] == "Đang vận chuyển"

    r_upd = client.put(
        f"/api/v1/orders/{pk}",
        json=_sample_order(order_id="DH-AUTO-AI-001", status="Đã giao hàng", quantity=3, total=52000000.0),
        headers=user_headers,
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["status"] == "Đã giao hàng"

    # Kiểm tra đồng bộ giữa orders và order_items + product_fk sau khi tạo và cập nhật
    synced_items = _get_order_items_sync(pk)
    assert len(synced_items) == 1
    assert synced_items[0].product_fk is not None
    assert synced_items[0].quantity == 3
    assert synced_items[0].subtotal == 52000000.0

    r_del = client.delete(f"/api/v1/orders/{pk}", headers=user_headers)
    assert r_del.status_code == 200
    assert r_del.json()["deleted_id"] == pk
    assert client.delete(f"/api/v1/orders/{pk}", headers=user_headers).status_code == 404
    assert client.delete(f"/api/v1/orders/{pk2}", headers=api_key_headers).status_code == 200
