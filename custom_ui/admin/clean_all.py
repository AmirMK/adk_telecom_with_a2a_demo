#!/usr/bin/env python3
"""Admin script 4: Runs cleaning (BigQuery + GCS), erases all memories, and deletes the deployed Agent & Memory Bank."""

import os
import sys
from pathlib import Path
from typing import Optional

# Allow running from either project root (`python3 admin/clean_all.py`) or `admin/` (`python3 clean_all.py`)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from admin.cleaning import GCP_LOCATION, clean_storage_and_bq, gcp_rest_request
from admin.erase_memory import erase_all_memories
from admin.read_memory import resolve_memory_bank_resource_name


def resolve_deployed_agent_resource_name() -> Optional[str]:
    """Reads the deployed Agent Reasoning Engine resource name from environment variable."""
    agent_res = (os.getenv("AGENT_RESOURCE_NAME") or "").strip()
    return agent_res or None


def delete_agent_and_memory_bank() -> None:
    """Deletes the deployed Agent Reasoning Engine and its corresponding Memory Bank Reasoning Engine."""
    # 1. Delete Deployed Agent Reasoning Engine
    agent_resource = resolve_deployed_agent_resource_name()
    if agent_resource:
        print(f"[Agent Engine] Deleting deployed agent `{agent_resource}`...")
        try:
            url = f"https://{GCP_LOCATION}-aiplatform.googleapis.com/v1beta1/{agent_resource}?force=true"
            gcp_rest_request(url, method="DELETE")
            print(f"[Agent Engine] Successfully deleted `{agent_resource}`.")
        except Exception as exc:
            print(f"[Agent Engine] Warning deleting `{agent_resource}`: {exc}")
    else:
        print("[Agent Engine] No deployed agent resource name provided.")

    # 2. Delete Memory Bank Reasoning Engine
    mb_resource = resolve_memory_bank_resource_name()
    if mb_resource:
        print(f"[Memory Bank] Deleting Memory Bank Engine `{mb_resource}`...")
        try:
            url = f"https://{GCP_LOCATION}-aiplatform.googleapis.com/v1beta1/{mb_resource}?force=true"
            gcp_rest_request(url, method="DELETE")
            print(f"[Memory Bank] Successfully deleted `{mb_resource}`.")
        except Exception as exc:
            print(f"[Memory Bank] Warning deleting `{mb_resource}`: {exc}")
    else:
        print("[Memory Bank] No Memory Bank Engine found to delete.")


def clean_all() -> None:
    """Executes full cleanup: BigQuery + GCS, Memory Bank erasure, and deletion of Agent + Memory Bank."""
    print("=== Step 1: Cleaning BigQuery Results Table & GCS Bucket ===")
    clean_storage_and_bq()

    print("\n=== Step 2: Erasing All Memories in Memory Bank ===")
    erase_all_memories()

    print("\n=== Step 3: Deleting Deployed Agent & Memory Bank Reasoning Engines ===")
    delete_agent_and_memory_bank()

    print("\n=== Clean All Complete ===")


if __name__ == "__main__":
    clean_all()
