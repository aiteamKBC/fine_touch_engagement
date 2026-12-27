#!/usr/bin/env bash
# Read-only pre-deployment checks for the Fine Touch VPS. Makes NO database changes.
# Usage (as the service user):  sudo -u finetouch bash deploy/scripts/preflight.sh
set -euo pipefail

APP=/opt/finetouch-ec
ENV_FILE=/etc/finetouch-ec/production.env
set -a; . "$ENV_FILE"; set +a
cd "$APP/backend"
PY=.venv/bin/python

echo "== 1. System checks (errors fail the run)"
"$PY" manage.py check --deploy --fail-level ERROR

echo "== 2. Database identity (expected Neon project/branch/endpoint)"
"$PY" manage.py verify_database_target

echo "== 3. Migrations: the database must already match the code"
if ! "$PY" manage.py migrate --check; then
  echo "STOP: unapplied migrations. Do not run migrate without the owner's written authorisation"
  echo "      (Engineering/ENVIRONMENTS.md §4). Plan for review:"
  "$PY" manage.py migrate --plan
  exit 1
fi

echo "== 4. Telephony state (expected: not_configured before provider integration)"
"$PY" - <<'PY'
import django
django.setup()
from apps.telephony import status
s = status.summary()
print(s)
assert s["test_mode"] is False, "test adapter must never run in production"
PY

echo "== 5. Celery tasks registered"
"$PY" - <<'PY'
import django
django.setup()
from config.celery import app
app.loader.import_default_modules()
assert "calls.run_maintenance" in app.tasks
print("calls.run_maintenance registered; queue:", app.conf.task_default_queue)
assert "orders.expire_due" in app.tasks  # native sales daily expiry (B041 R-1)
print("orders.expire_due registered; beat entry:", app.conf.beat_schedule["orders-expire"]["schedule"])
PY
echo "Preflight OK"
