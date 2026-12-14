import logging
from datetime import date, datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Customer, Order, OrderItem, Product
from app.schemas.ai import OrderPredictRequest
from app.schemas.order import OrderCreate, OrderUpdate
from app.services import ai_service

logger = logging.getLogger(__name__)


async def list_orders(
    db: AsyncSession,
    page: int = 1,
    limit: int = 20,
    keyword: str | None = None,
) -> list[Order]:
    """Lấy danh sách đơn hàng bất đồng bộ (AsyncSession) có phân trang và tìm kiếm nhanh."""
    stmt = select(Order)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                Order.order_id.ilike(pattern),
                Order.customer_name.ilike(pattern),
                Order.product.ilike(pattern),
                Order.product_description.ilike(pattern),
            )
        )
    offset = (page - 1) * limit
    stmt = stmt.order_by(Order.id.desc()).offset(offset).limit(limit)
    return list(await db.scalars(stmt))


async def get_by_id(db: AsyncSession, order_pk: int) -> Order | None:
    return await db.get(Order, order_pk)


async def get_by_code(db: AsyncSession, order_code: str) -> Order | None:
    stmt = select(Order).where(func.lower(Order.order_id) == order_code.strip().lower())
    return (await db.scalars(stmt)).first()


async def get_by_product(db: AsyncSession, keyword: str) -> list[Order]:
    pattern = f"%{keyword}%"
    stmt = (
        select(Order)
        .where(or_(Order.product.ilike(pattern), Order.product_description.ilike(pattern)))
        .order_by(Order.id.desc())
        .limit(200)
    )
    return list(await db.scalars(stmt))


async def get_by_priority(db: AsyncSession, priority: str, limit: int = 200) -> list[Order]:
    stmt = select(Order).where(Order.priority == priority).order_by(Order.id.desc()).limit(limit)
    return list(await db.scalars(stmt))


async def get_by_status(db: AsyncSession, status_val: str, limit: int = 200) -> list[Order]:
    stmt = select(Order).where(Order.status.ilike(f"%{status_val}%")).order_by(Order.id.desc()).limit(limit)
    return list(await db.scalars(stmt))


async def search_orders(
    db: AsyncSession,
    *,
    keyword: str | None = None,
    order_id: str | None = None,
    customer_name: str | None = None,
    product: str | None = None,
    priority: str | None = None,
    status_val: str | None = None,
    payment_method: str | None = None,
    coupon_code: str | None = None,
    referral_source: str | None = None,
    min_total: float | None = None,
    max_total: float | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    page: int = 1,
    limit: int = 50,
) -> list[Order]:
    """Tìm kiếm đơn hàng kết hợp nhiều điều kiện lọc qua AsyncSession."""
    stmt = select(Order)

    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                Order.order_id.ilike(pattern),
                Order.customer_name.ilike(pattern),
                Order.product.ilike(pattern),
                Order.product_description.ilike(pattern),
            )
        )
    if order_id:
        stmt = stmt.where(Order.order_id.ilike(f"%{order_id}%"))
    if customer_name:
        stmt = stmt.where(Order.customer_name.ilike(f"%{customer_name}%"))
    if product:
        pattern = f"%{product}%"
        stmt = stmt.where(or_(Order.product.ilike(pattern), Order.product_description.ilike(pattern)))
    if priority:
        stmt = stmt.where(Order.priority == priority)
    if status_val:
        stmt = stmt.where(Order.status.ilike(f"%{status_val}%"))
    if payment_method:
        stmt = stmt.where(Order.payment_method.ilike(f"%{payment_method}%"))
    if coupon_code:
        stmt = stmt.where(Order.coupon_code.ilike(f"%{coupon_code}%"))
    if referral_source:
        stmt = stmt.where(Order.referral_source.ilike(f"%{referral_source}%"))
    if min_total is not None:
        stmt = stmt.where(Order.total >= min_total)
    if max_total is not None:
        stmt = stmt.where(Order.total <= max_total)
    if from_date is not None:
        stmt = stmt.where(Order.order_date >= datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc))
    if to_date is not None:
        stmt = stmt.where(Order.order_date <= datetime.combine(to_date, datetime.max.time(), tzinfo=timezone.utc))

    offset = (page - 1) * limit
    stmt = stmt.order_by(Order.id.desc()).offset(offset).limit(limit)
    return list(await db.scalars(stmt))


