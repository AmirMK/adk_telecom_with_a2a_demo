# Cymbal FiberNet — Custom NaaS Telemetry & Agent Operations UI

A custom split-screen enterprise operations console for the **Telecom Network Telemetry Assistant** deployed on Vertex AI Agent Engine with `AGENT_IDENTITY`.

## Layout & Architecture

- **Top Header Bar**:
  - Mocked **Cymbal FiberNet // NaaS NOC AI** brand logo and live status badges (`Engine ID`, `GCP Project`, `AGENT_IDENTITY • mTLS`, and active `Session ID`).
  - Interactive **Circuit Catalog** modal (all 25 enterprise organizations and their circuits) and **Agent Spec** modal.
- **Left Panel — Agent Response, Visual Telemetry & Execution Pipeline**:
  - **Live ADK Orchestration Topology Bar**: Highlights active and completed nodes (`Root Agent` → `NL2SQL Sub-Agent` → `A2A NL2SQL Agent` → `BigQuery MCP` → `Analyst AgentTool` → `GCS Chart & BQ Callback` → `Jira Agent + Atlassian MCP`).
  - **Real-Time Step-by-Step Execution Trace**: Full transparency into every agent call, sub-agent transfer, generated BigQuery SQL query (`execute_sql_readonly`), structured JSON outputs, token counts, and state deltas.
  - **Agent Final Response & Rendered Chart Artifacts**: Displays the agent's response alongside any generated Matplotlib PNG chart (`telemetry_chart.png`) streamed directly from the configured GCS artifact bucket, plus full-screen lightbox zoom, PNG download, 1-click Jira confirmation, and deep-dive analyst tabs (Key Findings, Detailed Narrative, and Supporting BigQuery Table).
- **Right Panel — Customer Request & Command Studio**:
  - **1-Click Telecom Scenarios**: Pre-built enterprise prompts covering daily trend charts, Super Bowl congestion dual-axis charts, multi-site comparisons, hardware/optics prechecks, and bandwidth upgrade + Jira change ticket workflows.
  - **Guided Circuit Query Builder**: Select from any of the 25 organizations, facility circuits, seasonal windows, and operational intents.
  - **Submitted Request History Log** and **IME-Safe Message Composer**.

## Quick Start

Ensure your local `gcloud` CLI is authenticated (`gcloud auth login`), then run:

```bash
cd ~/Desktop/custom_ui_telcom_demo
python3 server.py
```

Open **[http://127.0.0.1:8080](http://127.0.0.1:8080)** in your browser.
