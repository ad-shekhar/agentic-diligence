"""
Global Pytest Isolation Fixture (Foundation 2 Hardening).

Guarantees:
1. Pytest NEVER reads or writes the developer/demo SQLite database (`./agentic_diligence.db`).
   `DATABASE_URL` is redirected to an ephemeral TemporaryDirectory BEFORE any test module imports `app.db.session`.
2. Calls to `build_due_diligence_report()` without an explicit `output_dir` are redirected
   to an isolated TemporaryDirectory during tests so repo root stays free of generated files.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import Optional

# Must run at module import time BEFORE any test imports `app.config` or `app.db.session`.
_PYTEST_ROOT_TMP = Path(tempfile.mkdtemp(prefix="agd_pytest_session_"))
_PYTEST_DB_PATH = _PYTEST_ROOT_TMP / "pytest_suite.db"
_PYTEST_REPORTS_DIR = _PYTEST_ROOT_TMP / "reports"
_PYTEST_REPORTS_DIR.mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{_PYTEST_DB_PATH.as_posix()}"
os.environ["AGD_DEFAULT_OUTPUT_DIR"] = str(_PYTEST_REPORTS_DIR)

import pytest  # noqa: E402


@pytest.fixture(autouse=True, scope="session")
def _isolate_default_report_output():
    """
    Redirects default `output_dir='.'` in `build_due_diligence_report` into an ephemeral
    session temp directory so test runs never pollute the repository root with PDF/ZIP/JSON files.
    """
    import app.reporting.builder as builder_mod

    orig_build = builder_mod.build_due_diligence_report

    def _isolated_build(
        db,
        company_id: str,
        pdf_output_path: Optional[str] = None,
        output_dir: Optional[str] = None,
        assessment_id: Optional[str] = None,
    ):
        target_dir = output_dir
        if not target_dir or target_dir == ".":
            target_dir = str(_PYTEST_REPORTS_DIR / company_id[:12])
        target_pdf = pdf_output_path
        if not target_pdf:
            os.makedirs(target_dir, exist_ok=True)
        return orig_build(
            db,
            company_id,
            pdf_output_path=target_pdf,
            output_dir=target_dir,
            assessment_id=assessment_id,
        )

    # Patch module attribute AND existing imports inside packages/tests on best-effort basis
    builder_mod.build_due_diligence_report = _isolated_build
    import app.api.v1.assessments as v1_ass
    import app.api.v1.ingest as v1_ing
    import app.api.v1.reports as v1_rep

    v1_ass.build_due_diligence_report = _isolated_build
    v1_ing.build_due_diligence_report = _isolated_build
    v1_rep.build_due_diligence_report = _isolated_build
    yield


def pytest_sessionfinish(session, exitstatus):
    """Disposes SQLite handles and removes ephemeral pytest temp directory cleanly."""
    try:
        from app.db.session import engine

        engine.dispose()
    except Exception:
        pass
    shutil.rmtree(_PYTEST_ROOT_TMP, ignore_errors=True)
