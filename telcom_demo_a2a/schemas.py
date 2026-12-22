"""Pydantic output schemas for agent structured responses and chart specifications."""

from typing import Literal, Optional
from pydantic import BaseModel, Field

CategoryType = Literal[
    "BANDWIDTH_CHANGE_VALIDATION",
    "USAGE_AND_FORECASTING",
    "INCIDENT_TROUBLESHOOTING",
    "HARDWARE_AND_INVENTORY",
    "COST_AND_RIGHTSIZING",
    "MULTI_SITE_COMPARISON",
]


class RequestCategorizationOutput(BaseModel):
    categories: Optional[list[CategoryType]] = Field(
        default=None,
        description="List of matching categories (1 or more), or None if the request does not match any category.",
    )


class DataSeries(BaseModel):
    name: str = Field(
        description="Display label for the series, e.g., 'Peak Gbps', 'Average Gbps', or 'Packet Drop Events'."
    )
    column_name: str = Field(
        description="Source BigQuery column name, e.g., 'peak_gbps', 'avg_gbps', or 'packet_drop_events'."
    )
    render_as: Literal["solid_line", "dashed_line", "shaded_area", "bar"] = Field(
        description="Visual style for this series."
    )
    y_axis: Literal["left", "right"] = Field(
        default="left",
        description="Which Y-axis to plot on ('left' for Gbps, 'right' for packet_drop_events in dual-axis charts).",
    )
    values: list[float] = Field(
        description="Numeric data values corresponding 1-to-1 with x_values."
    )


class ThresholdLine(BaseModel):
    label: str = Field(
        description="Reference line label, e.g., 'Provisioned Bandwidth' or 'Downgrade Guardrail'."
    )
    column_name: str = Field(
        description="Source BigQuery column name, e.g., 'provisioned_gbps', 'downgrade_guardrail_gbps', or 'max_capacity_gbps'."
    )
    value: float = Field(description="Numeric value of the horizontal threshold line.")
    color: Literal["red", "orange", "green"] = Field(
        description="Color of the horizontal reference line."
    )


class TelemetryChartSpec(BaseModel):
    sub_category: Literal[
        "DAILY_HISTORICAL_TREND",
        "USAGE_AND_CONGESTION_COMBO",
        "PHASE_SUMMARY_COMPARISON",
        "FUTURE_CAPACITY_FORECAST",
    ]
    chart_type: Literal[
        "multi_line", "dual_axis_combo", "grouped_bar", "forecast_projection"
    ]
    title: str = Field(
        description="Chart title including customer/site name and timeframe."
    )
    x_label: str = Field(
        description="X-axis title, e.g., 'Date' or 'Operational Phase / Site'."
    )
    left_y_label: str = Field(
        description="Left Y-axis title, e.g., 'Bandwidth (Gbps)'."
    )
    right_y_label: Optional[str] = Field(
        default=None,
        description="Right Y-axis title (only used for dual_axis_combo, e.g., 'Daily Packet Drops').",
    )
    x_values: list[str] = Field(
        description="X-axis labels (dates in YYYY-MM-DD format, phase names, or site names)."
    )
    series: list[DataSeries] = Field(
        description="Data series to plot on the chart."
    )
    thresholds: list[ThresholdLine] = Field(
        default_factory=list,
        description="Horizontal threshold reference lines.",
    )


class TelemetryAnalysisOutput(BaseModel):
    summary: str = Field(
        description="Maximum 3 concise sentences directly answering the user's question with headline numbers."
    )
    key_findings: list[str] = Field(
        description="3 to 5 short, single-sentence bullet points highlighting key metrics, peaks/anomalies, and constraints.",
        max_length=4,
    )
    detailed_description: str = Field(
        description="A comprehensive, in-depth analysis explaining the telemetry trends, date ranges, anomalies, hardware/guardrail implications, and recommendations in detail."
    )
    supporting_data: str = Field(
        description="A single concise Markdown table summarizing the relevant SQL data."
    )
    chart_spec: Optional[TelemetryChartSpec] = Field(
        default=None,
        description="Structured chart specification when visualization is required (USAGE_AND_FORECASTING or MULTI_SITE_COMPARISON), otherwise None.",
    )
