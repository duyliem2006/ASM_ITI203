from fastapi import APIRouter

from app.api.deps import AdminUser, CurrentUser, DbDep
from app.schemas.ai import AITrainResponse, OrderPredictRequest, OrderPredictResponse
from app.services import ai_service

router = APIRouter(prefix="/ai", tags=["ai"])


@router.get("/metrics", response_model=AITrainResponse)
async def get_model_metrics(db: DbDep, _: CurrentUser):
    """Lấy thông số huấn luyện của Logistic Regression và bảng đối chiếu cả 3 thuật toán."""
    return await ai_service.get_metrics(db)


@router.post("/train", response_model=AITrainResponse)
async def train_models(db: DbDep, _: AdminUser):
    """Huấn luyện lại Pipeline 3 mô hình và cập nhật file .pkl + RAM Cache (chỉ dành cho Admin / X-API-Key)."""
    return await ai_service.train_and_evaluate(db)


@router.post("/predict", response_model=OrderPredictResponse)
async def predict_order_priority(data: OrderPredictRequest, db: DbDep, _: CurrentUser):
    """Dự đoán mức độ ưu tiên đơn hàng từ mô hình đã cache trên RAM (nạp từ file .pkl)."""
    return await ai_service.predict_priority(db, data)
