import asyncio
import json
import logging
import pickle
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi.concurrency import run_in_threadpool
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.order import Order
from app.schemas.ai import (
    AITrainResponse,
    OrderPredictRequest,
    OrderPredictResponse,
    SingleModelPrediction,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MODEL_DIR = Path(__file__).resolve().parent.parent / "ml"
BUNDLE_PATH = MODEL_DIR / "models_bundle.pkl"
METRICS_PATH = MODEL_DIR / "metrics.json"
DATA_DIR = BASE_DIR / "database"

logger = logging.getLogger(__name__)

LABELS = ["High", "Medium", "Low"]
NUMERIC_COLS = ["total", "quantity", "unit_price", "items_in_cart"]
CAT_COLS = ["customer_tier"]
FEATURE_COLS = ["product_description", *NUMERIC_COLS, *CAT_COLS]

# Danh sách hư từ (stop-words) tiếng Việt phổ biến để loại bỏ nhiễu cho TfidfVectorizer
VIETNAMESE_STOP_WORDS = [
    "và", "của", "các", "có", "được", "trong", "cho", "với", "nếu", "khi",
    "này", "theo", "tại", "bởi", "một", "những", "như", "từ", "đến", "hoặc",
    "qua", "là", "để", "về", "ra", "lên", "xuống", "vào", "cũng", "đã",
    "sẽ", "đang", "kèm", "cần", "phiên", "bản", "trang", "bị", "mẫu", "màu",
    "thương", "hiệu", "sản", "phẩm", "ghi", "chú", "vận", "hành", "đơn", "hàng",
]

_SUGGESTIONS = {
    "High": (
        "Ưu tiên CAO (Xử lý hỏa tốc): Xác nhận đơn trong 30 phút, phân bổ kho gần nhất, "
        "ưu tiên bàn giao đơn vị vận chuyển nhanh và theo dõi sát hành trình."
    ),
    "Medium": (
        "Ưu tiên TRUNG BÌNH (Tiêu chuẩn): Đóng gói và bàn giao vận chuyển trong vòng 24 giờ, "
        "cập nhật mã vận đơn tự động cho khách hàng."
    ),
    "Low": (
        "Ưu tiên THẤP (Tiết kiệm): Gom đơn theo khung giờ cố định và tối ưu tuyến giao hàng tiêu chuẩn "
        "để tiết kiệm chi phí vận hành."
    ),
}

# In-memory Singleton Cache giúp không phải đọc lại file .pkl từ ổ cứng trên mỗi request /predict
_CACHE_LOCK = threading.Lock()
_ASYNC_TRAIN_LOCK = asyncio.Lock()
_BUNDLE_CACHE: dict[str, Any] | None = None
_METRICS_CACHE: AITrainResponse | None = None


def _load_csv_fallback_dataframe() -> pd.DataFrame:
    """Đọc dữ liệu huấn luyện từ các bảng CSV chuẩn hóa 3NF nếu DB chưa seed."""
    orders_df = pd.read_csv(DATA_DIR / "orders.csv", encoding="utf-8")
    if "id" in orders_df.columns and "order_id" not in orders_df.columns:
        orders_df = orders_df.rename(columns={"id": "order_id"})

    if (DATA_DIR / "customers.csv").exists() and "customer_id" in orders_df.columns:
        cust = (
            pd.read_csv(DATA_DIR / "customers.csv", encoding="utf-8")[["id", "customer_tier"]]
            .drop_duplicates("id")
            .rename(columns={"id": "customer_id"})
        )
        orders_df = orders_df.merge(cust, on="customer_id", how="left")

    if (DATA_DIR / "order_items.csv").exists():
        items = pd.read_csv(DATA_DIR / "order_items.csv", encoding="utf-8")
        if (DATA_DIR / "products.csv").exists() and "product_id" in items.columns:
            prods = (
                pd.read_csv(DATA_DIR / "products.csv", encoding="utf-8")
                .drop_duplicates("id")
                .rename(columns={"id": "product_id"})
            )
            items = items.merge(prods, on="product_id", how="left")
        items_agg = items.groupby("order_id", as_index=False).agg(
            {
                "quantity": "sum",
                "price": "mean",
                "product_name": lambda s: "; ".join(dict.fromkeys(s.dropna().astype(str))),
                "product_description": "first",
            }
        )
        orders_df = orders_df.merge(items_agg, on="order_id", how="left")

    prod_name = orders_df.get("product_name", pd.Series([""] * len(orders_df))).fillna("").astype(str)
    prod_desc = orders_df.get("product_description", pd.Series(["Sản phẩm"] * len(orders_df))).fillna("").astype(str)
    note = orders_df.get("fulfillment_note", pd.Series([""] * len(orders_df))).fillna("").astype(str).str.strip()

    # Giữ định dạng đồng nhất với seed_orders.py để tránh lệch dữ liệu giữa DB và CSV fallback
    combined_desc = prod_desc.where(note == "", prod_desc + " — Ghi chú vận hành: " + note)
    orders_df["product_description"] = (prod_name + " " + combined_desc).str.strip()
    orders_df["total"] = pd.to_numeric(orders_df.get("total", 0.0), errors="coerce").fillna(0.0)
    orders_df["quantity"] = pd.to_numeric(orders_df.get("quantity", 1), errors="coerce").fillna(1).astype(int)
    orders_df["unit_price"] = pd.to_numeric(orders_df.get("price", 0.0), errors="coerce").fillna(0.0)
    orders_df["items_in_cart"] = pd.to_numeric(orders_df.get("items_in_cart", 1), errors="coerce").fillna(1).astype(int)
    orders_df["customer_tier"] = orders_df.get("customer_tier", "Đồng").fillna("Đồng").astype(str)
    orders_df["priority"] = orders_df["priority"].where(orders_df["priority"].isin(LABELS), "Medium")
    return orders_df[[*FEATURE_COLS, "priority"]]


async def _load_training_dataframe_async(db: AsyncSession | None) -> pd.DataFrame:
    """Truy vấn bất đồng bộ chỉ các cột cần thiết từ bảng orders (tránh nạp toàn bộ ORM object nặng vào RAM)."""
    if db is not None:
        stmt = select(
            Order.product,
            Order.product_description,
            Order.total,
            Order.quantity,
            Order.unit_price,
            Order.items_in_cart,
            Order.customer_tier,
            Order.priority,
        ).where(Order.priority.in_(LABELS))
        rows = (await db.execute(stmt)).all()
        if len(rows) >= 50:
            records = [
                {
                    "product_description": f"{r.product or ''} {r.product_description or ''}".strip(),
                    "total": float(r.total or 0.0),
                    "quantity": int(r.quantity or 1),
                    "unit_price": float(r.unit_price or 0.0),
                    "items_in_cart": int(r.items_in_cart or 1),
                    "customer_tier": str(r.customer_tier or "Đồng"),
                    "priority": str(r.priority or "Medium"),
                }
                for r in rows
            ]
            return pd.DataFrame(records)

    return await run_in_threadpool(_load_csv_fallback_dataframe)


def _build_tfidf_vectorizer() -> TfidfVectorizer:
    return TfidfVectorizer(
        max_features=450,
        ngram_range=(1, 2),
        sublinear_tf=True,
        min_df=3,
        token_pattern=r"(?u)\b[^\W\d_]{2,}\b",
        stop_words=VIETNAMESE_STOP_WORDS,
    )


def _build_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("tfidf", _build_tfidf_vectorizer(), "product_description"),
            ("num", StandardScaler(), NUMERIC_COLS),
            ("cat", OneHotEncoder(handle_unknown="ignore"), CAT_COLS),
        ]
    )


