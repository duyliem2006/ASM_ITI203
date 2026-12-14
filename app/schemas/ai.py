from typing import Any

from pydantic import BaseModel, Field


class OrderPredictRequest(BaseModel):
    product: str | None = Field(default=None, max_length=255)
    product_description: str = Field(..., min_length=1, max_length=2000)
    quantity: int = Field(default=1, ge=1)
    unit_price: float = Field(default=0.0, ge=0)
    total: float | None = Field(default=None, ge=0)
    items_in_cart: int = Field(default=1, ge=0)
    customer_tier: str = Field(default="Đồng", max_length=50)


class SingleModelPrediction(BaseModel):
    model_key: str
    model_name: str
    is_selected: bool
    predicted_priority: str
    confidence: float
    probabilities: dict[str, float]


class OrderPredictResponse(BaseModel):
    predicted_priority: str
    confidence: float
    probabilities: dict[str, float]
    suggestion: str
    model_name: str
    model_artifact_path: str = "app/ml/models_bundle.pkl"
    loaded_from_cache: bool = True
    all_models_predictions: list[SingleModelPrediction] = []


class ClassMetrics(BaseModel):
    precision: float
    recall: float
    f1_score: float
    support: int


class ConfusionMatrixData(BaseModel):
    labels: list[str]
    matrix: list[list[int]]


class FeatureImportanceItem(BaseModel):
    feature: str
    importance: float


class ModelBenchmark(BaseModel):
    model_key: str
    model_name: str
    is_selected: bool
    hyperparameters: dict[str, Any]
    accuracy: float
    precision_macro: float
    recall_macro: float
    f1_macro: float
    f1_weighted: float
    cv_f1_macro_mean: float = 0.0
    cv_f1_macro_std: float = 0.0
    train_time_ms: float
    per_class: dict[str, ClassMetrics]
    confusion_matrix: ConfusionMatrixData
    top_features: list[FeatureImportanceItem] = []


class PreprocessingSpecs(BaseModel):
    vectorizer: str
    text_column: str
    tfidf_params: dict[str, Any]
    vocab_size: int
    text_only_accuracy: float = 0.0
    pure_product_text_accuracy: float = 0.0
    leakage_audit_note: str = ""
    sample_tokens: list[str]
    numeric_features: list[str]
    categorical_features: list[str]
    total_feature_dim: int
    total_samples: int
    train_samples: int
    test_samples: int
    class_distribution: dict[str, int]


class AITrainResponse(BaseModel):
    selected_model_key: str
    selected_model_name: str
    model_artifact_path: str = "app/ml/models_bundle.pkl"
    trained_at: str
    preprocessing: PreprocessingSpecs
    selected_model: ModelBenchmark
    models_comparison: list[ModelBenchmark]
