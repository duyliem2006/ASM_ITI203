import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.deps import CurrentUser, DbDep
from app.core.security import create_access_token
from app.schemas.token import Token
from app.schemas.user import (
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    ResetPasswordRequest,
    UserCreate,
    UserRead,
)
from app.services import user_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
async def register(data: UserCreate, db: DbDep):
    """Đăng ký tài khoản mới."""
    existing = await user_service.get_by_email(db, data.email)
    if existing:
        logger.warning("Đăng ký thất bại - email đã tồn tại: %s", data.email)
        raise HTTPException(status.HTTP_409_CONFLICT, "Email đã được đăng ký")
    user = await user_service.create(db, data)
    logger.info("Đăng ký tài khoản mới thành công: %s", user.email)
    return user


@router.post("/login", response_model=Token)
async def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], db: DbDep):
    """Đăng nhập và nhận JWT access token."""
    user = await user_service.authenticate(db, form.username, form.password)
    if not user:
        logger.warning("Đăng nhập thất bại cho email: %s", form.username)
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Sai email hoặc mật khẩu",
            headers={"WWW-Authenticate": "Bearer"},
        )
    logger.info("Đăng nhập thành công: %s (role=%s)", user.email, user.role)
    return Token(access_token=create_access_token(str(user.id), user.role))


@router.get("/me", response_model=UserRead)
async def read_me(current_user: CurrentUser):
    """Lấy thông tin người dùng hiện tại (hỗ trợ cả X-API-Key lẫn JWT)."""
    return current_user


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
async def forgot_password(data: ForgotPasswordRequest, db: DbDep):
    """Yêu cầu khôi phục mật khẩu an toàn: tuyệt đối không trả reset_token qua HTTP response (chống Account Takeover & User Enumeration)."""
    token = await user_service.create_reset_token(db, data.email)
    if token:
        # Giả lập gửi kênh out-of-band (email/audit log nội bộ server), không bao giờ lộ ra API response
        logger.info(
            "[OUT-OF-BAND EMAIL SIMULATION] Mã khôi phục mật khẩu cho %s (hiệu lực 15 phút): %s",
            data.email,
            token,
        )
    else:
        logger.info("Yêu cầu khôi phục mật khẩu cho email chưa đăng ký: %s", data.email)

    return ForgotPasswordResponse(
        message="Nếu email tồn tại trong hệ thống, mã khôi phục đã được gửi qua kênh thông báo (xem server log trong môi trường dev)."
    )


@router.post("/reset-password")
async def reset_password(data: ResetPasswordRequest, db: DbDep):
    """Đặt lại mật khẩu bằng mã khôi phục hợp lệ."""
    ok = await user_service.reset_password(db, data.email, data.reset_token, data.new_password)
    if not ok:
        logger.warning("Đặt lại mật khẩu thất bại (token sai/hết hạn) cho: %s", data.email)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Mã khôi phục không hợp lệ hoặc đã hết hạn")
    logger.info("Đổi mật khẩu thành công qua reset token cho: %s", data.email)
    return {"message": "Đổi mật khẩu thành công. Bạn có thể đăng nhập bằng mật khẩu mới."}
