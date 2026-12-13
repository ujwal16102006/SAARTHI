from __future__ import annotations

import logging
from typing import Any

from app.core.masking import mask_pii_text


class PIIMaskingFilter(logging.Filter):
    """Logging filter that scrubs PII from all application and framework logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_pii_text(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {
                    k: mask_pii_text(str(v)) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
            elif isinstance(record.args, tuple):
                sanitized: list[Any] = [
                    mask_pii_text(a) if isinstance(a, str) else a
                    for a in record.args
                ]
                record.args = tuple(sanitized)
        return True


def configure_logging() -> None:
    pii_filter = PIIMaskingFilter()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    for logger_name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy.engine"):
        logger = logging.getLogger(logger_name)
        if not any(isinstance(f, PIIMaskingFilter) for f in logger.filters):
            logger.addFilter(pii_filter)
        for handler in logger.handlers:
            if not any(isinstance(f, PIIMaskingFilter) for f in handler.filters):
                handler.addFilter(pii_filter)
