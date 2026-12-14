from fastapi import APIRouter

from app.api.deps import AdminUser, CurrentUser, DbDep
from app.schemas.user import UserRead
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserRead)
async def me(user: CurrentUser):
    return user


@router.get("", response_model=list[UserRead])
async def list_users(db: DbDep, _: AdminUser):
    return await user_service.list_users(db)
