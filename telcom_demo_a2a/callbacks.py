"""ADK callbacks, dynamic model configuration, two-scope memory tool, and chart rendering for telcom_demo_a2a."""

import io
import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional
from typing_extensions import override

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from google.cloud import bigquery, storage
from google.adk.agents.callback_context import CallbackContext
from google.adk.memory.memory_entry import MemoryEntry
from google.adk.models.registry import LLMRegistry
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.adk.utils import content_utils
from google.genai import types

from .config import (
    BUCKET_NAME,
    BQ_TABLE_ID,
    GCP_LOCATION,
    GCP_PROJECT_ID,
    JIRA_PROJECT_NAME,
    MEMORY_BANK_AGENT_ENGINE_ID,
    MODEL_NAME,
    _configure_runtime_mtls,
)


def artifact_service_builder():
    """GcsArtifactService requires bucket name WITHOUT 'gs://'."""
    from google.adk.artifacts import GcsArtifactService

    bucket = BUCKET_NAME.removeprefix("gs://")
    return GcsArtifactService(bucket_name=bucket)


def memory_service_builder():
    """Connects AdkApp to the separate dedicated Memory Bank Reasoning Engine."""
    from google.adk.memory import VertexAiMemoryBankService

    mb_engine_id = os.getenv("MEMORY_BANK_AGENT_ENGINE_ID") or MEMORY_BANK_AGENT_ENGINE_ID
    return VertexAiMemoryBankService(
        project=GCP_PROJECT_ID,
        location=GCP_LOCATION,
        agent_engine_id=mb_engine_id,
    )


def _validate_model_name(model_name: str) -> str:
    """Returns model_name if valid in ADK's LLMRegistry, otherwise falls back to MODEL_NAME."""
    try:
        LLMRegistry.resolve(model_name)
        return model_name
    except Exception:
        return MODEL_NAME


