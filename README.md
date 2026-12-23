# Telecom Network Telemetry Assistant — A2A Edition (Google ADK & Vertex AI Agent Engine)

An end-to-end multi-agent customer operations assistant for a Network-as-a-Service (NaaS) provider, built with the **Google Agent Development Kit (ADK)**, **Agent-to-Agent (A2A) protocol**, and deployed on **Vertex AI Agent Engine**.

> **Important Note:** This repository is the **A2A variation** of the Telecom Network Telemetry Assistant. Instead of generating BigQuery SQL locally inside a sub-agent, `telemetry_nl2sql_agent` delegates natural-language-to-SQL generation over the **A2A protocol** (`DeployableRemoteA2aAgent` / `RemoteA2aAgent`) to an **already deployed external A2A NL2SQL agent (`a2a_nl2sql`)**, and then executes the returned `sql_code` against Google Cloud's native **BigQuery MCP server**.
>
> **This deployment assumes that the external A2A NL2SQL agent (`a2a_nl2sql`) is already deployed and available on Vertex AI Agent Engine.**

---

## Overview

This project builds a collaborative team of specialized AI agents that help enterprise network customers:
- **Delegate NL2SQL via A2A & Execute via BigQuery MCP:** Clarify customer company and branch/location scope using BigQuery MCP (`get_table_info`, `execute_sql_readonly`), delegate SQL generation to an external **A2A NL2SQL Agent (`a2a_nl2sql`)**, and execute the returned `sql_code` against **BigQuery** via Google Cloud's native **BigQuery MCP server**.
- **Generate Visual Charts:** Automatically render telemetry charts (`telemetry_chart.png`) to **Google Cloud Storage** and log structured analysis results to BigQuery.
- **Validate Network Changes & File Jira Tickets:** Verify proposed bandwidth upgrades/rollbacks against physical router port limits and historical baselines, then create linked change tickets in **Atlassian Jira** via the Jira MCP server.
- **Remember Context Across Sessions:** Persist both **Personal** preferences (chart style, communication style) and **Company-wide** context (active Jira tickets, network constraints) using a dedicated **Vertex AI Memory Bank**.
- **Switch Foundation Models Dynamically:** Run local ADK agents with **Google Gemini**, **Anthropic Claude**, or **xAI Grok** (and dynamically select Gemini models for the remote A2A NL2SQL agent via A2A request metadata) without redeploying the agent.

---

## Repository Structure

```text
my_agent_a2a/
├── README.md                      # Project overview and quickstart guide
├── setup_env.sh                   # Step 1: Bootstraps GCP APIs, GCS buckets, BigQuery tables, & config.py
├── setup_venv.sh                  # Step 2: Creates & activates the Python 3.12 virtual environment (.venv)
├── requirements.txt               # Pinned Python dependencies for local & Agent Engine runtime (including a2a-sdk)
├── create_memory_bank.py          # Step 3: Provisions the standalone Vertex AI Memory Bank Engine
├── deploy.py                      # Step 4: Deploys the ADK + A2A agent to Agent Engine & binds IAM roles
├── cleanup_all.sh                 # Full GCP project teardown (Model Armor, Agent Engine, Memory Bank, BQ, & GCS)
├── test_prompts.txt               # Curated single-turn, multi-turn, & Jira test prompts
├── data/
│   └── naas_circuit_daily_telemetry.csv  # Synthetic NaaS daily circuit telemetry dataset (27,010 rows)
├── Model_Armor_set_up/            # Optional Step 5: Zero-code Agent Gateway + Model Armor setup
│   ├── deploy_model_armor.sh      # Runs all 4 Model Armor setup & verification scripts sequentially
│   ├── 1_create_templates.sh      # Creates separate Input & Output Model Armor templates
│   ├── 2_setup_gateway.sh         # Creates Client-to-Agent Gateway, AuthzExtension, & AuthzPolicy
│   ├── 3_associate_gateway.sh     # Grants service-agent IAM roles & binds Gateway to deployed agent
│   ├── 4_test_model_armor.sh      # Sends a prompt-injection test and verifies HTTP 403 block
│   └── cleanup_model_armor.sh     # Unbinds Gateway from agent & deletes Gateway/Policies/Templates
├── custom_ui/                     # Optional Step 6: Custom Web UI & Admin Console (Cloud Run ready)
│   ├── deploy_cloud_run.sh        # Creates a Service Account, grants IAM roles, & deploys UI to Cloud Run
│   ├── server.py                  # Backend proxy & Admin controller for Reasoning Engine & Memory Bank
│   ├── Dockerfile                 # Container definition for Cloud Run deployment
│   ├── static/                    # Frontend application (index.html, app.js, styles.css)
│   └── admin/                     # Operational & cleanup utility scripts invoked by the Admin Console
│       ├── cleaning.py            # Truncates BigQuery analysis logs and deletes generated chart images in GCS
│       ├── read_memory.py         # Inspects saved memories in the Memory Bank (by user and/or company)
│       ├── erase_memory.py        # Deletes all memories from the Memory Bank
│       └── clean_all.py           # Full teardown: cleans data, erases memories, and deletes both engines
└── telcom_demo_a2a/               # Core ADK + A2A Agent Package
    ├── __init__.py                # Exposes root_agent for ADK discovery
    ├── config.py                  # Project, BigQuery, GCS, A2A NL2SQL URLs, Jira, and model settings
    ├── a2a_utils.py               # Cloudpickle-safe DeployableRemoteA2aAgent & dynamic mTLS Bearer auth
    ├── agent.py                   # Defines the specialized ADK agents + external A2A NL2SQL sub-agent
    ├── callbacks.py               # Dynamic model setup, Memory Bank integration, chart rendering, & BQ logging
    ├── tools.py                   # BigQuery MCP and Jira MCP toolset definitions
    ├── schemas.py                 # Pydantic schemas for telemetry analysis & charts
    ├── prompts.py                 # System instructions for all agents
    └── skills/                    # ADK skills for bandwidth upgrade & rollback Jira ticket workflows
```

