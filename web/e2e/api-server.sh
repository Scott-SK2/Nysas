#!/usr/bin/env bash
# API pour les tests de bout en bout : base dédiée remise à zéro, données fictives, assistant de démonstration.
set -euo pipefail
cd "$(dirname "$0")/../../backend"
[ -d .venv ] && source .venv/bin/activate
export APP_ENV=local MFA_ENFORCED=false LLM_PROVIDER=demo STT_PROVIDER=demo WEB_ORIGIN="${E2E_WEB_ORIGIN:-http://127.0.0.1:3100}"
# Tâches exécutées sur place (pas de worker), fichiers dans un dossier jetable, faux antivirus, pas de push.
export CELERY_TASK_ALWAYS_EAGER=true FILE_STORAGE=local FILE_SCANNER="${E2E_FILE_SCANNER:-signature}" CLAMD_HOST="${E2E_CLAMD_HOST:-localhost}" PUSH_PROVIDER=
FILES_LOCAL_DIR="$(mktemp -d)"; export FILES_LOCAL_DIR
export DATABASE_URL="${E2E_DATABASE_URL:-postgres://nysas:nysas@localhost:5432/nysas_e2e}"
python manage.py migrate --noinput >/dev/null
python manage.py flush --noinput >/dev/null
python manage.py seed_demo --password "$E2E_PASSWORD" >/dev/null
exec python manage.py runserver 127.0.0.1:8010 --noreload
