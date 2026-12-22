#!/usr/bin/env python3
"""
Backend Proxy, Admin Controller & Static Server for the Telecom Network Telemetry Assistant Custom UI.
Dynamically resolves all project, bucket, BigQuery table, and runtime settings directly from the
deployed Agent Reasoning Engine resource name and Memory Bank ID entered by the user in the UI.
"""

import json
import mimetypes
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ADMIN_DIR = BASE_DIR / "admin"
PROJECT_ROOT_DIR = BASE_DIR
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
MODEL_CONFIG_FILE = BASE_DIR / "model_config_state.json"

PORT = int(os.getenv("PORT", "8080"))

RESOURCE_REGEX = re.compile(
    r"^projects/([^/]+)/locations/([^/]+)/reasoningEngines/([^/\s]+)$"
)

DEFAULT_MODEL = "gemini-helium"

AGENT_NAMES = (
    "telemetry_assistant_agent",
    "telemetry_nl2sql_agent",
    "telemetry_analysis_agent",
    "jira_agent",
    "bigquery_nl2sql_chase_agent",
    "chase_nl2sql_model",
)
GEMINI_ANALYSIS_MODELS = {
    "gemini-helium",
    "gemini-3.8-flash",
}
GEMINI_A2A_MODELS = {
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-4-neon",
}
ALL_ALLOWED_MODELS = {
    "gemini-helium",
    "gemini-3.8-flash",
    "gemini-4-neon",
    "claude-haiku-4-5",
    "grok-4.7",
    "vertex_ai/xai/grok-4.7",
}

# ---------------------------------------------------------------------------
# Dynamic Runtime Environment State & Per-Engine Metadata Cache
# (Initialized empty and populated dynamically when the user enters an Agent Resource Name or Memory Bank ID)
# ---------------------------------------------------------------------------
_ENGINE_SPEC_CACHE: dict[str, dict] = {}

_ACTIVE_RUNTIME: dict[str, str] = {
    "project_number": "",
    "project_id": "",
    "location": "us-central1",
    "agent_engine_id": "",
    "agent_resource_name": "",
    "memory_bank_engine_id": "",
    "memory_bank_resource_name": "",
    "bucket_name": "",
    "bq_table_id": "",
    "bq_mcp_url": "",
    "jira_mcp_url": "",
    "model_name": DEFAULT_MODEL,
}

def _init_active_runtime_from_local_metadata() -> None:
    """Seeds _ACTIVE_RUNTIME at startup from env vars or ../telcom_demo_a2a metadata & config if available."""
    if os.getenv("GCP_PROJECT_ID"):
        _ACTIVE_RUNTIME["project_id"] = os.environ["GCP_PROJECT_ID"]
        _ACTIVE_RUNTIME["bq_table_id"] = f"{os.environ['GCP_PROJECT_ID']}.telcom_demo.telemetry_analysis_results"
    if os.getenv("GCP_LOCATION"):
        _ACTIVE_RUNTIME["location"] = os.environ["GCP_LOCATION"]
    if os.getenv("AGENT_RESOURCE_NAME"):
        m = RESOURCE_REGEX.match(os.environ["AGENT_RESOURCE_NAME"].strip())
        if m:
            _ACTIVE_RUNTIME["project_number"] = m.group(1)
            _ACTIVE_RUNTIME["location"] = m.group(2)
            _ACTIVE_RUNTIME["agent_engine_id"] = m.group(3)
            _ACTIVE_RUNTIME["agent_resource_name"] = os.environ["AGENT_RESOURCE_NAME"].strip()

    parent_root = BASE_DIR.parent
    for pkg_name in ("telcom_demo_a2a", "telcom_demo"):
        pkg_dir = parent_root / pkg_name
        if not pkg_dir.exists():
            continue
        deploy_meta = pkg_dir / "deployment_metadata.json"
        mb_meta = pkg_dir / "memory_bank_metadata.json"
        cfg_file = pkg_dir / "config.py"

        if cfg_file.exists():
            try:
                cfg_text = cfg_file.read_text()
                def _get_val(var_name: str) -> str:
                    m = re.search(rf'{var_name}\s*=\s*os\.getenv\(\s*["\']{var_name}["\']\s*,\s*f?["\']([^"\']+)["\']\s*\)', cfg_text)
                    return m.group(1) if m and m.group(1) != "xxx" else ""

                proj = _get_val("GCP_PROJECT_ID")
                loc = _get_val("GCP_LOCATION")
                bkt = _get_val("BUCKET_NAME").removeprefix("gs://")
                if proj:
                    _ACTIVE_RUNTIME["project_id"] = proj
                    _ACTIVE_RUNTIME["bq_table_id"] = f"{proj}.telcom_demo.telemetry_analysis_results"
                if loc:
                    _ACTIVE_RUNTIME["location"] = loc
                if bkt:
                    _ACTIVE_RUNTIME["bucket_name"] = bkt
            except Exception:
                pass

        if deploy_meta.exists():
            try:
                d = json.loads(deploy_meta.read_text())
                rt = d.get("remote_agent_runtime_id", "")
                m = RESOURCE_REGEX.match(rt)
                if m:
                    _ACTIVE_RUNTIME["project_number"] = m.group(1)
                    _ACTIVE_RUNTIME["location"] = m.group(2)
                    _ACTIVE_RUNTIME["agent_engine_id"] = m.group(3)
                    _ACTIVE_RUNTIME["agent_resource_name"] = rt
                mb_id = str(d.get("memory_bank_engine_id") or "").strip()
                if mb_id and _ACTIVE_RUNTIME["project_number"]:
                    _ACTIVE_RUNTIME["memory_bank_engine_id"] = mb_id.split("/")[-1]
                    _ACTIVE_RUNTIME["memory_bank_resource_name"] = (
                        f"projects/{_ACTIVE_RUNTIME['project_number']}/locations/{_ACTIVE_RUNTIME['location']}"
                        f"/reasoningEngines/{_ACTIVE_RUNTIME['memory_bank_engine_id']}"
                    )
            except Exception:
                pass

        if mb_meta.exists():
            try:
                m_data = json.loads(mb_meta.read_text())
                mb_res = m_data.get("memory_bank_resource_name", "")
                if RESOURCE_REGEX.match(mb_res):
                    _ACTIVE_RUNTIME["memory_bank_resource_name"] = mb_res
                    _ACTIVE_RUNTIME["memory_bank_engine_id"] = mb_res.split("/")[-1]
            except Exception:
                pass
        break


