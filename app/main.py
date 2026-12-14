import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.logging_config import setup_logging
from app.db.base import Base
from app.db.session import AsyncSessionLocal, engine
from app.models import order, user  # noqa: F401  nạp đầy đủ các bảng quan hệ vào metadata
from app.schemas.user import UserCreate
from app.services import ai_service, user_service

setup_logging()
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent


async def _init_database_and_models() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as db:
        if not await user_service.get_by_email(db, settings.admin_email):
            await user_service.create(
                db,
                UserCreate(email=settings.admin_email, password=settings.admin_password),
                role="admin",
            )
            logger.info("Đã khởi tạo tài khoản quản trị mặc định: %s", settings.admin_email)
        await ai_service.preload_models(db)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logger.info("Đang khởi động hệ thống ASM 2 - Quản lý Đơn hàng & AI Phân loại (Async ORM)...")
    await _init_database_and_models()
    logger.info("Hệ thống đã sẵn sàng phục vụ request (ML Pipeline đã cache trên RAM).")
    yield
    await engine.dispose()
    logger.info("Đang đóng ứng dụng ASM 2...")


app = FastAPI(
    title="ASM 2 - Hệ thống Quản lý Đơn hàng & AI Phân loại (Orders API)",
    version="2.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_http_requests(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        elapsed_ms = (time.perf_counter() - start) * 1000
        logger.exception("Lỗi không mong muốn khi xử lý %s %s (%.2f ms)", request.method, request.url.path, elapsed_ms)
        raise

    elapsed_ms = (time.perf_counter() - start) * 1000
    logger.info("%s %s -> %d (%.2f ms)", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

# Các route API v1: /api/v1/...
app.include_router(api_router, prefix="/api/v1")


@app.get("/", tags=["public"])
async def root():
    return {"message": "ASM 2 Orders & AI Classification API đang hoạt động"}


@app.get("/health", tags=["public"])
async def health():
    return {"status": "ok"}


@app.get("/web", response_class=HTMLResponse, tags=["web"])
async def web_demo(request: Request):
    return templates.TemplateResponse(request=request, name="index.html")
