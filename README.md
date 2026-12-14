# ASM 2 - Hệ thống Quản lý Đơn hàng & AI Phân loại Tự động (FastAPI Async + SQLAlchemy 2.0)

## Kiến trúc kỹ thuật & Điểm nổi bật

- **Module 1 (Quản lý đơn hàng — Native Async ORM & CSDL quan hệ Hybrid)**:
  - Sử dụng **`AsyncEngine` + `AsyncSession`** thực thụ (`sqlalchemy.ext.asyncio` với `asyncpg` cho PostgreSQL và `aiosqlite` cho kiểm thử SQLite).
  - Thiết kế CSDL quan hệ dạng **Hybrid (Normalized core + Snapshot columns)**: 4 bảng có khóa ngoại (`customers` -> `orders` -> `order_items` <- `products`) cùng bảng người dùng `asm_users`, kết hợp lưu snapshot thông tin đơn tại thời điểm đặt trên `orders` để tối ưu hiệu năng truy vấn đọc và giữ nguyên lịch sử đơn hàng. Mọi thao tác `POST`/`PUT`/`PATCH` đều đồng bộ `customer_fk`, `product_fk` và bản ghi `order_items`.
  - Đầy đủ CRUD (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`) có `response_model` chuẩn Pydantic ở mọi endpoint, giới hạn an toàn `limit <= 200`, kiểm tra chống trùng mã `order_id` (`409 Conflict`), tìm kiếm đa điều kiện và thống kê doanh thu qua **SQL `GROUP BY`**.
  - **Tự động phân loại AI khi tạo đơn**: Nếu gọi `POST /api/v1/orders` mà không truyền `priority` (hoặc để `null`), Backend tự động suy luận `priority` bằng mô hình ML đang cache trên RAM.
- **Module 2 (AI phân loại đơn hàng — `sklearn.pipeline.Pipeline`, 5-Fold CV & RAM Cache `.pkl`)**:
  - Tiền xử lý tiếng Việt trên `product_description` bằng `TfidfVectorizer` (`ngram_range=(1, 2)`, `sublinear_tf=True`, lọc hư từ stop-words tiếng Việt & nhiễu số thuần túy), đóng gói trọn gói cùng `ColumnTransformer` vào **`sklearn.pipeline.Pipeline`**.
  - Huấn luyện, kiểm định chéo **5-fold Stratified Cross-Validation** (`cv_f1_macro_mean ± std`) và đối chiếu khách quan cả 3 mô hình: **Logistic Regression**, **Random Forest Classifier**, và **Decision Tree**; hệ thống **tự động chọn động mô hình tốt nhất** theo điểm CV F1-macro thay vì gán cứng.
  - Bổ sung kiểm định minh bạch **Data Leakage Audit** (`pure_product_text_accuracy` khi tách ghi chú vận hành so với `text_only_accuracy` đầy đủ).
  - Lưu trữ tại **`app/ml/models_bundle.pkl`** (schema v3) và **nạp sẵn lên RAM Cache một lần duy nhất trong `lifespan`** (không đọc lại ổ cứng trên mỗi request `/predict`, có `asyncio.Lock` chống race-condition khi train lại).
- **Hệ thống & Bảo mật (Y4)**:
  - Toàn bộ endpoint dữ liệu đơn hàng và dự đoán AI đều yêu cầu xác thực qua **`X-API-Key`** (so sánh hằng thời gian `secrets.compare_digest`) hoặc **Bearer JWT** (mật khẩu băm Argon2). Riêng `POST /api/v1/ai/train` giới hạn quyền **`AdminUser`**.
  - Kiểm tra cấu hình bảo mật khi khởi động (`ENVIRONMENT=production` sẽ từ chối chạy nếu `SECRET_KEY`, `API_KEY`, hoặc `ADMIN_PASSWORD` còn dùng giá trị mặc định yếu).
  - Khôi phục mật khẩu an toàn (không lộ `reset_token` trong HTTP response, ghi kênh out-of-band log nội bộ), giao diện Web chống XSS (`escapeHtml`) và không hardcode bất kỳ mật khẩu/API Key nào trong HTML.
  - Script `seed_orders.py` chạy ở chế độ an toàn mặc định (không tự `DROP TABLE` nếu DB đã có dữ liệu; chỉ reset khi truyền cờ `--reset`).
  - Hệ thống Logging ghi đồng thời ra Console và file xoay vòng `logs/app.log` kèm HTTP latency middleware.

## Cài đặt & Chạy Local (Windows PowerShell)

```powershell
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Cập nhật thông số DATABASE_URL, SECRET_KEY, API_KEY, ADMIN_PASSWORD trong file .env
python seed_orders.py
fastapi dev
```

- **Giao diện Web**: http://127.0.0.1:8000/web
- **Swagger UI**: http://127.0.0.1:8000/docs (hỗ trợ nút **Authorize** cho cả `X-API-Key` và `OAuth2/JWT`)

## Chạy Kiểm thử Tự động (Pytest)

```powershell
.\venv\Scripts\python.exe -m pytest -v
```

## Đóng gói File `.zip` Sạch để Nộp LMS

Không nén trực tiếp cả thư mục chứa `venv/` và `.env`. Chạy lệnh sau để xuất gói nộp bài sạch (`ASM_ITA203_Submission.zip`):

```powershell
.\venv\Scripts\python.exe export_submission_zip.py
```
