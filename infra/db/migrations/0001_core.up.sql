-- 0001_core: tenancy, identity, companies/projects, tasks & execution records, approvals,
-- audit (append-only, hash-chained, partitioned), cost events, policies, kill switch.
-- Blueprint 17.11 schema, extended with tenant_id on every row (17.8 data isolation) and RLS on every tenant table.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS citext;

-- RLS helpers ------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION app_tenant() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$;

CREATE OR REPLACE FUNCTION app_user() RETURNS uuid LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$;

-- company_scope: '*' => every company of the tenant; 'uuid,uuid' => only those; '' => none.
-- Rows with NULL company_id are tenant-level (system knowledge, owner-level memory).
CREATE OR REPLACE FUNCTION app_company_ok(c uuid) RETURNS boolean LANGUAGE sql STABLE AS
$$ SELECT c IS NULL
       OR coalesce(current_setting('app.company_scope', true), '') = '*'
       OR coalesce(c = ANY (string_to_array(nullif(current_setting('app.company_scope', true), ''), ',')::uuid[]), false) $$;

-- Tenancy & identity -----------------------------------------------------------------------
CREATE TABLE tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  plan text NOT NULL DEFAULT 'personal',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  email citext UNIQUE NOT NULL,
  display_name text,
  role text NOT NULL CHECK (role IN ('owner','admin','member','viewer','auditor','approver')),
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','invited','suspended')),
  approval_limit_inr numeric(14,2),
  created_at timestamptz NOT NULL DEFAULT now(),
  last_login_at timestamptz
);

CREATE TABLE companies (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  name text NOT NULL,
  industry_pack text,
  currency char(3) NOT NULL DEFAULT 'INR',
  fiscal_year_start int NOT NULL DEFAULT 4 CHECK (fiscal_year_start BETWEEN 1 AND 12),
  profile jsonb NOT NULL DEFAULT '{}',
  settings jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','archived','deleting')),
  is_sample boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, name)
);

CREATE TABLE user_company_grants (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('admin','member','viewer','auditor','approver')),
  approval_limit_inr numeric(14,2),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, company_id)
);

CREATE TABLE invitations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  email citext NOT NULL,
  role text NOT NULL,
  company_grants jsonb NOT NULL DEFAULT '[]',
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','revoked','expired')),
  invited_by uuid REFERENCES users(id),
  token_hash text,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Global auth tables (no business data; looked up before tenant context is known).
CREATE TABLE passkey_credentials (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  credential_id bytea UNIQUE NOT NULL,
  public_key bytea NOT NULL,
  sign_count bigint NOT NULL DEFAULT 0,
  transports text[] NOT NULL DEFAULT '{}',
  name text,
  created_at timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz
);

CREATE TABLE auth_challenges (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id uuid REFERENCES users(id) ON DELETE CASCADE,
  purpose text NOT NULL CHECK (purpose IN ('register','authenticate','step_up')),
  challenge bytea NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE sessions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  token_hash text UNIQUE NOT NULL,
  csrf_token text NOT NULL,
  auth_method text NOT NULL CHECK (auth_method IN ('passkey','oidc','dev')),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  idle_expires_at timestamptz NOT NULL,
  strong_auth_at timestamptz,
  revoked_at timestamptz,
  user_agent text
);
CREATE INDEX ON sessions (user_id);

