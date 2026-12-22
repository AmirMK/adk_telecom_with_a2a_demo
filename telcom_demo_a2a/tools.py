"""MCP and Skill toolset builders for BigQuery and Jira."""

import base64
from pathlib import Path
import subprocess

import google.auth
import google.auth.transport.mtls
import google.auth.transport.requests
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.skills import Skill, load_skill_from_dir
from google.adk.tools.mcp_tool import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from google.adk.tools.skill_toolset import SkillToolset
from google.adk.utils import _mtls_utils

from .config import (
    BQ_MCP_URL,
    GCP_PROJECT_ID,
    JIRA_API_TOKEN,
    JIRA_EMAIL,
    JIRA_MCP_URL,
    JIRA_PROJECT_NAME,
)

SKILLS_ROOT_DIR = Path(__file__).resolve().parent / "skills"


def _load_jira_skill(skill_dir_name: str) -> Skill:
    """Loads a Jira skill from telcom_demo_a2a/skills/<skill_dir_name> and injects JIRA_PROJECT_NAME."""
    skill = load_skill_from_dir(SKILLS_ROOT_DIR / skill_dir_name)
    skill.instructions = skill.instructions.replace(
        "{JIRA_PROJECT_NAME}", JIRA_PROJECT_NAME
    )
    return skill


def get_jira_skill_toolset() -> SkillToolset:
    """Returns a SkillToolset equipping jira_agent with upgrade and rollback ticket SOP skills."""
    return SkillToolset(
        skills=[
            _load_jira_skill("bandwidth-upgrade-ticket"),
            _load_jira_skill("bandwidth-rollback-ticket"),
        ],
        tool_filter=["load_skill"],
    )


class _DynamicMtlsStreamableHTTPParams(StreamableHTTPConnectionParams):
    """Dynamically resolves the .mtls.googleapis.com URL at runtime when client certs exist."""

    def __getattribute__(self, name: str):
        val = super().__getattribute__(name)
        if name == "url" and isinstance(val, str):
            if (
                _mtls_utils.use_client_cert_effective()
                and google.auth.transport.mtls.has_default_client_cert_source()
            ):
                return _mtls_utils.effective_googleapis_endpoint(val)
        return val


def _bq_mcp_header_provider(_context: ReadonlyContext) -> dict[str, str]:
    """Dynamically fetches and refreshes runtime ADC (Agent Identity) credentials, with local gcloud CLI fallback."""
    token = None
    project_id = GCP_PROJECT_ID
    try:
        credentials, detected_project = google.auth.default(
            scopes=["https://www.googleapis.com/auth/bigquery"]
        )
        credentials.refresh(google.auth.transport.requests.Request())
        token = credentials.token
        project_id = detected_project or GCP_PROJECT_ID
    except Exception:
        token = subprocess.check_output(
            ["gcloud", "auth", "print-access-token"], text=True, timeout=10
        ).strip()

    headers = {
        "x-goog-user-project": project_id or GCP_PROJECT_ID,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def get_bigquery_mcp_toolset() -> McpToolset:
    """Creates an authenticated McpToolset connected to the official BigQuery MCP endpoint."""
    return McpToolset(
        connection_params=_DynamicMtlsStreamableHTTPParams(
            url=BQ_MCP_URL,
        ),
        header_provider=_bq_mcp_header_provider,
        tool_filter=["get_table_info", "execute_sql_readonly"],
    )


def get_jira_mcp_toolset() -> McpToolset:
    """Creates an authenticated McpToolset connected to the Atlassian Jira MCP endpoint."""
    basic_auth_token = base64.b64encode(
        f"{JIRA_EMAIL}:{JIRA_API_TOKEN}".encode("utf-8")
    ).decode("utf-8")

    return McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=JIRA_MCP_URL,
            headers={
                "Authorization": f"Basic {basic_auth_token}",
            },
        ),
    )
