"""Settings and middleware that make the API safe to expose publicly."""
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import ConfigError, Settings

SITE = "https://main.d1abc.amplifyapp.com"


def settings(**env):
    return Settings.from_env(env)


# ---------------------------------------------------------------- configuration

def test_development_defaults_are_convenient():
    s = settings()
    assert s.environment == "development" and s.enable_docs and s.cors_origins == ("http://localhost:5173",)


def test_lambda_means_production():
    s = settings(AWS_LAMBDA_FUNCTION_NAME="f", SAMARIUM_CORS_ORIGINS=SITE)
    assert s.environment == "production" and not s.enable_docs and s.cors_origins == (SITE,)


def test_production_refuses_to_guess_the_allowed_origin():
    with pytest.raises(ConfigError, match="SAMARIUM_CORS_ORIGINS is not set"):
        settings(SAMARIUM_ENV="production")
    with pytest.raises(ConfigError, match="SAMARIUM_CORS_ORIGINS is not set"):
        settings(AWS_LAMBDA_FUNCTION_NAME="f")


@pytest.mark.parametrize("bad", ["*", "https://*.example.com", SITE + "/", SITE + "/app", "example.com", "ftp://example.com", "https://a b.com"])
def test_malformed_origins_are_rejected(bad):
    with pytest.raises(ConfigError, match="exact origins"):
        settings(SAMARIUM_CORS_ORIGINS=bad)


def test_production_website_origins_must_be_https_but_localhost_is_allowed():
    with pytest.raises(ConfigError, match="must use https"):
        settings(SAMARIUM_ENV="production", SAMARIUM_CORS_ORIGINS="http://site.example")
    ok = settings(SAMARIUM_ENV="production", SAMARIUM_CORS_ORIGINS=f"{SITE}, http://localhost:5173")
    assert ok.cors_origins == (SITE, "http://localhost:5173")


@pytest.mark.parametrize("env,message", [({"SAMARIUM_ENV": "staging"}, "SAMARIUM_ENV"), ({"SAMARIUM_ENABLE_DOCS": "maybe"}, "SAMARIUM_ENABLE_DOCS"),
                                         ({"SAMARIUM_MAX_BODY_BYTES": "10"}, "at least 1024"), ({"SAMARIUM_MAX_BODY_BYTES": "big"}, "whole number")])
def test_bad_values_name_the_setting(env, message):
    with pytest.raises(ConfigError, match=message):
        settings(**env)


# ---------------------------------------------------------------- behaviour

@pytest.fixture
def prod(tmp_path):
    return TestClient(create_app(tmp_path / "s.json", settings=Settings.from_env(
        {"SAMARIUM_ENV": "production", "SAMARIUM_CORS_ORIGINS": SITE, "SAMARIUM_STATE_PATH": str(tmp_path / "s.json")})), raise_server_exceptions=False)


@pytest.fixture
def dev(tmp_path):
    return TestClient(create_app(tmp_path / "s.json"))


def test_docs_are_off_in_production_and_on_in_development(prod, dev):
    assert [prod.get(p).status_code for p in ("/docs", "/redoc", "/openapi.json")] == [404, 404, 404]
    assert [dev.get(p).status_code for p in ("/docs", "/openapi.json")] == [200, 200]
    assert prod.get("/health").status_code == 200


def test_security_headers_on_api_responses(prod, dev):
    h = prod.get("/health").headers
    assert h["x-content-type-options"] == "nosniff" and h["x-frame-options"] == "DENY" and h["referrer-policy"] == "no-referrer"
    assert h["cache-control"] == "no-store" and "frame-ancestors 'none'" in h["content-security-policy"]
    assert "strict-transport-security" in h
    assert "strict-transport-security" not in dev.get("/health").headers      # plain http on a laptop
    docs = dev.get("/docs").headers
    assert "content-security-policy" not in docs and docs["x-content-type-options"] == "nosniff"   # the docs page needs its own scripts


def test_oversized_declared_body_is_a_413_with_cors(prod):
    r = prod.post("/api/ai/chat", content=b"x" * 70_000, headers={"content-type": "application/json", "origin": SITE})
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    assert r.headers["access-control-allow-origin"] == SITE and r.headers["x-content-type-options"] == "nosniff"


def test_oversized_streamed_body_is_a_413_even_without_content_length(prod):
    chunks = (b"x" * 16_384 for _ in range(8))                    # 128 KB, sent chunked
    r = prod.post("/api/ai/chat", content=chunks, headers={"content-type": "application/json", "origin": SITE})
    assert r.status_code == 413 and r.headers["access-control-allow-origin"] == SITE


def test_normal_requests_are_unaffected_by_the_cap(prod):
    r = prod.post("/api/simulate/failure", json={"node_id": "sub_a"})
    assert r.status_code == 201
    assert prod.post("/api/ai/chat", json={"question": "What is failing?"}).status_code == 200


def test_error_responses_also_carry_security_and_cors_headers(prod):
    prod.app.state.simulation.infrastructure = lambda: (_ for _ in ()).throw(RuntimeError("secret internal detail"))
    r = prod.get("/api/infrastructure", headers={"origin": SITE})
    assert r.status_code == 500 and "secret" not in r.text
    assert r.headers["access-control-allow-origin"] == SITE and r.headers["x-content-type-options"] == "nosniff"


def test_disallowed_origin_gets_no_cors_headers(prod):
    r = prod.get("/health", headers={"origin": "https://evil.example"})
    assert "access-control-allow-origin" not in r.headers


# ---------------------------------------------------------------- server entry point

def test_server_entry_point_checks_configuration_first(capsys, monkeypatch):
    from app import serve
    for k in ("SAMARIUM_CORS_ORIGINS", "WEB_CONCURRENCY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SAMARIUM_ENV", "production")
    assert serve.main() == 2
    assert "Configuration error: SAMARIUM_CORS_ORIGINS is not set" in capsys.readouterr().err


def test_several_workers_need_dynamodb():
    from app import serve
    base = {"SAMARIUM_ENV": "production", "SAMARIUM_CORS_ORIGINS": SITE}
    with pytest.raises(ConfigError, match="needs SAMARIUM_STORAGE=dynamodb"):
        serve.check({**base, "WEB_CONCURRENCY": "4"})
    assert serve.check({**base, "WEB_CONCURRENCY": "4", "SAMARIUM_STORAGE": "dynamodb"})[1] == 4
    for bad in ("0", "many"):
        with pytest.raises(ConfigError, match="WEB_CONCURRENCY"):
            serve.check({**base, "WEB_CONCURRENCY": bad})
