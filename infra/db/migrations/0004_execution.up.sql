-- 0004_execution: Postgres-backed durable workflow engine (ADR-004), activity ledger (idempotency),
-- signals (approvals/cancel), side-effect ledger, integrations & credential references, vault, OAuth state,
-- verified webhooks, tool settings, artifacts, workflow builder definitions, schedules, trace spans.
CREATE TABLE workflow_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  task_id uuid REFERENCES tasks(id) ON DELETE CASCADE,
  workflow text NOT NULL,
  input jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','waiting','paused','completed','failed','cancelled')),
  wait_reason text,
  next_run_at timestamptz NOT NULL DEFAULT now(),
  deadline_at timestamptz,
  lease_owner text,
  lease_expires_at timestamptz,
  attempts int NOT NULL DEFAULT 0,
  checkpoint jsonb NOT NULL DEFAULT '{}',
  result jsonb,
  error text,
  origin text NOT NULL DEFAULT 'user',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX workflow_runs_due ON workflow_runs (status, next_run_at);
CREATE INDEX ON workflow_runs (task_id);

CREATE TABLE workflow_activities (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  run_id uuid NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
  activity_key text NOT NULL,
  kind text NOT NULL,
  side_effect boolean NOT NULL DEFAULT false,
  status text NOT NULL CHECK (status IN ('started','completed','failed','compensated')),
  attempts int NOT NULL DEFAULT 0,
  result jsonb,
  error text,
  compensation jsonb,
  started_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz,
  UNIQUE (run_id, activity_key)
);

CREATE TABLE workflow_signals (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  run_id uuid NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
  name text NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}',
  consumed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON workflow_signals (run_id, name);

-- Local ledger of completed external operations (check-then-act idempotency, 14.7).
CREATE TABLE side_effect_ledger (
  idempotency_key text PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  tool text NOT NULL,
  result jsonb NOT NULL,
  external_ref text,
  compensated_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Simulated external systems used by mock connectors (clearly labelled; never presented as live).
CREATE TABLE connector_mock_objects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  provider text NOT NULL,
  object_type text NOT NULL,
  external_id text NOT NULL,
  data jsonb NOT NULL,
  status text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (provider, object_type, external_id)
);

CREATE TABLE vault_secrets (
  ref text PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  ciphertext bytea NOT NULL,
  key_version int NOT NULL DEFAULT 1,
  created_at timestamptz NOT NULL DEFAULT now(),
  rotated_at timestamptz,
  revoked_at timestamptz
);

CREATE TABLE integrations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  provider text NOT NULL,
  mode text NOT NULL CHECK (mode IN ('live','mock')),
  scopes text[] NOT NULL DEFAULT '{}',
  status text NOT NULL CHECK (status IN ('pending','connected','expired','error','revoked')),
  credential_ref text REFERENCES vault_secrets(ref),
  account_label text,
  health jsonb NOT NULL DEFAULT '{}',
  last_health_at timestamptz,
  rate_limit jsonb NOT NULL DEFAULT '{}',
  error text,
  connected_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  revoked_at timestamptz
);
CREATE UNIQUE INDEX integrations_active_uq ON integrations (tenant_id, coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), provider)
  WHERE status <> 'revoked';

CREATE TABLE oauth_states (
  state text PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  provider text NOT NULL,
  code_verifier text NOT NULL,
  redirect_uri text NOT NULL,
  scopes text[] NOT NULL DEFAULT '{}',
  expires_at timestamptz NOT NULL,
  used_at timestamptz
);

CREATE TABLE webhook_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  provider text NOT NULL,
  event_id text NOT NULL,
  verified boolean NOT NULL,
  payload jsonb NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  processed_at timestamptz,
  UNIQUE (provider, event_id)
);

CREATE TABLE tool_settings (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  tool text NOT NULL,
  enabled boolean NOT NULL DEFAULT true,
  note text,
  updated_by uuid REFERENCES users(id),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, tool)
);

CREATE TABLE tool_health (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  tool text NOT NULL,
  status text NOT NULL CHECK (status IN ('healthy','degraded','disabled','unknown')),
  detail text,
  checked_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, tool)
);

CREATE TABLE artifacts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE SET NULL,
  task_id uuid REFERENCES tasks(id) ON DELETE SET NULL,
  kind text NOT NULL,
  title text NOT NULL,
  mime text NOT NULL,
  storage_uri text NOT NULL,
  hash text NOT NULL,
  size_bytes bigint NOT NULL,
  version int NOT NULL DEFAULT 1,
  lineage_id uuid NOT NULL DEFAULT gen_random_uuid(),
  is_draft boolean NOT NULL DEFAULT true,
  verification jsonb,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON artifacts (tenant_id, company_id, created_at DESC);

