---
name: bandwidth-rollback-ticket
description: Standard Operating Procedure (SOP), downgrade guardrail validation rules, and required Jira ticket template for creating a Bandwidth Rollback, Step-Down, or Downgrade ticket. Load this skill whenever filing a Jira ticket to step down or revert circuit bandwidth.
---

# Bandwidth Rollback / Step-Down / Downgrade Ticket SOP

Use this SOP and template when creating a Jira ticket to step down, revert, or downgrade circuit bandwidth on a future date in the **"{JIRA_PROJECT_NAME}"** project:

## 1. Guardrail Validation & Summary Prefix Rule
Before setting the ticket summary, compare the requested step-down/downgrade bandwidth against `downgrade_guardrail_gbps` and historical baseline peak traffic:

- **If Safe (`Target Gbps >= downgrade_guardrail_gbps` and above baseline peak):**
  ```text
  [ROLLBACK / STEP-DOWN] <Organization Name> - <Site Name> (<Circuit ID>): <From Gbps> to <Target Gbps> effective <Date>
  ```
  *Example:*
  `[ROLLBACK / STEP-DOWN] PeakGear Retailers - Dallas Distribution Hub (LUMEN-DF-902): Revert 10 Gbps to 5 Gbps Baseline effective 2025-12-24`

- **If Guardrail Violated (`Target Gbps < downgrade_guardrail_gbps` or below baseline peak):**
  Still create the ticket, but prefix the summary with `[GUARDRAIL REVIEW REQUIRED]` and explicitly state the recommended safe step-down Gbps in the description:
  ```text
  [GUARDRAIL REVIEW REQUIRED] <Organization Name> - <Site Name> (<Circuit ID>): Requested Step-Down to <Target Gbps> effective <Date>
  ```

## 2. Required Ticket Description Sections
Include all four sections below in the Jira issue description:

1. **Customer & Site:**
   - Organization (`org_name`)
   - Account ID (`account_id`)
   - Facility Site (`site_name`) & City (`city`)
2. **Circuit & Hardware Details:**
   - Circuit ID (`circuit_id`)
   - Edge Router (`edge_router`), Port Interface (`port_interface`), Installed Optics (`installed_optics`), and Automation Playbook (`ansible_playbook`)
3. **Requested Rollback vs. Guardrail Validation:**
   - Requested Step-Down Bandwidth & Effective Date
   - Downgrade Guardrail Threshold (`downgrade_guardrail_gbps`)
   - Recommended Safe Baseline Bandwidth (e.g., returning to `provisioned_gbps` if the requested target is below the guardrail)
4. **Telemetry Justification:**
   - Post-event baseline Peak Gbps (`peak_gbps`), Average Gbps (`avg_gbps`), and Utilization % (`utilization_pct`) supporting the rollback window.
