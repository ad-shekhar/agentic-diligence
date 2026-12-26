"""Versioned `/api/v1` router aggregating domain routers."""

from fastapi import APIRouter

from app.api.v1 import (
    aibom,
    assessments,
    companies,
    evidence,
    ingest,
    projects,
    reports,
)

router = APIRouter(prefix="/api/v1")

router.include_router(projects.router)
router.include_router(ingest.router)
router.include_router(assessments.router)
router.include_router(evidence.router)
router.include_router(reports.router)
router.include_router(aibom.router)
router.include_router(companies.router)
