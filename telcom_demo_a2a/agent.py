"""Agent definitions for telcom_demo_a2a (delegating NL2SQL generation to the external A2A NL2SQL agent)."""

from google.adk.agents import Agent
from google.adk.tools.agent_tool import AgentTool
from google.genai import types

from .a2a_utils import DeployableRemoteA2aAgent
from .callbacks import (
    TwoScopePreloadMemoryTool,
    apply_session_models_callback,
    load_company_memory,
    save_analysis_to_bq_callback,
)
from .config import A2A_NL2SQL_AGENT_CARD_URL, JIRA_PROJECT_NAME, MODEL_NAME
from .prompts import (
    return_instructions_bq_executor,
    return_instructions_categorizer_agent,
    return_instructions_jira_agent,
    return_instructions_root_agent,
    return_instructions_telemetry_analysis_agent,
)
from .schemas import RequestCategorizationOutput, TelemetryAnalysisOutput
from .tools import (
    get_bigquery_mcp_toolset,
    get_jira_mcp_toolset,
    get_jira_skill_toolset,
)


jira_agent = Agent(
    name="jira_agent",
    model=MODEL_NAME,
    description=(
        "Specialized Jira assistant that fetches live status of existing Jira tickets or creates "
        f"network/bandwidth change tickets (upgrades, downgrades, rollbacks) in the '{JIRA_PROJECT_NAME}' Jira project."
    ),
    instruction=return_instructions_jira_agent(),
    tools=[
        get_jira_skill_toolset(),
        get_jira_mcp_toolset(),
    ],
    output_key="jira_result",
)


request_categorizer_agent = Agent(
    name="request_categorizer_agent",
    model=MODEL_NAME,
    description="Categorizes the user request into one or more telemetry intent categories, or None if unrelated.",
    instruction=return_instructions_categorizer_agent(),
    output_schema=RequestCategorizationOutput,
    output_key="request_categories",
)


telemetry_analysis_agent = Agent(
    name="telemetry_analysis_agent",
    model=MODEL_NAME,
    description="Analyzes telemetry SQL results against the user query and returns a structured report.",
    instruction=return_instructions_telemetry_analysis_agent(),
    generate_content_config=types.GenerateContentConfig(
        temperature=0.0,
    ),
    output_schema=TelemetryAnalysisOutput,
    output_key="analysis_result",
)


nl2sql_a2a_external_agent = DeployableRemoteA2aAgent(
    name="a2a_nl2sql",
    description=(
        "External deployed A2A BigQuery NL2SQL Agent (CHASE-SQL). "
        "Given a complete natural-language request containing the BigQuery project, dataset, "
        "table name, company name (org_name), branch/location (site_name), and date range, "
        "it resolves exact entity values, generates and validates the BigQuery SQL query, "
        "and returns JSON {'sql_code': '<SQL>' | null, 'text': '<message>' | null}."
    ),
    agent_card=A2A_NL2SQL_AGENT_CARD_URL,
    timeout=300.0,
    a2a_request_meta_provider=lambda ctx, msg: {
        "model_config": ctx.session.state.get(
            "model_config",
            {
                "bigquery_nl2sql_chase_agent": "gemini-helium",
                "chase_nl2sql_model": "gemini-helium",
            },
        )
    },
)


telemetry_nl2sql_agent = Agent(
    name="telemetry_nl2sql_agent",
    model=MODEL_NAME,
    description=(
        "Coordinates with the external A2A NL2SQL agent (`a2a_nl2sql`) to generate BigQuery SQL code "
        "(`{'sql_code': '...', 'text': null}`), executes the SQL query via BigQuery MCP (`execute_sql_readonly`), "
        "and passes the resulting data to `telemetry_analysis_agent`."
    ),
    instruction=return_instructions_bq_executor(),
    tools=[
        TwoScopePreloadMemoryTool(),
        AgentTool(agent=nl2sql_a2a_external_agent),
        get_bigquery_mcp_toolset(),
        AgentTool(agent=telemetry_analysis_agent),
    ],
)


root_agent = Agent(
    name="telemetry_assistant_agent",
    model=MODEL_NAME,
    description="you help user find insight",
    instruction=return_instructions_root_agent(),
    tools=[
        TwoScopePreloadMemoryTool(),
        load_company_memory,
        AgentTool(agent=request_categorizer_agent),
        AgentTool(agent=jira_agent),
    ],
    sub_agents=[telemetry_nl2sql_agent],
    before_agent_callback=apply_session_models_callback,
    after_agent_callback=save_analysis_to_bq_callback,
)
