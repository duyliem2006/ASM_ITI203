from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class OrderCreate(BaseModel):
    order_id: str = Field(..., min_length=1, max_length=100, description="Mã đơn hàng")
    customer_id: str | None = Field(default=None, max_length=100, description="Mã khách hàng")
    customer_name: str = Field(..., min_length=1, max_length=255, description="Tên khách hàng")
    customer_tier: str | None = Field(default="Đồng", max_length=50, description="Hạng khách hàng")
    product: str = Field(..., min_length=1, max_length=255, description="Tên sản phẩm")
    product_description: str = Field(..., min_length=1, max_length=2000, description="Mô tả chi tiết sản phẩm & ghi chú đơn")
    quantity: int = Field(default=1, ge=1, description="Số lượng")
    unit_price: float = Field(default=0.0, ge=0, description="Đơn giá")
    total: float | None = Field(default=None, ge=0, description="Tổng tiền (để trống sẽ tự tính quantity * unit_price)")
    order_date: datetime | None = Field(default=None, description="Ngày đặt hàng")
    priority: Literal["High", "Medium", "Low"] | None = Field(
        default=None,
        description="Mức độ ưu tiên: High / Medium / Low (để trống/null để AI tự động phân loại)",
    )
    status: str = Field(default="Chờ xử lý", max_length=50, description="Trạng thái đơn hàng")
    shipping_address: str | None = Field(default=None, max_length=255, description="Địa chỉ giao hàng")
    payment_method: str | None = Field(default=None, max_length=100, description="Phương thức thanh toán")
    tracking_number: str | None = Field(default=None, max_length=100, description="Mã vận đơn")
    items_in_cart: int = Field(default=1, ge=0, description="Số món trong giỏ hàng")
    coupon_code: str | None = Field(default=None, max_length=100, description="Mã giảm giá")
    referral_source: str | None = Field(default=None, max_length=100, description="Nguồn giới thiệu")


class OrderUpdate(BaseModel):
    order_id: str | None = Field(default=None, min_length=1, max_length=100)
    customer_id: str | None = Field(default=None, max_length=100)
    customer_name: str | None = Field(default=None, min_length=1, max_length=255)
    customer_tier: str | None = Field(default=None, max_length=50)
    product: str | None = Field(default=None, min_length=1, max_length=255)
    product_description: str | None = Field(default=None, min_length=1, max_length=2000)
    quantity: int | None = Field(default=None, ge=1)
    unit_price: float | None = Field(default=None, ge=0)
    total: float | None = Field(default=None, ge=0)
    order_date: datetime | None = None
    priority: Literal["High", "Medium", "Low"] | None = None
    status: str | None = Field(default=None, max_length=50)
    shipping_address: str | None = Field(default=None, max_length=255)
    payment_method: str | None = Field(default=None, max_length=100)
    tracking_number: str | None = Field(default=None, max_length=100)
    items_in_cart: int | None = Field(default=None, ge=0)
    coupon_code: str | None = Field(default=None, max_length=100)
    referral_source: str | None = Field(default=None, max_length=100)


class OrderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: str
    customer_fk: int | None = None
    customer_id: str | None = None
    customer_name: str
    customer_tier: str | None = None
    product: str
    product_description: str
    quantity: int = 1
    unit_price: float = 0.0
    total: float = 0.0
    order_date: datetime | None = None
    priority: str = "Medium"
    status: str
    shipping_address: str | None = None
    payment_method: str | None = None
    tracking_number: str | None = None
    items_in_cart: int = 1
    coupon_code: str | None = None
    referral_source: str | None = None


class MonthlyRevenueItem(BaseModel):
    month: str
    revenue: float


class OrderStatsResponse(BaseModel):
    total_orders: int
    total_revenue: float
    avg_order_value: float
    high_priority_count: int
    by_priority: dict[str, int]
    by_status: dict[str, int]
    by_payment_method: dict[str, int]
    monthly_revenue: list[MonthlyRevenueItem]


class OrderDeleteResponse(BaseModel):
    message: str
    deleted_id: int
