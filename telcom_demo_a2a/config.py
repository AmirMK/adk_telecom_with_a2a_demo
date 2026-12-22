"""Centralized configuration and environment settings for telcom_demo_a2a."""

import json
import os
from pathlib import Path

# ==============================================================================
# Project, Bucket, BigQuery, Model, Jira, and External A2A NL2SQL Configuration
# (Automatically populated when running ./setup_env.sh)
# ==============================================================================
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "xxx")
GCP_LOCATION = os.getenv("GCP_LOCATION", "xxx")

MODEL_NAME = os.getenv("MODEL_NAME", "xxx")

BUCKET_NAME = os.getenv("BUCKET_NAME", "xxx")
STAGING_BUCKET = os.getenv("STAGING_BUCKET", "xxx")

BQ_DATASET_ID = os.getenv("BQ_DATASET_ID", "xxx")
BQ_TELEMETRY_TABLE_NAME = os.getenv("BQ_TELEMETRY_TABLE_NAME", "xxx")
BQ_TELEMETRY_TABLE_ID = os.getenv("BQ_TELEMETRY_TABLE_ID", "xxx")
BQ_TABLE_ID = os.getenv("BQ_TABLE_ID", "xxx")
BQ_MCP_URL = os.getenv("BQ_MCP_URL", "xxx")

# External Deployed A2A NL2SQL Agent Card & Endpoint URLs
A2A_NL2SQL_AGENT_CARD_URL = os.getenv("A2A_NL2SQL_AGENT_CARD_URL", "xxx")
A2A_NL2SQL_ENDPOINT_URL = os.getenv("A2A_NL2SQL_ENDPOINT_URL", "xxx")

JIRA_PROJECT_NAME = os.getenv("JIRA_PROJECT_NAME", "xxx")
JIRA_EMAIL = os.getenv("JIRA_EMAIL", "xxx")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN", "xxx")
JIRA_MCP_URL = os.getenv("JIRA_MCP_URL", "xxx")


def _load_default_memory_bank_id() -> str:
    """Reads memory_bank_engine_id from telcom_demo_a2a/memory_bank_metadata.json."""
    meta_path = Path(__file__).resolve().parent / "memory_bank_metadata.json"
    if meta_path.exists():
        try:
            data = json.loads(meta_path.read_text())
            if data.get("memory_bank_engine_id"):
                return str(data["memory_bank_engine_id"])
        except Exception:
            pass
    return "xxx"


MEMORY_BANK_AGENT_ENGINE_ID = os.getenv(
    "MEMORY_BANK_AGENT_ENGINE_ID", _load_default_memory_bank_id()
)

# ==============================================================================
# Runtime Environment & Agent Identity mTLS Setup
# ==============================================================================
os.environ["GOOGLE_GENAI_USE_ENTERPRISE"] = "1"
os.environ["GOOGLE_CLOUD_PROJECT"] = GCP_PROJECT_ID
os.environ["GOOGLE_CLOUD_LOCATION"] = "global"
os.environ["VERTEXAI_PROJECT"] = GCP_PROJECT_ID
os.environ["VERTEXAI_LOCATION"] = "global"
_MTLS_CONFIGURED = False


def _configure_runtime_mtls() -> None:
    """Dynamically enables Agent Identity mTLS client certs and .mtls.googleapis.com routing on Agent Engine."""
    global _MTLS_CONFIGURED
    if _MTLS_CONFIGURED:
        return
    _MTLS_CONFIGURED = True

    import ssl
    from google.auth.transport import mtls
    from google.adk.utils import _mtls_utils

    _orig_create_default_context = ssl.create_default_context

    def _mtls_create_default_context(*args, **kwargs):
        ctx = _orig_create_default_context(*args, **kwargs)
        try:
            if (
                _mtls_utils.use_client_cert_effective()
                and mtls.has_default_client_cert_source()
            ):
                mtls.load_default_client_cert(ctx)
        except Exception:
            pass
        return ctx

    ssl.create_default_context = _mtls_create_default_context

    try:
        import httpcore2

        _orig_hc2_ctx = httpcore2.default_ssl_context

        def _mtls_hc2_ctx(*args, **kwargs):
            ctx = _orig_hc2_ctx(*args, **kwargs)
            try:
                if (
                    _mtls_utils.use_client_cert_effective()
                    and mtls.has_default_client_cert_source()
                ):
                    mtls.load_default_client_cert(ctx)
            except Exception:
                pass
            return ctx

        httpcore2.default_ssl_context = _mtls_hc2_ctx
    except Exception:
        pass

    for mod_name in ("httpx", "httpx2"):
        try:
            mod = __import__(mod_name)
            orig_send = mod.AsyncClient.send

            async def _mtls_send(
                self, request, *args, _orig=orig_send, _mod=mod, **kwargs
            ):
                if (
                    _mtls_utils.use_client_cert_effective()
                    and mtls.has_default_client_cert_source()
                ):
                    url = str(request.url)
                    mtls_url = _mtls_utils.effective_googleapis_endpoint(url)
                    if mtls_url != url:
                        request.url = _mod.URL(mtls_url)
                        request.headers["Host"] = request.url.netloc.decode("ascii")
                return await _orig(self, request, *args, **kwargs)

            mod.AsyncClient.send = _mtls_send
        except Exception:
            pass

    try:
        from litellm.llms.custom_httpx import http_handler

        http_handler._ssl_context_cache.clear()
    except Exception:
        pass


try:
    import certifi

    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:
    pass

_configure_runtime_mtls()
