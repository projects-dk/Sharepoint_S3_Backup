# SharePoint to S3 Backup System

## Overview

This project implements an automated, incremental backup system that synchronises files from **Microsoft SharePoint** to **Amazon S3** using the **Microsoft Graph Delta API**.  
The system efficiently backs up only *meaningful changes* (content updates, renames, moves, or metadata changes), avoiding duplicate uploads while preserving the original SharePoint folder structure.

The backup runs on an **AWS EC2 instance**, is scheduled via **cron**, and maintains a lightweight state file to ensure reliability, idempotency, and crash safety at scale.

---

## What This System Backs Up

- **Source:** Microsoft SharePoint  
- **Library:** Documents  
- **Scope:** Entire **General** folder and all its subfolders  

### Backup Behaviour

- **Baseline run:** Captures file state only (no uploads)
- **Incremental runs:** Upload files only when a meaningful change is detected

---

## Backup Frequency & Execution

- Runs automatically via a **cron job** on the EC2 instance
- Scheduled at **12:00 AM EST**
- Designed for **large datasets** (300k+ files, 700+ GB)

---

## Backup Destination (Amazon S3)

- **Bucket:** `s3://medxprts-report-data-backup/`

### Structure

- SharePoint folder hierarchy is preserved **exactly** in S3

### Access

- Controlled via **AWS IAM permissions**
- Accessible through the **AWS Management Console** using authorised credentials

---

## Audit & Logging

### Execution Logs

- Stored locally on the EC2 instance under the `logs/` directory

### File-Level Audit Logs

Each uploaded file is logged to **Airtable**, capturing:

- File name  
- SharePoint path  
- Created by / Created at  
- Modified by / Modified at  
- File size  
- S3 upload path  
- Log creation timestamp  

This ensures **full traceability and audit readiness**.

---

## State Management (Delta Handling)

The system maintains a lightweight `delta_state.json` file that stores:

- Microsoft Graph `deltaLink`
- Minimal fingerprint per file (ID, modified timestamp, hash, path, name)

### Guarantees

- No duplicate uploads  
- Safe restarts after crashes or disconnections  
- Correct handling of Graph delta replays  

⚠️ **Important:**  
Deleting `delta_state.json` forces a **fresh baseline scan** (no uploads). Incremental behaviour resumes automatically after this scan.

---

## Failure Detection & Monitoring

If a backup fails or does not run:

- Expected EC2 logs and Airtable entries will be missing
- This absence acts as the **primary failure indicator**

### Optional Extensions

- Cron health checks  
- Email alerts  

---

## Deployment & Operations

- **Runtime Environment:** AWS EC2 (Linux)
- **Language:** Python 3

### Key Dependencies

- `msal` – Microsoft authentication  
- `requests` – HTTP calls  
- `boto3` – AWS S3 interaction  

### Execution

- Managed via `run_backup.sh`
- Scheduled using `crontab`

---

## Key Design Principles

- Incremental and idempotent backups  
- No unnecessary uploads  
- Scales to hundreds of thousands of files  
- Crash-safe and restart-safe  
- Full auditability  

---

## Notes

- Do **not** edit production code directly on EC2; upload changes via SCP
- Ensure cron jobs do **not overlap**
- Baseline runs may take several hours for large SharePoint libraries — this is expected