---

## How `a2a_utils.py` Enables GCP Agent Topology Discovery

In the Google Cloud Console **Agent Engine -> Topology** tab, connections between agents (`telemetry_assistant_agent_a2a` -> `a2a_nl2sql`) and native MCP servers (`MCP for bigquery.googleapis.com`) are built dynamically from **recent successful Cloud Trace spans** (typically over the last ~1 hour).

`telcom_demo_a2a/a2a_utils.py` (`DeployableRemoteA2aAgent` and `_DynamicGoogleCloudBearerAuth`) is responsible for making sure the external `a2a_nl2sql` agent works reliably on Vertex AI Agent Engine and appears in the **Topology** graph:

1. **Inheriting ADK's `RemoteA2aAgent` OpenTelemetry Spans (`class DeployableRemoteA2aAgent(RemoteA2aAgent)`):**
   By subclassing ADK's `RemoteA2aAgent`, every call to `a2a_nl2sql` automatically emits the standard `invoke_agent a2a_nl2sql` and HTTP `POST .../reasoningEngines/<A2A_ENGINE_ID>/a2a/v1/message:send` trace spans linking the caller agent (`gen_ai.main_agent.id`) to the remote A2A Reasoning Engine.
2. **Cloudpickle-Safe Lazy Client Initialization (`__getstate__` / `_init_lazy_a2a_client`):**
   Standard `RemoteA2aAgent` instances hold live `httpx.AsyncClient` and socket objects that fail `cloudpickle` serialization during `deploy.py`. `DeployableRemoteA2aAgent` strips `_httpx_client` and `_a2a_client_factory` during pickling (`__getstate__`) and lazily reconstructs them inside the Agent Engine container at runtime.
3. **Dynamic Bearer Token & Periodic mTLS Client Certificate Refresh (`_DynamicGoogleCloudBearerAuth` + `_CLIENT_TTL_SECONDS = 300.0`):**
   When deployed with `AGENT_IDENTITY`, Vertex AI Agent Engine uses mutual TLS (`mtls.googleapis.com`) and periodically rotates the container's workload identity mTLS client certificate on disk. If an `httpx.AsyncClient` reuses its initial `ssl.SSLContext` indefinitely, the cached mTLS certificate eventually expires, causing A2A calls to fail with `HTTP 401 Unauthorized` (which prevents the remote A2A agent and downstream BigQuery MCP calls from executing and appearing in Topology).
   - `_DynamicGoogleCloudBearerAuth` attaches a fresh OAuth2 Bearer token and ensures `.mtls.googleapis.com` routing (`_configure_runtime_mtls()`) on every request.
   - `_ensure_httpx_client()` refreshes the `httpx.AsyncClient` and reloads a fresh `ssl.create_default_context()` every 5 minutes (`_CLIENT_TTL_SECONDS = 300.0`), guaranteeing `HTTP 200` A2A responses and continuous visibility in the GCP Agent Topology graph.

---

## Prerequisites

1. **Deployed External A2A NL2SQL Agent (`a2a_nl2sql`):**
   This setup assumes you already have the external **A2A NL2SQL agent** deployed on Vertex AI Agent Engine and have its **Resource Name** (`projects/<PROJECT>/locations/<LOCATION>/reasoningEngines/<ENGINE_ID>`), **Engine ID**, or **A2A Endpoint URL** ready to provide during `./setup_env.sh`.
