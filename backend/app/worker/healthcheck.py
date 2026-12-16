"""Container healthcheck: exit 0 if the worker heartbeat is younger than 30 seconds."""

import sys
from datetime import UTC, datetime

from app.db.session import SessionLocal
from app.modules.admin.models import AppSetting

with SessionLocal() as db:
    row = db.get(AppSetting, "worker_heartbeat")
age = (datetime.now(UTC) - datetime.fromisoformat(row.value["last_seen"])).total_seconds() if row else 1e9
sys.exit(0 if age < 30 else 1)
