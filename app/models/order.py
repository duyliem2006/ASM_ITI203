from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    mobile: Mapped[str | None] = mapped_column(String(50), default=None)
    address: Mapped[str | None] = mapped_column(String(255), default=None)
    customer_tier: Mapped[str] = mapped_column(String(50), index=True, default="Đồng")

    orders: Mapped[list["Order"]] = relationship(back_populates="customer")


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    product_code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    product_name: Mapped[str] = mapped_column(String(255), index=True)
    category: Mapped[str | None] = mapped_column(String(120), index=True, default=None)
    unit_price: Mapped[float] = mapped_column(Float, default=0.0)
    product_description: Mapped[str] = mapped_column(Text)

    order_items: Mapped[list["OrderItem"]] = relationship(back_populates="product")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    customer_fk: Mapped[int | None] = mapped_column(
        ForeignKey("customers.id", ondelete="SET NULL"),
        index=True,
        default=None,
    )
    customer_id: Mapped[str | None] = mapped_column(String(100), index=True, default=None)
    customer_name: Mapped[str] = mapped_column(String(255), index=True)
    customer_tier: Mapped[str | None] = mapped_column(String(50), default="Đồng")
    product: Mapped[str] = mapped_column(String(255), index=True)
    product_description: Mapped[str] = mapped_column(Text)
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[float] = mapped_column(Float, default=0.0)
    total: Mapped[float] = mapped_column(Float, default=0.0)
    order_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utc_now, index=True)
    priority: Mapped[str] = mapped_column(String(20), index=True, default="Medium")
    status: Mapped[str] = mapped_column(String(50), index=True, default="Chờ xử lý")
    shipping_address: Mapped[str | None] = mapped_column(String(255), default=None)
    payment_method: Mapped[str | None] = mapped_column(String(100), default=None)
    tracking_number: Mapped[str | None] = mapped_column(String(100), default=None)
    items_in_cart: Mapped[int] = mapped_column(Integer, default=1)
    coupon_code: Mapped[str | None] = mapped_column(String(100), default=None)
    referral_source: Mapped[str | None] = mapped_column(String(100), default=None)

    customer: Mapped["Customer | None"] = relationship(back_populates="orders")
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )


class OrderItem(Base):
    __tablename__ = "order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    item_code: Mapped[str | None] = mapped_column(String(100), unique=True, index=True, default=None)
    order_fk: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    product_fk: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL"),
        index=True,
        default=None,
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[float] = mapped_column(Float, default=0.0)
    subtotal: Mapped[float] = mapped_column(Float, default=0.0)

    order: Mapped["Order"] = relationship(back_populates="items")
    product: Mapped["Product | None"] = relationship(back_populates="order_items")