CREATE TABLE enrollment_tokens (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  purpose text NOT NULL CHECK (purpose IN ('passkey_enroll','bridge_enroll')),
  token_hash text UNIQUE NOT NULL,
  expires_at timestamptz NOT NULL,
  used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- SECURITY DEFINER lookups used by the auth layer before tenant context exists.
CREATE OR REPLACE FUNCTION auth_user_by_email(p_email text)
RETURNS TABLE (id uuid, tenant_id uuid, email citext, role text, status text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
$$ SELECT id, tenant_id, email, role, status FROM users WHERE email = p_email::citext $$;

CREATE OR REPLACE FUNCTION auth_user_by_id(p_id uuid)
RETURNS TABLE (id uuid, tenant_id uuid, email citext, role text, status text, display_name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
$$ SELECT id, tenant_id, email, role, status, display_name FROM users WHERE id = p_id $$;

CREATE OR REPLACE FUNCTION auth_touch_login(p_id uuid) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = public AS
$$ UPDATE users SET last_login_at = now() WHERE id = p_id $$;

-- Business structure ----------------------------------------------------------------------
CREATE TABLE projects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  name text NOT NULL,
  goal text,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','paused','archived')),
  memory_scope text NOT NULL DEFAULT 'project',
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, name)
);

CREATE TABLE goals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  title text NOT NULL,
  metric text,
  target numeric,
  due_date date,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','achieved','dropped')),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE kpis (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  name text NOT NULL,
  unit text,
  target numeric,
  direction text NOT NULL DEFAULT 'up' CHECK (direction IN ('up','down')),
  warn_pct numeric NOT NULL DEFAULT 10,
  source text NOT NULL DEFAULT 'manual',
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (company_id, name)
);

CREATE TABLE kpi_observations (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
  kpi_id uuid NOT NULL REFERENCES kpis(id) ON DELETE CASCADE,
  observed_at date NOT NULL,
  value numeric NOT NULL,
  source_ref text,
  is_sample boolean NOT NULL DEFAULT false,
  UNIQUE (kpi_id, observed_at)
);

-- Tasks & execution -----------------------------------------------------------------------
CREATE TABLE tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid NOT NULL REFERENCES companies(id),
  project_id uuid REFERENCES projects(id),
  parent_task_id uuid REFERENCES tasks(id),
  created_by uuid NOT NULL REFERENCES users(id),
  goal text NOT NULL,
  intent text,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','planning','awaiting_approval','running','verifying','done','failed','cancelled')),
  status_reason text,
  specialist_ids text[] NOT NULL DEFAULT '{}',
  budget_usd numeric(10,4) NOT NULL DEFAULT 2.00,
  autonomy_max text NOT NULL DEFAULT 'C2' CHECK (autonomy_max ~ '^C[0-8]$'),
  require_plan_approval boolean NOT NULL DEFAULT false,
  origin text NOT NULL DEFAULT 'user' CHECK (origin IN ('user','scheduled','workflow','eval')),
  idempotency_key text,
  attachments uuid[] NOT NULL DEFAULT '{}',
  plan jsonb,
  result jsonb,
  assignee text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  started_at timestamptz,
  ended_at timestamptz,
  UNIQUE (tenant_id, idempotency_key)
);
CREATE INDEX ON tasks (tenant_id, company_id, status, created_at DESC);

CREATE TABLE task_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  workflow_id text NOT NULL,
  attempt int NOT NULL DEFAULT 1,
  started_at timestamptz,
  ended_at timestamptz,
  status text NOT NULL,
  cost_usd numeric(10,4) NOT NULL DEFAULT 0,
  trace_id text
);
CREATE INDEX ON task_runs (task_id);

CREATE TABLE steps (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  task_run_id uuid NOT NULL REFERENCES task_runs(id) ON DELETE CASCADE,
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  seq int NOT NULL,
  kind text NOT NULL CHECK (kind IN ('plan','llm','tool','compute','verify','approval','retrieve','synthesize')),
  name text,
  specialist_id text,
  status text NOT NULL,
  input_ref text,
  output_ref text,
  detail jsonb NOT NULL DEFAULT '{}',
  error text,
  started_at timestamptz,
  ended_at timestamptz,
  UNIQUE (task_run_id, seq)
);
CREATE INDEX ON steps (task_id);

