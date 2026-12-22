"""Script to create and configure the dedicated Memory Bank Reasoning Engine."""

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import google.auth
import google.auth.credentials
import google.auth.transport.requests
import vertexai

from telcom_demo_a2a.config import GCP_LOCATION, GCP_PROJECT_ID, JIRA_PROJECT_NAME


class _GcloudCliCredentials(google.auth.credentials.Credentials):
    """Credentials backed by `gcloud auth print-access-token` for local execution."""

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


def _get_credentials() -> google.auth.credentials.Credentials:
    """Returns valid ADC credentials, falling back to `gcloud auth print-access-token`."""
    try:
        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(google.auth.transport.requests.Request())
        return creds
    except Exception:
        return _GcloudCliCredentials()


# 1. Structured Memory Schemas (Personal User Profile & Company Network Ledger)
STRUCTURED_MEMORY_CONFIGS = [
    {
        "schema_configs": [
            {
                "id": "user-profile",
                "memory_type": "STRUCTURED_PROFILE",
                "memory_schema": {
                    "type": "OBJECT",
                    "description": (
                        "Structured profile for the individual user, mapping them to their customer "
                        "organization, managed locations, and personal visualization/communication preferences."
                    ),
                    "properties": {
                        "org_name": {
                            "type": "STRING",
                            "description": (
                                "The customer organization/company the user works for (e.g., 'PeakGear Retailers', "
                                f"'Apex Tax & Advisory', 'VelociFreight Logistics'). NEVER set this to '{JIRA_PROJECT_NAME}' "
                                "(which is the internal Jira ticketing board)."
                            ),
                        },
                        "default_locations": {
                            "type": "ARRAY",
                            "description": "Facility locations (site_name) the user manages or checks.",
                            "items": {"type": "STRING"},
                        },
                        "preferred_chart_type": {
                            "type": "STRING",
                            "description": (
                                "User's preferred visualization chart type if stated (e.g., 'grouped_bar', "
                                "'multi_line', 'dual_axis_combo', 'forecast_projection')."
                            ),
                        },
                        "communication_style": {
                            "type": "STRING",
                            "description": (
                                "User's preferred communication style and formatting preferences "
                                "(e.g., 'concise bullet points', 'always include supporting Markdown table')."
                            ),
                        },
                    },
                },
            },
            {
                "id": "company-network-ledger",
                "memory_type": "STRUCTURED_PROFILE",
                "memory_schema": {
                    "type": "OBJECT",
                    "description": (
                        "Company-level ledger tracking filed Jira tickets, scheduled bandwidth changes, "
                        "and operational constraints for the customer organization."
                    ),
                    "properties": {
                        "org_name": {
                            "type": "STRING",
                            "description": "Customer company name (e.g., 'PeakGear Retailers').",
                        },
                        "jira_tickets": {
                            "type": "ARRAY",
                            "description": "List of filed Jira tickets and scheduled bandwidth changes for this company.",
                            "items": {
                                "type": "STRING",
                                "description": "Ticket summary including Jira Key (e.g. CG-24), site_name, circuit_id, action, Gbps, and effective date.",
                            },
                        },
                        "company_constraints": {
                            "type": "ARRAY",
                            "description": "Company-wide budget caps, downgrade guardrails, or maintenance policies.",
                            "items": {"type": "STRING"},
                        },
                    },
                },
            },
        ]
    }
]

# 2. Unstructured Memory Topics
MEMORY_TOPICS = [
    {"managed_memory_topic": {"managed_topic_enum": "USER_PERSONAL_INFO"}},
    {"managed_memory_topic": {"managed_topic_enum": "USER_PREFERENCES"}},
    {"managed_memory_topic": {"managed_topic_enum": "KEY_CONVERSATION_DETAILS"}},
    {"managed_memory_topic": {"managed_topic_enum": "EXPLICIT_INSTRUCTIONS"}},
    {
        "custom_memory_topic": {
            "label": "user_preferences_and_style",
            "description": (
                "Extract the user's personal visualization preferences (e.g., preferring bar charts, "
                "line charts, or dual-axis congestion charts), communication style (concise vs detailed, "
                "bullet points), and whether they want supporting Markdown tables displayed automatically."
            ),
        }
    },
    {
        "custom_memory_topic": {
            "label": "user_org_and_locations",
            "description": (
                f"Extract the customer company name (org_name, such as 'PeakGear Retailers' — never '{JIRA_PROJECT_NAME}' "
                "which is the Jira project name), account ID, and facility locations (site_name) managed by the user."
            ),
        }
    },
    {
        "custom_memory_topic": {
            "label": "company_jira_tickets_and_actions",
            "description": (
                "Extract filed Jira issue keys (e.g., CG-24, CG-25), approved bandwidth upgrades, rollbacks, "
                "step-downs, target Gbps, effective dates, circuit IDs, and past network actions."
            ),
        }
    },
]


def create_memory_bank() -> str:
    """Creates a dedicated Reasoning Engine configured as a Structured + Unstructured Memory Bank."""
    print(f"Initializing Vertex AI Client (project={GCP_PROJECT_ID}, location={GCP_LOCATION})...")
    creds = _get_credentials()
    client = vertexai.Client(
        project=GCP_PROJECT_ID,
        location=GCP_LOCATION,
        credentials=creds,
        http_options=dict(api_version="v1beta1"),
    )

    print("Creating dedicated Memory Bank Reasoning Engine (Structured + Unstructured)...")
    mb_engine = client.agent_engines.create(
        config={
            "display_name": "telemetry_memory_bank_a2a",
            "description": "Dedicated Structured & Unstructured Memory Bank for Telecom Telemetry Assistant (A2A).",
            "context_spec": {
                "memory_bank_config": {
                    "structured_memory_configs": STRUCTURED_MEMORY_CONFIGS,
                    "customization_configs": [
                        {"memory_topics": MEMORY_TOPICS}
                    ],
                }
            },
        }
    )

    mb_resource_name = mb_engine.api_resource.name
    mb_engine_id = mb_resource_name.split("/")[-1]
    print(f"Successfully created Memory Bank Engine: {mb_resource_name}")
    print(f"Memory Bank Engine ID: {mb_engine_id}")

    mb_metadata_path = Path("telcom_demo_a2a") / "memory_bank_metadata.json"
    mb_metadata_path.write_text(
        json.dumps(
            {
                "memory_bank_resource_name": mb_resource_name,
                "memory_bank_engine_id": mb_engine_id,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
            indent=2,
        )
    )
    print(f"Saved Memory Bank metadata to {mb_metadata_path}")
    return mb_engine_id


if __name__ == "__main__":
    create_memory_bank()
