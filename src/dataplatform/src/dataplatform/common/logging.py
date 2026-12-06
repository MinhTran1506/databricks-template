"""Logging for jobs: one line per event, `event key=value ...`, secrets redacted.

Job and pipeline driver logs are searched by people under pressure; a fixed `event key=value`
shape makes them greppable and parseable (Log Analytics, the job run page). Values of keys that
look like credentials are never written, even if a caller passes them by mistake.
"""

from __future__ import annotations

import logging
import re
import sys

_SECRET_KEY = re.compile(r"password|secret|token|key|credential", re.IGNORECASE)
_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def get_logger(name: str) -> logging.Logger:
    """A logger that writes to stdout (shown on the job run page) once, however often it is requested."""
    logger = logging.getLogger(name)
    if not any(getattr(h, "_dataplatform", False) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(_FORMAT))
        handler._dataplatform = True
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def looks_secret(key: str) -> bool:
    """True for names like password, client_secret, accessToken, api_key, credential.

    Shared by log redaction and the jobs that refuse such values as plain job parameters: what would
    be masked in a log must not sit in a parameter that the job page shows.
    """
    return bool(_SECRET_KEY.search(key))


def _value(key: str, value: object) -> str:
    if looks_secret(key):
        return "***"
    text = str(value)
    return f'"{text}"' if " " in text else text


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **fields: object) -> None:
    """Log `event key=value ...`; keys containing password/secret/token/key/credential are masked."""
    details = " ".join(f"{k}={_value(k, v)}" for k, v in fields.items())
    logger.log(level, f"{event} {details}".rstrip())