def _extract_feature_names(preprocessor: ColumnTransformer) -> list[str]:
    names: list[str] = []
    tfidf: TfidfVectorizer = preprocessor.named_transformers_["tfidf"]
    names.extend([f"tfidf:{t}" for t in tfidf.get_feature_names_out()])
    names.extend(NUMERIC_COLS)
    ohe: OneHotEncoder = preprocessor.named_transformers_["cat"]
    names.extend([str(c) for c in ohe.get_feature_names_out(CAT_COLS)])
    return names


def _strip_operational_note(series: pd.Series) -> pd.Series:
    """Tách bỏ phần ghi chú vận hành để kiểm định trung thực sức mạnh của mô tả sản phẩm thuần túy (chống data leakage)."""
    return series.astype(str).str.split("— Ghi chú vận hành:", n=1).str[0].str.strip()


def _train_from_dataframe_sync(df: pd.DataFrame) -> AITrainResponse:
    """Thực thi huấn luyện Scikit-learn Pipeline (CPU-bound), 5-fold CV, chọn model động và cập nhật RAM Cache + .pkl."""
    global _BUNDLE_CACHE, _METRICS_CACHE

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("Bắt đầu huấn luyện Scikit-learn Pipeline trên %d mẫu dữ liệu...", len(df))

    X = df[FEATURE_COLS]
    y = df["priority"]

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    # 1) Đánh giá độc lập sức mạnh ngữ nghĩa của TfidfVectorizer trên toàn bộ product_description
    text_only_pipe = Pipeline(
        [
            ("tfidf", _build_tfidf_vectorizer()),
            ("clf", LogisticRegression(max_iter=1000, random_state=42)),
        ]
    )
    text_only_pipe.fit(X_train["product_description"], y_train)
    text_only_acc = round(
        float(accuracy_score(y_test, text_only_pipe.predict(X_test["product_description"]))),
        4,
    )

    # 2) Kiểm định Data Leakage: đánh giá riêng mô tả sản phẩm thuần túy (đã loại bỏ '— Ghi chú vận hành: ...')
    pure_train_text = _strip_operational_note(X_train["product_description"])
    pure_test_text = _strip_operational_note(X_test["product_description"])
    pure_text_pipe = Pipeline(
        [
            ("tfidf", _build_tfidf_vectorizer()),
            ("clf", LogisticRegression(max_iter=1000, random_state=42)),
        ]
    )
    pure_text_pipe.fit(pure_train_text, y_train)
    pure_product_text_acc = round(
        float(accuracy_score(y_test, pure_text_pipe.predict(pure_test_text))),
        4,
    )
    leakage_audit_note = (
        f"Mô tả đầy đủ (gồm ghi chú vận hành) đạt {text_only_acc:.2%}; "
        f"mô tả sản phẩm thuần túy (đã tách ghi chú vận hành) đạt {pure_product_text_acc:.2%}. "
        "Khi dự đoán thực tế không có ghi chú vận hành, mô hình kết hợp thêm đặc trưng số (total, unit_price, quantity) và customer_tier."
    )

    candidate_specs: list[tuple[str, str, Any, dict[str, Any]]] = [
        (
            "logistic_regression",
            "Logistic Regression",
            LogisticRegression(max_iter=1000, random_state=42),
            {"solver": "lbfgs", "max_iter": 1000, "random_state": 42},
        ),
        (
            "random_forest",
            "Random Forest Classifier",
            RandomForestClassifier(
                n_estimators=60,
                max_depth=11,
                max_features="sqrt",
                min_samples_leaf=5,
                random_state=42,
                n_jobs=-1,
            ),
            {
                "n_estimators": 60,
                "max_depth": 11,
                "max_features": "sqrt",
                "min_samples_leaf": 5,
                "criterion": "gini",
                "random_state": 42,
            },
        ),
        (
            "decision_tree",
            "Decision Tree",
            DecisionTreeClassifier(max_depth=10, min_samples_leaf=5, random_state=42),
            {"criterion": "gini", "max_depth": 10, "min_samples_leaf": 5, "random_state": 42},
        ),
    ]

    cv_splitter = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    trained_pipelines: dict[str, Pipeline] = {}
    benchmarks: list[dict[str, Any]] = []

    for key, display_name, clf, hyperparams in candidate_specs:
        pipe = Pipeline(
            [
                ("preprocessor", _build_preprocessor()),
                ("classifier", clf),
            ]
        )
        t0 = time.perf_counter()
        cv_scores = cross_val_score(
            pipe,
            X_train,
            y_train,
            cv=cv_splitter,
            scoring="f1_macro",
            n_jobs=-1,
        )
        pipe.fit(X_train, y_train)
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)

        y_pred = pipe.predict(X_test)
        report = classification_report(y_test, y_pred, labels=LABELS, output_dict=True, zero_division=0)
        cm = confusion_matrix(y_test, y_pred, labels=LABELS).tolist()

        prep: ColumnTransformer = pipe.named_steps["preprocessor"]
        fitted_clf = pipe.named_steps["classifier"]
        feature_names = _extract_feature_names(prep)

        top_feats: list[dict[str, Any]] = []
        if hasattr(fitted_clf, "feature_importances_"):
            importances = np.asarray(fitted_clf.feature_importances_, dtype=float)
            top_idx = np.argsort(importances)[::-1][:12]
            top_feats = [
                {"feature": feature_names[idx], "importance": round(float(importances[idx]), 4)}
                for idx in top_idx
            ]
        elif hasattr(fitted_clf, "coef_"):
            mean_abs = np.mean(np.abs(fitted_clf.coef_), axis=0)
            norm = mean_abs / (mean_abs.sum() or 1.0)
            top_idx = np.argsort(norm)[::-1][:12]
            top_feats = [
                {"feature": feature_names[idx], "importance": round(float(norm[idx]), 4)}
                for idx in top_idx
            ]

        per_class = {
            lbl: {
                "precision": round(float(report[lbl]["precision"]), 4),
                "recall": round(float(report[lbl]["recall"]), 4),
                "f1_score": round(float(report[lbl]["f1-score"]), 4),
                "support": int(report[lbl]["support"]),
            }
            for lbl in LABELS
        }

        trained_pipelines[key] = pipe
        benchmarks.append(
            {
                "model_key": key,
                "model_name": display_name,
                "is_selected": False,
                "hyperparameters": hyperparams,
                "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
                "precision_macro": round(float(precision_score(y_test, y_pred, average="macro", zero_division=0)), 4),
                "recall_macro": round(float(recall_score(y_test, y_pred, average="macro", zero_division=0)), 4),
                "f1_macro": round(float(f1_score(y_test, y_pred, average="macro", zero_division=0)), 4),
                "f1_weighted": round(float(f1_score(y_test, y_pred, average="weighted", zero_division=0)), 4),
                "cv_f1_macro_mean": round(float(np.mean(cv_scores)), 4),
                "cv_f1_macro_std": round(float(np.std(cv_scores)), 4),
                "train_time_ms": elapsed_ms,
                "per_class": per_class,
                "confusion_matrix": {"labels": LABELS, "matrix": cm},
                "top_features": top_feats,
            }
        )

    # Chọn mô hình tốt nhất một cách tự động theo 5-fold CV F1-macro (phá hòa bằng test F1-macro và accuracy)
    selected_bench = max(
        benchmarks,
        key=lambda b: (b["cv_f1_macro_mean"], b["f1_macro"], b["accuracy"]),
    )
    selected_key = selected_bench["model_key"]
    selected_name = selected_bench["model_name"]
    selected_bench["is_selected"] = True

    selected_prep: ColumnTransformer = trained_pipelines[selected_key].named_steps["preprocessor"]
    tfidf_vec: TfidfVectorizer = selected_prep.named_transformers_["tfidf"]
    vocab_tokens = list(tfidf_vec.get_feature_names_out())
    total_feature_dim = len(_extract_feature_names(selected_prep))

    class_dist = {k: int(v) for k, v in y.value_counts().to_dict().items()}
    # Lấy các cụm từ ghép (bigram) tiêu biểu để minh họa trực quan chất lượng từ vựng tiếng Việt
    bigram_samples = [t for t in vocab_tokens if " " in t][:12]
    unigram_samples = [t for t in vocab_tokens if " " not in t][:6]
    sample_tokens = (bigram_samples + unigram_samples)[:18]

    preprocessing_info = {
        "vectorizer": "TfidfVectorizer (inside sklearn.pipeline.Pipeline)",
        "text_column": "product_description",
        "tfidf_params": {
            "max_features": 450,
            "ngram_range": "(1, 2)",
            "min_df": 3,
            "sublinear_tf": True,
            "vietnamese_stop_words": len(VIETNAMESE_STOP_WORDS),
        },
        "vocab_size": len(vocab_tokens),
        "text_only_accuracy": text_only_acc,
        "pure_product_text_accuracy": pure_product_text_acc,
        "leakage_audit_note": leakage_audit_note,
        "sample_tokens": sample_tokens,
        "numeric_features": NUMERIC_COLS,
        "categorical_features": CAT_COLS,
        "total_feature_dim": total_feature_dim,
        "total_samples": int(len(df)),
        "train_samples": int(len(X_train)),
        "test_samples": int(len(X_test)),
        "class_distribution": class_dist,
    }

    payload = {
        "selected_model_key": selected_key,
        "selected_model_name": selected_name,
        "model_artifact_path": "app/ml/models_bundle.pkl",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "preprocessing": preprocessing_info,
        "selected_model": selected_bench,
        "models_comparison": benchmarks,
    }

    bundle = {
        "schema_version": 3,
        "selected_key": selected_key,
        "selected_pipeline": trained_pipelines[selected_key],
        "pipelines": trained_pipelines,
        "names": {b["model_key"]: b["model_name"] for b in benchmarks},
    }

    tmp_bundle_path = MODEL_DIR / "models_bundle.pkl.tmp"
    with tmp_bundle_path.open("wb") as f:
        pickle.dump(bundle, f, protocol=pickle.HIGHEST_PROTOCOL)
    tmp_bundle_path.replace(BUNDLE_PATH)

    METRICS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    metrics_resp = AITrainResponse(**payload)

    with _CACHE_LOCK:
        _BUNDLE_CACHE = bundle
        _METRICS_CACHE = metrics_resp

    logger.info(
        "Huấn luyện hoàn tất: model=%s | full_acc=%.4f | text_only_acc=%.4f | file=%s (%.2f MB) -> đã nạp RAM Cache",
        payload["selected_model_name"],
        selected_bench["accuracy"],
        text_only_acc,
        BUNDLE_PATH.name,
        BUNDLE_PATH.stat().st_size / (1024 * 1024),
    )
    return metrics_resp