async def _resolve_customer_fk(
    db: AsyncSession,
    customer_code: str | None,
    customer_name: str,
    customer_tier: str | None,
    shipping_address: str | None,
) -> int | None:
    """Đồng bộ khóa ngoại với bảng customers chuẩn 3NF."""
    if not customer_code:
        return None
    existing = await db.scalar(select(Customer).where(Customer.customer_code == customer_code))
    if existing:
        return existing.id
    cust = Customer(
        customer_code=customer_code,
        name=customer_name,
        address=shipping_address,
        customer_tier=customer_tier or "Đồng",
    )
    db.add(cust)
    await db.flush()
    return cust.id


async def _resolve_product_fk(
    db: AsyncSession,
    product_name: str,
    product_description: str,
    unit_price: float,
) -> int:
    """Đồng bộ khóa ngoại với bảng products (tìm theo tên sản phẩm hoặc tạo mới nếu chưa có)."""
    cleaned_name = product_name.strip()
    existing = await db.scalar(select(Product).where(Product.product_name == cleaned_name))
    if existing:
        return existing.id

    prod_code = f"SP-AUTO-{abs(hash(cleaned_name)) % 10_000_000:07d}"
    existing_by_code = await db.scalar(select(Product).where(Product.product_code == prod_code))
    if existing_by_code:
        return existing_by_code.id

    prod = Product(
        product_code=prod_code,
        product_name=cleaned_name,
        category="Khác",
        unit_price=unit_price,
        product_description=product_description,
    )
    db.add(prod)
    await db.flush()
    return prod.id


async def create_order(db: AsyncSession, order_in: OrderCreate) -> Order:
    data = order_in.model_dump()
    if data.get("order_date") is None:
        data["order_date"] = datetime.now(timezone.utc)
    elif data["order_date"].tzinfo is None:
        data["order_date"] = data["order_date"].replace(tzinfo=timezone.utc)

    # Phân biệt rõ total is None (tự tính) với total == 0.0 (đơn miễn phí / giảm 100%)
    if data.get("total") is None:
        data["total"] = round(data["quantity"] * data["unit_price"], 2)

    # Nếu không chỉ định priority -> tự động gọi mô hình ML từ RAM Cache để phân loại!
    if data.get("priority") is None:
        pred = await ai_service.predict_priority(
            db,
            OrderPredictRequest(
                product=data.get("product"),
                product_description=data["product_description"],
                quantity=data["quantity"],
                unit_price=data["unit_price"],
                total=data["total"],
                items_in_cart=data.get("items_in_cart", 1),
                customer_tier=data.get("customer_tier") or "Đồng",
            ),
        )
        data["priority"] = pred.predicted_priority
        logger.info(
            "AI tự động phân loại đơn hàng mới %s -> priority=%s (confidence=%.4f)",
            data["order_id"],
            pred.predicted_priority,
            pred.confidence,
        )

    data["customer_fk"] = await _resolve_customer_fk(
        db,
        data.get("customer_id"),
        data["customer_name"],
        data.get("customer_tier"),
        data.get("shipping_address"),
    )

    new_order = Order(**data)
    db.add(new_order)
    await db.flush()

    # Lưu bản ghi chi tiết vào bảng order_items chuẩn quan hệ (có liên kết product_fk)
    product_fk = await _resolve_product_fk(
        db,
        new_order.product,
        new_order.product_description,
        new_order.unit_price,
    )
    db.add(
        OrderItem(
            item_code=f"ITEM-{new_order.order_id}",
            order_fk=new_order.id,
            product_fk=product_fk,
            quantity=new_order.quantity,
            unit_price=new_order.unit_price,
            subtotal=new_order.total,
        )
    )

    await db.commit()
    await db.refresh(new_order)
    logger.info(
        "Đã tạo đơn hàng mới: id=%d, order_id=%s, priority=%s",
        new_order.id,
        new_order.order_id,
        new_order.priority,
    )
    return new_order


