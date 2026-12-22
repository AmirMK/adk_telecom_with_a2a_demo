"""Script to deploy the Telecom Telemetry Assistant (A2A NL2SQL Variation) to Vertex AI Agent Engine."""

import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import google.auth
import google.auth.credentials
import google.auth.transport.requests
import vertexai
from vertexai import types
from agentplatform.frameworks.adk import AdkApp
from google.adk.artifacts import GcsArtifactService
from google.adk.memory import VertexAiMemoryBankService

from telcom_demo_a2a.agent import root_agent
from telcom_demo_a2a.callbacks import artifact_service_builder, memory_service_builder
from telcom_demo_a2a.config import (
    A2A_NL2SQL_AGENT_CARD_URL,
    A2A_NL2SQL_ENDPOINT_URL,
    BUCKET_NAME,
    BQ_DATASET_ID,
    BQ_MCP_URL,
    BQ_TABLE_ID,
    BQ_TELEMETRY_TABLE_ID,
    BQ_TELEMETRY_TABLE_NAME,
    GCP_LOCATION,
    GCP_PROJECT_ID,
    JIRA_API_TOKEN,
    JIRA_EMAIL,
    JIRA_MCP_URL,
    JIRA_PROJECT_NAME,
    MEMORY_BANK_AGENT_ENGINE_ID,
    MODEL_NAME,
    STAGING_BUCKET,
)


class _GcloudCliCredentials(google.auth.credentials.Credentials):
    """Credentials backed by `gcloud auth print-access-token` for local deployment."""

    def __init__(self) -> None:
        super().__init__()
        self.refresh(None)

    def refresh(self, request) -> None:
        token = subprocess.check_output(
            ["gcloud", "auth", "print-access-token"], text=True
        ).strip()
        self.token = token

    @property
    def expired(self) -> bool:
        return False

    @property
    def valid(self) -> bool:
        return bool(self.token)


def _get_deploy_credentials() -> google.auth.credentials.Credentials:
    """Returns valid ADC credentials, falling back to `gcloud auth print-access-token` if ADC is expired."""
    try:
        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(google.auth.transport.requests.Request())
        return creds
    except Exception:
        return _GcloudCliCredentials()


def resolve_memory_bank_engine_id(package_dir: str) -> str:
    """Resolves the existing Memory Bank Engine ID from config.py or memory_bank_metadata.json."""
    if MEMORY_BANK_AGENT_ENGINE_ID:
        return MEMORY_BANK_AGENT_ENGINE_ID

    mb_metadata_path = Path(package_dir) / "memory_bank_metadata.json"
    if mb_metadata_path.exists():
        saved = json.loads(mb_metadata_path.read_text())
        if saved.get("memory_bank_engine_id"):
            return saved["memory_bank_engine_id"]

    raise RuntimeError(
        "No Memory Bank Engine ID found. Run `python create_memory_bank.py` first "
        "or set MEMORY_BANK_AGENT_ENGINE_ID in telcom_demo_a2a/config.py."
    )


PROJECT_IAM_ROLES = [
    "roles/aiplatform.user",
    "roles/aiplatform.expressUser",
    "roles/mcp.toolUser",
    "roles/bigquery.admin",
    "roles/bigquery.jobUser",
    "roles/bigquery.dataEditor",
    "roles/bigquery.readSessionUser",
    "roles/serviceusage.serviceUsageConsumer",
    "roles/storage.objectAdmin",
]


