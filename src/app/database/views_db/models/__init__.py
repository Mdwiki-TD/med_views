"""
SQLAlchemy models for the medical views database (revised schema).
"""

from __future__ import annotations

from .base import BaseModel
from .language_count import LanguageCount
from .statistic import Statistic
from .title import Title
from .view import View

__all__ = [
    "BaseModel",
    "Title",
    "View",
    "LanguageCount",
    "Statistic",
]
