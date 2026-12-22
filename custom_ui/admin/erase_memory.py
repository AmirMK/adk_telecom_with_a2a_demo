#!/usr/bin/env python3
"""Admin script 3: Erases all memories (Structured & Unstructured) from the Memory Bank."""

import sys
from pathlib import Path

# Allow running from either project root (`python3 admin/erase_memory.py`) or `admin/` (`python3 erase_memory.py`)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from admin.cleaning import GCP_LOCATION, gcp_rest_request
from admin.read_memory import list_all_memories_rest, resolve_memory_bank_resource_name


def erase_all_memories() -> None:
    """Deletes all memory entries in the dedicated Memory Bank Reasoning Engine."""
    mb_resource = resolve_memory_bank_resource_name()
    if not mb_resource:
        print("[Memory Bank] No Memory Bank Engine found in metadata or config.")
        return

    print(f"[Memory Bank] Listing memories in `{mb_resource}`...")
    try:
        memories = list_all_memories_rest(mb_resource)
    except Exception as exc:
        print(f"[Memory Bank] Could not list memories: {exc}")
        return

    if not memories:
        print("[Memory Bank] Memory Bank is already empty (0 memories).")
        return

    deleted_count = 0
    for mem in memories:
        mem_name = mem.get("name")
        if mem_name:
            del_url = f"https://{GCP_LOCATION}-aiplatform.googleapis.com/v1beta1/{mem_name}"
            gcp_rest_request(del_url, method="DELETE")
            deleted_count += 1

    print(f"[Memory Bank] Erased {deleted_count} memory entry(ies) from `{mb_resource}`.")


if __name__ == "__main__":
    erase_all_memories()
