#!/usr/bin/env python3
"""Admin script 2: Reads and prints Structured and Unstructured memories filtered by user_name and/or company."""

import argparse
import json
import sys
import urllib.parse
from pathlib import Path
from typing import Optional

# Allow running from either project root (`python3 admin/read_memory.py`) or `admin/` (`python3 read_memory.py`)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from admin.cleaning import (
    GCP_LOCATION,
    GCP_PROJECT_ID,
    MEMORY_BANK_AGENT_ENGINE_ID,
    gcp_rest_request,
)


def resolve_memory_bank_resource_name() -> Optional[str]:
    """Resolves the Memory Bank Reasoning Engine resource name from environment variables."""
    if MEMORY_BANK_AGENT_ENGINE_ID:
        if MEMORY_BANK_AGENT_ENGINE_ID.startswith("projects/"):
            return MEMORY_BANK_AGENT_ENGINE_ID
        return (
            f"projects/{GCP_PROJECT_ID}/locations/{GCP_LOCATION}/"
            f"reasoningEngines/{MEMORY_BANK_AGENT_ENGINE_ID}"
        )
    return None


def list_all_memories_rest(mb_resource: str) -> list[dict]:
    """Fetches all memory entries from Vertex AI Memory Bank via REST API."""
    base_url = f"https://{GCP_LOCATION}-aiplatform.googleapis.com/v1beta1/{mb_resource}/memories"
    memories: list[dict] = []
    page_token = None

    while True:
        url = (
            f"{base_url}?pageSize=100&pageToken={urllib.parse.quote(page_token)}"
            if page_token
            else f"{base_url}?pageSize=100"
        )
        resp = gcp_rest_request(url, method="GET")
        memories.extend(resp.get("memories") or [])
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return memories


def _matches_filter(
    mem: dict,
    user_name: Optional[str],
    company: Optional[str],
) -> bool:
    """Returns True if the memory matches the specified user_name and/or company filter."""
    if not user_name and not company:
        return True

    scope = mem.get("scope") or {}
    scope_user_id = str(scope.get("user_id", ""))
    scope_lower = scope_user_id.lower()

    if user_name:
        u_lower = user_name.strip().lower()
        if scope_lower == u_lower:
            return True

    if company:
        c_lower = company.strip().lower()
        if scope_lower.startswith("org::") and c_lower in scope_lower:
            return True
        if scope_lower == f"org::{c_lower}":
            return True
        structured = (
            mem.get("structuredContent")
            or mem.get("structuredData")
            or mem.get("structured_data")
            or {}
        )
        profile = (
            structured.get("data")
            or structured.get("profile")
            if isinstance(structured, dict)
            else {}
        )
        if isinstance(profile, dict):
            org_val = str(profile.get("org_name", "")).lower()
            if org_val and c_lower in org_val and scope_lower.startswith("org::"):
                return True

    return False


def read_memories(
    user_name: Optional[str] = None,
    company: Optional[str] = None,
) -> None:
    """Lists and prints memories from the dedicated Memory Bank."""
    mb_resource = resolve_memory_bank_resource_name()
    if not mb_resource:
        print("[Memory Bank] No Memory Bank Engine found in metadata or config.")
        return

    print(f"[Memory Bank] Resource: {mb_resource}")
    if user_name or company:
        filters = []
        if user_name:
            filters.append(f"user_name='{user_name}'")
        if company:
            filters.append(f"company='{company}'")
        print(f"[Memory Bank] Filtering by: {', '.join(filters)}")
    else:
        print("[Memory Bank] No filter specified — printing ALL memories.")
    print("=" * 80)

    try:
        all_memories = list_all_memories_rest(mb_resource)
    except Exception as exc:
        print(f"[Memory Bank] Failed to list memories: {exc}")
        return

    matched = [m for m in all_memories if _matches_filter(m, user_name, company)]
    if not matched:
        print("No matching memories found.")
        return

    print(f"Found {len(matched)} matching memory entry(ies) (out of {len(all_memories)} total):\n")
    for idx, mem in enumerate(matched, start=1):
        mem_id = str(mem.get("name", "")).split("/")[-1]
        mem_type = str(mem.get("memoryType") or mem.get("memory_type") or "UNKNOWN")
        scope = mem.get("scope") or {}
        scope_user_id = scope.get("user_id", "")
        scope_kind = (
            f"COMPANY ({scope_user_id})"
            if str(scope_user_id).startswith("ORG::")
            else f"PERSONAL (user_id={scope_user_id})"
        )
        update_time = mem.get("updateTime") or mem.get("update_time")

        print(f"[{idx}] ID: {mem_id}")
        print(f"    Type       : {mem_type}")
        print(f"    Scope      : {scope_kind}")
        if update_time:
            print(f"    Updated At : {update_time}")

        structured_data = (
            mem.get("structuredContent")
            or mem.get("structuredData")
            or mem.get("structured_data")
        )
        fact = mem.get("fact")
        context_note = mem.get("context")

        if structured_data:
            schema_id = (
                structured_data.get("schemaId")
                or structured_data.get("schema_id")
                or ""
            )
            profile = (
                structured_data.get("data")
                or structured_data.get("profile")
                or {}
            )
            print(f"    Schema ID  : {schema_id}")
            print(f"    Data       : {json.dumps(profile, indent=2, ensure_ascii=False)}")
            if context_note:
                print(f"    Context    : {context_note}")
        elif fact:
            print(f"    Fact       : {fact}")

        print("-" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read memories from the Telecom Telemetry Assistant Memory Bank."
    )
    parser.add_argument(
        "--user",
        "--user_name",
        dest="user_name",
        default=None,
        help="Filter by personal user_name / user_id (e.g., 'Amir').",
    )
    parser.add_argument(
        "--company",
        dest="company",
        default=None,
        help="Filter by company name (e.g., 'PeakGear Retailers').",
    )
    args = parser.parse_args()
    read_memories(user_name=args.user_name, company=args.company)


if __name__ == "__main__":
    main()
