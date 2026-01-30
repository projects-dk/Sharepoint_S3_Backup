import json
import requests
import msal
import boto3
from datetime import datetime, timezone
import os
import sys

# =========================================================
# CONFIG
# =========================================================

STATE_FILE = "delta_state.json"
FIRST_RUN = not os.path.exists(STATE_FILE)

GRAPH_TIMEOUT = 30
AIRTABLE_TIMEOUT = 15

# Backup scope
BACKUP_ROOT_FOLDER = "/General"

# =========================================================
# LOAD CONFIG
# =========================================================

with open("secrets.json") as f:
    secrets = json.load(f)

with open("config.json") as f:
    config = json.load(f)

# =========================================================
# LOAD / INIT STATE
# =========================================================

if FIRST_RUN:
    state = {
        "delta_link": None,
        "files": {}   # file_id -> minimal fingerprint
    }
else:
    with open(STATE_FILE) as f:
        state = json.load(f)
        state.setdefault("files", {})

# =========================================================
# AUTH (MICROSOFT GRAPH)
# =========================================================

app = msal.ConfidentialClientApplication(
    secrets["client_id"],
    authority=f"https://login.microsoftonline.com/{secrets['tenant_id']}",
    client_credential=secrets["client_secret"]
)

token = app.acquire_token_for_client(
    scopes=["https://graph.microsoft.com/.default"]
)

if "access_token" not in token:
    print("❌ Failed to acquire Microsoft Graph token")
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {token['access_token']}"
}

# =========================================================
# S3 CLIENT
# =========================================================

s3 = boto3.client(
    "s3",
    aws_access_key_id=secrets["aws"]["access_key"],
    aws_secret_access_key=secrets["aws"]["secret_key"],
    region_name=secrets["aws"]["region"]
)

BUCKET = secrets["aws"]["bucket"]

# =========================================================
# HELPERS
# =========================================================

def extract_actor(actor_block):
    if not actor_block:
        return ""
    if actor_block.get("user"):
        return actor_block["user"].get("displayName", "")
    if actor_block.get("application"):
        return actor_block["application"].get("displayName", "")
    return ""

def fingerprint(item, parent_path):
    return {
        "m": item["lastModifiedDateTime"],
        "h": item.get("file", {}).get("hashes", {}).get("quickXorHash"),
        "p": parent_path,
        "n": item["name"]
    }

# =========================================================
# AIRTABLE LOGGER
# =========================================================

def log_file_to_airtable(item, s3_key):
    airtable = secrets["airtable"]

    url = f"https://api.airtable.com/v0/{airtable['base_id']}/{airtable['table']}"

    payload = {
        "records": [
            {
                "fields": {
                    "Log Created At": datetime.now(timezone.utc).isoformat(),
                    "File Name": item["name"],
                    "SharePoint Path": item.get("parentReference", {}).get("path", ""),
                    "Created By": extract_actor(item.get("createdBy")),
                    "Created At": item.get("createdDateTime"),
                    "Modified By": extract_actor(item.get("lastModifiedBy")),
                    "Modified At": item.get("lastModifiedDateTime"),
                    "File Size": item.get("size", 0),
                    "S3 Upload Path": f"s3://{BUCKET}/{s3_key}"
                }
            }
        ]
    }

    r = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {airtable['token']}",
            "Content-Type": "application/json"
        },
        json=payload,
        timeout=AIRTABLE_TIMEOUT
    )

    if r.status_code not in (200, 201):
        raise Exception(r.text)

# =========================================================
# SITE + DRIVE
# =========================================================

site = config["sites"][0]
site_id = site["site_id"]

drives = requests.get(
    f"https://graph.microsoft.com/v1.0/sites/{site_id}/drives",
    headers=headers,
    timeout=GRAPH_TIMEOUT
).json()["value"]

drive = next(d for d in drives if d["name"] == "Documents")
drive_id = drive["id"]

# =========================================================
# DELTA INITIALIZATION
# =========================================================

if FIRST_RUN:
    print("FIRST RUN → baseline scan only (NO uploads)")
    delta_url = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/root/delta"
else:
    print("Incremental delta run")
    delta_url = state["delta_link"]

files_uploaded = 0
seen_in_run = set()
delta_run_success = True

# =========================================================
# DELTA LOOP
# =========================================================

while delta_url:
    resp = requests.get(
        delta_url,
        headers=headers,
        timeout=GRAPH_TIMEOUT
    ).json()

    for item in resp.get("value", []):

        if "file" not in item:
            continue

        parent_path = item.get("parentReference", {}).get("path", "")
        if BACKUP_ROOT_FOLDER not in parent_path:
            continue

        file_id = item["id"]

        if file_id in seen_in_run:
            continue
        seen_in_run.add(file_id)

        current_fp = fingerprint(item, parent_path)
        previous_fp = state["files"].get(file_id)

        # BASELINE: only record fingerprint
        if FIRST_RUN:
            state["files"][file_id] = current_fp
            continue

        # Incremental change detection
        if previous_fp == current_fp:
            continue

        # Build S3 key
        modified_dt = datetime.fromisoformat(
            item["lastModifiedDateTime"].replace("Z", "+00:00")
        )
        ts = modified_dt.strftime("%Y-%m-%d_%H-%M-%S")
        name, ext = os.path.splitext(item["name"])
        final_name = f"{name}_{ts}{ext}"

        relative_path = parent_path.split("root:/")[-1].lstrip("/")
        s3_key = f"{relative_path}/{final_name}"

        print(f"Uploading: {s3_key}")

        try:
            content_url = (
                f"https://graph.microsoft.com/v1.0/"
                f"drives/{drive_id}/items/{file_id}/content"
            )

            file_bytes = requests.get(
                content_url,
                headers=headers,
                timeout=GRAPH_TIMEOUT
            ).content

            s3.put_object(
                Bucket=BUCKET,
                Key=s3_key,
                Body=file_bytes
            )

            log_file_to_airtable(item, s3_key)
            state["files"][file_id] = current_fp
            files_uploaded += 1

        except Exception as e:
            delta_run_success = False
            print(f"❌ Failed: {item['name']} → {e}")

    delta_url = resp.get("@odata.nextLink")

    if delta_run_success and "@odata.deltaLink" in resp:
        state["delta_link"] = resp["@odata.deltaLink"]

# =========================================================
# SAVE STATE
# =========================================================

if delta_run_success:
    with open(STATE_FILE, "w") as f:
        json.dump(state, f)
else:
    print("⚠️ Run incomplete — state NOT updated")

# =========================================================
# FINAL OUTPUT
# =========================================================

if FIRST_RUN:
    print("Baseline scan completed successfully.")
    print("No uploads performed.")
else:
    print(f"Backup completed successfully. Files uploaded: {files_uploaded}")