CREATE TABLE approvals (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id),
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  kind text NOT NULL DEFAULT 'tool' CHECK (kind IN ('tool','plan','workflow')),
  action_class text NOT NULL CHECK (action_class ~ '^C[0-8]$'),
  requested_action jsonb NOT NULL,
  impact jsonb NOT NULL,
  reversibility text NOT NULL,
  provenance jsonb NOT NULL DEFAULT '{}',
  why text,
  status text NOT NULL CHECK (status IN ('pending','approved','rejected','expired')),
  decided_by uuid REFERENCES users(id),
  decided_at timestamptz,
  decision_note text,
  modification jsonb,
  delegated_to uuid REFERENCES users(id),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON approvals (tenant_id, status, expires_at);

-- One decision per approval, enforced by the database (17.15.5 idempotency).
CREATE TABLE approval_decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  approval_id uuid NOT NULL UNIQUE REFERENCES approvals(id) ON DELETE CASCADE,
  decision text NOT NULL CHECK (decision IN ('approve','reject','modify','expire')),
  user_id uuid REFERENCES users(id),
  note text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE tool_calls (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id),
  task_id uuid REFERENCES tasks(id) ON DELETE CASCADE,
  step_id uuid REFERENCES steps(id) ON DELETE CASCADE,
  tool text NOT NULL,
  tool_version text NOT NULL,
  specialist_id text,
  action_class text NOT NULL CHECK (action_class IN ('C0','C1','C2','C3','C4','C5','C6','C7','C8')),
  args_hash text NOT NULL,
  args_redacted jsonb NOT NULL DEFAULT '{}',
  policy_decision text NOT NULL CHECK (policy_decision IN ('allow','require_approval','deny')),
  policy_rule_ids text[] NOT NULL DEFAULT '{}',
  policy_reasons text[] NOT NULL DEFAULT '{}',
  approval_id uuid REFERENCES approvals(id),
  idempotency_key text NOT NULL UNIQUE,
  result_status text,
  result_hash text,
  untrusted_output boolean NOT NULL DEFAULT false,
  mode text NOT NULL DEFAULT 'live' CHECK (mode IN ('live','mock','simulation')),
  latency_ms int,
  error text,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON tool_calls (step_id);
CREATE INDEX ON tool_calls (tenant_id, created_at DESC);

CREATE TABLE model_calls (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id),
  task_id uuid REFERENCES tasks(id) ON DELETE CASCADE,
  step_id uuid REFERENCES steps(id) ON DELETE SET NULL,
  task_class text NOT NULL,
  provider text NOT NULL,
  model text NOT NULL,
  mode text NOT NULL CHECK (mode IN ('live','mock')),
  input_tokens int NOT NULL DEFAULT 0,
  output_tokens int NOT NULL DEFAULT 0,
  cost_usd numeric(12,6) NOT NULL DEFAULT 0,
  latency_ms int,
  prompt_version text,
  status text NOT NULL,
  fallback_used boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON model_calls (task_id);

-- Task event stream (SSE source; id is the SSE event id used for Last-Event-ID replay).
CREATE TABLE task_events (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id),
  task_id uuid NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
  type text NOT NULL,
  data jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON task_events (task_id, id);

CREATE TABLE idempotency_keys (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  scope text NOT NULL,
  key text NOT NULL,
  request_hash text NOT NULL,
  response jsonb,
  status_code int,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  PRIMARY KEY (tenant_id, scope, key)
);

-- Cost metering ---------------------------------------------------------------------------
CREATE TABLE cost_events (
  id bigserial PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id),
  task_id uuid REFERENCES tasks(id) ON DELETE SET NULL,
  specialist_id text,
  kind text NOT NULL CHECK (kind IN ('model','tool','search','storage','embedding','compute')),
  model text,
  tool text,
  units numeric,
  usd numeric(12,6) NOT NULL,
  simulated boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON cost_events (tenant_id, company_id, created_at);
CREATE INDEX ON cost_events (task_id);

CREATE TABLE budgets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  monthly_cap_usd numeric(12,2) NOT NULL,
  hard_cap boolean NOT NULL DEFAULT true,
  alert_thresholds int[] NOT NULL DEFAULT '{50,80,100}',
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX budgets_scope_uq ON budgets (tenant_id, coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid));

