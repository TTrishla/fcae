"""Superset configuration for FCAE (local). Secrets come from reporting/superset/.env, never from git."""
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]  # set in reporting/superset/.env
# Superset's own metadata (dashboards, charts, users): a local SQLite file, never committed.
SQLALCHEMY_DATABASE_URI = f"sqlite:///{HERE / 'superset_home' / 'superset.db'}"

# Dashboards can be embedded in the FCAE website later.
FEATURE_FLAGS = {"EMBEDDED_SUPERSET": True, "DASHBOARD_NATIVE_FILTERS": True}

# Keep the dev server on this machine only.
WTF_CSRF_ENABLED = True
