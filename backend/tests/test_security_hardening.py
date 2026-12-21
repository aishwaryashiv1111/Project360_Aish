"""Security hardening: response headers, no API docs in production, no wildcard CORS in production."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, settings
from app.main import app, check_production_config

BACKEND = Path(__file__).resolve().parents[1]

BASE_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
    "permissions-policy": "camera=(), microphone=(), geolocation=()",
}


@pytest.fixture(scope="module")
def c():
    with TestClient(app) as client:
        yield client


@pytest.fixture
def production():
    settings.environment = "production"
    try:
        yield settings
    finally:
        settings.environment = "development"


@pytest.mark.parametrize("path", ["/api/health", "/api/does-not-exist", "/api/auth/me"])
def test_every_response_has_the_security_headers(c, path):
    h = c.get(path).headers  # 200, 404 and 401 responses alike
    for name, value in BASE_HEADERS.items():
        assert h[name] == value, name


def test_hsts_only_in_production(c, production):
    assert c.get("/api/health").headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"


def test_no_hsts_outside_production(c):
    assert "strict-transport-security" not in c.get("/api/health").headers


def test_api_docs_available_in_development(c):
    assert c.get("/api/docs").status_code == 200
    assert c.get("/api/openapi.json").status_code == 200


def test_api_docs_disabled_in_production(tmp_path):
    """The app is built at import time, so import it in a fresh interpreter with ENVIRONMENT=production."""
    probe = (
        "import json\n"
        "from fastapi.testclient import TestClient\n"
        "from app.main import app\n"
        "c = TestClient(app)\n"  # no `with`: start-up (and its production checks) does not run
        "paths = ['/api/docs', '/api/redoc', '/api/openapi.json', '/docs', '/redoc', '/openapi.json']\n"
        "print(json.dumps({p: c.get(p).status_code for p in paths}))\n"
    )
    env = {**os.environ, "ENVIRONMENT": "production", "FRONTEND_DIST": str(tmp_path / "no-ui"),
           "DATABASE_URL": f"sqlite:///{tmp_path}/prod-probe.db"}
    out = subprocess.run([sys.executable, "-c", probe], cwd=BACKEND, env=env,  # noqa: S603  # fixed argv, our own probe
                         capture_output=True, text=True, timeout=120, check=True).stdout
    codes = json.loads(out.strip().splitlines()[-1])
    assert all(code == 404 for code in codes.values()), codes


def _safe_production(monkeypatch, cors):
    monkeypatch.setenv("CORS_ORIGINS", cors)
    fresh = Settings()
    for name, value in {"environment": "production", "jwt_secret": "x" * 40, "seed_demo": False,
                        "database_url": "postgresql+psycopg://u@db/p360", "cors_origins": fresh.cors_origins}.items():
        monkeypatch.setattr(settings, name, value)


@pytest.mark.parametrize("cors", ["*", "https://p360.example.com,*", "https://p360.example.com, *"])
def test_production_refuses_wildcard_cors(monkeypatch, cors):
    _safe_production(monkeypatch, cors)
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        check_production_config()


def test_production_starts_with_explicit_origins(monkeypatch):
    _safe_production(monkeypatch, "https://p360.example.com, https://p360-test.example.com")
    assert settings.cors_origins == ["https://p360.example.com", "https://p360-test.example.com"]
    check_production_config()  # no error


def test_ui_files_cannot_escape_the_ui_folder(tmp_path):
    from app.main import ui_file
    dist, sibling = tmp_path / "dist", tmp_path / "dist-private"
    (dist / "assets").mkdir(parents=True)
    sibling.mkdir()
    (dist / "index.html").write_text("ui")
    (dist / "assets" / "app.js").write_text("js")
    (sibling / "secret.txt").write_text("no")
    assert ui_file(str(dist), "assets/app.js") == str(dist / "assets" / "app.js")
    assert ui_file(str(dist), "deals/42") == str(dist / "index.html")  # SPA route
    assert ui_file(str(dist), "../dist-private/secret.txt") == str(dist / "index.html")
    assert ui_file(str(dist), "/etc/passwd") == str(dist / "index.html")


def test_production_refuses_the_example_jwt_secret(monkeypatch):
    _safe_production(monkeypatch, "https://p360.example.com")
    monkeypatch.setattr(settings, "jwt_secret", "replace-with-a-long-random-string-at-least-32-chars")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        check_production_config()
