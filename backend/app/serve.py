"""
Production entry point for hosting the API as an ordinary server (a container, App Runner, a VM).
On AWS Lambda use app.lambda_handler.handler instead.

    python -m app.serve

It checks the configuration first, so a mistake is one clear line instead of a stack trace.
Environment: PORT (8000), HOST (127.0.0.1; a container sets 0.0.0.0), WEB_CONCURRENCY (1 worker; more than one needs SAMARIUM_STORAGE=dynamodb).
"""
import os
import sys

from app.settings import ConfigError, Settings


def check(env=None) -> tuple[Settings, int]:
    env = os.environ if env is None else env
    settings = Settings.from_env(env)
    try:
        workers = int(env.get("WEB_CONCURRENCY", "1"))
    except ValueError:
        raise ConfigError("WEB_CONCURRENCY must be a whole number") from None
    if workers < 1:
        raise ConfigError("WEB_CONCURRENCY must be at least 1")
    if workers > 1 and settings.storage == "local":
        raise ConfigError("More than one worker needs SAMARIUM_STORAGE=dynamodb. Local JSON storage is not safe across processes.")
    return settings, workers


def main() -> int:
    try:
        _, workers = check()
    except ConfigError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 2
    import uvicorn
    uvicorn.run("app.main:app", host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                workers=workers, server_header=False, timeout_keep_alive=30, log_level=os.environ.get("SAMARIUM_LOG_LEVEL", "info").lower())
    return 0


if __name__ == "__main__":
    sys.exit(main())
