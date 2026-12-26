"""
Backward-compatible API router aggregator.

Domain endpoints live in modular routers under `app/api/v1/`.
"""

from app.api.v1 import router

__all__ = ["router"]