CREATE TABLE budget_alerts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  month date NOT NULL,
  threshold int NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX budget_alerts_uq ON budget_alerts (tenant_id, coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), month, threshold);

-- Governance ------------------------------------------------------------------------------
CREATE TABLE policies (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  name text NOT NULL,
  rule jsonb NOT NULL,
  version int NOT NULL,
  active boolean NOT NULL DEFAULT true,
  source_hash text NOT NULL,
  note text,
  created_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX policies_version_uq ON policies (tenant_id, coalesce(company_id, '00000000-0000-0000-0000-000000000000'::uuid), name, version);

CREATE TABLE kill_switches (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  active boolean NOT NULL DEFAULT true,
  reason text NOT NULL,
  activated_by uuid REFERENCES users(id),
  activated_at timestamptz NOT NULL DEFAULT now(),
  released_by uuid REFERENCES users(id),
  released_at timestamptz
);
CREATE INDEX ON kill_switches (tenant_id, active);

CREATE TABLE settings (
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  key text NOT NULL,
  value jsonb NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (tenant_id, key)
);

CREATE TABLE notifications (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  user_id uuid REFERENCES users(id) ON DELETE CASCADE,
  kind text NOT NULL,
  severity text NOT NULL DEFAULT 'info' CHECK (severity IN ('info','warning','critical')),
  title text NOT NULL,
  body text,
  link text,
  push_status text,
  read_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON notifications (tenant_id, created_at DESC);

CREATE TABLE push_subscriptions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  endpoint text NOT NULL UNIQUE,
  p256dh text NOT NULL,
  auth text NOT NULL,
  user_agent text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- Audit log: append-only, per-tenant hash chain, monthly range partitions (17.11).
CREATE TABLE audit_events (
  id bigserial,
  tenant_id uuid NOT NULL,
  seq bigint NOT NULL,
  actor text NOT NULL,
  action text NOT NULL,
  target text,
  details text NOT NULL,          -- canonical JSON text (exact bytes hashed)
  details_hash text NOT NULL,
  prev_hash text,
  hash text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, created_at)
) PARTITION BY RANGE (created_at);
CREATE INDEX ON audit_events (tenant_id, seq);

CREATE OR REPLACE FUNCTION ensure_audit_partition(p_month date) RETURNS text LANGUAGE plpgsql AS $$
DECLARE v_start date := date_trunc('month', p_month)::date; v_end date := (date_trunc('month', p_month) + interval '1 month')::date;
        v_name text := 'audit_events_' || to_char(v_start, 'YYYYMM');
BEGIN
  IF to_regclass(v_name) IS NULL THEN
    EXECUTE format('CREATE TABLE %I PARTITION OF audit_events FOR VALUES FROM (%L) TO (%L)', v_name, v_start, v_end);
    -- partitions are only reachable through the parent (which carries RLS + insert-only grants)
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', v_name);
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'omnibrain_app') THEN EXECUTE format('REVOKE ALL ON %I FROM omnibrain_app', v_name); END IF;
  END IF;
  RETURN v_name;
END $$;

DO $$ DECLARE m date; BEGIN
  FOR m IN SELECT generate_series(date '2026-01-01', date '2027-12-01', interval '1 month')::date LOOP
    PERFORM ensure_audit_partition(m);
  END LOOP;
END $$;
CREATE TABLE audit_events_default PARTITION OF audit_events DEFAULT;