def apply_session_models_callback(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    """Runs ONLY on Turn 1 of a session to resolve and set agent models; exits immediately on Turn 2+."""
    _configure_runtime_mtls()
    state = callback_context.state
    if state.get("_models_set"):
        return None

    from . import agent as agent_module

    inv_ctx = getattr(callback_context, "_invocation_context", None)
    session = getattr(inv_ctx, "session", None)
    session_id = getattr(session, "id", None)

    raw_cfg = state.get("model_config")
    source = "session_state" if isinstance(raw_cfg, dict) and raw_cfg else None

    if not isinstance(raw_cfg, dict):
        raw_cfg = {}
    if not source:
        source = f"default ({MODEL_NAME})"

    default_requested = str(raw_cfg.get("default") or MODEL_NAME)
    target_agents = (
        agent_module.root_agent,
        agent_module.telemetry_nl2sql_agent,
        agent_module.telemetry_analysis_agent,
        agent_module.jira_agent,
    )

    resolved: dict[str, str] = {}
    for ag in target_agents:
        requested = str(raw_cfg.get(ag.name) or default_requested)
        effective_name = _validate_model_name(requested)
        ag.model = effective_name
        cache = getattr(ag, "_model_cache", None)
        if isinstance(cache, dict):
            cache.clear()
        resolved[ag.name] = effective_name

    # Also update the current invocation's cloned agents for Turn 1
    active_agent = getattr(inv_ctx, "agent", None)
    if active_agent is not None:
        for obj in (active_agent, *(getattr(active_agent, "sub_agents", []) or [])):
            if getattr(obj, "name", None) in resolved:
                obj.model = resolved[obj.name]
                if isinstance(getattr(obj, "_model_cache", None), dict):
                    obj._model_cache.clear()
            for tool in getattr(obj, "tools", []) or []:
                inner = getattr(tool, "agent", None)
                if inner is not None and getattr(inner, "name", None) in resolved:
                    inner.model = resolved[inner.name]
                    if isinstance(getattr(inner, "_model_cache", None), dict):
                        inner._model_cache.clear()

    resolved["request_categorizer_agent"] = MODEL_NAME
    if raw_cfg.get("bigquery_nl2sql_chase_agent"):
        resolved["bigquery_nl2sql_chase_agent"] = str(
            raw_cfg["bigquery_nl2sql_chase_agent"]
        )
    if raw_cfg.get("chase_nl2sql_model"):
        resolved["chase_nl2sql_model"] = str(raw_cfg["chase_nl2sql_model"])
    state["model_config"] = raw_cfg
    state["_resolved_agent_models"] = resolved
    state["_model_config_source"] = source
    state["_models_set"] = True

    print(
        f"[SessionModelConfig] session_id={session_id or 'new'} | source={source} | models={json.dumps(resolved)}",
        flush=True,
    )
    return None


def _extract_org_name_from_sql_or_events(session) -> Optional[str]:
    """Extracts `org_name` dynamically from executed SQL queries or tool calls in session events."""
    if not session or not getattr(session, "events", None):
        return None
    patterns = (
        re.compile(r"org_name\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE),
        re.compile(r"org_name\"?\s*:\s*\"([^\"]+)\"", re.IGNORECASE),
        re.compile(r"\[(?:UPGRADE|ROLLBACK[^\]]*|GUARDRAIL[^\]]*)\]\s*([^—\-\n]+?)\s*[—\-]", re.IGNORECASE),
    )
    for ev in reversed(session.events):
        text = content_utils.extract_text_from_content(ev.content) or ""
        for pat in patterns:
            match = pat.search(text)
            if match:
                return match.group(1).strip()
        if ev.content and ev.content.parts:
            for part in ev.content.parts:
                fc = getattr(part, "function_call", None)
                if fc and getattr(fc, "args", None):
                    if isinstance(fc.args, dict) and fc.args.get("org_name"):
                        return str(fc.args["org_name"]).strip()
                    args_str = json.dumps(fc.args)
                    for pat in patterns:
                        match = pat.search(args_str)
                        if match:
                            return match.group(1).strip()
    return None


async def load_company_memory(
    org_name: str,
    tool_context: ToolContext,
) -> dict[str, Any]:
    """Loads shared company-scope memories (Jira ticket keys, approved bandwidth changes, and past actions) for a given organization (`org_name`) from the Memory Bank.

    Call this tool after reading the user's message whenever the user mentions their company/organization name and `<COMPANY_SHARED_MEMORY>` was not already preloaded in `<PAST_CONVERSATIONS>`.

    Args:
        org_name: The exact company or organization name mentioned by the user (e.g., 'CloudForge Gaming', 'PeakGear Retailers').
    """
    clean_org = org_name.strip()
    tool_context.state["user_org_name"] = clean_org

    inv_ctx = tool_context._invocation_context
    memory_service = inv_ctx.memory_service
    if memory_service is None:
        return {"org_name": clean_org, "memories": [], "profiles": []}

    app_name = inv_ctx.app_name
    org_scope_id = f"ORG::{clean_org}"

    company_structured_lines: list[str] = []
    company_unstructured_lines: list[str] = []

    if hasattr(memory_service, "retrieve_profiles"):
        try:
            org_profiles = await memory_service.retrieve_profiles(
                app_name=app_name, user_id=org_scope_id
            )
            for p in org_profiles or []:
                prof_dict = getattr(p, "profile", None) or (
                    p.get("profile") if isinstance(p, dict) else None
                )
                if isinstance(prof_dict, dict) and prof_dict:
                    company_structured_lines.append(
                        json.dumps(prof_dict, ensure_ascii=False)
                    )
        except Exception as e:
            print(f"[Memory] load_company_memory profile warning: {e}")

    try:
        org_resp = await memory_service.search_memory(
            app_name=app_name,
            user_id=org_scope_id,
            query=f"{clean_org} Jira tickets bandwidth upgrade rollback actions",
        )
        for mem in org_resp.memories or []:
            text = content_utils.extract_text_from_content(mem.content)
            if text:
                company_unstructured_lines.append(text)
    except Exception as e:
        print(f"[Memory] load_company_memory search warning: {e}")

    return {
        "org_name": clean_org,
        "scope": org_scope_id,
        "structured_company_ledger": company_structured_lines,
        "company_jira_tickets_and_actions": company_unstructured_lines,
    }


class TwoScopePreloadMemoryTool(BaseTool):
    """Preloads both Structured Profiles and Unstructured Memories across Personal and Company scopes."""

    def __init__(self) -> None:
        super().__init__(
            name="preload_two_scope_memory",
            description="Preloads personal and company-scope structured/unstructured memories.",
        )

    @override
    async def process_llm_request(
        self,
        *,
        tool_context: ToolContext,
        llm_request,
    ) -> None:
        inv_ctx = tool_context._invocation_context
        memory_service = inv_ctx.memory_service
        if memory_service is None:
            return

        app_name = inv_ctx.app_name
        user_id = inv_ctx.user_id
        user_query = (
            content_utils.extract_text_from_content(
                tool_context.user_content, splitter=" "
            )
            or "user profile preferences company locations jira tickets"
        )

        personal_structured_lines: list[str] = []
        personal_unstructured_lines: list[str] = []
        detected_org: Optional[str] = tool_context.state.get("user_org_name")

        # 1. Personal Scope: Structured Profile (`retrieve_profiles`)
        if hasattr(memory_service, "retrieve_profiles"):
            try:
                profiles = await memory_service.retrieve_profiles(
                    app_name=app_name, user_id=user_id
                )
                for p in profiles or []:
                    prof_dict = getattr(p, "profile", None) or (
                        p.get("profile") if isinstance(p, dict) else None
                    )
                    if isinstance(prof_dict, dict) and prof_dict:
                        personal_structured_lines.append(
                            json.dumps(prof_dict, ensure_ascii=False)
                        )
                        org_val = str(prof_dict.get("org_name") or "").strip()
                        if (
                            not detected_org
                            and org_val
                            and org_val.lower() != JIRA_PROJECT_NAME.lower()
                        ):
                            detected_org = org_val
            except Exception as e:
                print(f"[Memory] Personal profile retrieval warning: {e}")

        # 2. Personal Scope: Unstructured Memories (`search_memory`)
        try:
            personal_resp = await memory_service.search_memory(
                app_name=app_name, user_id=user_id, query=user_query
            )
            for mem in personal_resp.memories or []:
                text = content_utils.extract_text_from_content(mem.content)
                if text:
                    personal_unstructured_lines.append(f"- {text}")
        except Exception as e:
            print(f"[Memory] Personal unstructured search warning: {e}")

        if not detected_org:
            detected_org = _extract_org_name_from_sql_or_events(inv_ctx.session)
        if detected_org:
            tool_context.state["user_org_name"] = detected_org

        # 3. Company Scope (`ORG::<org_name>`): Structured Profile & Unstructured Memories
        company_structured_lines: list[str] = []
        company_unstructured_lines: list[str] = []
        if detected_org:
            org_scope_id = f"ORG::{detected_org}"
            if hasattr(memory_service, "retrieve_profiles"):
                try:
                    org_profiles = await memory_service.retrieve_profiles(
                        app_name=app_name, user_id=org_scope_id
                    )
                    for p in org_profiles or []:
                        prof_dict = getattr(p, "profile", None) or (
                            p.get("profile") if isinstance(p, dict) else None
                        )
                        if isinstance(prof_dict, dict) and prof_dict:
                            company_structured_lines.append(
                                json.dumps(prof_dict, ensure_ascii=False)
                            )
                except Exception as e:
                    print(f"[Memory] Company profile retrieval warning: {e}")

            try:
                org_resp = await memory_service.search_memory(
                    app_name=app_name,
                    user_id=org_scope_id,
                    query=f"{user_query} Jira tickets bandwidth upgrade rollback actions",
                )
                for mem in org_resp.memories or []:
                    text = content_utils.extract_text_from_content(mem.content)
                    if text:
                        company_unstructured_lines.append(f"- {text}")
            except Exception as e:
                print(f"[Memory] Company unstructured search warning: {e}")

        if not (
            personal_structured_lines
            or personal_unstructured_lines
            or company_structured_lines
            or company_unstructured_lines
        ):
            return

        sections = [
            "The following long-term memories are retrieved for the current user and their organization.",
            "<PAST_CONVERSATIONS>",
        ]
        if personal_structured_lines or personal_unstructured_lines:
            sections.append(f'<PERSONAL_USER_MEMORY user_id="{user_id}">')
            if personal_structured_lines:
                sections.append("Structured User Profile:")
                sections.extend(personal_structured_lines)
            if personal_unstructured_lines:
                sections.append("Personal Preferences & History (Unstructured):")
                sections.extend(personal_unstructured_lines)
            sections.append("</PERSONAL_USER_MEMORY>")

        if detected_org and (company_structured_lines or company_unstructured_lines):
            sections.append(f'<COMPANY_SHARED_MEMORY org_name="{detected_org}">')
            if company_structured_lines:
                sections.append("Structured Company Ledger (Tickets & Actions):")
                sections.extend(company_structured_lines)
            if company_unstructured_lines:
                sections.append("Company Jira Tickets & Past Actions (Shared):")
                sections.extend(company_unstructured_lines)
            sections.append("</COMPANY_SHARED_MEMORY>")

        sections.append("</PAST_CONVERSATIONS>")
        memory_context = "\n".join(sections)

        llm_request._insert_transient_user_content(
            [
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=memory_context)],
                )
            ]
        )


