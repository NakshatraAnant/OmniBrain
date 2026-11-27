#!/bin/bash
# Runs once on first container start (as the postgres superuser).
# omnibrain_owner: owns schema objects, runs migrations (BYPASSRLS so SECURITY DEFINER helpers work).
# omnibrain_app:   runtime role used by api/worker — NO BYPASSRLS, so row-level security always applies.
set -euo pipefail
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
  CREATE ROLE omnibrain_owner LOGIN PASSWORD '${OMNIBRAIN_OWNER_PASSWORD:-omnibrain_owner}' BYPASSRLS CREATEDB;
  CREATE ROLE omnibrain_app LOGIN PASSWORD '${OMNIBRAIN_APP_PASSWORD:-omnibrain_app}' NOBYPASSRLS;
  -- template1 gets the extensions first (below) so scratch DBs created by the owner inherit them
  CREATE DATABASE omnibrain OWNER omnibrain_owner;
  CREATE DATABASE omnibrain_test OWNER omnibrain_owner;
EOSQL
for db in template1 omnibrain omnibrain_test; do
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$db" <<-EOSQL
  CREATE EXTENSION IF NOT EXISTS pgcrypto;
  CREATE EXTENSION IF NOT EXISTS vector;
  CREATE EXTENSION IF NOT EXISTS citext;
  ALTER SCHEMA public OWNER TO omnibrain_owner;
  REVOKE CREATE ON SCHEMA public FROM PUBLIC;
EOSQL
done
