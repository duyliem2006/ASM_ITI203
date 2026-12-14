import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import func, insert, select, text

from app.db.base import Base
from app.db.session import AsyncSessionLocal, engine
from app.models import order, user  # noqa: F401
from app.models.order import Customer, Order, OrderItem, Product

DATA_DIR = Path(__file__).resolve().parent / "database"
CHUNK_SIZE = 2500


async def seed(reset: bool = False) -> None:
    required_files = ["customers.csv", "products.csv", "orders.csv", "order_items.csv"]
    for fname in required_files:
        if not (DATA_DIR / fname).exists():
            raise FileNotFoundError(f"Thiếu file dữ liệu chuẩn hóa: {DATA_DIR / fname}")

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Bảo vệ dữ liệu thật: không tự ý DROP TABLE trừ khi người dùng truyền rõ cờ --reset
    async with AsyncSessionLocal() as check_db:
        existing_count = (await check_db.scalar(select(func.count(Order.id)))) or 0
        if existing_count > 0 and not reset:
            print(
                f"CSDL hiện đã có {existing_count:,} đơn hàng. "
                "Bỏ qua seed để bảo vệ dữ liệu hiện có (truyền --reset nếu muốn xóa và nạp lại từ đầu)."
            )
            await engine.dispose()
            return

    print("1. Đang đọc bộ dữ liệu từ thư mục database/ ...")
    customers_df = pd.read_csv(DATA_DIR / "customers.csv", encoding="utf-8").drop_duplicates("id")
    products_df = pd.read_csv(DATA_DIR / "products.csv", encoding="utf-8").drop_duplicates("id")
    orders_df = pd.read_csv(DATA_DIR / "orders.csv", encoding="utf-8").drop_duplicates("id")
    items_df = pd.read_csv(DATA_DIR / "order_items.csv", encoding="utf-8").drop_duplicates("id")

    print("2. Đang khởi tạo cấu trúc bảng quan hệ (customers, products, orders, order_items) ...")
    if reset:
        async with engine.begin() as conn:
            if engine.dialect.name == "postgresql":
                await conn.execute(text("DROP TABLE IF EXISTS order_logs CASCADE"))
                await conn.execute(text("DROP TABLE IF EXISTS order_master_view CASCADE"))
                await conn.execute(text("DROP TABLE IF EXISTS order_items CASCADE"))
                await conn.execute(text("DROP TABLE IF EXISTS orders CASCADE"))
                await conn.execute(text("DROP TABLE IF EXISTS products CASCADE"))
                await conn.execute(text("DROP TABLE IF EXISTS customers CASCADE"))
            else:
                await conn.run_sync(
                    Base.metadata.drop_all,
                    tables=[
                        OrderItem.__table__,
                        Order.__table__,
                        Product.__table__,
                        Customer.__table__,
                    ],
                )
            await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        # 2.1 Nạp bảng customers
        customer_rows = [
            {
                "customer_code": str(r.id),
                "name": str(r.name),
                "mobile": str(r.mobile) if pd.notna(r.mobile) else None,
                "address": str(r.address) if pd.notna(r.address) else None,
                "customer_tier": str(r.customer_tier) if pd.notna(r.customer_tier) else "Đồng",
            }
            for r in customers_df.itertuples(index=False)
        ]
        for start in range(0, len(customer_rows), CHUNK_SIZE):
            await db.execute(insert(Customer), customer_rows[start : start + CHUNK_SIZE])
        await db.commit()
        print(f"  - Đã nạp {len(customer_rows):,} dòng vào bảng 'customers'")

        # 2.2 Nạp bảng products
        product_rows = [
            {
                "product_code": str(r.id),
                "product_name": str(r.product_name),
                "category": str(r.category) if pd.notna(r.category) else None,
                "unit_price": float(r.unit_price or 0.0),
                "product_description": str(r.product_description),
            }
            for r in products_df.itertuples(index=False)
        ]
        for start in range(0, len(product_rows), CHUNK_SIZE):
            await db.execute(insert(Product), product_rows[start : start + CHUNK_SIZE])
        await db.commit()
        print(f"  - Đã nạp {len(product_rows):,} dòng vào bảng 'products'")

        # Lấy ánh xạ khóa ngoại thực tế
        cust_fk_map = dict((await db.execute(select(Customer.customer_code, Customer.id))).all())
        prod_fk_map = dict((await db.execute(select(Product.product_code, Product.id))).all())

        # Tổng hợp thông tin sản phẩm cho từng đơn hàng (hỗ trợ cả đơn 1 món lẫn đơn nhiều món không mất dữ liệu)
        items_enriched = items_df.merge(
            products_df.rename(columns={"id": "product_id"}),
            on="product_id",
            how="left",
        )
        items_agg = items_enriched.groupby("order_id", as_index=False).agg(
            total_qty=("quantity", "sum"),
            avg_unit_price=("price", "mean"),
            merged_products=("product_name", lambda s: "; ".join(dict.fromkeys(s.dropna().astype(str)))),
            merged_descriptions=("product_description", lambda s: " | ".join(dict.fromkeys(s.dropna().astype(str)))),
        )

        merged_orders = (
            orders_df.rename(columns={"id": "order_id"})
            .merge(
                customers_df.rename(
                    columns={"id": "customer_id", "name": "customer_name", "address": "shipping_address"}
                )[["customer_id", "customer_name", "shipping_address", "customer_tier"]],
                on="customer_id",
                how="left",
            )
            .merge(items_agg, on="order_id", how="left")
        )

        now_utc = datetime.now(timezone.utc)
        parsed_dates = pd.to_datetime(merged_orders["order_date"], errors="coerce", utc=True)

        order_rows = []
        for idx, r in enumerate(merged_orders.itertuples(index=False)):
            dt_val = parsed_dates.iloc[idx].to_pydatetime() if pd.notna(parsed_dates.iloc[idx]) else now_utc
            base_desc = str(r.merged_descriptions) if pd.notna(r.merged_descriptions) else "Sản phẩm chính hãng"
            note = str(getattr(r, "fulfillment_note", "") or "").strip()
            full_desc = f"{base_desc} — Ghi chú vận hành: {note}" if note else base_desc
            prio = str(r.priority) if r.priority in {"High", "Medium", "Low"} else "Medium"
            cust_code = str(r.customer_id) if pd.notna(r.customer_id) else None

            order_rows.append(
                {
                    "order_id": str(r.order_id),
                    "customer_fk": cust_fk_map.get(cust_code) if cust_code else None,
                    "customer_id": cust_code,
                    "customer_name": str(r.customer_name) if pd.notna(r.customer_name) else "Khách hàng",
                    "customer_tier": str(r.customer_tier) if pd.notna(r.customer_tier) else "Đồng",
                    "product": str(r.merged_products) if pd.notna(r.merged_products) else "Sản phẩm",
                    "product_description": full_desc,
                    "quantity": int(r.total_qty) if pd.notna(r.total_qty) else 1,
                    "unit_price": round(float(r.avg_unit_price), 2) if pd.notna(r.avg_unit_price) else 0.0,
                    "total": round(float(r.total or 0.0), 2),
                    "order_date": dt_val,
                    "priority": prio,
                    "status": str(r.status) if pd.notna(r.status) else "Chờ xử lý",
                    "shipping_address": str(r.shipping_address) if pd.notna(r.shipping_address) else None,
                    "payment_method": str(r.payment_method) if pd.notna(r.payment_method) else None,
                    "tracking_number": str(r.tracking_number) if pd.notna(r.tracking_number) else None,
                    "items_in_cart": int(r.items_in_cart) if pd.notna(r.items_in_cart) else 1,
                    "coupon_code": str(r.coupon_code) if pd.notna(r.coupon_code) else None,
                    "referral_source": str(r.referral_source) if pd.notna(r.referral_source) else None,
                }
            )

        for start in range(0, len(order_rows), CHUNK_SIZE):
            await db.execute(insert(Order), order_rows[start : start + CHUNK_SIZE])
        await db.commit()
        print(f"  - Đã nạp {len(order_rows):,} dòng vào bảng 'orders' (liên kết khóa ngoại customers.id)")

        # 2.4 Nạp bảng chi tiết đơn hàng order_items liên kết khóa ngoại orders.id & products.id
        order_fk_map = dict((await db.execute(select(Order.order_id, Order.id))).all())
        item_rows = []
        for r in items_df.itertuples(index=False):
            ord_fk = order_fk_map.get(str(r.order_id))
            if ord_fk is None:
                continue
            item_rows.append(
                {
                    "item_code": str(r.id),
                    "order_fk": ord_fk,
                    "product_fk": prod_fk_map.get(str(r.product_id)),
                    "quantity": int(r.quantity or 1),
                    "unit_price": float(r.price or 0.0),
                    "subtotal": float(r.subtotal or 0.0),
                }
            )
        for start in range(0, len(item_rows), CHUNK_SIZE):
            await db.execute(insert(OrderItem), item_rows[start : start + CHUNK_SIZE])
        await db.commit()
        print(f"  - Đã nạp {len(item_rows):,} dòng vào bảng 'order_items' (liên kết orders.id & products.id)")

    await engine.dispose()
    print("Hoàn tất! Toàn bộ CSDL quan hệ đã được đồng bộ qua AsyncEngine.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Nạp dữ liệu mẫu cho hệ thống ASM 2.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Xóa toàn bộ bảng dữ liệu đơn hàng cũ và nạp lại từ đầu (mặc định an toàn: không xóa nếu đã có dữ liệu).",
    )
    args = parser.parse_args()
    asyncio.run(seed(reset=args.reset))
