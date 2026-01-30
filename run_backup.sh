#!/bin/bash

# Always use absolute paths in cron
PROJECT_DIR="/home/ec2-user/sharepoint_s3_backup_final"
VENV_DIR="$PROJECT_DIR/venv"
LOG_DIR="$PROJECT_DIR/logs"

TIMESTAMP=$(date -u +"%Y-%m-%d_%H-%M-%S")

cd "$PROJECT_DIR" || exit 1

source "$VENV_DIR/bin/activate"

python backup_flatworld_last24h.py >> "$LOG_DIR/backup_$TIMESTAMP.log" 2>&1
