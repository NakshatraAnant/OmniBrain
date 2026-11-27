-- 0003_memory: scoped memory items (14.4.2 + 14.5 taxonomy), episodes, decisions (14.4.5), prediction ledger,
-- deletion requests & certificates.
CREATE TABLE memory_items (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  owner_user_id uuid NOT NULL REFERENCES users(id),
  scope text NOT NULL CHECK (scope IN ('user','company','project')),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  memory_type text NOT NULL DEFAULT 'semantic' CHECK (memory_type IN
    ('user','company','brand','project','operational','episodic','semantic','procedural','decision','knowledge','historical_outcome')),
  kind text NOT NULL CHECK (kind IN ('preference','fact','metric','policy','lesson','procedure','event')),
  statement text NOT NULL,
  value jsonb,
  source_type text NOT NULL CHECK (source_type IN ('user_stated','derived','connector','document','task')),
  source_ref text,
  confidence text NOT NULL CHECK (confidence IN ('confirmed','likely','tentative')),
  status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate','active','rejected','superseded','deleted')),
  version int NOT NULL DEFAULT 1,
  lineage_id uuid NOT NULL DEFAULT gen_random_uuid(),
  valid_from timestamptz,
  valid_to timestamptz,
  review_at timestamptz,
  superseded_by uuid REFERENCES memory_items(id) ON DELETE SET NULL,
  statement_hash text NOT NULL,
  allow_external boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  deleted_at timestamptz,
  embedding vector(384),
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', statement)) STORED,
  CONSTRAINT memory_scope_fields CHECK (
    (scope = 'user' AND company_id IS NULL AND project_id IS NULL)
    OR (scope = 'company' AND company_id IS NOT NULL AND project_id IS NULL)
    OR (scope = 'project' AND company_id IS NOT NULL AND project_id IS NOT NULL))
);
CREATE INDEX ON memory_items (tenant_id, scope, company_id, project_id, status);
CREATE INDEX memory_embedding_hnsw ON memory_items USING hnsw (embedding vector_cosine_ops);
CREATE INDEX memory_tsv_gin ON memory_items USING gin (tsv);
CREATE INDEX ON memory_items (lineage_id);

CREATE TABLE episodes (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  occurred_at timestamptz NOT NULL,
  title text NOT NULL,
  description text,
  source_ref text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE decisions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  title text NOT NULL,
  decided_at timestamptz,
  decided_by uuid REFERENCES users(id),
  context text,
  alternatives jsonb NOT NULL DEFAULT '[]',
  assumptions jsonb NOT NULL DEFAULT '[]',
  evidence_refs jsonb NOT NULL DEFAULT '[]',
  expected_outcomes jsonb NOT NULL DEFAULT '[]',
  actual_outcomes jsonb,
  lessons text,
  confidence text CHECK (confidence IN ('High','Medium','Low')),
  confidence_reason text,
  uncertainty_type text CHECK (uncertainty_type IN ('risk','uncertainty','deep_uncertainty')),
  evidence_grade text CHECK (evidence_grade IN ('A','B','C','D','E')),
  reversibility text,
  what_would_change text,
  status text NOT NULL CHECK (status IN ('proposed','approved','executed','reviewed','reversed')),
  review_dates date[] NOT NULL DEFAULT '{}',
  reverses_decision uuid REFERENCES decisions(id),
  created_by_task uuid REFERENCES tasks(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE predictions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  decision_id uuid REFERENCES decisions(id) ON DELETE CASCADE,
  metric text NOT NULL,
  value numeric NOT NULL,
  low numeric NOT NULL,
  high numeric NOT NULL,
  interval_level numeric NOT NULL DEFAULT 0.8,
  probability numeric CHECK (probability IS NULL OR (probability >= 0 AND probability <= 1)),
  horizon_date date NOT NULL,
  actual numeric,
  error numeric,
  in_interval boolean,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','void')),
  created_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  CHECK (low <= value AND value <= high)
);

CREATE TABLE deletion_requests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE SET NULL,
  kind text NOT NULL CHECK (kind IN ('memory','document','company','project','export')),
  target_id uuid,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','running','completed','failed')),
  requested_by uuid REFERENCES users(id),
  requested_at timestamptz NOT NULL DEFAULT now(),
  due_by timestamptz NOT NULL DEFAULT now() + interval '24 hours',
  completed_at timestamptz,
  certificate jsonb,
  artifact_uri text
);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['memory_items','episodes','decisions','predictions','deletion_requests'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant() AND app_company_ok(company_id)) '
                   'WITH CHECK (tenant_id = app_tenant() AND app_company_ok(company_id))', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE, DELETE ON memory_items, episodes, decisions, predictions, deletion_requests TO omnibrain_app;