CREATE TABLE workflow_definitions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  name text NOT NULL,
  description text,
  version int NOT NULL DEFAULT 1,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')),
  spec jsonb NOT NULL,
  source_playbook text,
  created_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  published_at timestamptz,
  UNIQUE (tenant_id, name, version)
);

CREATE TABLE schedules (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  name text NOT NULL,
  goal text,
  workflow_definition_id uuid REFERENCES workflow_definitions(id) ON DELETE CASCADE,
  interval_minutes int NOT NULL CHECK (interval_minutes >= 5),
  next_run_at timestamptz NOT NULL,
  last_run_at timestamptz,
  enabled boolean NOT NULL DEFAULT true,
  paused_by_killswitch boolean NOT NULL DEFAULT false,
  usual_volume numeric,
  created_by uuid NOT NULL REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE trace_spans (
  span_id text PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  trace_id text NOT NULL,
  parent_span_id text,
  task_id uuid REFERENCES tasks(id) ON DELETE CASCADE,
  name text NOT NULL,
  kind text NOT NULL,
  status text NOT NULL,
  attributes jsonb NOT NULL DEFAULT '{}',
  started_at timestamptz NOT NULL,
  ended_at timestamptz,
  duration_ms int
);
CREATE INDEX ON trace_spans (trace_id);
CREATE INDEX ON trace_spans (task_id);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['workflow_runs','side_effect_ledger','connector_mock_objects','integrations','oauth_states',
                           'webhook_events','artifacts','workflow_definitions','schedules','trace_spans'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant() AND app_company_ok(company_id)) '
                   'WITH CHECK (tenant_id = app_tenant() AND app_company_ok(company_id))', t);
  END LOOP;
  FOREACH t IN ARRAY ARRAY['workflow_activities','workflow_signals','vault_secrets','tool_settings','tool_health'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())', t);
  END LOOP;
END $$;

-- Worker claim: cross-tenant scheduling metadata only. Returns ids; the worker then opens a tenant-scoped
-- transaction for the real work. SECURITY DEFINER runs as the owner role (BYPASSRLS) for this narrow query.
CREATE OR REPLACE FUNCTION wf_claim(p_worker text, p_lease_s int)
RETURNS TABLE (run_id uuid, tenant_id uuid, company_id uuid, workflow text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
  RETURN QUERY
  WITH c AS (
    SELECT r.id FROM workflow_runs r
    WHERE (r.status = 'pending' AND r.next_run_at <= now())
       OR (r.status = 'waiting' AND r.next_run_at <= now())
       OR (r.status = 'running' AND r.lease_expires_at < now())
    ORDER BY r.next_run_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
  UPDATE workflow_runs w SET status = 'running', lease_owner = p_worker,
         lease_expires_at = now() + make_interval(secs => p_lease_s), attempts = w.attempts + 1, updated_at = now()
  FROM c WHERE w.id = c.id
  RETURNING w.id, w.tenant_id, w.company_id, w.workflow;
END $$;

CREATE OR REPLACE FUNCTION wf_heartbeat(p_run uuid, p_worker text, p_lease_s int) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = public AS $$
  UPDATE workflow_runs SET lease_expires_at = now() + make_interval(secs => p_lease_s)
  WHERE id = p_run AND lease_owner = p_worker AND status = 'running' RETURNING true $$;

CREATE OR REPLACE FUNCTION wf_due_schedules()
RETURNS TABLE (schedule_id uuid, tenant_id uuid, company_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
  SELECT id, tenant_id, company_id FROM schedules WHERE enabled AND next_run_at <= now() $$;

CREATE OR REPLACE FUNCTION wf_tenants() RETURNS TABLE (tenant_id uuid)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$ SELECT id FROM tenants $$;

GRANT EXECUTE ON FUNCTION wf_claim(text, int), wf_heartbeat(uuid, text, int), wf_due_schedules(), wf_tenants() TO omnibrain_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON workflow_runs, workflow_activities, workflow_signals, side_effect_ledger,
  connector_mock_objects, vault_secrets, integrations, oauth_states, webhook_events, tool_settings, tool_health, artifacts,
  workflow_definitions, schedules, trace_spans TO omnibrain_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO omnibrain_app;
