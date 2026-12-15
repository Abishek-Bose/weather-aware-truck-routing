import os
from pathlib import Path

from dotenv import load_dotenv

# Load backend/.env first so a DATABASE_URL in it wins over the placeholder below.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# An empty value (as in a copied .env.example) counts as unset.
if not os.environ.get("DJANGO_SECRET_KEY"):
    os.environ["DJANGO_SECRET_KEY"] = "test-only-insecure-key"
# Placeholder so the settings import without a .env file; tests that touch the database need a
# real PostgreSQL server and a DATABASE_URL that points at it (CI and local dev set one).
if not os.environ.get("DATABASE_URL"):
    os.environ["DATABASE_URL"] = "postgres://test:test@localhost:5432/weather_routing"

# Tests never use a shared cache from the environment: cache.clear() in a test would empty it
# for a running server too (on Redis it flushes the whole database).
os.environ["DJANGO_CACHE"] = "locmem"

from .settings import *  # noqa: E402, F403

# The collected static directory does not exist in a test run, and WhiteNoise warns about that.
# The API serves no static files, so the tests run without the middleware.
MIDDLEWARE = [m for m in MIDDLEWARE if not m.startswith("whitenoise.")]  # noqa: F405

# Tests behave the same whatever DJANGO_DEBUG is: no HTTPS redirect, and TLS to the database only
# when the URL itself asks for it (a CI database container has no TLS).
SECURE_SSL_REDIRECT = False
if "sslmode=" not in os.environ["DATABASE_URL"]:
    DATABASES["default"].get("OPTIONS", {}).pop("sslmode", None)  # noqa: F405
