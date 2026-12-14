from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentUser, DbDep
from app.schemas.order import (
    OrderCreate,
    OrderDeleteResponse,
    OrderResponse,
    OrderStatsResponse,
    OrderUpdate,
)
from app.services import order_service

router = APIRouter(prefix="/orders", tags=["orders"])


@router.get("", response_model=list[OrderResponse])
async def get_all_orders(
    db: DbDep,
    _: CurrentUser,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str | None = Query(default=None, description="Từ khóa tìm nhanh (mã đơn, khách hàng, sản phẩm)"),
):
    """Lấy danh sách đơn hàng bất đồng bộ (yêu cầu xác thực X-API-Key hoặc JWT)."""
    return await order_service.list_orders(db, page, limit, keyword)


@router.get("/stats", response_model=OrderStatsResponse)
async def get_order_stats(db: DbDep, _: CurrentUser):
    """Thống kê tổng hợp đơn hàng qua SQL GROUP BY (yêu cầu xác thực X-API-Key hoặc JWT)."""
    return await order_service.get_order_stats(db)


@router.get("/by-code/{order_code}", response_model=OrderResponse)
async def get_order_by_code(order_code: str, db: DbDep, _: CurrentUser):
    """Tìm đơn hàng theo mã đơn hàng (order_id)."""
    order = await order_service.get_by_code(db, order_code)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy mã đơn hàng này")
    return order


@router.get("/by-product", response_model=list[OrderResponse])
async def get_orders_by_product(
    db: DbDep,
    _: CurrentUser,
    keyword: str = Query(..., min_length=1, description="Từ khóa tên/mô tả sản phẩm"),
):
    """Tìm đơn hàng theo từ khóa sản phẩm."""
    results = await order_service.get_by_product(db, keyword)
    if not results:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn hàng có sản phẩm này")
    return results


@router.get("/by-priority", response_model=list[OrderResponse])
async def get_orders_by_priority(
    db: DbDep,
    _: CurrentUser,
    priority: Literal["High", "Medium", "Low"] = Query(..., description="Chọn High, Medium hoặc Low"),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Lọc đơn hàng theo mức độ ưu tiên."""
    return await order_service.get_by_priority(db, priority, limit)


@router.get("/by-status", response_model=list[OrderResponse])
async def get_orders_by_status(
    db: DbDep,
    _: CurrentUser,
    status_val: str = Query(..., min_length=1, description="Trạng thái đơn hàng"),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Lọc đơn hàng theo trạng thái đơn hàng."""
    results = await order_service.get_by_status(db, status_val, limit)
    if not results:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Không tìm thấy đơn hàng ở trạng thái này")
    return results


@router.get("/search", response_model=list[OrderResponse])
async def search_orders_all_fields(
    db: DbDep,
    _: CurrentUser,
    keyword: str | None = Query(default=None, description="Từ khóa chung"),
    order_id: str | None = Query(default=None, description="Mã đơn hàng"),
    customer_name: str | None = Query(default=None, description="Tên khách hàng"),
    product: str | None = Query(default=None, description="Tên hoặc mô tả sản phẩm"),
    priority: Literal["High", "Medium", "Low"] | None = Query(default=None, description="Độ ưu tiên"),
    status_val: str | None = Query(default=None, description="Trạng thái"),
    payment_method: str | None = Query(default=None, description="Phương thức thanh toán"),
    coupon_code: str | None = Query(default=None, description="Mã giảm giá"),
    referral_source: str | None = Query(default=None, description="Nguồn giới thiệu"),
    min_total: float | None = Query(default=None, ge=0, description="Tổng tiền từ"),
    max_total: float | None = Query(default=None, ge=0, description="Tổng tiền đến"),
    from_date: date | None = Query(default=None, description="Từ ngày (YYYY-MM-DD)"),
    to_date: date | None = Query(default=None, description="Đến ngày (YYYY-MM-DD)"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Tìm kiếm đa năng kết hợp nhiều trường cùng lúc (yêu cầu X-API-Key hoặc JWT)."""
    return await order_service.search_orders(
        db,
        keyword=keyword,
        order_id=order_id,
        customer_name=customer_name,
        product=product,
        priority=priority,
        status_val=status_val,
        payment_method=payment_method,
        coupon_code=coupon_code,
        referral_source=referral_source,
        min_total=min_total,
        max_total=max_total,
        from_date=from_date,
        to_date=to_date,
        page=page,
        limit=limit,
    )


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
async def create_order(order_in: OrderCreate, db: DbDep, _: CurrentUser):
    """Tạo mới đơn hàng (tự động dùng AI phân loại priority nếu không truyền)."""
    existing = await order_service.get_by_code(db, order_in.order_id)
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Mã đơn hàng đã tồn tại")
    return await order_service.create_order(db, order_in)


@router.put("/{order_pk}", response_model=OrderResponse)
async def update_order(order_pk: int, order_in: OrderCreate, db: DbDep, _: CurrentUser):
    """Cập nhật toàn bộ đơn hàng theo id (kiểm tra chống trùng mã order_id gây lỗi 500)."""
    order = await order_service.get_by_id(db, order_pk)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")

    conflict = await order_service.get_by_code(db, order_in.order_id)
    if conflict is not None and conflict.id != order.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Mã đơn hàng mới bị trùng với đơn hàng khác")

    return await order_service.update_order(db, order, order_in, partial=False)


@router.patch("/{order_pk}", response_model=OrderResponse)
async def patch_order(order_pk: int, order_in: OrderUpdate, db: DbDep, _: CurrentUser):
    """Cập nhật một phần (Partial Update) thông tin đơn hàng theo id."""
    order = await order_service.get_by_id(db, order_pk)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")

    if order_in.order_id is not None:
        conflict = await order_service.get_by_code(db, order_in.order_id)
        if conflict is not None and conflict.id != order.id:
            raise HTTPException(status.HTTP_409_CONFLICT, "Mã đơn hàng mới bị trùng với đơn hàng khác")

    return await order_service.update_order(db, order, order_in, partial=True)


@router.delete("/{order_pk}", response_model=OrderDeleteResponse)
async def delete_order(order_pk: int, db: DbDep, _: CurrentUser):
    """Xóa đơn hàng theo id (yêu cầu xác thực X-API-Key hoặc JWT)."""
    order = await order_service.get_by_id(db, order_pk)
    if order is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Order not found")
    await order_service.delete_order(db, order)
    return OrderDeleteResponse(message=f"Đã xóa đơn hàng có id = {order_pk}", deleted_id=order_pk)