async def train_and_evaluate(db: AsyncSession | None = None) -> AITrainResponse:
    """Huấn luyện lại toàn bộ Pipeline bất đồng bộ (có khóa chống race condition khi gọi đồng thời)."""
    async with _ASYNC_TRAIN_LOCK:
        df = await _load_training_dataframe_async(db)
        return await run_in_threadpool(_train_from_dataframe_sync, df)


def _load_bundle_from_disk_once() -> dict[str, Any] | None:
    """Đọc file .pkl vào RAM đúng 1 lần duy nhất nếu file hợp lệ (schema_version == 3)."""
    global _BUNDLE_CACHE
    with _CACHE_LOCK:
        if _BUNDLE_CACHE is not None:
            return _BUNDLE_CACHE
        if not BUNDLE_PATH.exists():
            return None
        try:
            with BUNDLE_PATH.open("rb") as f:
                bundle = pickle.load(f)
            if not isinstance(bundle, dict) or bundle.get("schema_version") != 3 or "pipelines" not in bundle:
                logger.warning("Phát hiện file %s phiên bản cũ, sẽ tự động huấn luyện lại Pipeline mới.", BUNDLE_PATH.name)
                return None
            _BUNDLE_CACHE = bundle
            logger.info("Đã nạp mô hình AI từ %s vào bộ nhớ RAM Cache.", BUNDLE_PATH.name)
            return _BUNDLE_CACHE
        except Exception:
            logger.exception("Không thể đọc file %s, sẽ huấn luyện lại.", BUNDLE_PATH.name)
            return None