async def update_order(db: AsyncSession, order: Order, order_in: OrderCreate | OrderUpdate, partial: bool = False) -> Order:
    data = order_in.model_dump(exclude_unset=partial)

    if not partial and data.get("total") is None:
        qty = data.get("quantity", order.quantity)
        price = data.get("unit_price", order.unit_price)
        data["total"] = round(qty * price, 2)

    if not partial and data.get("priority") is None:
        pred = await ai_service.predict_priority(
            db,
            OrderPredictRequest(
                product=data.get("product", order.product),
                product_description=data.get("product_description", order.product_description),
                quantity=data.get("quantity", order.quantity),
                unit_price=data.get("unit_price", order.unit_price),
                total=data.get("total", order.total),
                items_in_cart=data.get("items_in_cart", order.items_in_cart),
                customer_tier=data.get("customer_tier") or order.customer_tier or "Đồng",
            ),
        )
        data["priority"] = pred.predicted_priority

    for field, value in data.items():
        if field == "order_date":
            if value is None:
                continue
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
        if field == "priority" and value is None:
            continue
        if field == "total" and value is None:
            continue
        setattr(order, field, value)

    if "customer_id" in data:
        order.customer_fk = await _resolve_customer_fk(
            db,
            order.customer_id,
            order.customer_name,
            order.customer_tier,
            order.shipping_address,
        )

    # Đồng bộ ngược bảng order_items để tránh lệch dữ liệu khi PUT/PATCH đơn hàng
    if any(k in data for k in ("order_id", "product", "product_description", "quantity", "unit_price", "total")):
        product_fk = await _resolve_product_fk(
            db,
            order.product,
            order.product_description,
            order.unit_price,
        )
        existing_items = list(
            await db.scalars(select(OrderItem).where(OrderItem.order_fk == order.id).order_by(OrderItem.id.asc()))
        )
        if existing_items:
            primary_item = existing_items[0]
            primary_item.item_code = f"ITEM-{order.order_id}"
            primary_item.product_fk = product_fk
            primary_item.quantity = order.quantity
            primary_item.unit_price = order.unit_price
            primary_item.subtotal = order.total
        else:
            db.add(
                OrderItem(
                    item_code=f"ITEM-{order.order_id}",
                    order_fk=order.id,
                    product_fk=product_fk,
                    quantity=order.quantity,
                    unit_price=order.unit_price,
                    subtotal=order.total,
                )
            )

    await db.commit()
    await db.refresh(order)
    logger.info("Đã cập nhật đơn hàng: id=%d, order_id=%s, status=%s", order.id, order.order_id, order.status)
    return order


async def delete_order(db: AsyncSession, order: Order) -> None:
    order_pk, order_code = order.id, order.order_id
    await db.delete(order)
    await db.commit()
    logger.info("Đã xóa đơn hàng: id=%d, order_id=%s", order_pk, order_code)


async def get_order_stats(db: AsyncSession) -> dict:
    """Thống kê tổng hợp đơn hàng hoàn toàn bằng truy vấn SQL GROUP BY (không quét toàn bảng lên RAM Python)."""
    total_orders = (await db.scalar(select(func.count(Order.id)))) or 0
    total_revenue = float((await db.scalar(select(func.coalesce(func.sum(Order.total), 0.0)))) or 0.0)
    avg_order_value = round(total_revenue / total_orders, 2) if total_orders else 0.0

    priority_rows = (await db.execute(select(Order.priority, func.count(Order.id)).group_by(Order.priority))).all()
    by_priority = {str(p or "Unknown"): int(c) for p, c in priority_rows}

    status_rows = (await db.execute(select(Order.status, func.count(Order.id)).group_by(Order.status))).all()
    by_status = {str(s or "Unknown"): int(c) for s, c in status_rows}

    payment_rows = (
        await db.execute(select(Order.payment_method, func.count(Order.id)).group_by(Order.payment_method))
    ).all()
    by_payment_method = {str(pm or "Khác"): int(c) for pm, c in payment_rows}

    dialect_name = db.get_bind().dialect.name
    if dialect_name == "sqlite":
        month_expr = func.strftime("%Y-%m", Order.order_date)
    else:
        month_expr = func.to_char(Order.order_date, "YYYY-MM")

    monthly_stmt = (
        select(month_expr.label("month"), func.coalesce(func.sum(Order.total), 0.0).label("revenue"))
        .where(Order.order_date.is_not(None))
        .group_by(month_expr)
        .order_by(month_expr.desc())
        .limit(12)
    )
    monthly_rows = list((await db.execute(monthly_stmt)).all())
    monthly_rows.reverse()
    monthly_revenue = [{"month": str(m), "revenue": round(float(rev or 0.0), 2)} for m, rev in monthly_rows if m]

    return {
        "total_orders": int(total_orders),
        "total_revenue": round(total_revenue, 2),
        "avg_order_value": avg_order_value,
        "high_priority_count": by_priority.get("High", 0),
        "by_priority": by_priority,
        "by_status": by_status,
        "by_payment_method": by_payment_method,
        "monthly_revenue": monthly_revenue,
    }