2. **Google Cloud SDK (`gcloud`)** installed and authenticated:
   ```bash
   gcloud auth login
   gcloud auth application-default login
   ```
3. **Python 3.12** installed on your local machine.
4. **Atlassian Jira Account & Scoped MCP API Token:**
   Anyone can create a free Atlassian Jira Cloud account, create a Jira project, and generate a scoped MCP token:
   - **Open Atlassian API Tokens:** Go to [https://id.atlassian.com/manage-profile/security/api-tokens](https://id.atlassian.com/manage-profile/security/api-tokens)
   - **Start Scoped Token Creation:** Click **"Create API token with scopes"**.
   - **Name & Expiry:** Enter a token name, pick an expiration date, and click **Next**.
   - **Select the App (Important):** Choose **"Atlassian MCP"** *(do not select "Jira" or "Atlassian MCP (Legacy)")* and click **Next**.
   - **Select Scopes:** Check the permissions you need (or **Select all**) and click **Next**.
   - **Create & Copy:** Click **Create token** and copy the generated key (`ATATT3x...`).
5. *(Optional)* If you plan to use third-party partner models (such as **Claude Haiku 4.5** or **Grok 4.7**) for the orchestrator, NL2SQL coordinator, or Jira agents, enable them in **Vertex AI -> Model Garden** in the Google Cloud Console. *(Note: `telemetry_analysis_agent` and the external `a2a_nl2sql` agent support Google Gemini models).*

---

## Quickstart: Deploy on Your Own GCP Project

Run the following steps from the root of this repository:

### 1. Bootstrap GCP Resources & Configure `config.py`
```bash
./setup_env.sh
```
This interactive script:
- Enables required GCP APIs and the BigQuery MCP service.
- Creates the Cloud Storage artifact and staging buckets.
- Creates the BigQuery dataset, loads `data/naas_circuit_daily_telemetry.csv` into the telemetry table, and creates the analysis output table.
- Prompts for your **deployed A2A NL2SQL agent** (Resource Name, Engine ID, or URL), Jira credentials, and default model settings, and automatically updates `telcom_demo_a2a/config.py`.

### 2. Create & Activate the Python Virtual Environment
```bash
source ./setup_venv.sh
```
Creates a Python 3.12 `.venv`, installs all packages from `requirements.txt`, and activates the environment in your current shell.
*(Optional: You can run `adk web` at this point to test the agent locally).*

### 3. Provision the Memory Bank
```bash
python create_memory_bank.py
```
Creates a dedicated Vertex AI Reasoning Engine for the Memory Bank (`telemetry_memory_bank_a2a`) and saves its ID to `telcom_demo_a2a/memory_bank_metadata.json`.

### 4. Deploy the Agent to Vertex AI Agent Engine
```bash
python deploy.py
```
Deploys the multi-agent application (`telemetry_assistant_agent_a2a`) to Vertex AI Agent Engine, links it to your Memory Bank and external A2A NL2SQL agent, automatically grants the required IAM roles to the new Agent Identity, and saves the deployment metadata to `telcom_demo_a2a/deployment_metadata.json`.

### 5. *(Optional)* Attach Agent Gateway & Model Armor (`Model_Armor_set_up/`)
The deployed agent works out of the box after Step 4. If you also want to attach a **Google Cloud Agent Gateway** (`CLIENT_TO_AGENT`) with **Model Armor** input and output protection (without modifying any agent code), run:
```bash
./Model_Armor_set_up/deploy_model_armor.sh
```
*(Or run `1_create_templates.sh`, `2_setup_gateway.sh`, `3_associate_gateway.sh`, and `4_test_model_armor.sh` individually. To unbind the gateway and remove the Model Armor setup at any time without deleting your deployed agent, run `./Model_Armor_set_up/cleanup_model_armor.sh`).*

### 6. *(Optional)* Deploy the Custom Web UI to Cloud Run (`custom_ui/`)
To interact with your deployed agent through a dedicated web application (with live agent step tracing, inline chart rendering, and an Admin Console for per-agent model switching—including the A2A NL2SQL agent models—and memory inspection), you can deploy `custom_ui/` directly to **Google Cloud Run**:
```bash
cd custom_ui
./deploy_cloud_run.sh
```
This script automatically enables the required Cloud Run/Cloud Build APIs, creates a dedicated Cloud Run Service Account, binds the required IAM permissions, and deploys the UI container to Cloud Run. Once deployed, open the Cloud Run URL and enter your deployed **Agent Engine Resource Name / ID** (from Step 4) to connect and start chatting.
