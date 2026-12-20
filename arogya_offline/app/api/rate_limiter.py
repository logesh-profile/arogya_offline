"""SlowAPI rate limiter utilities returning 429 cleanly without external Redis."""

from __future__ import annotations

import os
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import settings

limiter = Limiter(key_func=get_remote_address)


def auth_rate_limit() -> str:
    return (os.getenv("AROGYA_RATE_LIMIT_AUTH") or settings.rate_limit_auth).strip()


def api_rate_limit() -> str:
    return (os.getenv("AROGYA_RATE_LIMIT_API") or settings.rate_limit_api).strip()
