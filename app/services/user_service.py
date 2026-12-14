import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate


async def get_by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(User.email == email))


async def list_users(db: AsyncSession) -> list[User]:
    result = await db.scalars(select(User).order_by(User.id))
    return list(result)


async def create(db: AsyncSession, data: UserCreate, role: str = "user") -> User:
    user = User(email=data.email, hashed_password=hash_password(data.password), role=role)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate(db: AsyncSession, email: str, password: str) -> User | None:
    user = await get_by_email(db, email)
    if not user or not verify_password(password, user.hashed_password):
        return None
    return user


async def create_reset_token(db: AsyncSession, email: str) -> str | None:
    user = await get_by_email(db, email)
    if not user:
        return None
    # Sử dụng token ngẫu nhiên mật mã học 16 hex chars (64-bit entropy)
    token = secrets.token_hex(8).upper()
    user.reset_token = token
    user.reset_token_expires = datetime.now(timezone.utc) + timedelta(minutes=15)
    await db.commit()
    return token


async def reset_password(db: AsyncSession, email: str, token: str, new_password: str) -> bool:
    user = await get_by_email(db, email)
    now = datetime.now(timezone.utc)
    if not user or not user.reset_token or not user.reset_token_expires:
        return False

    expires_at = user.reset_token_expires
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if not secrets.compare_digest(user.reset_token, token.strip().upper()) or expires_at < now:
        return False

    user.hashed_password = hash_password(new_password)
    user.reset_token = None
    user.reset_token_expires = None
    await db.commit()
    return True
