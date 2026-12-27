#!/bin/sh
set -e

# Wait for PostgreSQL using Python socket/psycopg check
python - <<'EOF'
import os, time, psycopg

dsn = os.environ.get("DATABASE_URL") or (
    f"postgresql://{os.environ.get('POSTGRES_USER', 'docvault')}:"
    f"{os.environ.get('POSTGRES_PASSWORD', 'docvault_secret')}@"
    f"{os.environ.get('POSTGRES_HOST', 'db')}:"
    f"{os.environ.get('POSTGRES_PORT', '5432')}/"
    f"{os.environ.get('POSTGRES_DB', 'docvault')}"
)

for attempt in range(30):
    try:
        with psycopg.connect(dsn, connect_timeout=2):
            print("PostgreSQL is ready.")
            break
    except Exception as exc:
        print(f"Waiting for PostgreSQL ({attempt + 1}/30): {exc}")
        time.sleep(2)
else:
    raise SystemExit("PostgreSQL did not become ready in time.")
EOF

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput
fi

if [ "${SEED_DEMO_ON_STARTUP:-false}" = "true" ]; then
    python manage.py seed_demo_data
fi

exec "$@"
