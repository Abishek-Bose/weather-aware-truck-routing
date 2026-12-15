import importlib.util
from pathlib import Path

import pytest

SETTINGS_ENV_NAMES = (
    "DJANGO_DEBUG",
    "DJANGO_SECRET_KEY",
    "DJANGO_ALLOWED_HOSTS",
    "DJANGO_CSRF_TRUSTED_ORIGINS",
    "DJANGO_SECURE_SSL_REDIRECT",
    "DJANGO_HSTS_SECONDS",
    "DJANGO_CACHE",
    "REDIS_URL",
    "DJANGO_NUM_PROXIES",
    "DATABASE_URL",
    "DATABASE_SSL_REQUIRE",
    "VERCEL_PROJECT_PRODUCTION_URL",
    "VERCEL_URL",
    "VERCEL_DEPLOYMENT_ID",
)
SETTINGS_FILE = Path(__file__).resolve().parents[2] / "config" / "settings.py"


@pytest.fixture
def load(monkeypatch):
    """Run config/settings.py as a fresh module under a clean environment plus the given values."""
    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)  # ignore a local .env

    def _load(**env):
        for name in SETTINGS_ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        spec = importlib.util.spec_from_file_location("settings_under_test", SETTINGS_FILE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return _load
