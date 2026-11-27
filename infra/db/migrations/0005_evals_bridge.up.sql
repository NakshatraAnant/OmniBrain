-- 0005_evals_bridge: specialist config registry, evaluation runs/results with evidence (Vol XVI), specialist levels,
-- bridge devices and signed bridge tasks (17.2.9).
CREATE TABLE specialist_versions (
  specialist_id text NOT NULL,
  version text NOT NULL,
  config jsonb NOT NULL,
  config_hash text NOT NULL,
  prompt_hash text NOT NULL,
  loaded_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (specialist_id, version, config_hash)
);

CREATE TABLE eval_runs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  suite text NOT NULL,
  benchmark_version text NOT NULL,
  specialist_id text,
  specialist_version text,
  config_hash text,
  prompt_hash text,
  model_route text NOT NULL,
  model_mode text NOT NULL CHECK (model_mode IN ('live','mock','n/a')),
  status text NOT NULL CHECK (status IN ('running','completed','error')),
  total int NOT NULL DEFAULT 0,
  passed int NOT NULL DEFAULT 0,
  failed int NOT NULL DEFAULT 0,
  blocked int NOT NULL DEFAULT 0,
  metrics jsonb NOT NULL DEFAULT '{}',
  threshold jsonb NOT NULL DEFAULT '{}',
  suite_passed boolean,
  cost_usd numeric(12,6) NOT NULL DEFAULT 0,
  duration_ms int,
  git_sha text,
  triggered_by text,
  error text,
  started_at timestamptz NOT NULL DEFAULT now(),
  ended_at timestamptz
);
CREATE INDEX ON eval_runs (tenant_id, suite, started_at DESC);

CREATE TABLE eval_results (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  run_id uuid NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
  case_id text NOT NULL,
  status text NOT NULL CHECK (status IN ('passed','failed','blocked','error')),
  score numeric,
  passed boolean,
  critical_failure boolean NOT NULL DEFAULT false,
  latency_ms int,
  cost_usd numeric(12,6) NOT NULL DEFAULT 0,
  evidence jsonb NOT NULL DEFAULT '{}',
  reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_id, case_id)
);

CREATE TABLE devices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  user_id uuid NOT NULL REFERENCES users(id),
  name text NOT NULL,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','active','revoked')),
  csr_pem text,
  cert_pem text,
  cert_fingerprint text UNIQUE,
  cert_serial text,
  capabilities jsonb NOT NULL DEFAULT '{"folders": [], "commands": []}',
  enrolled_at timestamptz,
  last_seen_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE bridge_tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  device_id uuid NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  task_id uuid REFERENCES tasks(id) ON DELETE SET NULL,
  kind text NOT NULL CHECK (kind IN ('list_dir','read_file','run_command')),
  args jsonb NOT NULL,
  signed_envelope text NOT NULL,
  signature text NOT NULL,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sent','completed','rejected','failed','expired')),
  result jsonb,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  completed_at timestamptz
);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['eval_runs','eval_results','devices','bridge_tasks'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant()) WITH CHECK (tenant_id = app_tenant())', t);
  END LOOP;
END $$;

-- Bridge gateway authenticates devices by client-certificate fingerprint before tenant context exists.
CREATE OR REPLACE FUNCTION bridge_device_by_fingerprint(p_fp text)
RETURNS TABLE (id uuid, tenant_id uuid, user_id uuid, status text, capabilities jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS
$$ SELECT id, tenant_id, user_id, status, capabilities FROM devices WHERE cert_fingerprint = p_fp $$;
GRANT EXECUTE ON FUNCTION bridge_device_by_fingerprint(text) TO omnibrain_app;

GRANT SELECT, INSERT, UPDATE, DELETE ON specialist_versions, eval_runs, eval_results, devices, bridge_tasks TO omnibrain_app;
