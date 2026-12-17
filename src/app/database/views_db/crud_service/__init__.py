"""
CRUD service package.

Layers (each one builds on the previous):
    CRUDServiceHelper -> CRUDUpsertService -> CRUDService
"""

from __future__ import annotations

from .helper import CRUDServiceHelper
from .service import SESSION_VAR, CRUDService
from .upsert import CRUDUpsertService

__all__ = [
    "SESSION_VAR",
    "CRUDService",
    "CRUDServiceHelper",
    "CRUDUpsertService",
]
