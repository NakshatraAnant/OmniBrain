-- 0002_knowledge: collections, documents (immutable versions), chunks with pgvector + FTS (14.2.3), contradictions.
CREATE TABLE collections (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  name text NOT NULL,
  description text,
  owner text NOT NULL DEFAULT 'owner',
  freshness_ttl_days int,
  visibility text NOT NULL DEFAULT 'company' CHECK (visibility IN ('system','company','project','private')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, name)
);

CREATE TABLE documents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  collection text NOT NULL,
  title text NOT NULL,
  source_type text NOT NULL CHECK (source_type IN ('internal','web','upload','connector','seed')),
  source_uri text,
  publisher text,
  licence text NOT NULL DEFAULT 'internal',
  credibility text NOT NULL DEFAULT 'B' CHECK (credibility IN ('A','B','C','D','E')),
  jurisdiction text,
  status text NOT NULL DEFAULT 'ingesting' CHECK (status IN ('ingesting','ready','failed','superseded','retired','deleted')),
  current_version int NOT NULL DEFAULT 0,
  content_hash text,
  mime text,
  size_bytes bigint,
  published_at date,
  fetched_at timestamptz NOT NULL DEFAULT now(),
  freshness_ttl_days int,
  error text,
  created_by uuid REFERENCES users(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  retired_at timestamptz,
  deleted_at timestamptz
);
CREATE INDEX ON documents (tenant_id, collection, status);
CREATE INDEX ON documents (tenant_id, content_hash);

CREATE TABLE document_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  version int NOT NULL,
  content_hash text NOT NULL,
  storage_uri text NOT NULL,
  parser text,
  status text NOT NULL DEFAULT 'ingesting' CHECK (status IN ('ingesting','ready','failed','superseded')),
  chunk_count int NOT NULL DEFAULT 0,
  stats jsonb NOT NULL DEFAULT '{}',
  error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (document_id, version)
);

CREATE TABLE chunks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  project_id uuid REFERENCES projects(id) ON DELETE CASCADE,
  document_id uuid NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  doc_version int NOT NULL,
  collection text NOT NULL,
  seq int NOT NULL,
  section_path text NOT NULL DEFAULT '',
  element text,
  competency_ids text[] NOT NULL DEFAULT '{}',
  contextual_header text NOT NULL DEFAULT '',
  text text NOT NULL,
  summary text,
  tokens int NOT NULL,
  hash text NOT NULL,
  page int,
  visibility text NOT NULL DEFAULT 'company',
  source jsonb NOT NULL DEFAULT '{}',
  credibility text NOT NULL DEFAULT 'B',
  licence text NOT NULL DEFAULT 'internal',
  jurisdiction text,
  valid_from date,
  valid_to date,
  freshness_ttl_days int,
  fetched_at timestamptz NOT NULL DEFAULT now(),
  superseded_by uuid REFERENCES chunks(id) ON DELETE SET NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','superseded','retired')),
  embedding vector(384),
  embedding_model text,
  tsv tsvector GENERATED ALWAYS AS (
    setweight(to_tsvector('english', coalesce(contextual_header, '')), 'A') || setweight(to_tsvector('english', text), 'B')
  ) STORED,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64);
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX ON chunks (tenant_id, collection, status);
CREATE INDEX ON chunks (document_id, doc_version);
CREATE INDEX ON chunks (tenant_id, company_id);

CREATE TABLE contradictions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants(id),
  company_id uuid REFERENCES companies(id) ON DELETE CASCADE,
  chunk_a uuid NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
  chunk_b uuid NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
  subject text,
  description text NOT NULL,
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','dismissed')),
  resolution text,
  winner_chunk uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  resolved_at timestamptz,
  UNIQUE (chunk_a, chunk_b)
);

DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['collections','documents','document_versions','chunks','contradictions'] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('CREATE POLICY tenant_isolation ON %I USING (tenant_id = app_tenant() AND app_company_ok(company_id)) '
                   'WITH CHECK (tenant_id = app_tenant() AND app_company_ok(company_id))', t);
  END LOOP;
END $$;
GRANT SELECT, INSERT, UPDATE, DELETE ON collections, documents, document_versions, chunks, contradictions TO omnibrain_app;
