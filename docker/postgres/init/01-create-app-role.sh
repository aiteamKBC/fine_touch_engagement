#!/bin/sh
# SUPERSEDED 2026-12-12 (T016 rev.): applies only to the legacy local Docker volume.
# Runs once, on first initialisation of the project's own Postgres volume.
# Creates the least-privilege application role and the application database (T006).
set -eu
psql -v ON_ERROR_STOP=1 \
     -v app_user="$POSTGRES_APP_USER" -v app_password="$POSTGRES_APP_PASSWORD" -v app_db="$POSTGRES_APP_DB" \
     --username "$POSTGRES_USER" --dbname postgres <<'SQL'
CREATE ROLE :"app_user" LOGIN CREATEDB PASSWORD :'app_password';
CREATE DATABASE :"app_db" OWNER :"app_user" ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE :"app_db" FROM PUBLIC;
\connect :"app_db"
ALTER SCHEMA public OWNER TO :"app_user";
SQL
