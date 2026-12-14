"""Công cụ đóng gói file .zip nộp bài sạch lên LMS (tự động loại bỏ venv, .env, cache, logs)."""

from pathlib import Path
import zipfile

ROOT_DIR = Path(__file__).resolve().parent
OUTPUT_ZIP = ROOT_DIR.parent / "ASM_ITA203_Submission.zip"

EXCLUDED_DIRS = {"venv", ".venv", "__pycache__", ".pytest_cache", ".git", "logs", "node_modules"}
EXCLUDED_FILES = {".env", "test.db", "orders_local.db"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".tmp"}


def build_clean_zip(output_path: Path = OUTPUT_ZIP) -> Path:
    count = 0
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(ROOT_DIR.rglob("*")):
            rel = path.relative_to(ROOT_DIR)
            if any(part in EXCLUDED_DIRS for part in rel.parts):
                continue
            if path.is_dir():
                continue
            if path.name in EXCLUDED_FILES or path.suffix in EXCLUDED_SUFFIXES:
                continue
            zf.write(path, arcname=Path("ASM") / rel)
            count += 1

    size_mb = output_path.stat().st_size / (1024 * 1024)
    print(f"Đã đóng gói thành công {count} file sạch vào: {output_path} ({size_mb:.2f} MB)")
    return output_path


if __name__ == "__main__":
    build_clean_zip()