_init_active_runtime_from_local_metadata()
_TOKEN_CACHE = {
    "token": None,
    "expires_at": 0.0,
}


def get_access_token(force_refresh: bool = False) -> str:
    """Fetches a GCP OAuth2 Bearer token via gcloud CLI or google.auth."""
    now = time.time()
    if (
        not force_refresh
        and _TOKEN_CACHE["token"]
        and now < _TOKEN_CACHE["expires_at"]
    ):
        return _TOKEN_CACHE["token"]

    gcloud_candidates = [
        "gcloud",
        os.path.expanduser("~/google-cloud-sdk/bin/gcloud"),
        "/usr/local/bin/gcloud",
        "/opt/homebrew/bin/gcloud",
    ]
    for gcloud_bin in gcloud_candidates:
        try:
            proc = subprocess.run(
                [gcloud_bin, "auth", "print-access-token"],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            token = proc.stdout.strip()
            if token:
                _TOKEN_CACHE["token"] = token
                _TOKEN_CACHE["expires_at"] = now + 2400
                return token
        except Exception:
            continue

    try:
        import google.auth
        import google.auth.transport.requests

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(google.auth.transport.requests.Request())
        if creds.token:
            _TOKEN_CACHE["token"] = creds.token
            _TOKEN_CACHE["expires_at"] = now + 2400
            return creds.token
    except Exception as exc:
        raise RuntimeError(
            f"Unable to obtain GCP access token via gcloud or ADC: {exc}"
        ) from exc

    raise RuntimeError(
        "Unable to obtain GCP access token. Please ensure `gcloud auth login` is active."
    )


def vertex_json_request(
    url: str,
    method: str = "GET",
    payload: dict | None = None,
    quota_project: str | None = None,
) -> dict:
    """Performs an authenticated JSON request against Vertex AI REST API."""
    token = get_access_token()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    user_proj = quota_project or _ACTIVE_RUNTIME.get("project_id") or _ACTIVE_RUNTIME.get("project_number")
    if user_proj:
        headers["x-goog-user-project"] = user_proj

    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            token = get_access_token(force_refresh=True)
            req.add_header("Authorization", f"Bearer {token}")
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        err_body = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Vertex AI HTTP {e.code}: {err_body}") from e


def resolve_reasoning_engine(
    resource_input: str | None,
    fallback_default: str | None = None,
) -> dict[str, str]:
    """
    Parses a full Vertex AI Reasoning Engine resource name:
      projects/<project>/locations/<location>/reasoningEngines/<engine_id>
    or a bare <engine_id>, using the active project/location when only an ID is given.
    """
    raw = (resource_input or "").strip()
    if not raw:
        raw = fallback_default or _ACTIVE_RUNTIME["agent_resource_name"]

    match = RESOURCE_REGEX.match(raw)
    if match:
        project, location, engine_id = match.group(1), match.group(2), match.group(3)
        resource_name = f"projects/{project}/locations/{location}/reasoningEngines/{engine_id}"
    else:
        project = _ACTIVE_RUNTIME["project_number"] or _ACTIVE_RUNTIME["project_id"]
        location = _ACTIVE_RUNTIME["location"] or "us-central1"
        engine_id = raw.split("/")[-1]
        resource_name = f"projects/{project}/locations/{location}/reasoningEngines/{engine_id}"

    vertex_base_url = f"https://{location}-aiplatform.googleapis.com/v1beta1/{resource_name}"
    return {
        "project": project,
        "location": location,
        "engine_id": engine_id,
        "resource_name": resource_name,
        "vertex_base_url": vertex_base_url,
    }


def discover_and_cache_agent_env(resource_input: str | None) -> dict:
    """
    Queries the deployed Reasoning Engine ONCE per resource_name, caches its
    spec.deploymentSpec.env (GCP_PROJECT_ID, BUCKET_NAME, BQ_TABLE_ID,
    MEMORY_BANK_AGENT_ENGINE_ID, etc.), and syncs _ACTIVE_RUNTIME + local metadata files.
    """
    target = resolve_reasoning_engine(
        resource_input, fallback_default=_ACTIVE_RUNTIME["agent_resource_name"]
    )
    res_name = target["resource_name"]

    if res_name in _ENGINE_SPEC_CACHE:
        cached = _ENGINE_SPEC_CACHE[res_name]
        _apply_discovered_to_active_runtime(cached)
        return cached

    raw = vertex_json_request(
        target["vertex_base_url"],
        method="GET",
        quota_project=target["project"],
    )
    env_list = raw.get("spec", {}).get("deploymentSpec", {}).get("env", [])
    env_map = {item["name"]: item["value"] for item in env_list if "name" in item}

    project_id = env_map.get("GCP_PROJECT_ID") or target["project"]
    location = env_map.get("GCP_LOCATION") or target["location"]
    bucket_name = (env_map.get("BUCKET_NAME") or _ACTIVE_RUNTIME["bucket_name"]).removeprefix("gs://")
    bq_table_id = env_map.get("BQ_TABLE_ID") or f"{project_id}.telcom_demo.telemetry_analysis_results"
    mb_id_from_env = (env_map.get("MEMORY_BANK_AGENT_ENGINE_ID") or "").strip()

    info = {
        "status": "ONLINE",
        "project_id": project_id,
        "project_number": target["project"],
        "location": location,
        "reasoning_engine_id": target["engine_id"],
        "resource_name": raw.get("name", res_name),
        "display_name": raw.get("displayName", "telemetry_assistant_agent"),
        "description": raw.get("description", ""),
        "agent_framework": raw.get("spec", {}).get("agentFramework", "google-adk"),
        "identity_type": raw.get("spec", {}).get("identityType", "AGENT_IDENTITY"),
        "effective_identity": raw.get("spec", {}).get("effectiveIdentity", ""),
        "python_version": raw.get("spec", {}).get("packageSpec", {}).get("pythonVersion", "3.12"),
        "model_name": env_map.get("MODEL_NAME", DEFAULT_MODEL),
        "bucket_name": bucket_name,
        "artifact_bucket": f"gs://{bucket_name}",
        "bq_table_id": bq_table_id,
        "bq_mcp_url": env_map.get("BQ_MCP_URL", "https://bigquery.googleapis.com/mcp"),
        "jira_mcp_url": env_map.get("JIRA_MCP_URL", "https://mcp.atlassian.com/v2/mcp"),
        "memory_bank_engine_id": mb_id_from_env,
        "update_time": raw.get("updateTime", ""),
    }

    _ENGINE_SPEC_CACHE[res_name] = info
    _apply_discovered_to_active_runtime(info)
    return info


def _apply_discovered_to_active_runtime(info: dict) -> None:
    """Updates _ACTIVE_RUNTIME and local metadata files from discovered Reasoning Engine spec."""
    _ACTIVE_RUNTIME["project_number"] = info.get("project_number") or _ACTIVE_RUNTIME["project_number"]
    _ACTIVE_RUNTIME["project_id"] = info.get("project_id") or _ACTIVE_RUNTIME["project_number"]
    _ACTIVE_RUNTIME["location"] = info.get("location") or _ACTIVE_RUNTIME["location"]
    _ACTIVE_RUNTIME["agent_engine_id"] = info.get("reasoning_engine_id") or _ACTIVE_RUNTIME["agent_engine_id"]
    _ACTIVE_RUNTIME["agent_resource_name"] = info.get("resource_name") or _ACTIVE_RUNTIME["agent_resource_name"]
    _ACTIVE_RUNTIME["bucket_name"] = info.get("bucket_name") or _ACTIVE_RUNTIME["bucket_name"]
    _ACTIVE_RUNTIME["bq_table_id"] = info.get("bq_table_id") or _ACTIVE_RUNTIME["bq_table_id"]
    _ACTIVE_RUNTIME["bq_mcp_url"] = info.get("bq_mcp_url") or _ACTIVE_RUNTIME["bq_mcp_url"]
    _ACTIVE_RUNTIME["jira_mcp_url"] = info.get("jira_mcp_url") or _ACTIVE_RUNTIME["jira_mcp_url"]
    _ACTIVE_RUNTIME["model_name"] = info.get("model_name") or DEFAULT_MODEL

    mb_id = info.get("memory_bank_engine_id")
    if mb_id:
        mb_target = resolve_reasoning_engine(mb_id)
        _ACTIVE_RUNTIME["memory_bank_engine_id"] = mb_target["engine_id"]
        _ACTIVE_RUNTIME["memory_bank_resource_name"] = mb_target["resource_name"]
        sync_local_memory_bank_metadata(mb_target["resource_name"])

    sync_local_deployment_metadata(_ACTIVE_RUNTIME["agent_resource_name"])


def sync_local_deployment_metadata(agent_resource: str) -> None:
    """Updates _ACTIVE_RUNTIME with the active Agent Reasoning Engine resource."""
    if not agent_resource:
        return
    try:
        target = resolve_reasoning_engine(agent_resource)
        _ACTIVE_RUNTIME["project_number"] = target["project"]
        _ACTIVE_RUNTIME["location"] = target["location"]
        _ACTIVE_RUNTIME["agent_engine_id"] = target["engine_id"]
        _ACTIVE_RUNTIME["agent_resource_name"] = target["resource_name"]
    except Exception:
        pass


def sync_local_memory_bank_metadata(mb_resource: str) -> None:
    """Updates _ACTIVE_RUNTIME with the active Memory Bank Reasoning Engine resource."""
    if not mb_resource:
        return
    try:
        target = resolve_reasoning_engine(
            mb_resource, fallback_default=_ACTIVE_RUNTIME["memory_bank_resource_name"]
        )
        _ACTIVE_RUNTIME["memory_bank_engine_id"] = target["engine_id"]
        _ACTIVE_RUNTIME["memory_bank_resource_name"] = target["resource_name"]
    except Exception:
        pass


def build_admin_subprocess_env() -> dict[str, str]:
    """
    Constructs environment variables for running admin/*.py scripts
    so they dynamically use the discovered project, bucket, BQ table, Agent, and Memory Bank ID.
    """
    if _ACTIVE_RUNTIME["agent_resource_name"] and (
        not _ACTIVE_RUNTIME["project_id"] or not _ACTIVE_RUNTIME["bq_table_id"]
    ):
        try:
            discover_and_cache_agent_env(_ACTIVE_RUNTIME["agent_resource_name"])
        except Exception:
            pass

    env = os.environ.copy()
    project_id = _ACTIVE_RUNTIME["project_id"] or _ACTIVE_RUNTIME["project_number"]
    env["GCP_PROJECT_ID"] = project_id
    env["GCP_LOCATION"] = _ACTIVE_RUNTIME["location"]
    env["BUCKET_NAME"] = _ACTIVE_RUNTIME["bucket_name"]
    env["BQ_TABLE_ID"] = (
        _ACTIVE_RUNTIME["bq_table_id"]
        or (f"{project_id}.telcom_demo.telemetry_analysis_results" if project_id else "")
    )
    env["AGENT_RESOURCE_NAME"] = _ACTIVE_RUNTIME["agent_resource_name"]
    env["MEMORY_BANK_AGENT_ENGINE_ID"] = _ACTIVE_RUNTIME["memory_bank_resource_name"]
    return env


# ---------------------------------------------------------------------------
# Dynamic Model Config State
# ---------------------------------------------------------------------------
def normalize_model_value(agent_name: str, raw_model: str | None) -> str:
    val = (raw_model or DEFAULT_MODEL).strip()
    if val == "grok-4.7":
        val = "vertex_ai/xai/grok-4.7"

    if agent_name == "telemetry_analysis_agent":
        if val not in GEMINI_ANALYSIS_MODELS:
            return DEFAULT_MODEL
        return val

    if agent_name in ("bigquery_nl2sql_chase_agent", "chase_nl2sql_model"):
        if val not in GEMINI_A2A_MODELS:
            return DEFAULT_MODEL
        return val

    if val not in ALL_ALLOWED_MODELS:
        return DEFAULT_MODEL
    return val


def load_model_config_state() -> dict:
    default_cfg = {ag: DEFAULT_MODEL for ag in AGENT_NAMES}
    if MODEL_CONFIG_FILE.exists():
        try:
            data = json.loads(MODEL_CONFIG_FILE.read_text())
            raw_cfg = data.get("model_config") or {}
            clean_cfg = {
                ag: normalize_model_value(ag, raw_cfg.get(ag))
                for ag in AGENT_NAMES
            }
            return {
                "model_config": clean_cfg,
                "version": int(data.get("version") or 1),
                "updated_at": data.get("updated_at") or "",
            }
        except Exception:
            pass
    return {
        "model_config": default_cfg,
        "version": 1,
        "updated_at": "",
    }


def save_model_config_state(new_cfg: dict) -> dict:
    current = load_model_config_state()
    clean_cfg = {
        ag: normalize_model_value(ag, new_cfg.get(ag))
        for ag in AGENT_NAMES
    }
    state_obj = {
        "model_config": clean_cfg,
        "version": current["version"] + 1,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    MODEL_CONFIG_FILE.write_text(json.dumps(state_obj, indent=2))
    return state_obj


def sanitize_event(event: dict, user_id: str, session_id: str, engine_id: str) -> dict:
    """Strips internal base64 thought_signature blobs and attaches artifact URLs."""
    content = event.get("content")
    if isinstance(content, dict) and isinstance(content.get("parts"), list):
        for part in content["parts"]:
            if isinstance(part, dict):
                if "thought_signature" in part:
                    part["has_thought_signature"] = True
                    part.pop("thought_signature", None)

    bucket_name = _ACTIVE_RUNTIME["bucket_name"]
    actions = event.get("actions")
    if isinstance(actions, dict):
        artifact_delta = actions.get("artifact_delta")
        if isinstance(artifact_delta, dict) and artifact_delta:
            artifact_urls = {}
            for filename, version in artifact_delta.items():
                qs = urllib.parse.urlencode(
                    {
                        "bucket": bucket_name,
                        "engine_id": engine_id,
                        "user_id": user_id,
                        "session_id": session_id,
                        "filename": filename,
                        "version": version,
                        "t": int(time.time() * 1000),
                    }
                )
                artifact_urls[filename] = {
                    "version": version,
                    "url": f"/api/artifact?{qs}",
                    "gcs_uri": f"gs://{bucket_name}/{engine_id}/{user_id}/{session_id}/{filename}/{version}",
                }
            event["resolved_artifacts"] = artifact_urls

    return event


def build_create_session_payload(user_id: str) -> dict:
    cfg_state = load_model_config_state()
    return {
        "class_method": "async_create_session",
        "input": {
            "user_id": user_id,
            "state": {
                "model_config": cfg_state["model_config"],
            },
        },
    }


class TelecomUIRequestHandler(SimpleHTTPRequestHandler):
    """HTTP handler serving static frontend, Reasoning Engine proxy, and Admin endpoints."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC_DIR), **kwargs)

    def log_message(self, format: str, *args) -> None:
        sys.stderr.write(
            "[%s] %s\n"
            % (self.log_date_time_string(), format % args)
        )

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/api/agent-info":
            self._handle_agent_info(parsed.query)
            return

        if parsed.path == "/api/artifact":
            self._handle_get_artifact(parsed.query)
            return

        if parsed.path == "/api/admin/model-config":
            self._send_json(HTTPStatus.OK, load_model_config_state())
            return

        if parsed.path == "/api/admin/defaults":
            self._handle_admin_defaults()
            return

        if parsed.path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)

        if parsed.path == "/api/session/create":
            self._handle_create_session()
            return

        if parsed.path == "/api/session/get":
            self._handle_get_session()
            return

        if parsed.path == "/api/session/list":
            self._handle_list_sessions()
            return

        if parsed.path == "/api/chat/stream":
            self._handle_chat_stream()
            return

        if parsed.path == "/api/admin/model-config":
            self._handle_save_model_config()
            return

        if parsed.path == "/api/admin/run-script":
            self._handle_run_admin_script()
            return

        if parsed.path == "/api/admin/memory/options":
            self._handle_memory_options()
            return

        if parsed.path == "/api/admin/memory/read":
            self._handle_memory_read()
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint {parsed.path}"})

    # -----------------------------------------------------------------------
    # Customer & Reasoning Engine Endpoints
    # -----------------------------------------------------------------------
    def _handle_agent_info(self, query_string: str) -> None:
        params = urllib.parse.parse_qs(query_string)
        resource_param = (params.get("resource_name") or [""])[0]
        try:
            info = dict(discover_and_cache_agent_env(resource_param))
            info["active_model_config"] = load_model_config_state()["model_config"]
            self._send_json(HTTPStatus.OK, info)
        except Exception as exc:
            target = resolve_reasoning_engine(resource_param)
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "status": "ERROR",
                    "error": str(exc),
                    "resource_name": target["resource_name"],
                },
            )

    def _handle_create_session(self) -> None:
        try:
            body = self._read_json_body()
            user_id = body.get("user_id") or "cymbal_noc_operator"
            resource_name = body.get("resource_name")

            try:
                discover_and_cache_agent_env(resource_name)
            except Exception:
                sync_local_deployment_metadata(resource_name or _ACTIVE_RUNTIME["agent_resource_name"])

            target = resolve_reasoning_engine(resource_name)
            create_payload = build_create_session_payload(user_id)
            resp = vertex_json_request(
                f"{target['vertex_base_url']}:query",
                method="POST",
                payload=create_payload,
                quota_project=target["project"],
            )
            session_obj = resp.get("output", {})
            self._send_json(
                HTTPStatus.OK,
                {
                    "session": session_obj,
                    "resource_name": target["resource_name"],
                    "engine_id": target["engine_id"],
                    "request_payload_sent": create_payload,
                },
            )
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_get_session(self) -> None:
        try:
            body = self._read_json_body()
            user_id = body.get("user_id") or "cymbal_noc_operator"
            session_id = body.get("session_id")
            target = resolve_reasoning_engine(body.get("resource_name"))
            if not session_id:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "session_id is required"})
                return
            resp = vertex_json_request(
                f"{target['vertex_base_url']}:query",
                method="POST",
                payload={
                    "class_method": "async_get_session",
                    "input": {"user_id": user_id, "session_id": session_id},
                },
                quota_project=target["project"],
            )
            self._send_json(HTTPStatus.OK, {"session": resp.get("output")})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_list_sessions(self) -> None:
        try:
            body = self._read_json_body()
            user_id = body.get("user_id") or "cymbal_noc_operator"
            target = resolve_reasoning_engine(body.get("resource_name"))
            resp = vertex_json_request(
                f"{target['vertex_base_url']}:query",
                method="POST",
                payload={
                    "class_method": "async_list_sessions",
                    "input": {"user_id": user_id},
                },
                quota_project=target["project"],
            )
            self._send_json(HTTPStatus.OK, {"sessions": resp.get("output")})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_get_artifact(self, query_string: str) -> None:
        params = urllib.parse.parse_qs(query_string)
        bucket_name = (params.get("bucket") or [_ACTIVE_RUNTIME["bucket_name"]])[0]
        engine_id = (params.get("engine_id") or [_ACTIVE_RUNTIME["agent_engine_id"]])[0]
        user_id = (params.get("user_id") or [""])[0]
        session_id = (params.get("session_id") or [""])[0]
        filename = (params.get("filename") or ["telemetry_chart.png"])[0]
        version = (params.get("version") or ["0"])[0]

        if not user_id or not session_id:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": "Missing user_id or session_id query parameters"},
            )
            return

        object_path = f"{engine_id}/{user_id}/{session_id}/{filename}/{version}"
        encoded_object = urllib.parse.quote(object_path, safe="")
        media_url = f"https://storage.googleapis.com/storage/v1/b/{bucket_name}/o/{encoded_object}?alt=media"

        try:
            token = get_access_token()
            req = urllib.request.Request(
                media_url,
                method="GET",
                headers={"Authorization": f"Bearer {token}"},
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                img_bytes = resp.read()
                content_type = (
                    mimetypes.guess_type(filename)[0]
                    or resp.headers.get("Content-Type")
                    or "image/png"
                )
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(img_bytes)))
                self.send_header("Cache-Control", "public, max-age=300")
                self.end_headers()
                self.wfile.write(img_bytes)
        except Exception as exc:
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "error": f"Failed to load artifact from gs://{bucket_name}/{object_path}: {exc}"
                },
            )

    def _handle_chat_stream(self) -> None:
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON: {exc}"})
            return

        user_id = body.get("user_id") or "cymbal_noc_operator"
        session_id = body.get("session_id")
        message = (body.get("message") or "").strip()
        resource_name = body.get("resource_name")

        if not message:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "message is required"})
            return

        try:
            discover_and_cache_agent_env(resource_name)
        except Exception:
            sync_local_deployment_metadata(resource_name or _ACTIVE_RUNTIME["agent_resource_name"])

        target = resolve_reasoning_engine(resource_name)

        self.close_connection = True
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-transform")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def emit_sse(event_type: str, payload: dict) -> None:
            line = f"event: {event_type}\ndata: {json.dumps(payload)}\n\n"
            self.wfile.write(line.encode("utf-8"))
            self.wfile.flush()

        try:
            if not session_id:
                create_payload = build_create_session_payload(user_id)
                session_resp = vertex_json_request(
                    f"{target['vertex_base_url']}:query",
                    method="POST",
                    payload=create_payload,
                    quota_project=target["project"],
                )
                session_obj = session_resp.get("output", {})
                session_id = session_obj.get("id")
                emit_sse(
                    "session",
                    {
                        "session_id": session_id,
                        "user_id": user_id,
                        "resource_name": target["resource_name"],
                    },
                )

            emit_sse(
                "stream_start",
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "resource_name": target["resource_name"],
                    "timestamp": time.time(),
                },
            )

            token = get_access_token()
            stream_url = f"{target['vertex_base_url']}:streamQuery?alt=sse"
            stream_payload = {
                "class_method": "async_stream_query",
                "input": {
                    "user_id": user_id,
                    "session_id": session_id,
                    "message": message,
                },
            }
            req = urllib.request.Request(
                stream_url,
                data=json.dumps(stream_payload).encode("utf-8"),
                method="POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )

            with urllib.request.urlopen(req, timeout=300) as resp:
                for raw_line in resp:
                    line_str = raw_line.decode("utf-8", errors="replace").strip()
                    if not line_str:
                        continue
                    if line_str.startswith("data:"):
                        line_str = line_str[5:].strip()
                    if not line_str.startswith("{"):
                        continue
                    try:
                        event_obj = json.loads(line_str)
                        clean_obj = sanitize_event(
                            event_obj, user_id, session_id, target["engine_id"]
                        )
                        emit_sse("agent_event", clean_obj)
                    except json.JSONDecodeError:
                        continue

            emit_sse(
                "stream_end",
                {
                    "session_id": session_id,
                    "user_id": user_id,
                    "resource_name": target["resource_name"],
                    "timestamp": time.time(),
                },
            )
        except BrokenPipeError:
            return
        except urllib.error.HTTPError as http_err:
            err_text = http_err.read().decode("utf-8", errors="replace")
            emit_sse(
                "stream_error",
                {
                    "error": f"Vertex AI HTTP {http_err.code}: {err_text}",
                },
            )
        except Exception as exc:
            emit_sse("stream_error", {"error": str(exc)})

    # -----------------------------------------------------------------------
    # Admin Console Endpoints
    # -----------------------------------------------------------------------
    def _handle_admin_defaults(self) -> None:
        self._send_json(
            HTTPStatus.OK,
            {
                "default_agent_resource": _ACTIVE_RUNTIME["agent_resource_name"],
                "default_memory_bank_resource": _ACTIVE_RUNTIME["memory_bank_resource_name"],
                "model_config_state": load_model_config_state(),
            },
        )

    def _handle_save_model_config(self) -> None:
        try:
            body = self._read_json_body()
            resource_name = (body.get("resource_name") or "").strip()
            if resource_name:
                try:
                    discover_and_cache_agent_env(resource_name)
                except Exception:
                    sync_local_deployment_metadata(resource_name)
            incoming_cfg = body.get("model_config") or {}
            saved = save_model_config_state(incoming_cfg)
            self._send_json(HTTPStatus.OK, saved)
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_run_admin_script(self) -> None:
        try:
            body = self._read_json_body()
            resource_name = (body.get("resource_name") or "").strip()
            if resource_name:
                try:
                    discover_and_cache_agent_env(resource_name)
                except Exception:
                    sync_local_deployment_metadata(resource_name)
            elif _ACTIVE_RUNTIME["agent_resource_name"]:
                try:
                    discover_and_cache_agent_env(_ACTIVE_RUNTIME["agent_resource_name"])
                except Exception:
                    pass
            script_name = (body.get("script") or "").strip()
            allowed_scripts = {
                "cleaning.py": ADMIN_DIR / "cleaning.py",
                "erase_memory.py": ADMIN_DIR / "erase_memory.py",
                "clean_all.py": ADMIN_DIR / "clean_all.py",
            }
            if script_name not in allowed_scripts:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": f"Invalid script name: {script_name}"},
                )
                return

            if script_name == "clean_all.py":
                confirm_text = (body.get("confirm_text") or "").strip().lower()
                if confirm_text != "clean all":
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "Confirmation text must be exact: 'clean all'"},
                    )
                    return

            # Ensure local metadata files and subprocess env reflect the active agent & memory bank
            sync_local_deployment_metadata(_ACTIVE_RUNTIME["agent_resource_name"])
            sync_local_memory_bank_metadata(_ACTIVE_RUNTIME["memory_bank_resource_name"])
            sub_env = build_admin_subprocess_env()

            script_path = allowed_scripts[script_name]
            proc = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=str(PROJECT_ROOT_DIR),
                env=sub_env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            output = (proc.stdout or "") + (
                f"\n[STDERR]\n{proc.stderr}" if proc.stderr else ""
            )
            self._send_json(
                HTTPStatus.OK,
                {
                    "script": script_name,
                    "exit_code": proc.returncode,
                    "output": output.strip() or "Completed with no output.",
                },
            )
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _fetch_all_memories_for_resource(self, mb_resource_input: str) -> tuple[dict, list[dict]]:
        target = resolve_reasoning_engine(
            mb_resource_input, fallback_default=_ACTIVE_RUNTIME["memory_bank_resource_name"]
        )
        sync_local_memory_bank_metadata(target["resource_name"])
        base_url = f"{target['vertex_base_url']}/memories"
        memories: list[dict] = []
        page_token = None

        while True:
            url = (
                f"{base_url}?pageSize=100&pageToken={urllib.parse.quote(page_token)}"
                if page_token
                else f"{base_url}?pageSize=100"
            )
            resp = vertex_json_request(
                url, method="GET", quota_project=target["project"]
            )
            memories.extend(resp.get("memories") or [])
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        return target, memories

    def _handle_memory_options(self) -> None:
        try:
            body = self._read_json_body()
            mb_input = (body.get("memory_bank_resource") or "").strip()
            if not mb_input:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "memory_bank_resource is required"},
                )
                return

            target, memories = self._fetch_all_memories_for_resource(mb_input)
            users_set: set[str] = set()
            companies_set: set[str] = set()

            for mem in memories:
                scope = mem.get("scope") or {}
                scope_uid = str(scope.get("user_id") or "").strip()
                if scope_uid:
                    if scope_uid.upper().startswith("ORG::"):
                        comp_name = scope_uid[5:].strip()
                        if comp_name:
                            companies_set.add(comp_name)
                    else:
                        users_set.add(scope_uid)

                structured = (
                    mem.get("structuredContent")
                    or mem.get("structuredData")
                    or mem.get("structured_data")
                    or {}
                )
                profile = (
                    structured.get("data")
                    or structured.get("profile")
                    if isinstance(structured, dict)
                    else {}
                )
                if isinstance(profile, dict):
                    org_val = str(profile.get("org_name") or "").strip()
                    if org_val and org_val.lower() != "cymbal group":
                        companies_set.add(org_val)
                    uid_val = str(profile.get("user_name") or "").strip()
                    if uid_val and not uid_val.upper().startswith("ORG::"):
                        users_set.add(uid_val)

            self._send_json(
                HTTPStatus.OK,
                {
                    "memory_bank_resource": target["resource_name"],
                    "total_memories": len(memories),
                    "users": sorted(users_set, key=lambda s: s.lower()),
                    "companies": sorted(companies_set, key=lambda s: s.lower()),
                },
            )
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _handle_memory_read(self) -> None:
        try:
            body = self._read_json_body()
            mb_input = (body.get("memory_bank_resource") or "").strip()
            user_filter = (body.get("user") or "").strip()
            company_filter = (body.get("company") or "").strip()

            if not mb_input:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "memory_bank_resource is required"},
                )
                return

            target, all_memories = self._fetch_all_memories_for_resource(mb_input)

            cmd = [sys.executable, str(ADMIN_DIR / "read_memory.py")]
            if user_filter:
                cmd.extend(["--user", user_filter])
            if company_filter:
                cmd.extend(["--company", company_filter])

            sub_env = build_admin_subprocess_env()
            proc = subprocess.run(
                cmd,
                cwd=str(PROJECT_ROOT_DIR),
                env=sub_env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            cli_output = (proc.stdout or "") + (
                f"\n{proc.stderr}" if proc.stderr else ""
            )

            from admin.read_memory import _matches_filter

            matched_raw = [
                m
                for m in all_memories
                if _matches_filter(
                    m,
                    user_filter if user_filter else None,
                    company_filter if company_filter else None,
                )
            ]

            formatted_items = []
            for idx, mem in enumerate(matched_raw, start=1):
                mem_id = str(mem.get("name", "")).split("/")[-1]
                mem_type = str(
                    mem.get("memoryType") or mem.get("memory_type") or "UNKNOWN"
                )
                scope = mem.get("scope") or {}
                scope_user_id = str(scope.get("user_id") or "")
                is_company = scope_user_id.upper().startswith("ORG::")
                update_time = mem.get("updateTime") or mem.get("update_time") or ""
                structured_data = (
                    mem.get("structuredContent")
                    or mem.get("structuredData")
                    or mem.get("structured_data")
                )
                fact = mem.get("fact") or ""
                context_note = mem.get("context") or ""

                schema_id = ""
                profile = None
                if isinstance(structured_data, dict):
                    schema_id = (
                        structured_data.get("schemaId")
                        or structured_data.get("schema_id")
                        or ""
                    )
                    profile = (
                        structured_data.get("data")
                        or structured_data.get("profile")
                        or {}
                    )

                formatted_items.append(
                    {
                        "index": idx,
                        "id": mem_id,
                        "type": mem_type,
                        "scope_kind": "COMPANY" if is_company else "PERSONAL",
                        "scope_user_id": scope_user_id,
                        "update_time": update_time,
                        "schema_id": schema_id,
                        "profile": profile,
                        "fact": fact,
                        "context": context_note,
                    }
                )

            self._send_json(
                HTTPStatus.OK,
                {
                    "memory_bank_resource": target["resource_name"],
                    "total_memories": len(all_memories),
                    "matched_count": len(formatted_items),
                    "items": formatted_items,
                    "script_output": cli_output.strip(),
                },
            )
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


def main() -> None:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("", PORT), TelecomUIRequestHandler)
    print(f"==================================================================")
    print(f"  Cymbal Telecom NaaS Telemetry & Admin Operations UI Server")
    print(f"  Listening on: http://localhost:{PORT} (and http://127.0.0.1:{PORT})")
    print(f"==================================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()


if __name__ == "__main__":
    main()
