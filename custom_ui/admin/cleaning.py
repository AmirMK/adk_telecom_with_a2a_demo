#!/usr/bin/env python3
"""Admin script 1: Truncates the agent's BigQuery results table and deletes all chart objects in GCS."""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import importlib.util
from pathlib import Path

# Allow running from either project root (`python3 admin/cleaning.py`) or `admin/` (`python3 cleaning.py`)
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "")
GCP_LOCATION = os.getenv("GCP_LOCATION", "us-central1")
BUCKET_NAME = os.getenv("BUCKET_NAME", "")
BQ_TABLE_ID = os.getenv(
    "BQ_TABLE_ID",
    f"{GCP_PROJECT_ID}.telcom_demo.telemetry_analysis_results" if GCP_PROJECT_ID else "",
)
MEMORY_BANK_AGENT_ENGINE_ID = os.getenv("MEMORY_BANK_AGENT_ENGINE_ID", "")


def get_access_token() -> str:
    """Fetches a GCP OAuth2 Bearer token via gcloud CLI or google.auth."""
    gcloud_candidates = [
        "gcloud",
        os.path.expanduser("~/google-cloud-sdk/bin/gcloud"),
        "/usr/local/bin/gcloud",
        "/opt/homebrew/bin/gcloud",
    ]
    for gcloud_bin in gcloud_candidates:
        try:
            proc = subprocess.run(
                [gcloud_bin, "auth", "print-access-token"],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
            token = proc.stdout.strip()
            if token:
                return token
        except Exception:
            continue

    try:
        import google.auth
        import google.auth.transport.requests

        creds, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        creds.refresh(google.auth.transport.requests.Request())
        if creds.token:
            return creds.token
    except Exception as exc:
        raise RuntimeError(
            f"Unable to obtain GCP access token via gcloud or ADC: {exc}"
        ) from exc

    raise RuntimeError(
        "Unable to obtain GCP access token. Please ensure `gcloud auth login` is active."
    )


def gcp_rest_request(
    url: str,
    method: str = "GET",
    payload: dict | None = None,
) -> dict:
    """Performs an authenticated JSON REST request against Google Cloud APIs."""
    token = get_access_token()
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-goog-user-project": GCP_PROJECT_ID,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} ({url}): {err_body}") from exc


def truncate_bq_results_table() -> None:
    """Truncates the agent's BigQuery output table (`BQ_TABLE_ID`)."""
    print(f"[BigQuery] Truncating table `{BQ_TABLE_ID}`...")
    url = f"https://bigquery.googleapis.com/bigquery/v2/projects/{GCP_PROJECT_ID}/queries"
    try:
        resp = gcp_rest_request(
            url,
            method="POST",
            payload={
                "query": f"TRUNCATE TABLE `{BQ_TABLE_ID}`",
                "useLegacySql": False,
            },
        )
        if resp.get("jobComplete") is not False:
            print(f"[BigQuery] Successfully truncated `{BQ_TABLE_ID}`.")
        else:
            print(f"[BigQuery] Truncate job submitted for `{BQ_TABLE_ID}`.")
    except Exception as exc:
        print(f"[BigQuery] Warning while truncating `{BQ_TABLE_ID}`: {exc}")


def clear_gcs_bucket() -> None:
    """Deletes all objects (visualizations/artifacts) in the agent's GCS bucket (`BUCKET_NAME`)."""
    bucket_name = BUCKET_NAME.removeprefix("gs://")
    print(f"[GCS] Listing and deleting all objects in `gs://{bucket_name}`...")

    list_url = f"https://storage.googleapis.com/storage/v1/b/{bucket_name}/o"
    items: list[dict] = []
    page_token = None

    while True:
        url = (
            f"{list_url}?pageToken={urllib.parse.quote(page_token)}"
            if page_token
            else list_url
        )
        resp = gcp_rest_request(url, method="GET")
        items.extend(resp.get("items") or [])
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    if not items:
        print(f"[GCS] Bucket `gs://{bucket_name}` is already empty (0 objects).")
        return

    deleted_count = 0
    for item in items:
        obj_name = item.get("name")
        if not obj_name:
            continue
        encoded_name = urllib.parse.quote(obj_name, safe="")
        del_url = f"https://storage.googleapis.com/storage/v1/b/{bucket_name}/o/{encoded_name}"
        gcp_rest_request(del_url, method="DELETE")
        deleted_count += 1

    print(f"[GCS] Deleted {deleted_count} object(s) from `gs://{bucket_name}`.")


def clean_storage_and_bq() -> None:
    """Runs both BigQuery table truncation and GCS artifact bucket cleanup."""
    truncate_bq_results_table()
    clear_gcs_bucket()


if __name__ == "__main__":
    clean_storage_and_bq()
