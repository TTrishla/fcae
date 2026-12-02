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

# FCAE report colours: data in shades of blue, headers in deep red (see the dashboard wireframe).
FCAE_BLUES = ["#1D4ED8", "#60A5FA", "#0EA5E9", "#A9CBF5", "#1E3A8A", "#93C5FD", "#2563EB", "#BFDBFE"]
EXTRA_CATEGORICAL_COLOR_SCHEMES = [
    {"id": "fcae_blues", "label": "FCAE blues", "description": "FCAE report palette", "isDefault": True,
     "colors": FCAE_BLUES},
]
EXTRA_SEQUENTIAL_COLOR_SCHEMES = [
    {"id": "fcae_blue_scale", "label": "FCAE blue scale", "description": "Light to deep blue", "isDefault": True,
     "isDiverging": False, "colors": ["#DBEAFE", "#93C5FD", "#3B82F6", "#1D4ED8"]},
]
# Let dashboard text blocks colour their headings (style attribute only; scripts stay stripped).
HTML_SANITIZATION_SCHEMA_EXTENSIONS = {"attributes": {"*": ["style"]}}

# Embedding in the FCAE website (local: http://localhost:3000). The website asks Superset for a
# short-lived guest token; the guest role can only read, and only the dashboards in the token.
import copy
import sys

WEBSITE_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
GUEST_ROLE_NAME = "FCAE Embedded"  # created by setup_embed.py: Gamma + read access to the FCAE Cube database
GUEST_TOKEN_JWT_SECRET = os.environ["GUEST_TOKEN_JWT_SECRET"]  # set in reporting/superset/.env
GUEST_TOKEN_JWT_EXP_SECONDS = 300

# Keep Superset's default security headers, but let the website pages frame the dashboard.
_defaults = sys.modules.get("superset.config")
for _name in ("TALISMAN_CONFIG", "TALISMAN_DEV_CONFIG"):
    _cfg = copy.deepcopy(getattr(_defaults, _name))
    _cfg["content_security_policy"]["frame-ancestors"] = ["'self'", *WEBSITE_ORIGINS]
    _cfg["frame_options"] = None  # X-Frame-Options can't list origins; frame-ancestors above does the job
    globals()[_name] = _cfg
