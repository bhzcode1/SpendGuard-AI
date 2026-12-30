"""Ensure test environment is configured before any app modules are imported."""

from __future__ import annotations

import os
import tempfile

os.environ.setdefault("ENVIRONMENT", "testing")
os.environ.setdefault("STORAGE_LOCAL_PATH", tempfile.mkdtemp(prefix="spendguard_pytest_"))
os.environ.setdefault("ENABLE_EMBEDDED_WORKER", "false")
os.environ["LLM_PROVIDER"] = "none"
os.environ["METRICS_TOKEN"] = ""
os.environ["AUTH_MODE"] = "hybrid"
os.environ["CLERK_ISSUER"] = ""
os.environ["CLERK_JWKS_URL"] = ""
os.environ["CLERK_SECRET_KEY"] = ""
os.environ["CLERK_AUTHORIZED_PARTIES"] = ""
