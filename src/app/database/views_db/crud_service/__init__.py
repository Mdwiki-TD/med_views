"""
CRUD service package.

Layers (each one builds on the previous):
    CRUDServiceHelper -> CRUDUpsertService -> CRUDService
"""

from .helper import CRUDServiceHelper
from .service import CRUDService
from .upsert import CRUDUpsertService

__all__ = [
    "CRUDService",
    "CRUDServiceHelper",
    "CRUDUpsertService",
]
