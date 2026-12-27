"""
Isolated E2E test server launcher for Playwright.

Boots Uvicorn on 127.0.0.1:8109 backed by a fresh SQLite database inside
./artifacts/e2e_test.db so local dev databases are never mutated.
"""

import os
import sys

import uvicorn

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT_DIR)

artifacts_dir = os.path.join(ROOT_DIR, "artifacts")
os.makedirs(artifacts_dir, exist_ok=True)

e2e_db_path = os.path.join(artifacts_dir, "e2e_test.db")
for suffix in ("", "-wal", "-shm"):
    candidate = e2e_db_path + suffix
    if os.path.exists(candidate):
        os.remove(candidate)

os.environ["DATABASE_URL"] = f"sqlite:///{e2e_db_path.replace(os.sep, '/')}"
os.environ["AGD_DEFAULT_OUTPUT_DIR"] = os.path.join(artifacts_dir, "e2e_reports")

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8109, log_level="warning")