async def preload_models(db: AsyncSession | None = None) -> None:
    """Khởi tạo và nạp sẵn mô hình vào RAM ngay trong FastAPI lifespan."""
    bundle = await run_in_threadpool(_load_bundle_from_disk_once)
    if bundle is None or not METRICS_PATH.exists():
        await train_and_evaluate(db)


async def _ensure_bundle_cached(db: AsyncSession | None = None) -> tuple[dict[str, Any], bool]:
    """Trả về (bundle, loaded_from_ram_cache). Nếu đã có trong RAM thì không đọc đĩa."""
    if _BUNDLE_CACHE is not None:
        return _BUNDLE_CACHE, True
    bundle = await run_in_threadpool(_load_bundle_from_disk_once)
    if bundle is not None:
        return bundle, False
    await train_and_evaluate(db)
    assert _BUNDLE_CACHE is not None
    return _BUNDLE_CACHE, False


async def get_metrics(db: AsyncSession | None = None) -> AITrainResponse:
    global _METRICS_CACHE
    if _METRICS_CACHE is not None and _BUNDLE_CACHE is not None:
        return _METRICS_CACHE

    await _ensure_bundle_cached(db)
    if METRICS_PATH.exists():
        try:
            data = json.loads(METRICS_PATH.read_text(encoding="utf-8"))
            _METRICS_CACHE = AITrainResponse(**data)
            return _METRICS_CACHE
        except Exception:
            logger.warning("File metrics.json không khớp schema mới, tiến hành huấn luyện lại...")
    return await train_and_evaluate(db)


