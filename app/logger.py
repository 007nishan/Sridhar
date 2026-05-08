"""
Centralized logger module for the RDR Dashboard application.

Provides two named loggers:
  - app_logger      → logs/app.log       (used by blueprints and slack_notify)
  - scheduler_logger → logs/scheduler.log (used exclusively by sla_scheduler)

Both loggers use a RotatingFileHandler (10 MB, 5 backups) and a TraceFilter
that injects per-request trace IDs from Flask's g object, falling back to
'scheduler' when called outside a request context.
"""

import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = 'logs'
os.makedirs(LOG_DIR, exist_ok=True)


class TraceFilter(logging.Filter):
    """
    Injects trace_id into each log record.

    During an HTTP request, reads g.trace_id from Flask's application context.
    Outside a request context (e.g., scheduler threads), falls back to 'scheduler'.
    """

    def filter(self, record):
        try:
            from flask import g
            record.trace_id = g.trace_id
        except RuntimeError:
            # No active Flask application/request context (scheduler threads)
            record.trace_id = 'scheduler'
        return True


def _make_logger(name: str, log_file: str) -> logging.Logger:
    """Create and configure a named logger with a RotatingFileHandler."""
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)

    # Avoid adding duplicate handlers if the module is reloaded
    if logger.handlers:
        return logger

    handler = RotatingFileHandler(
        os.path.join(LOG_DIR, log_file),
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=5,
        encoding='utf-8',
    )
    handler.setLevel(logging.DEBUG)

    formatter = logging.Formatter(
        '[%(asctime)s] [%(trace_id)s] [%(levelname)s] [%(module)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    handler.setFormatter(formatter)
    handler.addFilter(TraceFilter())

    logger.addHandler(handler)
    # Prevent log records from propagating to the root logger (avoids duplicate output)
    logger.propagate = False

    return logger


app_logger = _make_logger('rdr.app', 'app.log')
scheduler_logger = _make_logger('rdr.scheduler', 'scheduler.log')
