import logging
import secrets
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import decode_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import UserCreate
from app.services import user_service

logger = logging.getLogger(__name__)

api_key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Xác thực bằng API Key (theo cấu hình API_KEY trong .env)",
)
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/v1/auth/login",
    auto_error=False,
)

DbDep = Annotated[AsyncSession, Depends(get_db)]


async def _resolve_api_key_user(db: AsyncSession) -> User:
    user = await user_service.get_by_email(db, settings.admin_email)
    if user is None:
        user = await user_service.create(
            db,
            UserCreate(email=settings.admin_email, password=settings.admin_password),
            role="admin",
        )
    return user


async def get_current_user(
    db: DbDep,
    api_key: Annotated[str | None, Depends(api_key_header)] = None,
    token: Annotated[str | None, Depends(oauth2_scheme)] = None,
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Yêu cầu xác thực hợp lệ qua header X-API-Key hoặc Bearer JWT",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if api_key:
        if not secrets.compare_digest(api_key.strip(), settings.api_key):
            logger.warning("Từ chối truy cập: X-API-Key không hợp lệ")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API Key không hợp lệ",
                headers={"WWW-Authenticate": "ApiKey"},
            )
        user = await _resolve_api_key_user(db)
        if not user.is_active:
            raise credentials_error
        logger.debug("Xác thực thành công qua X-API-Key (%s)", user.email)
        return user

    if not token:
        raise credentials_error

    try:
        payload = decode_token(token)
        user_id = int(payload["sub"])
        user = await db.get(User, user_id)
    except (jwt.PyJWTError, KeyError, ValueError):
        logger.warning("Từ chối truy cập: JWT token không hợp lệ hoặc đã hết hạn")
        raise credentials_error

    if user is None or not user.is_active:
        raise credentials_error
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_role(*roles: str):
    async def checker(user: CurrentUser) -> User:
        if user.role not in roles:
            logger.warning("Người dùng %s không đủ quyền truy cập (role=%s)", user.email, user.role)
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Không đủ quyền truy cập (yêu cầu quyền Admin)")
        return user

    return checker


AdminUser = Annotated[User, Depends(require_role("admin"))]
