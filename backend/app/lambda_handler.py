"""AWS Lambda entry point for API Gateway HTTP APIs (payload v2). Handler: app.lambda_handler.handler"""
import json
import logging

from mangum import Mangum

from app.data.errors import StorageError
from app.main import create_app
from app.settings import ConfigError

log = logging.getLogger("gridsentry")
_mangum: Mangum | None = None


def handler(event, context):
    """
    The app is built on the first request, not at import time. If DynamoDB or the configuration is
    broken the caller gets a clear 503 and the next request tries again, instead of the function
    crash-looping in its init phase.
    """
    global _mangum
    if _mangum is None:
        try:
            _mangum = Mangum(create_app(), lifespan="off")
        except (StorageError, ConfigError) as e:
            log.error("startup_failed", extra={"ctx": {"reason": str(e)}})
            return {"statusCode": 503, "headers": {"content-type": "application/json"}, "body": json.dumps({"detail": str(e)})}
    return _mangum(event, context)
