import pickle

from sklearn.pipeline import Pipeline

from app.services.ai_service import BUNDLE_PATH


def test_ai_pipeline_ram_cache_rbac_and_text_signal(client, user_headers, admin_headers, api_key_headers):
    # 1. Bảo mật & Phân quyền: chưa đăng nhập -> 401; user thường gọi /train -> 403 Forbidden
    assert client.get("/api/v1/ai/metrics").status_code == 401
    assert (
        client.post(
            "/api/v1/ai/predict",
            json={"product_description": "Giao hỏa tốc trong ngày"},
        ).status_code
        == 401
    )
    assert client.post("/api/v1/ai/train", headers=user_headers).status_code == 403

    # 2. Admin (hoặc X-API-Key) huấn luyện Pipeline -> 200 OK
    r_train = client.post("/api/v1/ai/train", headers=admin_headers)
    assert r_train.status_code == 200
    data = r_train.json()

    assert data["selected_model_key"] in {"logistic_regression", "random_forest", "decision_tree"}
    assert data["selected_model"]["is_selected"] is True
    assert data["selected_model"]["cv_f1_macro_mean"] >= 0.85
    assert data["model_artifact_path"] == "app/ml/models_bundle.pkl"
    assert "TfidfVectorizer" in data["preprocessing"]["vectorizer"]
    assert data["preprocessing"]["text_column"] == "product_description"
    # Chứng minh riêng văn bản product_description qua TfidfVectorizer có sức mạnh dự đoán thực sự (>= 80%)
    assert data["preprocessing"]["text_only_accuracy"] >= 0.80
    assert data["preprocessing"]["pure_product_text_accuracy"] > 0.0
    assert data["preprocessing"]["leakage_audit_note"]
    assert data["selected_model"]["accuracy"] >= 0.88

    # 3. Xác minh file .pkl lưu chuẩn sklearn.pipeline.Pipeline và tối ưu dung lượng (< 5 MB)
    assert BUNDLE_PATH.suffix == ".pkl"
    assert BUNDLE_PATH.exists()
    assert BUNDLE_PATH.stat().st_size < 5 * 1024 * 1024
    with BUNDLE_PATH.open("rb") as f:
        loaded_bundle = pickle.load(f)
    assert loaded_bundle["schema_version"] == 3
    assert isinstance(loaded_bundle["selected_pipeline"], Pipeline)
    assert set(loaded_bundle["pipelines"].keys()) == {
        "logistic_regression",
        "random_forest",
        "decision_tree",
    }

    # 4. Đối chiếu cả 3 thuật toán & kiểm tra chọn động theo CV F1-macro
    models = data["models_comparison"]
    assert len(models) == 3
    names = [m["model_name"] for m in models]
    assert names == ["Logistic Regression", "Random Forest Classifier", "Decision Tree"]
    best_by_cv = max(models, key=lambda m: (m["cv_f1_macro_mean"], m["f1_macro"], m["accuracy"]))
    assert data["selected_model_key"] == best_by_cv["model_key"]
    assert sum(1 for m in models if m["is_selected"]) == 1

    # 5. Predict chạy trực tiếp từ RAM Cache (loaded_from_cache == True, không đọc lại ổ cứng)
    r_pred = client.post(
        "/api/v1/ai/predict",
        headers=api_key_headers,
        json={
            "product": "Máy tính xách tay ASUS ROG",
            "product_description": (
                "Máy tính xách tay RTX 4070 nguyên seal dễ vỡ — "
                "Khách doanh nghiệp cần giao hỏa tốc trong ngày để kịp sự kiện, xuất hóa đơn VAT ngay."
            ),
            "customer_tier": "Kim Cương",
            "quantity": 2,
            "unit_price": 32000000.0,
            "total": 64000000.0,
        },
    )
    assert r_pred.status_code == 200
    pred = r_pred.json()
    assert pred["predicted_priority"] == "High"
    assert pred["loaded_from_cache"] is True
    assert "Logistic Regression" in pred["model_name"]
    assert len(pred["all_models_predictions"]) == 3
