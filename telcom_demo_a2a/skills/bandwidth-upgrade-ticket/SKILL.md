---
name: bandwidth-upgrade-ticket
description: Standard Operating Procedure (SOP) and required Jira ticket template for creating a Bandwidth Upgrade or Burst ticket. Load this skill whenever filing a Jira ticket to increase circuit bandwidth.
---

# Bandwidth Upgrade / Burst Ticket SOP

Use this template when creating a Jira ticket to increase or burst circuit bandwidth in the **"{JIRA_PROJECT_NAME}"** project:

## 1. Required Ticket Summary Format
```text
[UPGRADE] <Organization Name> - <Site Name> (<Circuit ID>): <Current Gbps> to <Target Gbps> effective <Date>
```
*Example:*
`[UPGRADE] PeakGear Retailers - Dallas Distribution Hub (LUMEN-DF-902): 5 Gbps to 10 Gbps effective 2025-11-20`

## 2. Required Ticket Description Sections
Include all four sections below in the Jira issue description:

1. **Customer & Site:**
   - Organization (`org_name`)
   - Account ID (`account_id`)
   - Facility Site (`site_name`) & City (`city`)
2. **Circuit & Hardware Readiness:**
   - Circuit ID (`circuit_id`)
   - Edge Router (`edge_router`) & Port Interface (`port_interface`)
   - Installed Optics (`installed_optics`), Max Port Capacity (`max_capacity_gbps`), and Hardware Precheck Status (`hardware_precheck`)
   - Automation Playbook (`ansible_playbook`)
3. **Requested Upgrade & Commercial Details:**
   - Current Provisioned Bandwidth (`provisioned_gbps`) $\rightarrow$ Target Upgrade Bandwidth
   - Effective Upgrade Date
   - Daily Burst Rate (`daily_burst_rate_usd`, if applicable)
4. **Telemetry Justification:**
   - Historical Peak Gbps (`peak_gbps`), Utilization % (`utilization_pct`), and Packet Drop Events (`packet_drop_events`) justifying the bandwidth increase.
