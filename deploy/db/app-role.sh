#!/bin/sh
# Tia'i's PostgreSQL application role: owner of the database and its
# tables, WITHOUT superuser. The POSTGRES_USER account, the superuser created
# by the image, is now only used for administration (backups, this script).
#
# Why: a superuser can read and write any file in the
# container and run a program there (COPY … TO PROGRAM). An SQL injection or
# a compromised dependency on the backend side would then take over the
# database server; with this role, it stops at Tia'i's tables.
#
# Two uses, one script (idempotent):
#   - new database: mounted in /docker-entrypoint-initdb.d, the image runs it
#     when the volume is first initialised;
#   - existing database: run it once, before the version upgrade —
#       docker compose exec db sh /docker-entrypoint-initdb.d/10-app-role.sh
#     It creates the role, gives it the database, the public schema and all tables
#     (their sequences follow).
#
# Read by the image with `source` when it is not executable: no `exit`, and no
# `set -e`, which would outlive the script.

: "${POSTGRES_APP_USER:=tiai_app}"
if [ -z "${POSTGRES_APP_PASSWORD:-}" ]; then
  echo "app-role.sh: POSTGRES_APP_PASSWORD is empty — application role not created" >&2
  return 1 2>/dev/null || exit 1
fi

psql -v ON_ERROR_STOP=1 \
  --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_user="$POSTGRES_APP_USER" -v app_password="$POSTGRES_APP_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE %I LOGIN', :'app_user')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'app_user') \gexec
SELECT format(
  'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
  :'app_user', :'app_password'
) \gexec
SELECT format('ALTER DATABASE %I OWNER TO %I', current_database(), :'app_user') \gexec
SELECT format('ALTER SCHEMA public OWNER TO %I', :'app_user') \gexec
SELECT format('ALTER TABLE public.%I OWNER TO %I', tablename, :'app_user')
FROM pg_tables WHERE schemaname = 'public' \gexec
SELECT format('ALTER VIEW public.%I OWNER TO %I', viewname, :'app_user')
FROM pg_views WHERE schemaname = 'public' \gexec
SQL
echo "app-role.sh: role '$POSTGRES_APP_USER' ready (not superuser, owner of $POSTGRES_DB)"
