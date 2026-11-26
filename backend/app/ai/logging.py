"""Content-free assistant HTTP access records, including rejected paths/queries."""
import logging

from app.ai.safety import unquote


class AssistantAccessLogFilter(logging.Filter):
    def filter(self, record):
        # Decode only for matching. Neither the original nor decoded path is kept.
        message = record.getMessage()
        decoded = message
        for _ in range(3):
            decoded = unquote(decoded)
        if "/api/v2/assistant" in decoded.casefold():
            method, status = "UNKNOWN", "UNKNOWN"
            if isinstance(record.args, tuple) and len(record.args) == 5:
                if record.args[1] in ("GET", "POST", "DELETE", "PUT", "PATCH", "OPTIONS", "HEAD"):
                    method = record.args[1]
                if type(record.args[4]) is int:
                    status = record.args[4]
            record.msg = "assistant HTTP request method=%s status=%s [path and query redacted]"
            record.args = (method, status)
        return True


def install_access_log_filter():
    """Called once from main.py; duplicate installation is harmless."""
    for name in ("uvicorn.access", "httpx", "httpx2"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, AssistantAccessLogFilter) for f in logger.filters):
            logger.addFilter(AssistantAccessLogFilter())
