# ADR-002: PostgreSQL 16 as primary store incl. pgvector and full-text search
Status: Accepted · 17.2.3, 17.2.4

## Decision
Transactional data, documents/chunks (JSONB metadata), embeddings (pgvector HNSW, cosine) and keyword search (generated tsvector +
GIN) live in one Postgres. Hybrid retrieval with Reciprocal Rank Fusion (k = 60) is a single SQL statement. Row-level security on every
tenant table; the runtime role has no BYPASSRLS; RLS also enforces company scope through the `app.company_scope` setting.

## Consequences
One backup/restore path (local drill: 11 s). Very large corpora may later need a dedicated vector engine behind `retrieval.search`.