CREATE OR REPLACE FUNCTION audit_ts(t timestamptz) RETURNS text LANGUAGE sql IMMUTABLE AS
$$ SELECT to_char(t AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') $$;

CREATE OR REPLACE FUNCTION audit_append(p_tenant uuid, p_actor text, p_action text, p_target text, p_details text)
RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE v_prev text; v_seq bigint; v_ts timestamptz := clock_timestamp(); v_dh text; v_hash text; v_id bigint;
BEGIN
  IF p_tenant IS DISTINCT FROM app_tenant() THEN
    RAISE EXCEPTION 'audit_append tenant mismatch' USING ERRCODE = '42501';
  END IF;
  PERFORM pg_advisory_xact_lock(hashtextextended('audit:' || p_tenant::text, 0));
  SELECT a.hash, a.seq INTO v_prev, v_seq FROM audit_events a WHERE a.tenant_id = p_tenant ORDER BY a.seq DESC LIMIT 1;
  v_seq := coalesce(v_seq, 0) + 1;
  v_dh := encode(digest(p_details, 'sha256'), 'hex');
  v_hash := encode(digest(concat_ws('|', coalesce(v_prev, 'GENESIS'), p_tenant::text, v_seq::text, p_actor, p_action,
                                    coalesce(p_target, ''), v_dh, audit_ts(v_ts)), 'sha256'), 'hex');
  INSERT INTO audit_events (tenant_id, seq, actor, action, target, details, details_hash, prev_hash, hash, created_at)
  VALUES (p_tenant, v_seq, p_actor, p_action, p_target, p_details, v_dh, v_prev, v_hash, v_ts)
  RETURNING id INTO v_id;
  RETURN v_id;
END $$;

CREATE OR REPLACE FUNCTION audit_block_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF coalesce(current_setting('omnibrain.audit_retention', true), '') = 'on' AND TG_OP = 'DELETE' THEN
    RETURN OLD;  -- retention job (owner role, break-glass setting) may drop expired rows
  END IF;
  RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = '42501';
END $$;
CREATE TRIGGER audit_events_immutable BEFORE UPDATE OR DELETE ON audit_events
  FOR EACH ROW EXECUTE FUNCTION audit_block_mutation();

-- Row-level security ----------------------------------------------------------------------
DO $$
DECLARE t text;
BEGIN
  -- tables with company_id: tenant + company scope
  FOREACH t IN ARRAY ARRAY['companies_self','projects','goals','kpis','kpi_observations','tasks','approvals','tool_calls',
                           'model_calls','task_events','cost_events','budgets','budget_alerts','policies','kill_switches','notifications']
  LOOP
    IF t = 'companies_self' THEN CONTINUE; END IF;
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant() AND app_company_ok(company_id)) '
                   'WITH CHECK (tenant_id = app_tenant() AND app_company_ok(company_id))', t);
  END LOOP;
  -- tables keyed only by tenant
  FOREACH t IN ARRAY ARRAY['users','user_company_grants','invitations','task_runs','steps','approval_decisions',
                           'idempotency_keys','settings','push_subscriptions','audit_events']
  LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())', t);
  END LOOP;
END $$;

-- companies: the row's own id is the company scope
ALTER TABLE companies ENABLE ROW LEVEL SECURITY;
ALTER TABLE companies FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON companies USING (tenant_id = app_tenant() AND app_company_ok(id))
  WITH CHECK (tenant_id = app_tenant() AND app_company_ok(id));

ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON tenants USING (id = app_tenant()) WITH CHECK (id = app_tenant());

-- Privileges for the runtime role (no DDL, no BYPASSRLS; audit/cost rows are insert-only).
GRANT USAGE ON SCHEMA public TO omnibrain_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO omnibrain_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO omnibrain_app;
REVOKE UPDATE, DELETE ON audit_events FROM omnibrain_app;
DO $$ DECLARE p text; BEGIN
  FOR p IN SELECT inhrelid::regclass::text FROM pg_inherits WHERE inhparent = 'audit_events'::regclass LOOP
    EXECUTE format('REVOKE ALL ON %s FROM omnibrain_app', p);
  END LOOP;
END $$;
REVOKE UPDATE, DELETE ON cost_events FROM omnibrain_app;
REVOKE INSERT, UPDATE, DELETE ON tenants FROM omnibrain_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO omnibrain_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO omnibrain_app;