def _predict_from_bundle_sync(bundle: dict[str, Any], req: OrderPredictRequest, from_cache: bool) -> OrderPredictResponse:
    pipelines: dict[str, Pipeline] = bundle["pipelines"]
    names: dict[str, str] = bundle["names"]
    selected_key: str = bundle["selected_key"]

    total = req.total if req.total is not None else round(req.quantity * req.unit_price, 2)
    text_val = f"{req.product or ''} {req.product_description}".strip()

    input_df = pd.DataFrame(
        [
            {
                "product_description": text_val,
                "total": total,
                "quantity": req.quantity,
                "unit_price": req.unit_price,
                "items_in_cart": req.items_in_cart,
                "customer_tier": req.customer_tier or "Đồng",
            }
        ]
    )

    all_preds: list[SingleModelPrediction] = []
    selected_pred_str = "Medium"
    selected_conf = 0.0
    selected_probs: dict[str, float] = {}

    for key in ["logistic_regression", "random_forest", "decision_tree"]:
        pipe = pipelines[key]
        pred = str(pipe.predict(input_df)[0])
        proba_arr = pipe.predict_proba(input_df)[0]
        classes = [str(c) for c in pipe.classes_]
        probs = {cls: round(float(p), 4) for cls, p in zip(classes, proba_arr)}
        conf = probs.get(pred, max(probs.values()))
        is_sel = key == selected_key

        all_preds.append(
            SingleModelPrediction(
                model_key=key,
                model_name=names[key],
                is_selected=is_sel,
                predicted_priority=pred,
                confidence=conf,
                probabilities=probs,
            )
        )
        if is_sel:
            selected_pred_str = pred
            selected_conf = conf
            selected_probs = probs

    logger.info(
        "Dự đoán AI (cache=%s) -> priority=%s (confidence=%.4f)",
        from_cache,
        selected_pred_str,
        selected_conf,
    )
    return OrderPredictResponse(
        predicted_priority=selected_pred_str,
        confidence=selected_conf,
        probabilities=selected_probs,
        suggestion=_SUGGESTIONS.get(selected_pred_str, _SUGGESTIONS["Medium"]),
        model_name=f"{names[selected_key]} (Pipeline + TfidfVectorizer)",
        model_artifact_path="app/ml/models_bundle.pkl",
        loaded_from_cache=from_cache,
        all_models_predictions=all_preds,
    )


async def predict_priority(db: AsyncSession | None, req: OrderPredictRequest) -> OrderPredictResponse:
    bundle, from_cache = await _ensure_bundle_cached(db)
    return await run_in_threadpool(_predict_from_bundle_sync, bundle, req, from_cache)