def grant_agent_identity_roles(effective_identity: str) -> None:
    """Automatically grants required project and GCS bucket IAM roles to the new Agent Identity."""
    member = (
        effective_identity
        if effective_identity.startswith("principal://")
        else f"principal://{effective_identity}"
    )
    print(f"\nGranting IAM roles to Agent Identity:\n  {member}")

    for role in PROJECT_IAM_ROLES:
        print(f"  -> Binding {role} on project {GCP_PROJECT_ID}...")
        subprocess.run(
            [
                "gcloud",
                "projects",
                "add-iam-policy-binding",
                GCP_PROJECT_ID,
                f"--member={member}",
                f"--role={role}",
                "--condition=None",
                "--quiet",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    for raw_bucket in (BUCKET_NAME, STAGING_BUCKET):
        bucket_uri = (
            raw_bucket if raw_bucket.startswith("gs://") else f"gs://{raw_bucket}"
        )
        print(f"  -> Binding roles/storage.objectUser on {bucket_uri}...")
        subprocess.run(
            [
                "gcloud",
                "storage",
                "buckets",
                "add-iam-policy-binding",
                bucket_uri,
                f"--member={member}",
                "--role=roles/storage.objectUser",
                "--quiet",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )

    print("All IAM roles granted successfully!\n")


def deploy() -> None:
    """Deploys `telemetry_assistant_agent` (A2A variation) and connects it to the existing Memory Bank."""
    print(f"Initializing Vertex AI Client (project={GCP_PROJECT_ID}, location={GCP_LOCATION})...")
    deploy_creds = _get_deploy_credentials()
    vertexai.init(
        project=GCP_PROJECT_ID,
        location=GCP_LOCATION,
        credentials=deploy_creds,
    )
    client = vertexai.Client(
        project=GCP_PROJECT_ID,
        location=GCP_LOCATION,
        credentials=deploy_creds,
        http_options=dict(api_version="v1beta1"),
    )

    package_dir = "telcom_demo_a2a"
    mb_engine_id = resolve_memory_bank_engine_id(package_dir)
    os.environ["MEMORY_BANK_AGENT_ENGINE_ID"] = mb_engine_id
    print(f"Connecting to existing Memory Bank Engine ID: {mb_engine_id}")

    deployable_app = AdkApp(
        agent=root_agent,
        artifact_service_builder=artifact_service_builder,
        memory_service_builder=memory_service_builder,
        enable_tracing=True,
    )

    deploy_config = {
        "display_name": "telemetry_assistant_agent_a2a",
        "description": (
            "Telecom Network Telemetry Assistant with External A2A NL2SQL Delegation, "
            "BigQuery MCP Execution, Chart Artifacts, Jira Integration with ADK Skills, "
            "Dynamic Multi-Model Support, and Two-Scope Structured/Unstructured Memory Bank."
        ),
        "identity_type": types.IdentityType.AGENT_IDENTITY,
        "staging_bucket": (
            STAGING_BUCKET
            if STAGING_BUCKET.startswith("gs://")
            else f"gs://{STAGING_BUCKET}"
        ),
        "requirements": [
            line.strip()
            for line in (Path(__file__).resolve().parent / "requirements.txt")
            .read_text()
            .splitlines()
            if line.strip() and not line.strip().startswith("#")
        ],
        "extra_packages": [package_dir],
        "env_vars": {
            "MODEL_NAME": MODEL_NAME,
            "GCP_PROJECT_ID": GCP_PROJECT_ID,
            "GCP_LOCATION": GCP_LOCATION,
            "GOOGLE_CLOUD_LOCATION": "global",
            "VERTEXAI_PROJECT": GCP_PROJECT_ID,
            "VERTEXAI_LOCATION": "global",
            "GOOGLE_API_USE_CLIENT_CERTIFICATE": "true",
            "GOOGLE_CLOUD_AGENT_ENGINE_ENABLE_TELEMETRY": "true",
            "OTEL_SEMCONV_STABILITY_OPT_IN": "gen_ai_latest_experimental",
            "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "EVENT_ONLY",
            "BUCKET_NAME": BUCKET_NAME,
            "BQ_DATASET_ID": BQ_DATASET_ID,
            "BQ_TELEMETRY_TABLE_NAME": BQ_TELEMETRY_TABLE_NAME,
            "BQ_TELEMETRY_TABLE_ID": BQ_TELEMETRY_TABLE_ID,
            "BQ_TABLE_ID": BQ_TABLE_ID,
            "BQ_MCP_URL": BQ_MCP_URL,
            "A2A_NL2SQL_AGENT_CARD_URL": A2A_NL2SQL_AGENT_CARD_URL,
            "A2A_NL2SQL_ENDPOINT_URL": A2A_NL2SQL_ENDPOINT_URL,
            "JIRA_PROJECT_NAME": JIRA_PROJECT_NAME,
            "JIRA_EMAIL": JIRA_EMAIL,
            "JIRA_API_TOKEN": JIRA_API_TOKEN,
            "JIRA_MCP_URL": JIRA_MCP_URL,
            "MEMORY_BANK_AGENT_ENGINE_ID": mb_engine_id,
        },
    }

    print("Deploying agent with AGENT_IDENTITY (this takes 5-10 minutes)...")
    remote_app = client.agent_engines.create(
        agent=deployable_app,
        config=deploy_config,
    )

    resource_name = remote_app.api_resource.name
    effective_identity = getattr(
        remote_app.api_resource.spec, "effective_identity", None
    )

    print(f"Successfully deployed! Resource name: {resource_name}")
    print(f"Connected to Memory Bank Engine ID: {mb_engine_id}")
    if effective_identity:
        print(f"Effective Agent Identity Principal:\n  {effective_identity}")
        grant_agent_identity_roles(effective_identity)

    metadata_path = Path(package_dir) / "deployment_metadata.json"
    metadata = {
        "remote_agent_runtime_id": resource_name,
        "memory_bank_engine_id": mb_engine_id,
        "a2a_nl2sql_agent_card_url": A2A_NL2SQL_AGENT_CARD_URL,
        "effective_identity": effective_identity,
        "deployment_target": "agent_runtime",
        "deployment_timestamp": datetime.now(timezone.utc).isoformat(),
    }
    metadata_path.write_text(json.dumps(metadata, indent=2))
    print(f"Saved deployment metadata to {metadata_path}")


if __name__ == "__main__":
    deploy()
