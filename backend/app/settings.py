"""All configuration comes from environment variables. Nothing here needs AWS to run locally."""
import os
import re
from dataclasses import dataclass
from pathlib import Path


class ConfigError(ValueError):
    """An environment variable has a value the app cannot use. The message is safe to show."""


def _int(env, name: str, default: int, low: int = 0) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got '{raw}'") from None
    if value < low:
        raise ConfigError(f"{name} must be at least {low}")
    return value


ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d{1,5})?$")
LOCAL = re.compile(r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$")


def _origins(raw: str, production: bool) -> tuple[str, ...]:
    """Browser origins allowed to call the API. Exact origins only: no '*', no path, no trailing slash."""
    origins = tuple(o.strip() for o in raw.split(",") if o.strip())
    for o in origins:
        if not ORIGIN.match(o):
            raise ConfigError(f"SAMARIUM_CORS_ORIGINS has '{o}'. Use exact origins such as https://main.d1abc.amplifyapp.com "
                              "(scheme and host, no path, no trailing slash, no '*').")
        if production and o.startswith("http://") and not LOCAL.match(o):
            raise ConfigError(f"SAMARIUM_CORS_ORIGINS has '{o}'. In production a website origin must use https.")
    return origins


@dataclass(frozen=True)
class Settings:
    storage: str = "local"                         # "local" (JSON file, no AWS) or "dynamodb"
    state_path: Path = Path(".data/simulation.json")
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    topology_id: str = "port-meridian"             # partition key of the topology tables
    simulation_id: str = "default"                 # partition key of the state tables
    table_prefix: str = "GridSentry-"
    ddb_endpoint: str | None = None                # DynamoDB Local / LocalStack
    region: str | None = None
    history_ttl_days: int = 0                      # 0 keeps every snapshot forever
    log_format: str = "text"                       # "json" in Lambda, so CloudWatch can filter on fields
    log_level: str = "INFO"
    environment: str = "development"               # "production" is implied on Lambda; it makes the safe settings mandatory
    enable_docs: bool = True                       # /docs, /redoc and /openapi.json. Off by default in production
    max_body_bytes: int = 65_536                   # larger request bodies get a 413 before they are read

    @classmethod
    def from_env(cls, env=None, state_path: Path | None = None) -> "Settings":
        env = os.environ if env is None else env
        storage = env.get("SAMARIUM_STORAGE", "local").strip().lower() or "local"
        if storage not in {"local", "dynamodb"}:
            raise ConfigError(f"SAMARIUM_STORAGE must be 'local' or 'dynamodb', got '{storage}'")
        in_lambda = bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))
        environment = (env.get("SAMARIUM_ENV") or ("production" if in_lambda else "development")).strip().lower()
        if environment not in {"development", "production"}:
            raise ConfigError(f"SAMARIUM_ENV must be 'development' or 'production', got '{environment}'")
        production = environment == "production"
        fmt = (env.get("SAMARIUM_LOG_FORMAT") or ("json" if in_lambda else "text")).lower()
        if fmt not in {"json", "text"}:
            raise ConfigError("SAMARIUM_LOG_FORMAT must be 'json' or 'text'")
        raw_origins = env.get("SAMARIUM_CORS_ORIGINS", "").strip()
        if not raw_origins:
            if production:
                raise ConfigError("SAMARIUM_CORS_ORIGINS is not set. List the website origin(s) allowed to call this API, "
                                  "for example https://main.d1abc.amplifyapp.com")
            raw_origins = "http://localhost:5173"      # development convenience only
        docs = (env.get("SAMARIUM_ENABLE_DOCS") or ("false" if production else "true")).strip().lower()
        if docs not in {"true", "false"}:
            raise ConfigError("SAMARIUM_ENABLE_DOCS must be 'true' or 'false'")
        return cls(
            storage=storage,
            state_path=state_path or Path(env.get("SAMARIUM_STATE_PATH", ".data/simulation.json")),
            cors_origins=_origins(raw_origins, production),
            topology_id=env.get("SAMARIUM_TOPOLOGY_ID", "port-meridian").strip(),
            simulation_id=env.get("SAMARIUM_SIMULATION_ID", "default").strip(),
            table_prefix=env.get("SAMARIUM_DDB_TABLE_PREFIX", "GridSentry-"),
            ddb_endpoint=env.get("SAMARIUM_DDB_ENDPOINT") or None,
            region=env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION") or None,
            history_ttl_days=_int(env, "SAMARIUM_HISTORY_TTL_DAYS", 0),
            log_format=fmt,
            log_level=(env.get("SAMARIUM_LOG_LEVEL") or "INFO").upper(),
            environment=environment,
            enable_docs=docs == "true",
            max_body_bytes=_int(env, "SAMARIUM_MAX_BODY_BYTES", 65_536, low=1024),
        )
