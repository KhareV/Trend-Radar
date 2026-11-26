"""Content-free HTTP access logging, including unrouteable/encoded attack paths."""
import logging


class SafeHttpAccessFilter(logging.Filter):
    def filter(self, record):
        method, status = "UNKNOWN", "UNKNOWN"
        if isinstance(record.args, tuple) and len(record.args) == 5:
            if record.args[1] in ("GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS", "HEAD"):
                method = record.args[1]
            if type(record.args[4]) is int:
                status = record.args[4]
        record.msg = "HTTP access method=%s status=%s [address/path/query redacted]"
        record.args = (method, status)
        return True


def install():
    for name in ("uvicorn.access", "httpx", "httpx2"):
        logger = logging.getLogger(name)
        if not any(isinstance(f, SafeHttpAccessFilter) for f in logger.filters):
            logger.addFilter(SafeHttpAccessFilter())
