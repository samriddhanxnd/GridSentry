"""Structured logging. In Lambda each line is one JSON object, so CloudWatch metric filters can match on its fields."""
import json
import logging
import time
from datetime import datetime, timezone

from app.settings import Settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
               "level": record.levelname, "logger": record.name, "msg": record.getMessage()}
        out.update(getattr(record, "ctx", {}))
        if record.exc_info:
            out["exception"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def configure_logging(settings: Settings) -> None:
    root = logging.getLogger()
    root.setLevel(settings.log_level)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for handler in root.handlers:
        handler.setFormatter(JsonFormatter() if settings.log_format == "json"
                             else logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    # boto3 debug output contains request details; keep it quiet whatever the app level is
    for noisy in ("boto3", "botocore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


request_log = logging.getLogger("gridsentry.request")


async def log_requests(request, call_next):
    """One line per request: method, path, status, duration. Never bodies, headers or query strings."""
    started = time.perf_counter()
    event = request.scope.get("aws.event") or {}
    rid = (event.get("requestContext") or {}).get("requestId")
    try:
        response = await call_next(request)
    except Exception:
        request_log.exception("request", extra={"ctx": {"method": request.method, "path": request.url.path, "status": 500, "request_id": rid}})
        raise
    ms = round((time.perf_counter() - started) * 1000)
    level = logging.ERROR if response.status_code >= 500 else logging.INFO
    request_log.log(level, "request", extra={"ctx": {"method": request.method, "path": request.url.path,
                                                    "status": response.status_code, "ms": ms, "request_id": rid}})
    return response