def render_chart_spec_to_png(chart_spec: dict) -> bytes:
    """Renders a TelemetryChartSpec dictionary into PNG bytes using Matplotlib."""
    x_values = chart_spec.get("x_values", [])
    series_list = chart_spec.get("series", [])
    thresholds = chart_spec.get("thresholds", [])
    chart_type = chart_spec.get("chart_type", "multi_line")

    fig, ax_left = plt.subplots(figsize=(11, 5.5), dpi=150)
    ax_right = None

    has_right_axis = any(s.get("y_axis") == "right" for s in series_list)
    if has_right_axis:
        ax_right = ax_left.twinx()

    x_indices = list(range(len(x_values)))
    left_bars = [
        s
        for s in series_list
        if s.get("render_as") == "bar" and s.get("y_axis", "left") == "left"
    ]
    bar_idx = 0

    for s in series_list:
        name = s.get("name", "Series")
        render_as = s.get("render_as", "solid_line")
        y_axis = s.get("y_axis", "left")
        values = s.get("values", [])
        target_ax = (
            ax_right if (y_axis == "right" and ax_right is not None) else ax_left
        )

        n = min(len(x_indices), len(values))
        x_plot = x_indices[:n]
        y_plot = values[:n]

        if render_as == "solid_line":
            target_ax.plot(
                x_plot, y_plot, label=name, linewidth=2.2, marker="o", markersize=4
            )
        elif render_as == "dashed_line":
            target_ax.plot(
                x_plot,
                y_plot,
                label=name,
                linewidth=2.2,
                linestyle="--",
                marker="o",
                markersize=4,
            )
        elif render_as == "shaded_area":
            target_ax.plot(x_plot, y_plot, label=name, linewidth=1.8)
            target_ax.fill_between(x_plot, y_plot, alpha=0.2)
        elif render_as == "bar":
            if y_axis == "right":
                target_ax.bar(
                    x_plot,
                    y_plot,
                    width=0.45,
                    alpha=0.35,
                    color="tab:red",
                    label=name,
                )
            else:
                num_bars = max(len(left_bars), 1)
                width = 0.7 / num_bars
                offset = (bar_idx - (num_bars - 1) / 2) * width
                target_ax.bar(
                    [i + offset for i in x_plot],
                    y_plot,
                    width=width,
                    alpha=0.8,
                    label=name,
                )
                bar_idx += 1

    for t in thresholds:
        t_label = t.get("label", "Threshold")
        t_val = t.get("value")
        t_color = t.get("color", "red")
        if t_val is not None:
            ax_left.axhline(
                y=t_val,
                color=t_color,
                linestyle="--",
                linewidth=1.5,
                label=f"{t_label} ({t_val} Gbps)",
            )

    ax_left.set_title(
        chart_spec.get("title", "Telemetry Analysis"),
        fontsize=12,
        fontweight="bold",
        pad=12,
    )
    ax_left.set_xlabel(chart_spec.get("x_label", "Date"))
    ax_left.set_ylabel(chart_spec.get("left_y_label", "Bandwidth (Gbps)"))

    if ax_right is not None and chart_spec.get("right_y_label"):
        ax_right.set_ylabel(chart_spec.get("right_y_label"))

    step = max(1, len(x_values) // 15)
    ax_left.set_xticks(x_indices[::step])
    ax_left.set_xticklabels(
        [x_values[i] for i in x_indices[::step]],
        rotation=45 if chart_type != "grouped_bar" else 15,
        ha="right",
    )
    ax_left.grid(True, linestyle=":", alpha=0.6)

    handles_left, labels_left = ax_left.get_legend_handles_labels()
    if ax_right is not None:
        handles_right, labels_right = ax_right.get_legend_handles_labels()
        ax_left.legend(
            handles_left + handles_right,
            labels_left + labels_right,
            loc="upper left",
        )
    else:
        ax_left.legend(loc="upper left")

    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


async def save_analysis_to_bq_callback(
    callback_context: CallbackContext,
) -> Optional[types.Content]:
    """Saves personal & company-scoped memories, renders chart artifacts, and logs analysis to BigQuery."""
    inv_ctx = callback_context._invocation_context
    memory_service = inv_ctx.memory_service
    session = inv_ctx.session

    detected_org = callback_context.state.get("user_org_name")
    if not detected_org:
        detected_org = _extract_org_name_from_sql_or_events(session)
        if detected_org:
            callback_context.state["user_org_name"] = detected_org

    # 1. Save Personal Scope (Structured User Profile + Unstructured User Preferences)
    if memory_service is not None and session is not None:
        try:
            await callback_context.add_session_to_memory()
        except Exception as e:
            print(f"Personal Memory Bank save warning: {e}")

        # 2. Save Company Scope (`ORG::<org_name>`) for company-wide Jira tickets & actions
        if detected_org:
            org_scope_id = f"ORG::{detected_org}"
            try:
                await memory_service.add_events_to_memory(
                    app_name=session.app_name,
                    user_id=org_scope_id,
                    events=session.events,
                )
            except Exception as e:
                print(f"Company Memory Bank ingest warning: {e}")

            jira_result = callback_context.state.get("jira_result")
            if jira_result:
                raw_jira_str = str(jira_result).strip()
                keys = re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", raw_jira_str)
                unique_keys = list(dict.fromkeys(keys))
                keys_prefix = (
                    f"Jira Ticket Keys: {', '.join(unique_keys)} | "
                    if unique_keys
                    else ""
                )
                compact_lines = [
                    line.strip()
                    for line in raw_jira_str.splitlines()
                    if line.strip()
                    and (
                        any(k in line for k in unique_keys)
                        or "[UPGRADE]" in line
                        or "[ROLLBACK" in line
                        or "[GUARDRAIL" in line
                    )
                ]
                summary_body = (
                    " ; ".join(compact_lines) if compact_lines else raw_jira_str
                )
                ticket_fact = (
                    f"[Company Jira Tickets for {detected_org} (filed by {session.user_id})]: "
                    f"{keys_prefix}{summary_body}"
                )[:1800]
                entry = MemoryEntry(
                    content=types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=ticket_fact)],
                    ),
                    author=session.user_id,
                )
                try:
                    await memory_service.add_memory(
                        app_name=session.app_name,
                        user_id=org_scope_id,
                        memories=[entry],
                    )
                    await memory_service.add_memory(
                        app_name=session.app_name,
                        user_id=session.user_id,
                        memories=[entry],
                    )
                except Exception as e:
                    print(f"Direct Jira memory save warning: {e}")
                callback_context.state["jira_result"] = None

    analysis_result = callback_context.state.get("analysis_result")
    if not analysis_result:
        return None

    if isinstance(analysis_result, str):
        analysis_result = json.loads(analysis_result)

    user_request = ""
    if callback_context.user_content and callback_context.user_content.parts:
        user_request = "\n".join(
            part.text for part in callback_context.user_content.parts if part.text
        )

    chart_spec = analysis_result.get("chart_spec")

    if chart_spec:
        try:
            png_bytes = render_chart_spec_to_png(chart_spec)
            await callback_context.save_artifact(
                filename="telemetry_chart.png",
                artifact=types.Part.from_bytes(data=png_bytes, mime_type="image/png"),
            )
        except Exception as e:
            print(f"Chart artifact generation error: {e}")

    row_to_insert = {
        "user_request": user_request,
        "summary": analysis_result.get("summary"),
        "key_findings": analysis_result.get("key_findings", []),
        "detailed_description": analysis_result.get("detailed_description"),
        "supporting_data": analysis_result.get("supporting_data"),
        "chart_spec": json.dumps(chart_spec) if chart_spec else None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    client = bigquery.Client(project=GCP_PROJECT_ID)
    errors = client.insert_rows_json(BQ_TABLE_ID, [row_to_insert])
    if errors:
        print(f"BigQuery insert errors: {errors}")

    callback_context.state["analysis_result"] = None
    return None
